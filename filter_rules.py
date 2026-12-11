#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
filter_rules.py - 互动量筛选规则（v1.5.0 新增）
================================================
把 config.filter.rules（min_digg / min_comment / min_share）从「死配置」
接进主链路：在 run_daily 提取前按互动量拦截低质条目，省下无谓的 ASR 时间。

设计契约
--------
1. 规则默认 enabled=false、阈值全 0，行为与 v1.4.x 完全一致（全放行）。
2. 判定沿用旧 douyin_fetch.py filter 的语义：
       digg >= min_digg AND (comment >= min_comment OR share >= min_share)
3. 配置损坏一律 fail-closed（经 paths.CFG 的 __config_error__ 哨兵）。
4. dry-run 是纯只读预演：不改账本、不改队列、不改 consumed/reported。
5. 被过滤的条目只跳过提取，不写任何状态账；下次阈值放宽后会自动重新参与。

用法
----
  python filter_rules.py --dry-run                         # 用配置里的规则预览
  python filter_rules.py --dry-run --min-digg 20000 ...    # 临时覆盖阈值预览
  python filter_rules.py --dry-run --source queue --json   # 只看队列、输出 JSON
  python filter_rules.py --dry-run --out filter_preview.md # 落盘预览报告
"""
import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent
if str(SKILL_DIR) not in sys.path:
    sys.path.insert(0, str(SKILL_DIR))

import paths
import safe_state

DEFAULT_RULES = {
    "enabled": False,
    "min_digg": 0,
    "min_comment": 0,
    "min_share": 0,
}

_URL_ID = re.compile(r"/video/(\d+)")


# ---------------------------------------------------------------- 规则读取
def _as_int(value, name: str) -> int:
    if value is None or value == "":
        return 0
    if isinstance(value, bool) or (isinstance(value, float) and not value.is_integer()):
        raise ValueError(f"filter.rules.{name} 必须是整数，收到 {value!r}")
    try:
        n = int(value)
    except (TypeError, ValueError):
        raise ValueError(f"filter.rules.{name} 必须是整数，收到 {value!r}")
    if n < 0:
        raise ValueError(f"filter.rules.{name} 不能为负数，收到 {n}")
    return n


def load_rules(cfg=None, overrides=None) -> dict:
    """从 config.filter.rules 读规则；显式阈值 >0 且 enabled 未指定时自动启用。

    overrides 里出现的阈值键一律视为「本次显式指定」，用于 dry-run 临时预览。
    配置损坏（__config_error__）直接抛错，绝不静默放行。
    """
    cfg = paths.CFG if cfg is None else cfg
    if isinstance(cfg, dict) and cfg.get("__config_error__"):
        raise ValueError(f"config.json 损坏：{cfg['__config_error__']}")
    cfg = cfg or {}
    raw = ((cfg.get("filter") or {}).get("rules") or {})
    if not isinstance(raw, dict):
        raise ValueError("config.filter.rules 必须是对象")

    rules = dict(DEFAULT_RULES)
    for k in ("min_digg", "min_comment", "min_share"):
        rules[k] = _as_int(raw.get(k, 0), k)
    if "enabled" in raw:
        rules["enabled"] = bool(raw["enabled"])

    overrides = overrides or {}
    for k in ("min_digg", "min_comment", "min_share", "enabled"):
        if k in overrides and overrides[k] is not None:
            if k == "enabled":
                rules[k] = bool(overrides[k])
            else:
                rules[k] = _as_int(overrides[k], k)

    # 显式给了非零阈值但没写 enabled：自动视为启用，避免「配了阈值却不生效」
    explicit_threshold = any(
        k in (overrides or {}) and (overrides[k] or 0) > 0
        for k in ("min_digg", "min_comment", "min_share"))
    if explicit_threshold and "enabled" not in (overrides or {}):
        rules["enabled"] = True
    return rules


def rules_hash(rules: dict) -> str:
    payload = {k: rules.get(k) for k in DEFAULT_RULES}
    return hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True,
                   separators=(",", ":")).encode("utf-8")).hexdigest()[:12]


# ---------------------------------------------------------------- 单条判定
def _metric(item: dict, *names: str) -> int:
    for n in names:
        v = item.get(n) if isinstance(item, dict) else None
        if v is not None:
            try:
                return max(0, int(v))
            except (TypeError, ValueError):
                return 0
    return 0


def evaluate(item: dict, rules: dict) -> dict:
    """返回 {passed, reasons, metrics}；rules 未启用时一律放行。"""
    metrics = {
        "digg": _metric(item, "digg", "digg_count"),
        "comment": _metric(item, "comment", "comment_count"),
        "share": _metric(item, "share", "share_count"),
    }
    if not rules.get("enabled"):
        return {"passed": True, "reasons": [], "metrics": metrics, "active": False}

    reasons = []
    if metrics["digg"] < rules["min_digg"]:
        reasons.append(f"赞 {metrics['digg']} < {rules['min_digg']}")
    if metrics["comment"] < rules["min_comment"] and metrics["share"] < rules["min_share"]:
        reasons.append(f"评 {metrics['comment']} < {rules['min_comment']} "
                       f"且 转 {metrics['share']} < {rules['min_share']}")
    return {"passed": not reasons, "reasons": reasons, "metrics": metrics, "active": True}


def filter_items(items: list, rules: dict) -> tuple[list, list]:
    """把条目拆成 (passed, filtered)；filtered 每项带 _filter 诊断字段。"""
    passed, filtered = [], []
    for it in items or []:
        res = evaluate(it, rules)
        if res["passed"]:
            passed.append(it)
        else:
            clone = dict(it)
            clone["_filter"] = res
            filtered.append(clone)
    return passed, filtered


# ---------------------------------------------------------------- 数据源
def video_id_of(url_or_id: str) -> str:
    s = str(url_or_id or "")
    if s.isdigit():
        return s
    m = _URL_ID.search(s)
    return m.group(1) if m else ""


def ledger_stats() -> dict:
    """从账本读 aweme_id -> 互动量字典（只读，不建库）。"""
    import ledger
    if not ledger.DB_PATH.exists():
        return {}
    out = {}
    with ledger.connect() as conn:
        for row in conn.execute("SELECT aweme_id, desc, stats_json FROM favorites"):
            try:
                st = json.loads(row["stats_json"] or "{}")
            except Exception:
                st = {}
            if not isinstance(st, dict):
                st = {}
            out[row["aweme_id"]] = {
                "aweme_id": row["aweme_id"],
                "desc": row["desc"] or "",
                **st,
            }
    return out


def filter_pending(urls: list, rules: dict, stats: dict = None) -> tuple[list, list]:
    """run_daily 提取前调用：按账本互动量过滤待提取 URL。

    账本里查不到的条目一律放行（宁可多提，不可误杀）。
    """
    if not rules.get("enabled"):
        return list(urls), []
    stats = ledger_stats() if stats is None else stats
    passed, filtered = [], []
    for url in urls:
        aid = video_id_of(url)
        item = stats.get(aid)
        if not item:
            passed.append(url)
            continue
        res = evaluate(item, rules)
        if res["passed"]:
            passed.append(url)
        else:
            filtered.append({"url": url, "aweme_id": aid,
                             "desc": item.get("desc", ""), "_filter": res})
    return passed, filtered


# ---------------------------------------------------------------- dry-run
def _load_queue() -> list:
    p = SKILL_DIR / "_fav_queue.txt"
    if not p.exists():
        return []
    try:
        return [l.strip() for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]
    except Exception:
        return []


def build_preview(rules: dict, source: str = "all", ids: list = None) -> dict:
    """纯只读预览：列出按规则会被过滤掉的条目与原因。"""
    stats = ledger_stats()
    if source == "queue":
        seeds = _load_queue()
    elif source == "ids":
        seeds = list(ids or [])
    else:
        seeds = list(stats.keys())
        for u in _load_queue():
            aid = video_id_of(u)
            if aid and aid not in stats:
                stats[aid] = {"aweme_id": aid, "desc": "", "digg": 0,
                              "comment": 0, "share": 0}

    passed_urls, filtered_urls = filter_pending(seeds, rules, stats)
    # filter_pending 返回 URL 原串；统一成表格行
    rows = []
    for f in filtered_urls:
        res = f["_filter"]
        aid = f["aweme_id"] or video_id_of(f["url"])
        raw_url = str(f["url"] or "")
        url = raw_url if raw_url.startswith("http") else (
            f"https://www.douyin.com/video/{aid}" if aid else raw_url)
        rows.append({
            "aweme_id": aid,
            "desc": (f["desc"] or "")[:60],
            "url": url,
            "digg": res["metrics"]["digg"],
            "comment": res["metrics"]["comment"],
            "share": res["metrics"]["share"],
            "reasons": res["reasons"],
        })
    return {
        "ok": True,
        "dry_run": True,
        "enabled": bool(rules.get("enabled")),
        "rules": {k: rules[k] for k in DEFAULT_RULES},
        "rules_hash": rules_hash(rules),
        "source": source,
        "scanned": len(seeds),
        "passed": len(passed_urls),
        "filtered_count": len(rows),
        "filtered": rows,
    }


def render_text(preview: dict) -> str:
    r = preview["rules"]
    lines = [
        "筛选规则 dry-run（只读，未改动任何状态文件）",
        f"  enabled={preview['enabled']}  "
        f"赞>={r['min_digg']} 且 (评>={r['min_comment']} 或 转>={r['min_share']})",
        f"  扫描 {preview['scanned']} 条 · 通过 {preview['passed']} 条 · "
        f"过滤 {preview['filtered_count']} 条",
        "",
    ]
    if not preview["enabled"]:
        lines.append("⚠️ 规则未启用：当前全放行。用 --min-digg/--min-comment/--min-share 临时预览。")
        lines.append("")
    if not preview["filtered"]:
        lines.append("（无条目被过滤）")
    else:
        lines.append(f"{'#':<3} {'id':<21} {'赞':>8} {'评':>7} {'转':>7}  标题 / 原因")
        for i, row in enumerate(preview["filtered"], 1):
            lines.append(
                f"{i:<3} {row['aweme_id']:<21} {row['digg']:>8} "
                f"{row['comment']:>7} {row['share']:>7}  {row['desc']}")
            lines.append(f"    └─ {'; '.join(row['reasons'])}  {row['url']}")
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description="互动量筛选规则 dry-run 预览（只读）")
    ap.add_argument("--dry-run", action="store_true", help="只读预览（默认动作）")
    ap.add_argument("--source", choices=("ledger", "queue", "all"), default="all")
    ap.add_argument("--min-digg", type=int)
    ap.add_argument("--min-comment", type=int)
    ap.add_argument("--min-share", type=int)
    ap.add_argument("--enable", action="store_true", help="本次预览强制启用规则")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    ap.add_argument("--out", help="把预览报告写到指定文件")
    args = ap.parse_args()

    overrides = {"enabled": True} if args.enable else {}
    for k in ("min_digg", "min_comment", "min_share"):
        v = getattr(args, k)
        if v is not None:
            overrides[k] = v
    try:
        rules = load_rules(paths.CFG, overrides)
    except ValueError as exc:
        print(json.dumps({"ok": False, "stage": "filter_rules",
                          "error": str(exc),
                          "repair": "python safe_state.py repair config"},
                         ensure_ascii=False, indent=2))
        return 3
    preview = build_preview(rules, source=args.source)
    text = render_text(preview)
    if args.json:
        print(json.dumps(preview, ensure_ascii=False, indent=2))
    else:
        sys.stdout.write(text)
    if args.out:
        import ledger as _ledger
        p = Path(args.out)
        _ledger.atomic_write_text(p, text)
        print(f"[ok] 预览报告已写入 {p}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
