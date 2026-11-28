---
name: video-favorites-morning
description: >
  抖音收藏夹增量同步 + 视频转写 + 解析式早报生成技能。每日把个人抖音收藏中新增的
  视频整理到本地，生成逐字稿，再产出一份结构化「视频收藏早报」
  写入用户的 Obsidian Vault。适合做个人内容选题雷达、灵感沉淀与二次创作素材库。
  触发场景：抖音收藏转文字、收藏视频出逐字稿、每日收藏早报、抖音选题雷达、
  自动同步抖音收藏夹；以及「分析 / 安装 / 配置 / 装好能用 video-favorites-morning
  技能包」——收到这类意图时可参照「首次运行引导」给出配置到可用状态的完整流程；是否授权后续配置由用户决定。
description_zh: 收藏存了不看、想用找不着、素材进不了知识库？本技能每日自动增量同步你的抖音收藏，字幕优先、无字幕用本地 faster-whisper 转写，数据不出本机。从视频中提炼含一句话速览、核心看点、可借鉴角度与选题钩子的解析式早报，写入 Obsidian知识库。把收藏夹变成可检索、可引用、能直接开工的选题素材库。
description_en: Favorites sit unread, are hard to reuse, and never reach your knowledge base. This skill auto-syncs your newly saved Douyin favorites each day, prefers platform captions and falls back to local faster-whisper transcription so nothing leaves your machine. It distills each video into an analytical morning brief with a one-line overview, key takeaways, reusable angles and topic hooks, written into your Obsidian vault. Turn your favorites into a searchable, citable topic bank you can act on.
version: 1.0.0
author: 北辰
display_name: 视频收藏早报
display_name_en: Video Favorites Morning Brief
license: 免费使用授权协议 v1.0
visibility: public
tags: [抖音, 收藏同步, 自动化, 视频转写, Obsidian, 自媒体, 选题雷达]
---

# 视频收藏早报 · video-favorites-morning

> 作者：北辰 ｜ 用途：把「手机抖音收藏」变成「每日可消费的选题/灵感早报」，沉淀进知识库。

## 功能

自动把你在抖音**收藏**的视频，变成可读、可检索、可二次创作的素材：

1. **单浏览器同步**：用独立干净 Chromium profile（默认端口 9222）登录**你自己的抖音账号**，只读收藏夹。同步与提取共用同一个窗口、同一个端口——**一个账号、一次登录**即可，不需要小号，也不复制日常浏览器的 User Data。
2. **增量拉取**：只取「上次同步之后新增」的收藏，不重复处理历史。
3. **下载 + 转写**：视频优先取 API 字幕，无字幕则下载视频走本地 faster-whisper ASR。
4. **解析式早报**：AI 按模板把每条收藏重排成「速览表 + 四段解析卡（一句话速览/核心看点/可借鉴角度/选题钩子）+ 边界提示 + 双链」，写入 Obsidian Vault 的参考资料区。

## 前置条件

### 必需
- Python 3.10–3.13（依赖链已在 3.12 / 3.13 核实 Windows wheel 覆盖；本机是 3.13 时**无需另装 3.11/3.12**）
- 本机已安装 **任一 Chromium 内核浏览器**（Chrome / Edge / Brave / Chromium）。`paths.py` 自动探测可执行文件**并配对对应的 User Data**，Edge / Brave 无需手改 `config.json`
- **一个抖音账号即可**（不需要小号 / 第二个账号）：首次 `--setup` 在弹出的独立窗口里登录一次，会话持久化在 profile 目录，之后每日自动复用
- 依赖：`python -m pip install -r requirements.txt`（含 playwright / httpx / faster-whisper / modelscope / imageio-ffmpeg；须用运行本技能的同一解释器）

### 条件必需（收藏中含无字幕视频时）
- **FFmpeg**：**无需手动安装** —— `imageio-ffmpeg` 随依赖提供内置 ffmpeg；系统 PATH 已有 ffmpeg 时优先使用，也可在 `config.json` 指定 `ffmpeg`
- **本地 ASR 模型**：首次使用 ASR 前**必须先跑一次** `python ensure_model.py`，从 modelscope 拉取 `Systran/faster-whisper-base`（权重文件约 **145MB**，快照合计约 141MB，国内可达）到 `model_cache_dir`。本技能**强制离线加载**，运行时不会联网下载；模型缺失会明确提示并跳过该条，不产生空逐字稿。

