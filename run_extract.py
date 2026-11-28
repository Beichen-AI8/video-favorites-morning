#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
run_extract.py - 统一提取入口（抖音收藏视频 → 逐字稿）
=================================================
识别抖音链接 → 校验 CDP（端口取自 paths.CDP_PORT）→ 路由到 douyin_auto.py → 输出 _out/<id>.txt。

前置（一次性）：先启动独立干净 profile 的浏览器（复用登录态）
  python fetch_favorites.py --setup   # 启动后在弹出窗口登录抖音一次；同步与提取共用该窗口

用法:
  python run_extract.py <抖音链接 或 video_id>
选项:
  --save-raw   保存拦截到的原始 JSON
  --no-asr     禁用 ASR 兜底（只走 API 字幕 / 图文文案）
"""
import sys
import json
import subprocess
import urllib.request
from pathlib import Path

import paths

SKILL_DIR = Path(__file__).resolve().parent
CDP_URL = f"http://127.0.0.1:{paths.CDP_PORT}"


def cdp_up() -> bool:
    # 本地端口直连不使用系统代理：环境若设 http_proxy，127.0.0.1 会被发到代理 → 502
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        opener.open(CDP_URL + "/json/version", timeout=3)
        return True
    except Exception:
        return False


def detect_platform(url: str):
    u = url.lower()
    if "douyin.com" in u or "iesdouyin.com" in u or "tiktok.com" in u:
        return "douyin"
    return None


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not args:
        print(__doc__)
        return 2

    url = args[0]
    platform = detect_platform(url)
    if not platform:
        print("[ERROR] 无法识别平台，本技能仅支持 douyin.com 链接")
        return 2

    if not cdp_up():
        print(json.dumps({
            "ok": False, "stage": "cdp",
            "error": f"CDP 未启动（{paths.CDP_PORT} 端口不可达）",
            "hint": f"运行 python fetch_favorites.py --setup 启动独立浏览器并登录抖音一次（无需退出日常浏览器；本技能不会结束你正在使用的浏览器进程）",
        }, ensure_ascii=False, indent=2))
        return 3

    cmd = [sys.executable, str(SKILL_DIR / "douyin_auto.py"), url] + \
          [a for a in sys.argv[1:] if a.startswith("--")]
    print(f"[route] 平台={platform} → douyin_auto.py")
    r = subprocess.run(cmd)
    return r.returncode


if __name__ == "__main__":
    raise SystemExit(main())
