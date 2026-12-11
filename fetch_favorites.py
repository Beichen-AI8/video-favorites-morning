#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
fetch_favorites.py - 抖音收藏夹增量同步器（同步层 · v1.1.0）
================================================================
通过 CDP 接管【独立干净 profile】的浏览器窗口，导航抖音收藏夹页面，
拦截收藏列表接口，提取新增收藏的视频，输出链接队列供批量提取。

【单浏览器设计】与提取环节共用 paths.PROFILE_DIR + paths.CDP_PORT，
只需一个抖音账号、一次登录、一个窗口；不复制日常 User Data。

【v1.1.0 可靠性升级】
  * 默认 dry-run：只报差异，不写队列 / 状态 / 账本；--apply 才落盘。
  * SQLite 账本（ledger.py）按内容 SHA-256 防重，不再只靠 last_top_id 游标。
  * 昵称 / 互动数变化记为 metadata_drift，可自动更新元数据，不重新入队；
    文案变化记为 content_conflict，fail-closed，附人工迁移命令。
  * 所有文件写走原子替换；失败 JSON 带可直接复制的 retry 命令。

前置（首次一次性）：
  python fetch_favorites.py --setup
    -> 创建干净 profile 并在 CDP_PORT（默认 9222）端口启动浏览器，
       请在弹出窗口登录你自己的抖音账号，登录后回「已登录」即可。
  （之后该 profile 自带会话，每日自动复用，无需重登）
  可选 --import-login：尝试从日常浏览器导入登录态；失败会自动退回干净 profile。

用法：
  python fetch_favorites.py                  # 默认 dry-run，预览差异
  python fetch_favorites.py --apply          # 真正落盘（run_daily.py 用这条）
  python fetch_favorites.py --list-drift     # 只列漂移 / 冲突，只读
  python fetch_favorites.py --diagnose       # 诊断：dump 拦截到的接口 URL
  python fetch_favorites.py --max-scroll 8
  python fetch_favorites.py --force --apply  # 忽略游标全量抓，但仍按账本防重