## 目录结构

```
video-favorites-morning/
├── SKILL.md              ← 本文件（AI 操作指引）
├── README.md             ← 面向用户的安装与使用说明
├── LICENSE               ← 免费使用授权协议
├── requirements.txt      ← Python 依赖
├── config.json           ← 本机路径/参数配置（全空占位，可改）
├── config.example.json   ← 配置样例
├── paths.py              ← 路径与端口集中解析（CDP_PORT / PROFILE_DIR / ffmpeg，跨机器可配）
├── cdp_boot.py           ← 通用 Chromium CDP 启动器（单浏览器 · 独立干净 profile）
├── fetch_favorites.py    ← 收藏夹增量同步器（共用 CDP_PORT）
├── run_extract.py        ← 统一提取入口（校验 CDP_PORT → 路由 douyin_auto.py）
├── douyin_auto.py        ← 提取器（详情页接口响应；字幕/ASR/图文兜底）
├── douyin_fetch.py       ← 底层：下载 / ASR（本地 faster-whisper，离线可用）
├── build_morning_report.py ← 朴素早报拼装（_morning/<日期>.md）
├── run_daily.py          ← 每日编排器（ensure CDP → 同步 → 提取 → 拼报）
├── ensure_model.py       ← 预拉取 faster-whisper 模型（无字幕视频必跑，国内可达源）
└── report_template.md    ← 早报排版模板（AI 写 Vault 早报时仿照）

注：安装包为**平铺结构**（`SKILL.md` 直接在 zip 根，与已上架的 `steam-book-v1.0.2.zip`
一致），本地安装与开放平台提交**共用同一个包**。手动安装时新建
`~/.workbuddy/skills/video-favorites-morning/`，把解压出的散文件全部放进去；交给
WorkBuddy 安装时由 AI 建该目录。图标（icon-*.png / icon.svg）
不进安装包，提交市场时在表单单独上传；上架简介.md、运行时目录（_out/_morning/）与
__pycache__ 亦不随包分发。

（以下为运行时生成，不随发布包分发）
├── _out/                 ← <id>.txt 逐字稿 + <id>.meta.json
├── _morning/             ← 朴素早报
└── _fav_queue.txt / _fav_state.json / _fav_session.json ← 同步游标
```

## 配置说明（config.json）

所有「本机专属」路径都集中到 `config.json` + `paths.py`，**分享给别人只改 config.json，源码一行不动**：

| 配置项 | 说明 | 默认值（自动探测） |
|--------|------|------|
| `cdp_port` | 调试端口（同步与提取**共用**） | `9222` |
| `profile_dir` | 独立干净 profile 目录（同步与提取**共用**） | `%LOCALAPPDATA%\cdp_profile`（Win） / `~/.cache/cdp_profile` |
| `chrome_src` | 日常 User Data 来源；**仅** `--import-login` 可选导入登录态时才读取 | 与探测到的浏览器**自动配对**（Chrome / Edge / Brave） |
| `chrome_exe` | 浏览器可执行文件 | 自动探测 Chrome / Edge / Brave / Chromium；找不到返回空串并给出可操作提示 |
| `browser_kind` | 浏览器类型（日志用） | 自动判定为 `chrome` / `edge` / `brave` / `chromium` |
| `model_cache_dir` | ASR 模型缓存目录 | `%LOCALAPPDATA%\whisper_models`（Win，与 paths.py 默认一致） |
| `ffmpeg` | FFmpeg 路径 | 系统 PATH → `imageio-ffmpeg` 内置 → 裸命令兜底，无需手装 |
| `report_dir` | 朴素早报输出目录 | `<技能目录>/_morning` |
| `output_dir` | 下载/转写产物根目录 | `<技能目录>/_out` |
| `download.timeout` / `max_retry` | 视频下载超时 / 失败重试次数 | 90 秒 / 3 次 |
| `filter` 等 | 旧筛选规则（保留兼容，本技能主用收藏同步） | —— |

> **任一 Chromium 内核浏览器装好即用**：`paths.py` 自动探测 exe 与 User Data 并成对返回（例如只装 Edge 时自动用 Edge），无需改 `config.json`。只有「本机一个 Chromium 都没有」或「装在了非标准路径」时才需要手填 `chrome_exe` / `chrome_src`。非 Windows（macOS/Linux）已含 `chromium` / `brave` / `edge` 候选。本技能通过 CDP 连接本机浏览器，无需下载 Playwright 内置 Chromium。Firefox / Safari 等非 Chromium 浏览器不支持 CDP，无法使用。
> **默认不复制日常 User Data**：`profile_dir` 留空即用平台默认目录，无需填本机路径；同步与提取共用它，因此只需登录一次抖音。

