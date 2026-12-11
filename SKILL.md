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
version: 1.5.0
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
5. **v1.1.0 可靠性底座**：SQLite 内容防重账本（SHA-256）、默认 dry-run、昵称/互动数漂移自动更新、文案冲突 fail-closed；可选的 `scan → review → promote` 人工闸门，批准文件绑定 review 哈希，review 一被改动批准即作废。
6. **v1.1.1 媒体兼容与降级标记**：下载响应接受 `video/*` 与 `audio/*`（抖音对部分收藏视频返回纯音频流 `audio/mpeg`，旧版误判为错误页而放弃）；视频在但只拿到 desc 兜底时，`method=desc_fallback`、`degraded=true`，出报侧必须按「待听核」处理，不得当真逐字稿。
7. **v1.1.2 可靠性加固（两个 P0）**：① `ledger.migrate` 真正写入冲突时持久化的 `pending_hash/pending_desc`，作者改稿迁移后不再反复判冲突卡死；旧账本缺待迁移数据时 fail-closed 并给出重抓指引。② `fetch_favorites --apply` 在本轮 `new=0` 时**保留**既有队列 / session / 审核候选，只更新游标——避免开启审核闸门后「apply → 闸门拒绝 → 补批准 → 再 apply」路径把待消费批次清空导致早报永不出。
8. **v1.2.0 闸门与健壮性加固（P1/P2）**：① `run_daily` 与出报脚本共用 `review_gate.py`，重算 review 文件 SHA-256 并做 `review_id` 双绑定，伪造 / 过期批准一律 fail-closed；② 出报子进程失败时透传退出码，失败绝不打印 `ALL DONE`；③ 下载器改为**黑名单拦截 + 落盘内容探测**，`application/octet-stream` 等二进制 CT 不再误杀；④ 逐字稿 / meta / 早报原子写；⑤ 账本按 `aweme_id` 去重；⑥ `review scan` 先写新 review 再清旧批准；⑦ 任何来源的过短逐字稿（图文笔记除外）都标 `low_confidence`；⑧ `scanned=0` 输出 `captured_xhr` / `last_top_hit` / `risk_control_suspected` 与诊断提示，区分「无新增」和「风控空响应」。
9. **v1.3.0 批次与队列生命周期（N1/N2/N3）**：① 批准凭据与 review 同时绑定 `_fav_session.json` 的字节哈希（`session_sha256`），新收藏入队改写 session 后旧批准自动作废，杜绝「批准批 A、出报批 B」；旧凭据缺该字段一律 fail-closed 并要求重走闸门。② 队列改为**追加去重**，`new>0` 不再覆盖上一批未消费链接；session 用 `batches` 分段累积，出报按未出报批次合并，`_fav_reported.json` 单独记账（不改动 session 字节，批准凭据不失效）。③ `_fav_consumed.json` 记录已成功提取的链接，`run_daily` 只处理未消费行，失败项留在队列下次重试。
10. **v1.3.1 退出码语义与健壮性收尾（N4–N10）**：① 出报「无未出报批次」用 rc=4、「逐字稿全缺」用 rc=5 并输出 `status: skipped`，编排器只打印 `ALL DONE (SKIPPED: 原因)`，**绝不冒充早报已生成**；② 提取有失败时默认 fail-closed（rc=2），只有显式 `ALLOW_PARTIAL=1` 才出带占位条目的早报，且早报顶部标注缺失数；③ `--force` 下 `scanned=0` 的诊断改为按 XHR/风控给可操作结论，不再建议重复 `--force`；④ `review_id` 加随机后缀，同秒多次 scan 不重号，凭据加 `schema_version: 2`；⑤ 短链 `--save-raw` 用 URL 哈希做临时文件名，解析出真实 id 后规范化；⑥ `review scan` 账本兜底超 200 条时输出 `truncated=true` 与总数警告；⑦ session JSON 损坏或根节点非对象时输出 JSON 错误 + rc=1，不再抛 traceback。
11. **v1.4.0 状态文件损坏统一 fail-closed**：所有状态文件（config / 消费账 / 出报账 / session / 游标 / 审核凭据）的读取统一走 `safe_state.py`——**文件不存在 = 正常冷启动（空状态），文件存在但损坏 / 类型错误 = 结构化 JSON 错误 + 非 0 退出码，绝不静默降级**。具体：`config.json` 损坏时闸门强制关闭（rc=3，不会把 `review.required` 当成 false 放行）；消费账损坏时不重提整批（避免 36 条约 28 分钟 ASR 白跑）；出报账损坏时不重出历史批次；同步游标损坏时中止而非全量盲抓；`review.py` 的凭据读取同样收口。修复走显式命令：`python safe_state.py doctor` 体检，`python safe_state.py repair config|consumed|reported|session|state|all` 重建（先备份坏文件；config 重建后 `review.required=true` 保持闸门开启，session 重建为空批次骨架并需重走闸门）。
12. **v1.4.1 批次语义与内容质量（A1/A5/A6）**：① 出报按**批次自身的 date** 分组，昨天与今天的收藏各落 `_morning/<各自日期>.md`，不再把昨天的条目合并成"今日新增"（`reports` 数组逐组列出结果，顶层 `report` 兼容旧 reader）；② 空文件 / 纯空白逐字稿一律算缺失，`douyin_auto` 在拿不到 transcript 时不再落空 txt、只写 `transcript_status=failed` 的 meta，出报侧对空稿标"待听核"且不再出现"字数：0 的成功条目"；③ `session.batches[].reported=true` 与 `_fav_reported.json` **双轨互认**——出报前先把 session 的已报标记回写账本，之后 pending 同时排除两处已报批次，避免删/坏账本时历史批次重出。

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
├── fetch_favorites.py    ← 收藏夹增量同步器（共用 CDP_PORT；默认 dry-run，--apply 落盘）
├── ledger.py             ← SQLite 防重账本（内容 SHA-256 / 漂移 / 冲突 / 原子写）
├── review.py             ← 写 Vault 前的人工闸门（scan / show / approve / promote / migrate）
├── review_gate.py        ← v1.2.0：闸门唯一判定（hash + review_id 双绑定，编排器/出报共用）
├── safe_state.py         ← v1.4.0：状态文件统一安全读取 + doctor / repair 修复命令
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
├── _fav_queue.txt / _fav_state.json / _fav_session.json ← 同步游标
├── _fav_ledger.sqlite3   ← 防重账本（v1.1.0；WAL 模式）
└── _fav_review*.json / _fav_approve.json / _fav_approved.json ← 审核凭据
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
| `review.required` | `true` 时同步与出报都必须先走 `review.py scan → approve → promote`；`false` 保持原全自动体验 | `false` |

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
| 编排完成 | 三态：**`ALL DONE`**=早报已生成（全部子进程 rc=0）；**`ALL DONE (SKIPPED: 原因)`**=正常结束但**未生成早报**（rc=4 无新增批次 / rc=5 逐字稿全缺），必须照样报给用户；失败打印 `[abort] ... rc=N` 且**不打印任何 `ALL DONE`** |
| 同步 | `new=N` 且 N>0；同步失败必须 `[abort]` 中止而非继续出报 |
| 提取 | `extract done: ok>=1 fail=0`；全部失败应见 `[abort] 本批逐字稿全部提取失败` 且不产早报；**部分失败**（fail>0）默认也中止（rc=2），只有显式 `ALLOW_PARTIAL=1` 才继续，此时早报顶部必带「逐字稿缺失」标注 |
| 转写两分支 | 带字幕与无字幕两条的 `_out/<id>.txt` **均非空**；日志无「本地 ASR 模型缺失」（出现则补跑 B3） |
| 同日回归 | **连跑第二次**：`new=0`、队列不被重复消费、`_morning/<日期>.md` 未被覆盖且无空文件；若当日确有新增并重跑，早报另存 `<日期>-2.md`，不覆盖历史 |
| 账本防重 | `python -c "import ledger; print(ledger.stats())"` 显示 `sync_runs>=1` 且 `new` 条目数等于首跑新增数；二次同步 `new=0`、无重复入队。`python fetch_favorites.py --list-drift` 在无漂移时返回空数组 |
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