"""
import sys
import json
import hashlib
import urllib.request
from pathlib import Path
from datetime import datetime

import paths
import cdp_boot as boot_mod
import ledger
import safe_state
import filter_rules

SKILL_DIR = Path(__file__).resolve().parent
PORT = paths.CDP_PORT
PROFILE = paths.PROFILE_DIR

QUEUE_FILE = SKILL_DIR / "_fav_queue.txt"
SESSION_FILE = SKILL_DIR / "_fav_session.json"
STATE_FILE = SKILL_DIR / "_fav_state.json"
REVIEW_CAND_FILE = SKILL_DIR / "_fav_review_candidate.json"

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


def _detect_risk_control(page_url: str, page_html: str, frame_urls: list) -> bool:
    """v1.2.0 V10：粗判页面是否落在验证码 / 风控挑战上。

    scanned=0 既可能是「游标命中首条、确无新增」，也可能是被风控拦成空响应。
    这里只看 URL / iframe / 页面标记，不做任何自动绕过，仅用于给出可诊断提示。
    """
    urls = " ".join([str(page_url or "")] +
                    [str(u or "") for u in (frame_urls or [])]).lower()
    if any(k in urls for k in ("captcha", "verify", "challenge", "security-check")):
        return True
    html = (page_html or "").lower()
    return any(k in html for k in (
        "captcha_container", "slide_captcha", "captcha-verify",
        "verifycode", "yzm-container", "security-check"))


def _fail(stage: str, error: str, retry: str, **extra):
    payload = {"ok": False, "stage": stage, "error": error,
               "retry": retry, **extra}
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    sys.exit(1)


def main():
    diagnose = "--diagnose" in sys.argv
    force = "--force" in sys.argv
    apply = "--apply" in sys.argv
    list_drift = "--list-drift" in sys.argv
    auto_update_meta = "--no-auto-update-metadata" not in sys.argv
    max_scroll = 6
    for i, a in enumerate(sys.argv):
        if a == "--max-scroll" and i + 1 < len(sys.argv):
            try:
                max_scroll = int(sys.argv[i + 1])
            except Exception:
                pass

    if list_drift:
        print(json.dumps({"ok": True, "drift": ledger.list_drift(),
                          "stats": ledger.stats()}, ensure_ascii=False, indent=2))
        return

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
            _fail("browser", "独立浏览器启动失败",
                  "python fetch_favorites.py --setup")

    captured = []
    all_xhr = []
    page_html = ""
    frame_urls = []
    final_url = ""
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
            page_html = page.content() or ""
        except Exception:
            pass
        try:
            frame_urls = [f.url for f in page.frames]
        except Exception:
            pass
        if "passport" in page.url or "/login" in page.url:
            _fail("auth", "抖音未登录",
                  "python fetch_favorites.py --setup  # 然后在弹出窗口登录一次",
                  hint="只需一个账号、一次登录；同步与提取共用该窗口")
        for _ in range(max_scroll):
            page.mouse.wheel(0, 4000)
            page.wait_for_timeout(2000)
        final_url = page.url  # v1.2.0 V10：风控诊断用
        page.close()

    if diagnose or not captured:
        log("===== DIAGNOSE: 拦截到的候选 XHR =====")
        for u, ln in all_xhr[:40]:
            log(f"  len={ln:>7}  {u[:150]}")
        if captured:
            log("----- 首条命中响应头 1500 字 -----")
            log(json.dumps(captured[0], ensure_ascii=False)[:1500])
        if not captured:
            _fail("capture", "未拦截到收藏接口，请按上方诊断 URL 调整匹配模式",
                  f"python fetch_favorites.py --diagnose --max-scroll {max_scroll}")
        if diagnose:
            print(json.dumps({"ok": True, "diagnose": True, "captured": len(captured)},
                             ensure_ascii=False))
            sys.exit(0)

    # v1.4.0：同步游标也走统一契约（损坏即中止，不静默从头全量抓）
    try:
        state = {} if force else (
            safe_state.load_state(STATE_FILE, label="同步游标", expected=dict) or {})
    except safe_state.StateCorruptError as exc:
        safe_state.abort_corrupt(exc, stage="state")
    last_top = state.get("last_top_id", "")
    seen = set()
    all_items = []
    for d in captured:
        for it in extract_items(d):
            item = parse_item(it)
            if item["aweme_id"] and item["aweme_id"] not in seen:
                seen.add(item["aweme_id"])
                all_items.append(item)

    # 游标仍用于减少抓取量，但最终去重由账本裁决
    cursor_items = []
    hit = False
    for it in all_items:
        if last_top and it["aweme_id"] == last_top:
            hit = True
            break
        cursor_items.append(it)
    if last_top and not hit:
        log(f"[warn] last_top={last_top} 未命中，可能换号/删收藏，"
            f"保守取全部 {len(all_items)} 条交由账本裁决")
    candidates = all_items if force else cursor_items

    # v1.2.0 V10：scanned=0 的可诊断化。区分「游标命中首条、无新增」与
    # 「风控空响应 / 接口未命中」，避免再靠人工翻 CDP 标签猜原因。
    # v1.3.1 N6：last_top_hit 只表示「游标确实命中首条」，与 --force 无关。
    # 旧版 force 时恒 False，导致 hint 建议用户「再 --force 复核」的自相矛盾。
    last_top_hit = bool(last_top and hit)
    risk_control_suspected = _detect_risk_control(
        final_url, page_html, frame_urls)
    diagnostics = {
        "captured_xhr": len(all_xhr),
        "last_top_hit": last_top_hit,
        "risk_control_suspected": risk_control_suspected,
    }
    if len(candidates) == 0:
        if force:
            # v1.3.1 N6：已全量抓取，不能再建议 --force；按 XHR/风控给可操作结论
            if risk_control_suspected:
                diagnostics["hint"] = ("已 --force 全量抓取仍为空且疑似风控；"
                                       "检查 CDP 登录态 / 验证码后重试")
            elif diagnostics["captured_xhr"] == 0:
                diagnostics["hint"] = ("已 --force 全量抓取但接口零命中；"
                                       "检查登录态 / 收藏页 URL / 匹配模式")
            else:
                diagnostics["hint"] = ("已 --force 全量抓取仍为空；"
                                       "确认收藏页确无内容或接口返回空响应")
        elif last_top_hit:
            diagnostics["hint"] = "游标命中首条且无更新条目，通常表示今日无新增收藏（正常）"
        elif risk_control_suspected:
            diagnostics["hint"] = ("疑似触发风控/验证码；检查 CDP 窗口状态后重试，"
                                   "或用 --force --diagnose 全量复核")
        else:
            diagnostics["hint"] = ("未命中游标且未抓到条目：可能确无新增，也可能接口空响应；"
                                   "建议 --diagnose 或 --force 复核")
        log(f"[diag] scanned=0: {diagnostics['hint']}")

    # 账本比对：dry-run 默认不写任何状态
    result = ledger.ingest(candidates, apply=apply,
                           auto_update_metadata=auto_update_meta)
    new_items = result["new"]

    retry = ("python fetch_favorites.py --apply --max-scroll %d" % max_scroll)
    if not apply:
        log("[dry-run] 未写队列 / 状态 / 账本。确认无误后加 --apply 落盘。")
        # v1.5.0 功能 2：同步 dry-run 同时预览「按筛选规则会过滤掉哪几条」
        try:
            frules = filter_rules.load_rules(getattr(paths, "CFG", {}) or {})
            _passed, _filtered = filter_rules.filter_items(new_items, frules)
        except ValueError as exc:
            frules, _filtered = {"enabled": False}, []
            log(f"[warn] 筛选规则配置错误：{exc}")
        filter_preview = {
            "enabled": bool(frules.get("enabled")),
            "rules": {k: frules.get(k, 0) for k in filter_rules.DEFAULT_RULES},
            "would_filter": len(_filtered),
            "items": [{"url": f.get("url", ""), "desc": (f.get("desc") or "")[:40],
                       "reasons": f["_filter"]["reasons"]} for f in _filtered],
        }
        print(json.dumps({
            "ok": True, "dry_run": True, "scanned": len(candidates),
            "new": len(new_items),
            "unchanged": result["unchanged"],
            "metadata_drift": len(result["drift"]),
            "content_conflict": len(result["conflict"]),
            # v1.2.0 V10：scanned=0 时区分无新增 / 风控空响应
            "captured_xhr": diagnostics["captured_xhr"],
            "last_top_hit": diagnostics["last_top_hit"],
            "risk_control_suspected": diagnostics["risk_control_suspected"],
            "diagnostics": diagnostics,
            "items": [{"author": it["author"], "desc": it["desc"][:40], "url": it["url"]}
                      for it in new_items],
            "drift": result["drift"], "conflict": result["conflict"],
            "filter_preview": filter_preview,
            "apply_with": retry,
        }, ensure_ascii=False, indent=2))
        return

    # ---- 以下才真正落盘 ----
    # v1.1.2：无新增时绝不重写队列 / session / 审核候选。
    # 闸门路径 apply(落盘) → 闸门未批准 exit 3 → 补批准 → 再 apply(new=0)：
    # 旧版会在第二次 apply 把上一批待消费的 36 条清空，早报永远出不来。
    if not new_items:
        log("[skip] 本轮无新增，保留既有队列 / session / 审核候选，"
            "不覆盖待消费批次")
        links = []
    else:
        links = [it["url"] for it in new_items if it["url"]]
        _write_session([it["aweme_id"] for it in new_items], links)
        _write_review_candidate(new_items)
    # 游标始终更新：避免下次重复抓同样内容；账本仍是最终裁决者
    _save_state(all_items, state)

    print(json.dumps({
        "ok": True, "dry_run": False, "applied": True,
        "scanned": len(candidates), "new": len(new_items),
        "unchanged": result["unchanged"],
        "metadata_drift": len(result["drift"]),
        "content_conflict": len(result["conflict"]),
        "captured_xhr": diagnostics["captured_xhr"],
        "last_top_hit": diagnostics["last_top_hit"],
        "risk_control_suspected": diagnostics["risk_control_suspected"],
        "diagnostics": diagnostics,
        "queue": str(QUEUE_FILE),
        "review_candidate": str(REVIEW_CAND_FILE),
        "items": [{"author": it["author"], "desc": it["desc"][:40], "url": it["url"]}
                  for it in new_items],
        "drift": result["drift"],
        "conflict": result["conflict"],
        "retry": retry,
    }, ensure_ascii=False, indent=2))


def _new_batch_id(ids: list[str]) -> str:
    """v1.3.0：批次号 = 时间戳 + id 集合短哈希，同秒多批也不重号。"""
    seed = "|".join(ids)
    return ("b-" + datetime.now().strftime("%Y%m%d-%H%M%S") + "-"
            + hashlib.sha256(seed.encode("utf-8")).hexdigest()[:6])


def session_sha256(path=None) -> str:
    """v1.3.0：session 文件字节哈希，用于批准凭据绑定本批次。"""
    p = Path(path) if path else SESSION_FILE
    if not p.exists():
        return ""
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _append_queue(links: list[str]) -> None:
    """v1.3.0：队列只追加去重，绝不覆盖上一批未消费的链接（N2）。"""
    existing = []
    if QUEUE_FILE.exists():
        existing = [l.strip() for l in
                    QUEUE_FILE.read_text(encoding="utf-8").splitlines() if l.strip()]
    merged = list(dict.fromkeys(existing + [u for u in links if u]))
    ledger.atomic_write_text(
        QUEUE_FILE, "".join(f"{url}\n" for url in merged))


def _write_session(ids: list[str], links: list[str]) -> None:
    """v1.3.0：批次分段持久化（N2/N3）。

    * 顶层 ``date`` / ``ids`` / ``batch_id`` 仍表示最近一批，兼容旧 reader；
    * ``batches`` 累积所有批次（含已出报的，用 reported 标记），新批次来了
      不会把上一批未出报的内容挤掉；
    * 旧版 session（无 batches）作为 ``legacy`` 批次补入并直接标 reported=true，
      避免升级后把已出报的历史重复生成一遍。
    """
    today = datetime.now().strftime("%Y-%m-%d")
    # v1.4.0：session 损坏时不能当空批次重写——会抹掉历史未出报批次，
    # 且批准凭据绑定的 session 哈希也会静默变化。统一 fail-closed。
    try:
        old = safe_state.load_state(SESSION_FILE, label="批次会话", expected=dict) or {}
    except safe_state.StateCorruptError as exc:
        safe_state.abort_corrupt(exc, stage="session")
    batches = [b for b in (old.get("batches") or []) if isinstance(b, dict)]
    if not batches and old.get("ids"):
        batches.append({"batch_id": "legacy", "date": old.get("date", today),
                        "ids": old["ids"], "reported": True})

    batch_id = _new_batch_id(ids)
    batches.append({"batch_id": batch_id, "date": today,
                    "ids": ids, "links": links, "reported": False})

    _append_queue(links)
    ledger.atomic_write_text(
        SESSION_FILE, json.dumps(
            {"date": today, "batch_id": batch_id, "ids": ids,
             "batches": batches},
            ensure_ascii=False, indent=2))


def _save_state(all_items, state):
    top = all_items[0]["aweme_id"] if all_items else state.get("last_top_id", "")
    ledger.atomic_write_text(
        STATE_FILE, json.dumps(
            {"last_top_id": top,
             "last_sync": datetime.now().isoformat(timespec="seconds"),
             "seen_count": len(all_items)},
            ensure_ascii=False, indent=2))


def _write_review_candidate(new_items):
    """给 review.py scan 的输入：只含本轮新增，带内容 hash 绑定。"""
    payload = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "source": "fetch_favorites --apply",
        "items": [{
            "aweme_id": it["aweme_id"], "url": it.get("url", ""),
            "author": it.get("author", ""), "desc": it.get("desc", ""),
            "content_sha256": ledger.content_hash(it),
        } for it in new_items],
    }
    ledger.atomic_write_text(
        REVIEW_CAND_FILE, json.dumps(payload, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