## 首次运行引导（Bootstrap · 流程参考）

> **触发**：用户第一次使用本技能、换了一台机器、依赖 / 模型 / profile 丢失，或明示「重新配置 / 帮我装好」；也包括用户把本技能的 zip / 目录交给 WorkBuddy 并说「分析这个 skill」「给我安装」「装好能用」，或明确授权按本节配置到可用状态。
> **目标**：提供一套可复现、可逐项授权的配置流程，让本技能从「文件已安放」走到「跑通首跑验收」；自动化部分与人工环节在 B0 明确分界。
> **授权前提（重要）**：本节是给 AI 的流程参考，**不是用户对 AI 的预授权**。涉及安装依赖、下载模型、启动浏览器的动作，一律以当前用户在本轮对话中的明确同意为前提；未获授权时只做只读体检并说明待办，不自行执行。本包不要求、也不期望 AI 绕过用户确认。
> **幂等**：每步先探测，已满足即跳过；不重复安装、不重复拉取、不覆盖已有 profile。
> **与「快速开始」的关系**：下方「快速开始」是同一套流程的纯人工等价路径；人自己敲命令时按它，AI 引导时按本节。
>
> **标准流程（在用户明确授权后适用）**：若用户已授权「按 Bootstrap 配置到可用状态」，建议按 B1 → B7 推进：只读体检 → 逐项询问后装依赖与模型 → 人工环节暂停等待 → 跑通首跑验收。若用户只说了「分析 / 安装」而未授权后续配置，**安放文件 + 只读体检即为本轮合理终点**，向用户说明继续配置需要哪些授权，由用户决定；这不视为未完成。
> 安装时也不要擅自把 `config.json` 填成本机路径：浏览器、FFmpeg、profile 目录均由 `paths.py` 自动解析。

### B0 职责边界（以用户当前授权为准）

| AI 可执行（Bash） | 必须人来做（AI 只提示 + 等待确认） |
|---|---|
| 环境体检、读 `config.json`、读日志 | 仅当本机一个 Chromium 都没有时，请人安装浏览器（**禁止静默自动安装任何软件**）；Python 3.10–3.13 与 FFmpeg 均已无需人装 |
| 经用户确认后 `python -m pip install -r requirements.txt` | **在弹出的独立浏览器窗口里登录抖音一次**（可能含二次验证，AI 不代操作） |
| 经用户确认后 `python ensure_model.py` | 在测试账号里先收藏 3–5 条视频（含带字幕 1 条 + 无字幕 1 条） |
| 经用户确认后执行一次 `--setup` 命令、`run_daily.py`、验收回归 | 日常浏览器窗口**无需退出**；本技能不会结束它 |

> 权限原则（建议边界，最终以用户当前指令为准）：`pip` 装包与模型下载都要**先问、得到明确同意再执行**；AI 不替用户登录、不替人操作图形界面、不改动用户已有的浏览器进程。

### B1 环境体检（只读 · 无需授权）

```bash
cd "<技能目录>"
python - <<'PY'
import sys, importlib.util, shutil, socket, os, paths
print("PY          :", sys.version.split()[0], sys.executable)
print("DEPS        :", {m: bool(importlib.util.find_spec(m)) for m in ("playwright", "httpx", "faster_whisper", "modelscope", "imageio_ffmpeg")})
print("BROWSER     :", paths.BROWSER_KIND, "|", paths.CHROME, "| exists =", os.path.isfile(paths.CHROME))
print("USER_DATA   :", paths.CHROME_SRC, "| exists =", os.path.isdir(paths.CHROME_SRC))
print("CDP_PORT    :", paths.CDP_PORT)
print("PROFILE_DIR :", paths.PROFILE_DIR, "| exists =", os.path.isdir(paths.PROFILE_DIR))
print("FFMPEG      :", paths.FFMPEG, "| ok =", os.path.isfile(paths.FFMPEG) or bool(shutil.which(paths.FFMPEG)))
print("MODEL_CACHE :", paths.MODEL_CACHE, "exists =", os.path.isdir(paths.MODEL_CACHE))
with socket.socket() as s:
    print("PORT", paths.CDP_PORT, ":", "BUSY" if s.connect_ex(("127.0.0.1", paths.CDP_PORT)) == 0 else "FREE")
PY
```

