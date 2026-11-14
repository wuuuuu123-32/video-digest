# -*- coding: utf-8 -*-
"""
B 站扫码登录 → cookies.txt
==========================
用途：B 站现在不登录就拿不到任何字幕（含 CC / AI 字幕，2026-10 实测三条视频全为空），
      所以给 video-digest 准备一份登录 cookie。扫码一次，之后自动复用。

产出：
  cookies.txt               —— Netscape 格式，给 yt-dlp --cookies 用
  bili-refresh-token.txt    —— 备用，以后 cookie 过期可尝试刷新而不用重扫码
  out/bili-qr.png           —— 二维码，手机 B 站 App 扫

运行（依赖在 pylibs/，直接跑即可，二维码会自动弹到桌面）：
  python bili-login.py
"""
import os
import queue
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
# 依赖装在 pylibs/，这里直接加进 sys.path：不用再设 PYTHONPATH（2026-11-14）
sys.path.insert(0, os.path.join(HERE, 'pylibs'))

try:
    import requests
except ImportError:
    print('Missing package: requests')
    print('Install with: python -m pip install --target pylibs requests')
    sys.exit(4)

try:
    import qrcode
except ImportError:
    print('Missing package: qrcode[pil]')
    print('Install with: python -m pip install --target pylibs "qrcode[pil]"')
    sys.exit(4)

OUT = os.path.join(HERE, 'out')
COOKIE_FILE = os.path.join(HERE, 'cookies.txt')
TOKEN_FILE = os.path.join(HERE, 'bili-refresh-token.txt')
QR_PNG = os.path.join(OUT, 'bili-qr.png')

UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36')

S = requests.Session()
S.headers.update({'User-Agent': UA, 'Referer': 'https://www.bilibili.com/'})

STATUS = {0: '登录成功', 86038: '二维码已过期', 86090: '已扫码，等待你在手机上确认', 86101: '等待扫码'}


def _pump(root, seconds):
    """在等待期间持续处理 Tk 事件，让窗口能拖动、关闭、刷新。"""
    if root is None:
        time.sleep(seconds)
        return
    end = time.time() + seconds
    while time.time() < end:
        try:
            root.update()
        except Exception:
            return
        time.sleep(0.05)