## v1.1.0 可靠性命令（账本与审核闸门）

### 同步：默认只看差异，确认后才落盘
```bash
python fetch_favorites.py                 # dry-run：只输出 new / drift / conflict，不写任何文件
python fetch_favorites.py --apply         # 真正写队列、session、游标与账本（run_daily.py 内部用这条）
python fetch_favorites.py --list-drift    # 只读列出历史漂移与冲突
python fetch_favorites.py --force --apply # 忽略游标全量抓；账本仍防重，不会重复入队
```
- 内容哈希 = `SHA256(canonical_json({aweme_id, desc}))`；昵称、互动数、抓取时间**不参与哈希**。
- 昵称/互动数变化 → `metadata_drift`：默认自动更新账本元数据，**不重新入队**；如需只列不写，加 `--no-auto-update-metadata`。
- 文案变化 → `content_conflict`：**fail-closed**，不覆盖旧哈希、不重新入队，输出可复制的迁移指引。
- 所有文件写走临时文件 + `os.replace`；失败 JSON 含 `retry` 字段，可直接复制执行。

### 审核闸门（可选，写 Vault 前）
```bash
python review.py scan                                  # 生成 _fav_review.json，输出 REVIEW_SHA256
python review.py approve --review <sha256> --note "已看过" # 用户显式批准
python review.py promote                               # 校验 hash 后写 _fav_approved.json
python review.py status                                # 只读查看 valid_for_vault
```
- `approve` 必须显式传入 scan 输出的 hash；`promote` 会重算文件哈希，**review 被改动则批准作废、exit 3、不覆盖凭据**。
- 要让闸门成为硬约束：在 `config.json` 设 `"review": {"required": true}`，此时 `run_daily.py` 与 `build_morning_report.py` 都会在无有效凭据时中止（exit 3）。
- AI 写 Vault 前，若 `review.required=true`，须确认 `_fav_approved.json` 的 `review_sha256` 与当前 `_fav_review.json` 一致；不一致就停止并报「批准失效」。

