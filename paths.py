#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""paths.py - 路径与运行参数集中解析（跨用户 / 跨机器可配置）
============================================================
所有「本机专属」路径都从这里解析：
  * 优先读同目录 config.json 的覆盖项；
  * 否则自动探测 Chromium 内核浏览器（Chrome / Edge / Brave / Chromium），
    「可执行文件」与「User Data 目录」成对返回（仅 --import-login 可选导入登录态时用到）；
  * 一律经 os.path.expanduser / expandvars 展开，杜绝写死 C:\\Users\\YourName 之类。
打包分享给别人时无需改 config.json，源码一行都不用动。
"""
import json
import os
import shutil
import sys
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent
IS_WIN = sys.platform.startswith("win")


CONFIG_ERROR = None


def _load_cfg() -> dict:
    """v1.4.0 A4：损坏配置绝不能静默退回「闸门关闭」。

    文件不存在 → {}（正常默认）；文件存在但不可解析 → 返回带
    __config_error__ 的哨兵，并置 CONFIG_ERROR，供 review_gate 强制 fail-closed。
    """
    global CONFIG_ERROR
    import safe_state
    p = SKILL_DIR / "config.json"
    try:
        data = safe_state.load_state(p, label="config.json", expected=dict)
    except safe_state.StateCorruptError as exc:
        CONFIG_ERROR = exc
        return {"__config_error__": exc.reason, "repair": exc.hint}
    return data or {}


CFG = _load_cfg()


def _default(var_name: str, win_default: str, posix_default: str) -> str:
    """根据平台返回某项的默认路径（未展开）。"""
    return win_default if IS_WIN else posix_default


def _expand(value: str) -> str:
    return os.path.expandvars(os.path.expanduser(value))


# ---- 浏览器探测：(kind, exe, user_data) 三元组 ----
def _win_browsers() -> list[tuple[str, str, str]]:
    local = os.path.expandvars(r"%LOCALAPPDATA%")
    pf64 = os.environ.get("ProgramFiles") or r"C:\Program Files"
    pf32 = os.environ.get("ProgramFiles(x86)") or r"C:\Program Files (x86)"
    chrome_data = rf"{local}\Google\Chrome\User Data"
    edge_data = rf"{local}\Microsoft\Edge\User Data"
    brave_data = rf"{local}\BraveSoftware\Brave-Browser\User Data"
    return [
        ("chrome", rf"{pf64}\Google\Chrome\Application\chrome.exe", chrome_data),
        ("chrome", rf"{pf32}\Google\Chrome\Application\chrome.exe", chrome_data),
        ("chrome", rf"{local}\Google\Chrome\Application\chrome.exe", chrome_data),
        ("edge", rf"{pf32}\Microsoft\Edge\Application\msedge.exe", edge_data),
        ("edge", rf"{pf64}\Microsoft\Edge\Application\msedge.exe", edge_data),
        ("brave", rf"{pf64}\BraveSoftware\Brave-Browser\Application\brave.exe", brave_data),
        ("brave", rf"{pf32}\BraveSoftware\Brave-Browser\Application\brave.exe", brave_data),
        ("chromium", rf"{local}\Chromium\Application\chrome.exe", rf"{local}\Chromium\User Data"),
    ]


def _posix_browsers() -> list[tuple[str, str, str]]:
    return [
        ("chrome", "/usr/bin/google-chrome", "~/.config/google-chrome"),
        ("chrome", "/usr/bin/google-chrome-stable", "~/.config/google-chrome"),
        ("chromium", "/usr/bin/chromium", "~/.config/chromium"),
        ("chromium", "/usr/bin/chromium-browser", "~/.config/chromium"),
        ("chromium", "/snap/bin/chromium", "~/snap/chromium/common/chromium"),
        ("brave", "/usr/bin/brave-browser", "~/.config/BraveSoftware/Brave-Browser"),
        ("edge", "/usr/bin/microsoft-edge", "~/.config/microsoft-edge"),
    ]


def _detect_browser() -> tuple[str, str, str]:
    """返回 (kind, exe, user_data)；找不到任何浏览器时返回三个空串。

    优先选「exe 与 User Data 都存在」的候选；若浏览器装了但从未启动过
    （User Data 尚未生成），退而取 exe 存在的候选，让 --setup 自行创建。
    """
    cands = _win_browsers() if IS_WIN else _posix_browsers()
    for kind, exe, src in cands:
        if os.path.isfile(exe) and os.path.isdir(_expand(src)):
            return kind, exe, _expand(src)
    for kind, exe, src in cands:
        if os.path.isfile(exe):
            return kind, exe, _expand(src)
    return "", "", ""


def _src_for_exe(exe: str) -> str:
    """config 只覆盖 chrome_exe 时，按 exe 路径推断对应 User Data。"""
    low = exe.lower().replace("/", "\\")
    local = os.path.expandvars(r"%LOCALAPPDATA%")
    if "microsoft\\edge" in low:
        return rf"{local}\Microsoft\Edge\User Data"
    if "bravesoftware" in low:
        return rf"{local}\BraveSoftware\Brave-Browser\User Data"
    if "google\\chrome" in low:
        return rf"{local}\Google\Chrome\User Data"
    return ""


_KIND, _EXE, _SRC = _detect_browser()

# ---- Chrome/Edge/Brave 可执行文件 ----
CHROME = (CFG.get("chrome_exe") or "").strip() or _EXE
BROWSER_KIND = (CFG.get("browser_kind") or "").strip() or _KIND or "custom"

# ---- 默认 profile 来源（含登录态）：与探测到的浏览器严格对应 ----
WIN_CHROME_SRC = r"C:\Users\%USERNAME%\AppData\Local\Google\Chrome\User Data"
POSIX_CHROME_SRC = "~/.config/google-chrome"
_cfg_src = (CFG.get("chrome_src") or "").strip()
if _cfg_src:
    CHROME_SRC = _expand(_cfg_src)
elif (CFG.get("chrome_exe") or "").strip() and _src_for_exe(CFG["chrome_exe"]):
    CHROME_SRC = _expand(_src_for_exe(CFG["chrome_exe"]))
else:
    CHROME_SRC = _expand(_SRC or _default("chrome_src", WIN_CHROME_SRC, POSIX_CHROME_SRC))

# ---- 独立干净 profile：同步与提取共用，只需一个浏览器窗口 / 一次登录 ----
WIN_PROFILE_DST = r"C:\Users\%USERNAME%\AppData\Local\cdp_profile"
POSIX_PROFILE_DST = "~/.cache/cdp_profile"
PROFILE_DIR = _expand(CFG.get("profile_dir") or CFG.get("main_profile_dir")
                      or _default("profile_dir", WIN_PROFILE_DST, POSIX_PROFILE_DST))

# 兼容旧版别名：一律指向同一个 profile，绝不再产生第二个浏览器实例
MAIN_DST = PROFILE_DIR
FAV_DST = PROFILE_DIR

# ---- CDP 端口：单浏览器只用一个（可用 config.json 的 cdp_port 覆盖）----
try:
    CDP_PORT = int(CFG.get("cdp_port") or 9222)
except (TypeError, ValueError):
    CDP_PORT = 9222


def _detect_chrome() -> str:
    """兼容旧调用：返回最终解析出的浏览器 exe；找不到返回空串而非不存在的候选。"""
    return CHROME


# ---- robocopy（仅 Windows 下 --import-login 可选导入登录态需要）----
ROBO = r"C:\Windows\System32\robocopy.exe" if IS_WIN else "cp"

# ---- ASR 模型缓存 ----
WIN_MODEL_CACHE = r"%LOCALAPPDATA%\whisper_models"
POSIX_MODEL_CACHE = "~/.cache/whisper_models"
MODEL_CACHE = _expand(CFG.get("model_cache_dir") or _default("model_cache_dir", WIN_MODEL_CACHE, POSIX_MODEL_CACHE))


# ---- ffmpeg：系统 PATH → 随 pip 依赖提供的 imageio-ffmpeg → 裸命令兜底 ----
def _detect_ffmpeg() -> str:
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe() or ""
    except Exception:
        return ""


FFMPEG = (CFG.get("ffmpeg") or "").strip() or _detect_ffmpeg() or "ffmpeg"

# ---- 早报产出目录（可选；不填则由 AI 写入用户 Vault）----
REPORT_DIR = _expand(CFG.get("report_dir") or str(SKILL_DIR / "_morning"))


def resolve(name: str):
    return {
        "browser_kind": BROWSER_KIND,
        "chrome_src": CHROME_SRC,
        "cdp_port": CDP_PORT,
        "profile_dir": PROFILE_DIR,
        "main_profile_dir": MAIN_DST,
        "fav_profile_dir": FAV_DST,
        "chrome_exe": CHROME,
        "robocopy": ROBO,
        "model_cache_dir": MODEL_CACHE,
        "ffmpeg": FFMPEG,
        "report_dir": REPORT_DIR,
    }.get(name)
