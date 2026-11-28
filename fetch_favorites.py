#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
fetch_favorites.py - 抖音收藏夹增量同步器（同步层）
================================================================
通过 CDP 接管【独立干净 profile】的浏览器窗口，导航抖音收藏夹页面，
拦截收藏列表接口，提取新增收藏的视频，输出链接队列供批量提取。

【单浏览器设计】与提取环节共用 paths.PROFILE_DIR + paths.CDP_PORT，
只需一个抖音账号、一次登录、一个窗口；不复制日常 User Data，不需要
第二个账号，也不需要预先退出日常浏览器。

前置（首次一次性）：
  python fetch_favorites.py --setup
    -> 创建干净 profile 并在 CDP_PORT（默认 9222）端口启动浏览器，
       请在弹出窗口登录你自己的抖音账号，登录后回「已登录」即可。
  （之后该 profile 自带会话，每日自动复用，无需重登）
  可选 --import-login：尝试从日常浏览器导入登录态；失败会自动退回干净 profile。

用法：
  python fetch_favorites.py            # 增量同步（默认）
  python fetch_favorites.py --diagnose # 诊断：dump 拦截到的接口 URL
  python fetch_favorites.py --max-scroll 8
  python fetch_favorites.py --force    # 忽略增量游标，全量（调试）