把结果原样报给用户，按此判据决定跳过哪些步骤：

| 输出 | PASS 判据 | 不达标时 |
|---|---|---|
| `PY` | 3.10–3.13 均可（依赖 wheel 已在 3.12 / 3.13 核实；**3.13 不必换解释器**） | 仅当 <3.10 时请人升级，AI 不代装 |
| `DEPS` | 五项全 `True` | 走 B2 |
| `BROWSER` / `USER_DATA` | 两项 `exists=True`，且 `USER_DATA` 与浏览器类型匹配 | 本机一个 Chromium 都没有时请人安装；**不要**用 `config.json` 硬填不存在的路径 |
| `CDP_PORT` / `PROFILE_DIR` | 端口 `FREE`；profile 目录不存在属**正常**（B5 自动创建），已存在则复用其中的登录会话 | `BUSY` 说明被别的调试器占用，请先释放端口，**不要**复用别人的 Chrome |
| `FFMPEG` | `ok=True`（B2 装完 `imageio-ffmpeg` 后自动满足，无需手装） | 走 B2；仍失败才在 `config.json` 指定 `ffmpeg` |
| `MODEL_CACHE` | 目录存在且含模型权重 | 走 B3 |

### B2 Python 与依赖（需先询问）

1. 先锁定解释器，后续**所有** `python` 都指它：

```bash
python -c "import sys; print(sys.executable)"
```

2. 若本机多版本 Python，用上一步打印的**绝对路径**代替 `python`。询问「是否现在安装 `requirements.txt` 里的运行依赖？」得到同意后执行：

```bash
python -m pip install -r requirements.txt
```

- 禁止裸 `pip install`（易装到另一个解释器）；禁止 `playwright install chromium`（本技能用 CDP 连本机浏览器，不需要内置 Chromium）。
- 失败分支：先看报错首行；`ModuleNotFoundError` 说明装错解释器，用绝对路径重跑；若报 `av` 源码编译 / `Failed building wheel`，说明 `requirements.txt` 的 `av>=13,<16` 约束未生效（Python 3.13 下必须避开 av 16+），检查是否用了别的 `requirements.txt`；网络超时提示用户检查网络后重试，**不要**擅自换源或改全局 pip 配置。
- **装完需重跑一次 B1 体检**：`paths.FFMPEG` 是模块级常量，装依赖前那次体检只会看到裸命令 `ffmpeg`；只有重新 `import paths` 才会取到 `imageio-ffmpeg` 的内置可执行文件。确认 `DEPS` 五项全 `True`、`FFMPEG ok=True` 后再进 B3，此时**不要**改 `config.json`。

### B3 本地 ASR 模型（需先询问）

询问「是否现在预拉取约 145MB 的本地 ASR 模型？」同意后：

```bash
python ensure_model.py
```

判据：输出含 `WEIGHTS_OK True`。脚本幂等（modelscope 命中本地缓存即跳过），可安全重跑；它内置清理代理，勿在前面挂代理或强制离线变量。若报网络错误，提示用户检查网络后重跑，**不要**改成在线回退（提取阶段强制离线加载）。

### B4 人工前置：无需退出日常浏览器（AI 只提示）

向用户输出：「本技能使用**独立干净 profile**，不会复制你的日常 User Data，也不需要退出你正在用的浏览器窗口；首次只需在稍后弹出的独立窗口里登录一次抖音。」用户如果仍想关闭其它窗口可自行操作，但**禁止** AI 执行 `taskkill`、`Stop-Process` 或任何等价操作。

### B5 一次 setup 登录（AI 启动命令 + 人登录，一个暂停点）

> `--setup` 只会创建/复用独立干净 profile 并启动浏览器，**默认不复制日常 User Data、不覆盖已有会话**。只有换机或登录态失效时才需重跑。可选 `--import-login` 才尝试从日常浏览器导入登录态，导入失败只警告、自动退回干净 profile，不阻塞启动。

AI 执行：

```bash
python fetch_favorites.py --setup
```

脚本启动浏览器后**立即退出、无任何交互**。AI 提示：「请在弹出的独立浏览器窗口登录【你自己的抖音账号】一次；同步与提取共用这个窗口，**不需要第二个账号、也不需要第二次登录**。登录完成后回复『已登录』」，**暂停等待**。

