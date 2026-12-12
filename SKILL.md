---
name: video-digest
description: 把视频（尤其 B站）降维成 agent 能读的材料——字幕全文 + 关键帧拼图，然后读文字、看图来提取视频信息。当用户给出视频链接（B站 / YouTube / b23.tv 等）并要求总结、提取信息、"看看这个视频讲了什么"、看教程 / 插件介绍 / 演示类视频时使用。不适用于音频文件转写，也不适用于只要视频元数据（标题、时长、播放量）的场景。
---

# 视频信息提取

把「视频链接 → 可读材料 → 结论」这条流水线跑完。

## 核心事实：agent 看不了视频流

必须降维。工具走两条通道，**两条都要用**：

| 通道 | 拿到什么 | 覆盖 |
|---|---|---|
| 字幕 | `transcript.md`，带时间戳全文 | B站约 60% 视频有 AI 字幕 |
| 关键帧 | `sheets/*.jpg`，每张 12 格拼图 | 100%，且能补字幕的错 |

❗**两条通道是互补关系，不是备选关系**（2026-10-12 实测）：

- AI 字幕**有识别错误**：把 `MoSearch` 听成 `MOSEARCH`、`DSH Neon` 听成 `dh neon`、`DSH University Office` 听成 `Dsa h university office`
- **关键数据常常只在画面上**：某个 DSH 插件榜单视频，字幕里完全没有 `14,329 个在架 / 4,603 个有效下载`、也没有 npm 包名 `dsh-plugin-shopping-catalog`，这些**只出现在画面里**

→ 只看字幕会漏关键数字和专有名词，只看画面会漏口播细节。

## 怎么跑

```powershell
node E:\dsh\config\video-digest\watch-video.mjs "<视频链接>"
```

参数：

| 参数 | 说明 |
|---|---|
| `--frames 60` | 关键帧目标数（默认 60）。2~3 分钟视频用 24~40 足够 |
| `--scene` | 场景采样：每槽取画面变化最强点之后 0.5 秒的落定帧，快速演示/翻页/切窗口不会被均匀采样漏掉 |
| `--subs-only` | 只要字幕不下载视频，几秒完成 |
| `--at 1:23,4:56` | 抽指定时间点的**全分辨率**单帧，用来看清画面小字 |
| `--region x,y,w,h` | 配合 `--at`：裁一块并放大，用来读界面/终端里的小字 |
| `--height 480` | 下载画质上限（默认 480p，抽帧够用） |