"""
import sys
import json
import time
import urllib.request
from pathlib import Path
from datetime import datetime

import paths
import cdp_boot as boot_mod

SKILL_DIR = Path(__file__).resolve().parent
PORT = paths.CDP_PORT
PROFILE = paths.PROFILE_DIR

QUEUE_FILE = SKILL_DIR / "_fav_queue.txt"
SESSION_FILE = SKILL_DIR / "_fav_session.json"
STATE_FILE = SKILL_DIR / "_fav_state.json"

try:
    from playwright.sync_api import sync_playwright
except Exception as e:  # noqa: BLE001
    print(json.dumps({"ok": False, "error": "playwright 未安装: %s" % e}, ensure_ascii=False))
    sys.exit(2)


def log(m):
    print(m, flush=True)


def cdp_up():
    return boot_mod.cdp_up(PORT)


def get_ws():
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
            f"http://127.0.0.1:{PORT}/json/version", timeout=5) as r:
        return json.loads(r.read())["webSocketDebuggerUrl"]


def extract_items(resp):
    items = []
    for key in ("aweme_list", "item_list", "data"):
        v = resp.get(key)
        if isinstance(v, list) and v:
            for it in v:
                if isinstance(it, dict):
                    aweme = it.get("aweme_info", it)
                    if isinstance(aweme, dict) and (aweme.get("aweme_id") or aweme.get("aweme_id_str")):
                        items.append(aweme)
            if items:
                return items
    if isinstance(resp.get("aweme_detail"), dict):
        items.append(resp["aweme_detail"])
    return items


def parse_item(a):
    aid = str(a.get("aweme_id") or a.get("aweme_id_str") or "")
    desc = (a.get("desc") or "").strip()
    au = a.get("author") or {}
    st = a.get("statistics") or {}
    return {"aweme_id": aid, "desc": desc, "author": au.get("nickname") or "",
            "digg": st.get("digg_count", 0), "comment": st.get("comment_count", 0),
            "collect": st.get("collect_count", 0), "share": st.get("share_count", 0),
            "url": f"https://www.douyin.com/video/{aid}" if aid else ""}


def main():
    diagnose = "--diagnose" in sys.argv
    force = "--force" in sys.argv
    max_scroll = 6
    for i, a in enumerate(sys.argv):
        if a == "--max-scroll" and i + 1 < len(sys.argv):
            try:
                max_scroll = int(sys.argv[i + 1])
            except Exception:
                pass

    if "--setup" in sys.argv:
        rc = boot_mod.boot(PORT, PROFILE, import_login="--import-login" in sys.argv)
        if rc == 0:
            log("[setup] 独立浏览器已启动。请在弹出的窗口登录你自己的抖音账号一次，"
                "登录成功后回来告诉我「已登录」，我再帮你验证。")
        sys.exit(rc)

    if not cdp_up():
        log("[boot] 启动独立浏览器...")
        rc = boot_mod.boot(PORT, PROFILE)
        if rc != 0:
            print(json.dumps({"ok": False, "error": "独立浏览器启动失败"},
                             ensure_ascii=False))
            sys.exit(1)

    captured = []
    all_xhr = []
    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp(get_ws())
        ctx = browser.contexts[0] if browser.contexts else browser.new_context()
        page = ctx.new_page()
        page.set_default_timeout(60000)

        def on_response(resp):
            u = resp.url
            if ("favorite" in u or "collection" in u or
                    ("aweme" in u and "detail" not in u and "list" in u)):
                try:
                    data = resp.json()
                except Exception:
                    return
                all_xhr.append((u, len(json.dumps(data))))
                if extract_items(data):
                    captured.append(data)

        page.on("response", on_response)
        # 收藏专属页：favorite_collection=收藏；showTab=favorite 实为"点赞"，会抓错
        page.goto("https://www.douyin.com/user/self?from_tab_name=main&showSubTab=video&showTab=favorite_collection",
                  wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(3000)
        try:
            _ = page.content()
        except Exception:
            pass
        if "passport" in page.url or "/login" in page.url:
            print(json.dumps(
                {"ok": False, "stage": "auth", "error": "抖音未登录",
                 "hint": "python fetch_favorites.py --setup 后在弹出窗口登录一次抖音（同一个账号即可）"},
                ensure_ascii=False, indent=2))
            sys.exit(1)
        for _ in range(max_scroll):
            page.mouse.wheel(0, 4000)
            page.wait_for_timeout(2000)
        page.close()

    if diagnose or not captured:
        log("===== DIAGNOSE: 拦截到的候选 XHR =====")
        for u, ln in all_xhr[:40]:
            log(f"  len={ln:>7}  {u[:150]}")
        if captured:
            log("----- 首条命中响应头 1500 字 -----")
            log(json.dumps(captured[0], ensure_ascii=False)[:1500])
        if not captured:
            print(json.dumps(
                {"ok": False, "stage": "capture",
                 "error": "未拦截到收藏接口，请按上方诊断 URL 调整匹配模式"},
                ensure_ascii=False, indent=2))
            sys.exit(1)
        if diagnose:
            print(json.dumps({"ok": True, "diagnose": True, "captured": len(captured)},
                             ensure_ascii=False))
            sys.exit(0)

    state = {} if force else (
        json.loads(STATE_FILE.read_text(encoding="utf-8")) if STATE_FILE.exists() else {})
    last_top = state.get("last_top_id", "")
    seen = set()
    all_items = []
    for d in captured:
        for it in extract_items(d):
            item = parse_item(it)
            if item["aweme_id"] and item["aweme_id"] not in seen:
                seen.add(item["aweme_id"])
                all_items.append(item)

    new_items = []
    hit = False
    for it in all_items:
        if last_top and it["aweme_id"] == last_top:
            hit = True
            break
        new_items.append(it)
    if last_top and not hit:
        log(f"[warn] last_top={last_top} 未命中，可能换号/删收藏，保守取全部 {len(all_items)} 条")

    lines = [it["url"] for it in new_items if it["url"]]
    _write_session([it["aweme_id"] for it in new_items], lines)
    _save_state(all_items, state)
    if not new_items:
        print(json.dumps({"ok": True, "new": 0, "msg": "无新增收藏"}, ensure_ascii=False))
        return
    print(json.dumps(
        {"ok": True, "new": len(new_items), "queue": str(QUEUE_FILE),
         "items": [{"author": it["author"], "desc": it["desc"][:40], "url": it["url"]}
                   for it in new_items]},
        ensure_ascii=False, indent=2))


def _write_session(ids: list[str], links: list[str]) -> None:
    """每次同步后重写队列与当日 session，杜绝旧队列被次日重复消费。"""
    QUEUE_FILE.write_text("".join(f"{url}\n" for url in links), encoding="utf-8")
    SESSION_FILE.write_text(json.dumps(
        {"date": datetime.now().strftime("%Y-%m-%d"), "ids": ids},
        ensure_ascii=False, indent=2), encoding="utf-8")


def _save_state(all_items, state):
    top = all_items[0]["aweme_id"] if all_items else state.get("last_top_id", "")
    STATE_FILE.write_text(json.dumps(
        {"last_top_id": top,
         "last_sync": datetime.now().isoformat(timespec="seconds"),
         "seen_count": len(all_items)},
        ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