### B6 首次测试数据（必须人做）

提示用户：在测试账号里**先收藏 3–5 条视频，且至少 1 条带 API 字幕、1 条无字幕**。否则首次 `new=0` 全程跳过，等于没测。

### B7 首跑与验收（授权后执行）

```bash
python run_daily.py > _run_daily.log 2>&1
```

读 `_run_daily.log` 逐项核验并报给用户：

| 项 | PASS 判据 |
|---|---|
| 编排完成 | 末尾 `ALL DONE`（脚本只打印这一句，无 `EXIT=0`） |
| 同步 | `new=N` 且 N>0；同步失败必须 `[abort]` 中止而非继续出报 |
| 提取 | `extract done: ok>=1 fail=0`；若全部失败应看到 `[abort] 本批逐字稿全部提取失败` 且**不产早报** |
| 转写两分支 | 带字幕与无字幕两条的 `_out/<id>.txt` **均非空**；日志无「本地 ASR 模型缺失」（出现则补跑 B3） |
| 同日回归 | **连跑第二次**：`new=0`、队列不被重复消费、`_morning/<日期>.md` 未被覆盖且无空文件；若当日确有新增并重跑，早报另存 `<日期>-2.md`，不覆盖历史 |
| 日常浏览器不受影响 | 跑前开一个日常浏览器窗口，跑完**必须还在**；全程不应出现 taskkill / 强关窗口 |

全部 PASS → 告诉用户「环境配置完成」，进入下方「AI 操作指引」第 1 步生成解析式早报。任一 FAIL → 附 `_run_daily.log` 原文与完整堆栈，**不要自行改用户的浏览器、账号或 profile**。

### B8 日常使用

依赖、模型、独立 profile 齐备后，以后**跳过本节**，直接走「AI 操作指引」四步。仅当用户明示「换机 / 重装 / 重新配置」，或 B1 体检出现不达标项时，才重跑对应步骤。

## 快速开始

```bash
# ① 首次：预拉取本地 ASR 模型（约 145MB，一次性；收藏中含无字幕视频时必需）
python ensure_model.py

# ② 首次：启动独立浏览器并登录一次（无需退出日常浏览器）
python fetch_favorites.py --setup
#   → 在弹出的窗口登录你自己的抖音账号；命令无交互，登录完成即可
#   （可选：追加 --import-login 尝试导入日常浏览器登录态，失败会自动退回干净 profile）

# ③ 每日运行（建议挂系统定时 / WorkBuddy 自动化，每天一次）：
python run_daily.py
#   自动完成：确保独立浏览器 → 增量同步新增收藏 → 批量下载转写 → 拼朴素早报
```

## AI 操作指引（全自动闭环）

当用户说「生成本日收藏早报」「把今天收藏的做成早报」「同步抖音收藏」时，AI 按下面四步操作：

> ⚠️ **首次使用 / 换机 / 依赖丢失时，先执行上面的「首次运行引导（Bootstrap）」**，验收通过后再进入本节。

### 第 1 步 · 跑流水线（采集 + 转写 + 朴素早报）
在 Bash 执行（落日志便于排查）：
```bash
cd "<技能目录>" && python run_daily.py > _run_daily.log 2>&1
```
读取 `_run_daily.log` 末尾确认 `ALL DONE`（脚本只打印这一句，无 `EXIT=0`）。若 `extract done: ok=0 fail=0` 且同步 `new=0`，说明今日无新增收藏，向用户报「今日无新增，早报跳过」并结束。

### 第 2 步 · 读素材
读取 `report_template.md` 作为排版基准；读取 `_morning/<今天>.md`（朴素版）与各 `_out/<id>.txt`（逐字稿全文）。

### 第 3 步 · 生成解析式早报（写 Vault）
仿 `report_template.md` 生成新文件，落到用户的 Obsidian Vault 参考资料区：
- 路径示例：`03 - 参考资料/早报/视频收藏早报 <日期>.md`（**具体 Vault 路径由用户确认**）
- 结构：frontmatter（日期/来源/本期详析数）+ 速览表 + 每条四段解析卡 + 边界提示 + 双链
- **链接一律用 markdown 可点格式**：`[🔗 打开原视频](URL)`，保证 Obsidian 里可点直接跳浏览器
- 若某条已沉淀知识卡（如 WY 编号），加 `[[双链]]`；未沉淀不要编造编号
- 安全规则：文件名按当天日期；若当天文件已存在，**不要覆盖**，改为追加未详析条目或跳过并说明