### 冲突迁移（需人工确认）
```bash
python review.py migrate --aweme-id <id>                 # 只预演
python review.py migrate --aweme-id <id> --accept-new    # 显式接受新内容哈希
```

## AI 操作指引（全自动闭环）

当用户说「生成本日收藏早报」「把今天收藏的做成早报」「同步抖音收藏」时，AI 按下面四步操作：

> ⚠️ **首次使用 / 换机 / 依赖丢失时，先执行上面的「首次运行引导（Bootstrap）」**，验收通过后再进入本节。

### 第 1 步 · 跑流水线（采集 + 转写 + 朴素早报）
在 Bash 执行（落日志便于排查）：
```bash
cd "<技能目录>" && python run_daily.py > _run_daily.log 2>&1
```
读取 `_run_daily.log` 末尾，按**三态**处理（v1.3.1 起）：① 末尾 `ALL DONE` = 早报已生成，可继续写 Vault；② `ALL DONE (SKIPPED: 无新增/无未出报批次)` 或 `(SKIPPED: 本批逐字稿全部缺失)` = 正常结束但**没有早报**，向用户如实报「今日未生成早报」并结束，**不要**假装已出报；③ `[abort] ...` = 失败，绝不写 Vault。若日志显示 `extract done: ok=0 fail=0` 且同步 `new=0`，同样属跳过。若出现 `[abort] 本批 N/M 条提取失败`，默认 fail-closed；确认可接受占位条目后可用 `ALLOW_PARTIAL=1 python run_daily.py`，早报会标注缺失数。`run_daily.py` 内部调用 `fetch_favorites.py --apply`；人工单独调用 `fetch_favorites.py` 时默认 dry-run，不加 `--apply` 不会入队。出现 `[abort] ... rc=3` 说明闸门失配，按提示重跑闸门后再继续。

