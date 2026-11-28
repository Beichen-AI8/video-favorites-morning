#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
run_daily.py - 视频收藏早报每日编排器（替代 bat，避免中文路径编码问题）
==============================================================
统一调度：确保 CDP（单浏览器） -> 收藏同步 -> 队列批量提取 -> 拼早报。
关键设计：
  * 同步与提取共用同一个 profile + 同一个端口（paths.PROFILE_DIR /
    paths.CDP_PORT），只需一个抖音账号、一次登录、一个浏览器窗口；
  * 每条提取前 self-heal：端口不可达则自动重启；
  * 提取全部失败时不产早报，避免生成带占位条目的空文件。
所有路径来自 paths.py，不写死任何本机用户名 / 盘符 / 端口。
运行：
  python run_daily.py
"""
import sys
import subprocess
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent
PY = sys.executable
sys.path.insert(0, str(SKILL_DIR))
import paths
import cdp_boot as cdp

PORT = paths.CDP_PORT
PROFILE = paths.PROFILE_DIR


def ensure_cdp():
    if cdp.cdp_up(PORT):
        print(f"[ok] CDP {PORT} alive, reuse", flush=True)
        return
    print(f"[boot] launching single browser on {PORT}...", flush=True)
    rc = cdp.boot(PORT, PROFILE)
    if rc != 0:
        print("[FAIL] browser boot failed", flush=True)
        sys.exit(1)


def sync_favorites():
    print(f"[2/4] sync favorites (same browser, port {PORT})...", flush=True)
    r = subprocess.run([PY, str(SKILL_DIR / "fetch_favorites.py")])
    print(f"       sync rc={r.returncode}", flush=True)
    return r.returncode


def extract_queue():
    q = SKILL_DIR / "_fav_queue.txt"
    if not q.exists() or not q.read_text(encoding="utf-8").strip():
        print("[skip] queue empty, nothing to extract", flush=True)
        return 0, 0, 0
    links = [l.strip() for l in q.read_text(encoding="utf-8").splitlines() if l.strip()]
    print(f"[3/4] extract {len(links)} queued links (self-heal {PORT} per item)...", flush=True)
    ok = fail = 0
    for i, url in enumerate(links, 1):
        if not cdp.cdp_up(PORT):
            print(f"       [heal] {PORT} down, restarting browser...", flush=True)
            cdp.boot(PORT, PROFILE)
        print(f"   [{i}/{len(links)}] -> {url[:55]}", flush=True)
        r = subprocess.run([PY, str(SKILL_DIR / "run_extract.py"), url])
        if r.returncode == 0:
            ok += 1
        else:
            fail += 1
            print(f"       [warn] rc={r.returncode}, 见 run_extract 日志", flush=True)
    print(f"       extract done: ok={ok} fail={fail}", flush=True)
    return ok, fail, len(links)


def build_report():
    print("[4/4] build morning report...", flush=True)
    subprocess.run([PY, str(SKILL_DIR / "build_morning_report.py")])


if __name__ == "__main__":
    print(f"[1/4] ensure single browser on {PORT}", flush=True)
    ensure_cdp()
    if sync_favorites() != 0:
        # 同步失败时队列可能仍是上一次的残留，必须中止，避免重复提取 / 覆盖旧早报
        print("[abort] 收藏同步失败，跳过提取与出报", flush=True)
        sys.exit(1)
    ok, fail, total = extract_queue()
    if total and ok == 0:
        print("[abort] 本批逐字稿全部提取失败，跳过早报生成（不产空文件）", flush=True)
        sys.exit(2)
    build_report()
    print("ALL DONE", flush=True)