### 第 4 步 · 汇报与下一步
向用户报告：今日新增 N 条、早报路径、有无异常。提示可继续做的深度加工（按需，不预支）：
- 用 `insight-alchemy` 为每条出选题角度 + 前 3 秒钩子
- 用 `spoken-script-forge` 出完整口播逐字稿
- 用 `knowledge-forge` 沉淀成 WY/NY 标准知识卡（进 `06 - Wikis` 双链网络）

## 关键环境约束（踩坑结论，勿回退）

1. **Chrome 136+ 禁止对默认 profile 开调试端口** → 使用独立干净 profile 目录（`profile_dir`），**默认不复制日常 User Data**。这同时消除了 Cookies 文件独占锁，也避免把全站 Cookie / 历史 / 扩展复制进调试实例。
2. **单 profile 必须持久化**：首次 `--setup` 由用户在弹出的独立窗口登录一次抖音（会话绑定到该 profile），同步与提取共用它，之后 `boot()` 复用、不覆盖。换机或删除 profile 目录才需重登。
3. **无需退出日常浏览器**：独立 `--user-data-dir` 与日常窗口并行不冲突；默认不复制文件，因此不存在独占锁。本技能不会、也不允许 AI 结束浏览器进程。只有显式 `--import-login` 才读取 `chrome_src`，且导入失败只警告、不阻塞。
4. **CDP 发现接口走代理会 502** → `run_extract.py`/`douyin_auto.py` 用 urllib 直连 `127.0.0.1:<port>/json/version` 拿 `webSocketDebuggerUrl`，并显式用空代理。
5. **本地 ASR 模型离线可用**：`ensure_model.py` 从 modelscope 拉 `Systran/faster-whisper-base` 到 `model_cache_dir`（默认用户缓存目录），使用国内可达源避免直连超时。提取时强制 `HF_HUB_OFFLINE=1` 且清空代理，**模型缺失不再回退在线下载**（该路径在离线模式下必然失败），改为给出可操作提示并跳过该条。
6. **视频下载偶发失败**：抖音 CDN 瞬时抖动会导致 httpx 下载失败 → `douyin_fetch.download_video` 内置 **3 次重试 + 退避 + 容错**（过小文件判定为错误页并重试），无需人工干预。
7. **detached Chrome 跨进程调用会被回收** → 必须在**同一条命令**内启动 Chrome 并跑抓取；`cdp_boot.boot()` 用 `DETACHED_PROCESS` 让 Chrome 脱离启动它的进程组独立存活。
8. **抖音短链（`v.douyin.com/...`）可直接使用**：`douyin_auto.py` 对 http(s) 开头的链接直接交给已登录浏览器导航，由浏览器完成 302 跳转，再从 `aweme/detail` **接口响应**里取真实 `aweme_id`；**不要**从落地页 HTML 正则抓 id（会抓到推荐流里的其它视频，制造「每次不同」假象）。裸 `/video/<id>`、`/note/<id>` 与纯数字 id 才走 `resolve_video_id()`。

## 注意事项

- 视频需有口播内容才能转写；API 字幕仅对带字幕视频有效，无字幕自动走 ASR。
- **只需要一个抖音账号、一次登录**；不需要小号，也不需要两个浏览器窗口分别登录。
- 请控制调用频率（默认每日一次足够），并遵守平台服务条款与版权规范。
- 本技能**仅用于个人收藏的合法备份与二次创作素材沉淀**，请遵守平台服务条款与版权规范。

## 技术原理

1. **收藏同步**：CDP 连接独立浏览器 → 导航收藏专属页（`showTab=favorite_collection`，**不是** `showTab=favorite` 点赞页）→ 读取收藏列表接口响应 → 按 `last_top_id` 游标增量取新增。
2. **视频信息**：提取时读取详情页接口响应，解析 SSR 数据（`RENDER_DATA`）拿作者/互动/字幕轨。
3. **下载 + 转写**：API 字幕优先 → 无字幕则 httpx 下载视频（3 次重试）→ FFmpeg 抽音频 → faster-whisper 本地推理。
4. **早报重排**：AI 读逐字稿按 `report_template.md` 重排为解析式结构化早报，写入 Vault。