v1.3.0 的队列不再被新批次覆盖：日志里的 `queue=` 是累计链接数，`consumed=` 是已成功提取数，`extract N` 才是本轮真正处理的条数。失败项不会记入 `_fav_consumed.json`，下次自动重试。

同步 JSON 中还有 `captured_xhr` / `last_top_hit` / `risk_control_suspected` / `diagnostics.hint`（v1.2.0）。当 `scanned=0` 时先读这些字段：游标命中首条 = 正常无新增；`risk_control_suspected=true` = 疑似验证码/风控空响应，需检查 CDP 窗口或 `--force --diagnose` 复核，不要直接判定「今日无新增」。

### 第 2 步 · 读素材
读取 `report_template.md` 作为排版基准；读取 `_morning/<今天>.md`（朴素版）与各 `_out/<id>.txt`（逐字稿全文）。

v1.5.0 起可先跑一次打包，把全部素材合成一份喂料，避免逐文件翻读：
```bash
python prepare_brief.py --json
```
它只读状态文件，生成 `_brief/<日期>-feed.md`（概览表 + 每条逐字稿全文）和 `_brief/<日期>-cards-skeleton.md`（四段解析卡占位骨架），同日重跑顺延编号不覆盖。默认只处理未出报批次；复盘历史用 `--all`，指定条目用 `--ids id1,id2`，逐字稿过长用 `--max-chars 3000` 截断。**AI 读整份 feed.md 后填空骨架即可，不要改结构**；它不调用任何 LLM，也不写 Vault，写 Vault 仍按第 3 步执行。

### 互动量筛选（v1.5.0 · 默认关闭）
`config.json` 的 `filter.rules` 已接进主链路：设 `enabled=true` 并配 `min_digg/min_comment/min_share` 后，`run_daily.py` 会在提取前按「赞>=min_digg 且 (评>=min_comment 或 转>=min_share)」跳过低互动条目（不写 consumed，阈值放宽后自动复活）。**启用前必须 dry-run 预览**：
```bash
python filter_rules.py --dry-run --min-digg 5000 --min-comment 100 --min-share 50
```
输出会列出每条被过滤的 ID、赞/评/转与命中原因；`--source queue` 只看队列，`--json` 给结构化结果。同步的 dry-run JSON 也带 `filter_preview` 字段。规则未配置或 `enabled=false` 时行为与旧版完全一致。

