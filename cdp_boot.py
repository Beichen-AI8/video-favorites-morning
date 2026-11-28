#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""cdp_boot.py - Chromium CDP 启动器（单浏览器 · 独立干净 profile）
================================================================
职责：
  * 在独立目录创建/复用一个干净 profile，绕开 Chrome 136+ 禁止对默认
    profile 开启调试端口的限制；
  * 以 --remote-debugging-port 启动 detached Chromium，停在 about:blank；
  * 提供端口健康检测（cdp_up）与自愈（ensure）。

设计要点：
  * 【默认不复制】日常 User Data 不会被复制，因而没有 Cookies 文件独占锁、
    不需要先退出日常浏览器，也不会把全站 Cookie / 历史 / 扩展带进调试实例。
    首次请在弹出的窗口登录一次抖音，会话持久化在该 profile 目录，之后复用。
  * 【可选导入】只有显式传 --import-login 时才尝试复制默认 User Data 的
    登录态；复制失败只警告、不阻塞，自动退回干净 profile。
  * 同步与提取共用同一个 profile + 同一个端口：一个账号、一次登录即可。
所有路径与端口来自 paths.py，不写死任何用户名 / 盘符 / 端口。
"""
import os
import subprocess
import sys
import time
import urllib.request

import paths

SRC = paths.CHROME_SRC
CHROME = paths.CHROME
ROBO = paths.ROBO

EXCLUDE_DIRS = [
    "Cache", "Code Cache", "Media Cache", "GPUCache",
    "optimization_guide_model_store", "GrShaderCache", "ShaderCache",
    "component_crx_cache", "Crashpad", "BrowserMetrics", "Safe Browsing",
    "ThumbnailCache", "SiteCache",
]

DETACH = getattr(subprocess, "DETACHED_PROCESS", 0) | \
    getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)


def log(msg: str) -> None:
    print(msg, flush=True)


def note_no_kill() -> None:
    """明确不会结束用户浏览器进程；干净 profile 与日常窗口互不干扰。"""
    log("[info] 使用独立干净 profile；日常浏览器窗口无需退出，本技能不会结束任何浏览器进程。")


def _count_cookies(path: str, host: str) -> int:
    import sqlite3
    try:
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        n = con.execute("SELECT COUNT(*) FROM cookies WHERE host_key LIKE ?",
                        (f"%{host}%",)).fetchone()[0]
        con.close()
        return n
    except Exception:
        return -1


def _copy(src: str, dst: str) -> bool:
    """可选：从默认 User Data 导入登录态。失败只警告，不阻塞启动。"""
    for attempt in range(2):
        if ROBO.endswith("robocopy.exe"):
            args = [ROBO, src, dst, "/E", "/R:2", "/W:1", "/NFL", "/NDL",
                    "/NJH", "/NJS", "/NP", "/XD"] + EXCLUDE_DIRS
        else:  # 非 Windows：用 cp -a 近似
            args = ["cp", "-a", src, dst]
        log(f"[copy] profile -> {dst} (attempt {attempt + 1}) ...")
        r = subprocess.run(args, capture_output=True, text=True)
        ck = os.path.join(dst, "Default", "Network", "Cookies")
        dy = _count_cookies(ck, "douyin")
        log(f"[copy] rc={r.returncode} DOUYIN_cookies={dy}")
        if dy > 0 or (os.path.exists(ck) and os.path.getsize(ck) > 0):
            return True
        log("[copy] 未检出登录态 cookie，重试...")
        time.sleep(2)
    return False


def _prepare_profile(dst: str, import_login: bool) -> None:
    os.makedirs(dst, exist_ok=True)
    if not import_login:
        log(f"[profile] 独立干净 profile: {dst}")
        return
    log("[profile] --import-login：尝试从默认 User Data 导入登录态（可选）")
    if not _copy(SRC, dst):
        log("[warn] 导入失败（常见于 Cookies 被后台进程占用）；继续使用干净 profile，"
            "请在弹出的窗口登录一次抖音")


def _launch(dst: str, port: int) -> None:
    log(f"[launch] starting chromium with port {port} (detached) ...")
    subprocess.Popen(
        [CHROME, f"--remote-debugging-port={port}",
         "--remote-debugging-address=127.0.0.1",
         "--no-first-run", "--no-default-browser-check",
         f"--user-data-dir={dst}", "about:blank"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        stdin=subprocess.DEVNULL, creationflags=DETACH, close_fds=True)


def _wait_port(port: int, timeout: int = 40) -> bool:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for i in range(timeout):
        time.sleep(1)
        try:
            resp = opener.open(f"http://127.0.0.1:{port}/json/version", timeout=2)
            log("[OK] PORT READY: " + resp.read().decode()[:160])
            return True
        except Exception:
            if i % 5 == 4:
                log(f"[wait] {i + 1}s port {port} not ready")
    log("[TIMEOUT] port not ready")
    return False


def cdp_up(port: int) -> bool:
    try:
        urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
            f"http://127.0.0.1:{port}/json/version", timeout=3)
        return True
    except Exception:
        return False


def boot(port: int, dst: str, import_login: bool = False) -> int:
    """智能启动：端口已起则复用；否则准备独立 profile 后启动浏览器。"""
    if not os.path.exists(CHROME):
        log("[FAIL] 未找到 Chromium 内核浏览器（Chrome / Edge / Brave），请安装其一或在 config.json 指定 chrome_exe 与 chrome_src")
        return 1
    if cdp_up(port):
        log(f"[boot] CDP {port} 已存活，复用")
        return 0
    note_no_kill()
    _prepare_profile(dst, import_login)
    _launch(dst, port)
    return 0 if _wait_port(port) else 1


def ensure(port: int, dst: str) -> None:
    """自愈：端口不可达则重启。供编排器每条提取前调用。"""
    if not cdp_up(port):
        log(f"[heal] {port} down, restarting...")
        boot(port, dst)


if __name__ == "__main__":
    import_login = "--import-login" in sys.argv
    if "--setup" in sys.argv:
        log("[setup] 将启动一个独立浏览器窗口；首次请在其中登录抖音一次。")
        log("[setup] 同步与提取共用这一个窗口，无需第二个账号，也无需第二次登录。")
    raise SystemExit(boot(paths.CDP_PORT, paths.PROFILE_DIR, import_login=import_login))