def open_qr_window(png_path, tip_text):
    """把二维码用置顶窗口弹出来；Tk 不可用时退回系统看图程序。返回 (root, tip)。"""
    root = None
    try:
        import tkinter as tk
        from PIL import Image, ImageTk
        root = tk.Tk()
        root.title('B站扫码登录 · video-digest')
        root.attributes('-topmost', True)
        root.resizable(False, False)
        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        img = Image.open(png_path)
        # 目标宽度：尽量 560px，但必须放得进屏幕（高度还要给状态文字和边距留位置）
        max_w = min(560, int(sw * 0.55), max(240, int((sh - 170) * 0.8)))
        if img.size[0] > max_w:
            ratio = max_w / float(img.size[0])
            img = img.resize((max_w, int(img.size[1] * ratio)), Image.NEAREST)
            img.save(png_path)  # 回退到系统看图程序时也是放得下的尺寸
        photo = ImageTk.PhotoImage(img)
        lab = tk.Label(root, image=photo)
        lab.image = photo  # 防止被 GC
        lab.pack(padx=16, pady=(14, 4))
        tip = tk.Label(root, text=tip_text, font=('Microsoft YaHei UI', 11))
        tip.pack(pady=(0, 14))
        w, h = img.size[0] + 40, img.size[1] + 110
        root.geometry('%dx%d+%d+%d' % (w, h, (sw - w) // 2, max(0, (sh - h) // 2 - 40)))
        root.update()
        root.lift()  # 置顶显示，但不抢键盘焦点（避免打断用户正在输入的内容）
        return root, tip
    except Exception as e:
        print('弹窗失败（%s），改用系统默认程序打开：%s' % (e, png_path), flush=True)
        close_qr_window(root)  # ❗Tk 已创建但后续步骤失败时，别留一个假死窗口
        try:
            if sys.platform.startswith('win'):
                os.startfile(png_path)
            elif sys.platform == 'darwin':
                os.system('open "%s"' % png_path)
            else:
                os.system('xdg-open "%s"' % png_path)
        except Exception as e2:
            print('打开图片也失败了：%s' % e2, flush=True)
        return None, None


def close_qr_window(root):
    if root is None:
        return
    try:
        root.destroy()
    except Exception:
        pass


def _atomic_write(path, text):
    """先写 .tmp 再 replace：中途失败不会把原 cookie 弄坏。"""
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8', newline='\n') as f:
        f.write(text)
    os.replace(tmp, path)


def _poll_worker(key, q, seconds=180):
    """轮询放后台线程：主线程只负责刷新窗口，慢网时窗口也不会卡住。"""
    deadline = time.time() + seconds
    last = None
    while time.time() < deadline:
        time.sleep(2)
        try:
            p = S.get('https://passport.bilibili.com/x/passport-login/web/qrcode/poll',
                      params={'qrcode_key': key}, timeout=15).json()
        except Exception as e:  # 网络抖动不算失败，继续轮询
            q.put(('log', 'poll 异常: %s' % e))
            continue
        d = p.get('data') or {}
        code = d.get('code')
        msg = STATUS.get(code, 'code=%s' % code)
        if msg != last:
            q.put(('status', msg))
            last = msg
        if code in (0, 86038):
            q.put(('done', code, d))
            return
    q.put(('timeout', None, None))


def main():
    os.makedirs(OUT, exist_ok=True)

    r = S.get('https://passport.bilibili.com/x/passport-login/web/qrcode/generate', timeout=20)
    j = r.json()
    if j.get('code') != 0:
        print('生成二维码失败:', j)
        return 1

    url = j['data']['url']
    key = j['data']['qrcode_key']

    img = qrcode.make(url)
    img.save(QR_PNG)
    # 默认二维码约 490px：放大到 560px 宽，手机更好扫（窗口函数再按屏幕尺寸缩）
    try:
        from PIL import Image
        im = Image.open(QR_PNG)
        if im.size[0] < 560:
            im = im.resize((560, int(im.size[1] * 560 / float(im.size[0]))), Image.NEAREST)
            im.save(QR_PNG)
    except Exception as e:
        print('二维码放大失败（不影响扫码）：%s' % e, flush=True)

    print('QR_READY ' + QR_PNG, flush=True)
    root, tip = open_qr_window(QR_PNG, '用手机 B站 App 扫码，然后在手机上点「确认」')

    q = queue.Queue()
    threading.Thread(target=_poll_worker, args=(key, q), daemon=True).start()

    def show(text):
        nonlocal root, tip
        if tip is None:
            return
        try:
            tip.config(text=text)
            root.update()
        except Exception:
            root, tip = None, None  # 用户把窗口关了，不再更新

    while True:
        # 窗口保持响应：拖动 / 关闭 / 刷新（线程在跑网络请求，主线程不会卡）
        if root is not None:
            try:
                root.update()
            except Exception:
                root, tip = None, None
        try:
            item = q.get(timeout=0.1)
        except queue.Empty:
            continue

        kind = item[0]
        if kind == 'log':
            print(item[1], flush=True)
            continue
        if kind == 'status':
            print('[%s] %s' % (time.strftime('%H:%M:%S'), item[1]), flush=True)
            show(item[1])
            continue
        if kind == 'timeout':
            print('超时（180 秒内没扫），重跑一次即可', flush=True)
            close_qr_window(root)
            return 3

        code, d = item[1], item[2]
        if code == 86038:
            print('二维码过期了，重跑一次即可', flush=True)
            close_qr_window(root)
            return 2

        # code == 0：登录成功，先确认 SESSDATA 再落盘
        rows = ['# Netscape HTTP Cookie File', '# 由 bili-login.py 生成', '']
        names = []
        for c in S.cookies:
            dom = c.domain or ''
            if 'bilibili' not in dom and 'biligame' not in dom:
                continue
            # domain 以 . 开头才允许子域，Netscape 格式第二列必须是 TRUE/FALSE
            rows.append('\t'.join([
                dom,
                'TRUE' if dom.startswith('.') else 'FALSE',
                c.path or '/',
                'FALSE',
                str(int(c.expires)) if c.expires else '0',
                c.name,
                c.value or '',
            ]))
            names.append(c.name)

        if 'SESSDATA' not in names:
            # ❗没有 SESSDATA 就不覆盖：不能把一份可用的旧 cookie 换成无效的
            print('⚠ 没有 SESSDATA，登录没有真正完成；保留原有 cookies.txt 不覆盖', flush=True)
            show('登录未完成（没有 SESSDATA），请重跑')
            _pump(root, 1.5)
            close_qr_window(root)
            return 4

        _atomic_write(COOKIE_FILE, '\n'.join(rows) + '\n')
        if d.get('refresh_token'):
            _atomic_write(TOKEN_FILE, d['refresh_token'])

        print('COOKIE_SAVED ' + COOKIE_FILE, flush=True)
        print('收到 cookie: ' + ', '.join(names), flush=True)
        show('登录成功，cookies.txt 已更新')
        _pump(root, 1.5)  # 让用户看清成功提示
        close_qr_window(root)
        return 0


if __name__ == '__main__':
    sys.exit(main())