### 第 3 步 · 生成解析式早报（写 Vault）
仿 `report_template.md` 生成新文件，落到用户的 Obsidian Vault 参考资料区：
- 路径示例：`03 - 参考资料/早报/视频收藏早报 <日期>.md`（**具体 Vault 路径由用户确认**）
- 结构：frontmatter（日期/来源/本期详析数）+ 速览表 + 每条四段解析卡 + 边界提示 + 双链
- **链接一律用 markdown 可点格式**：`[🔗 打开原视频](URL)`，保证 Obsidian 里可点直接跳浏览器
- 若某条已沉淀知识卡（如 WY 编号），加 `[[双链]]`；未沉淀不要编造编号
- 安全规则：文件名按当天日期；若当天文件已存在，**不要覆盖**，改为追加未详析条目或跳过并说明
- **闸门规则**：`config.json` 的 `review.required=true` 时，写 Vault 前先跑 `python review.py status`，只有 `valid_for_vault=true` 才写；否则停止并让用户重新 `scan → approve → promote`。`false` 时按原流程直接写。v1.3.0 起凭据绑定 `review_sha256` + `review_id` + **`session_sha256`**（当前 `_fav_session.json` 字节哈希）三者；只要在批准后又同步到新收藏，批准即自动作废，必须重新审核新批次。旧凭据缺 `session_sha256` 会 fail-closed，`review.py scan` 也会拒绝在无 session 时生成审核单。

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
6. **视频下载偶发失败**：抖音 CDN 瞬时抖动会导致 httpx 下载失败 → `douyin_fetch.download_video` 内置 **3 次重试 + 退避 + 容错**（过小文件判定为错误页并重试），无需人工干预。v1.2.0 起 content-type 采用**黑名单**：只拒 `text/*` / `image/*` / `application/json` / `*+xml` 等确定非媒体类型，`video/*` / `audio/*` / `application/octet-stream` / `binary/octet-stream` 等二进制流全部放行；非严格媒体 CT 落盘后再读文件头探测 HTML/JSON 错误页，避免误杀真实音频/视频。
10. **desc 兜底不得冒充逐字稿（v1.1.1，v1.2.0 扩展）**：视频存在但无字幕、下载/ASR 也失败时，脚本退回 desc 并标记 `method=desc_fallback`、`degraded=true`（同时写入 `_out/<id>.meta.json` 与 stdout JSON）。AI 出报时遇 `degraded=true` 必须标注「待听核」，不计入完整逐字稿；图文笔记的 `method=text` 是合法底稿，不算降级。v1.2.0 起 `low_confidence` 不再只限 ASR：任何来源（图文 `text` 除外）逐字稿少于 20 字都会标记，出报侧一律按「内容不足（待听核）」处理。
7. **detached Chrome 跨进程调用会被回收** → 必须在**同一条命令**内启动 Chrome 并跑抓取；`cdp_boot.boot()` 用 `DETACHED_PROCESS` 让 Chrome 脱离启动它的进程组独立存活。
8. **抖音短链（`v.douyin.com/...`）可直接使用**：`douyin_auto.py` 对 http(s) 开头的链接直接交给已登录浏览器导航，由浏览器完成 302 跳转，再从 `aweme/detail` **接口响应**里取真实 `aweme_id`；**不要**从落地页 HTML 正则抓 id（会抓到推荐流里的其它视频，制造「每次不同」假象）。裸 `/video/<id>`、`/note/<id>` 与纯数字 id 才走 `resolve_video_id()`。

9. **账本优先于游标**：`last_top_id` 未命中（换号/删收藏）时会保守取全部候选，此时靠账本避免重复入队；文案变更属内容冲突，必须 `review.py migrate --accept-new` 人工确认，**禁止**静默覆盖哈希。`--force` 只忽略游标，不绕过账本。

## 注意事项

- 视频需有口播内容才能转写；API 字幕仅对带字幕视频有效，无字幕自动走 ASR。
- **只需要一个抖音账号、一次登录**；不需要小号，也不需要两个浏览器窗口分别登录。
- 请控制调用频率（默认每日一次足够），并遵守平台服务条款与版权规范。
- 本技能**仅用于个人收藏的合法备份与二次创作素材沉淀**，请遵守平台服务条款与版权规范。

## 技术原理

1. **收藏同步**：CDP 连接独立浏览器 → 导航收藏专属页（`showTab=favorite_collection`，**不是** `showTab=favorite` 点赞页）→ 读取收藏列表接口响应 → 按 `last_top_id` 游标缩小抓取范围 → **再由 SQLite 账本按内容 SHA-256 裁决最终新增**（游标只是加速器，不是唯一依据）。
2. **视频信息**：提取时读取详情页接口响应，解析 SSR 数据（`RENDER_DATA`）拿作者/互动/字幕轨。
3. **下载 + 转写**：API 字幕优先 → 无字幕则 httpx 下载视频（3 次重试）→ FFmpeg 抽音频 → faster-whisper 本地推理。
4. **早报重排**：AI 读逐字稿按 `report_template.md` 重排为解析式结构化早报，写入 Vault。