产出在 `E:\dsh\config\video-digest\out\<BV号>\`：`transcript.md`、`sheets/sheet-NN.jpg`、`meta.json`、`run.log`。

❗**沙箱下不用再复制整棵目录**：本文件在 `~/.dsh/skills/video-digest`（junction 指过来），
`workspace-write` 时 DSH 把 skill 目录当只读资源，`.tmp\` 和 `out\` 都写不进去。
脚本会自动降级（临时目录 → `<cwd>\.video-digest-tmp`，输出 → `<cwd>\.video-digest-out`），
降级时会打印一行 `· …默认位置不可写，改用 <实际路径>`，**去那个路径找产出**，不要以为失败了。

## 拿到产出后怎么做

1. `read` 读 `transcript.md` —— 主体内容
2. 用 `read_image` 逐张看 `sheets/*.jpg` —— **必须看**，用来校正字幕错字、抓画面上的数字 / 包名 / 代码 / 界面
3. 拼图看不清的细节 → 看 `meta.json` 的 `frames` 定位时间点 → `--at <时间点>` 抽全分辨率单帧再看；
   如果是**界面/终端里的小字**（不是整屏），加 `--region x,y,w,h` 按原始像素裁一块并放大，比全屏单帧清楚得多
4. 演示类视频（快速翻页、频繁切窗口、直播切片）直接用 `--scene`：均匀采样会漏掉一闪而过的关键画面。
   `meta.sampling.mode` 为 `scene` 时看 `maxGap` 判断最大盲区；`uniform-fallback` 表示切点太少已回退
5. 给结论时区分「口播说的」和「画面写的」；专有名词以**画面**为准

## 硬规则（踩过的坑，别重踩）

- ❗**B站字幕必须登录**才拿得到。cookie 已存在 `video-digest\cookies.txt`，脚本自动使用。
  脚本会先查 `nav.code` 再查 `isLogin`：风控（-352）报接口错误，只有明确未登录才提示扫码；
  要字幕的默认用法会 **exit 2** 并打印修复命令，**不再把它当成「视频没有字幕」**
  （2026-11-14 修：以前失效时会静默输出「B站返回空列表」，看起来像视频没字幕，实际是登录过期）。
  明确带了 `--frames` / `--at`（只看画面）时不会中断，会继续抽帧，最后仍以 exit 2 标出「本次没有字幕」
- ❗**退出码要分开读**：0 = 拿到字幕或确认视频确实没字幕；2 = 登录失效（只此一种）；1 = 取字幕/下载/抽帧**失败**。
  看到 1 不能说「视频没字幕」——`meta.json` 里 `subtitleError` / `login` 会写明原因。cookies.txt 为空、nav 风控、字幕 JSON 拉取失败都走 1
- ❗**b23.tv 短链也能取字幕**：脚本等 yt-dlp 解析出真实 BV 后再补做登录自检和 wbi 取字幕；多 P 链接（`?p=2`）用对应分 P 的 cid
- ❗本次没拿到字幕时，脚本会删掉目录里上一次的 `transcript.md`，避免旧字幕被当成本次结果；读到「有 transcript.md」也要先看退出码
- ❗**yt-dlp 拿不到 B站字幕**（它报 `subtitles=[]`）。抽 34 个视频实测：yt-dlp 说 0 个有字幕，直接调 B站 API 实际 20 个有。字幕是本工具自己实现 **wbi 签名直连** `x/player/wbi/v2` 拿的。
  **不要**试图用 `yt-dlp --write-auto-subs` 去解决 B站字幕问题
- ❗B站约 **40% 视频没有 AI 字幕**（本次实测 14/34；登录态正常时才成立）。这时只能靠画面硬字幕读，效果明显下降 —— **要主动把这一点告诉用户**，别假装读全了
- ❗**别用官方 `yt-dlp.exe`**：它是 PyInstaller onefile，在 DSH 沙箱里必然报
  `[PYI-xxxxx:ERROR] Failed to create parent directory structure.`。要用 `bin\yt-dlp`（zipapp + anaconda Python）
- ❗脚本里这些看着多余的代码**别删**，都是沙箱逼出来的：
  - 子进程 stdout/stderr 全部写文件句柄（受限令牌下 node 开不了管道）
  - 所有子进程的 `TEMP/TMP` 被改到脚本的 `.tmp\`（沙箱给的 `%TEMP%` 是 `...\Temp\dsh-xxxxxx`，**拒绝访问**）
  - yt-dlp 用 `-P temp:`，且 `--cookies` 指向一份**副本**（yt-dlp 会回写 cookie jar，还会加 CRLF）
- ❗**skill 目录只读时别复制整棵目录**：以前的做法是把 `watch-video.mjs` + `bin\` + `pylibs\` 复制到别处再跑，
  现在脚本自己降级到当前工作区（见「怎么跑」）。复制那一份只会让你改完源码忘了同步、跑到旧版本
- 抽帧完成后视频会自动删除（省空间）。要 `--at` 重抽，重跑一遍即可

## cookie 过期怎么办（约 1 个月一次）

直接跑（依赖路径已内置，不用再设 PYTHONPATH）：

```powershell
& python E:\dsh\config\video-digest\bili-login.py
```

**二维码会自动以置顶窗口弹到桌面**，手机 B站 App 扫码确认即可；窗口里的状态会跟着变（等待扫码 / 已扫码 / 登录成功）。
成功标志：日志出现 `COOKIE_SAVED`，且 cookie 里有 `SESSDATA`；成功后窗口自动关闭。
二维码 3 分钟过期，用户说看不到或过期就重跑一次。
