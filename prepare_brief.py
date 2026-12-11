#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
prepare_brief.py - 解析式早报「一次读入」喂料打包（v1.5.0 新增）
================================================================
现状：run_daily.py 只产出逐字稿 + 朴素早报，四段解析卡（一句话速览 /
核心看点 / 可借鉴角度 / 选题钩子）仍需 AI 逐文件读 _out/*.txt 手搓。

本脚本把未出报批次的 meta + 逐字稿整合成一份结构化喂料，并生成带
占位符的解析卡骨架。AI 一次读入整份喂料即可填空，不必翻 36 个文件。

设计契约
--------
1. 只读 _fav_session.json / _out / 出报账本；不写任何状态账。
2. 产物只落 _brief/ 目录，同日重跑顺延编号，绝不覆盖历史喂料。
3. 与 build_morning_report.py 用同一套「未出报批次」判定口径。
4. 不调用任何 LLM / 云服务，纯本地打包。

用法
----
  python prepare_brief.py                          # 未出报批次打包
  python prepare_brief.py --all                    # 含已出报批次（复盘用）
  python prepare_brief.py --date 2026-11-30        # 指定日期
  python prepare_brief.py --ids id1,id2            # 显式指定条目
  python prepare_brief.py --max-chars 3000         # 每条逐字稿截断长度
  python prepare_brief.py --json                   # 输出 JSON 摘要
"""
import argparse
import hashlib
import json
import sys
from datetime import datetime
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent
if str(SKILL_DIR) not in sys.path:
    sys.path.insert(0, str(SKILL_DIR))

import paths
import ledger
import safe_state

OUT = SKILL_DIR / "_out"
SESSION = SKILL_DIR / "_fav_session.json"
REPORTED_FILE = SKILL_DIR / "_fav_reported.json"
BRIEF_DIR = SKILL_DIR / "_brief"


def _load_json(path: Path, label: str, expected=dict):
    try:
        return safe_state.load_state(path, label=label, expected=expected)
    except safe_state.StateCorruptError as exc:
        safe_state.abort_corrupt(exc, stage=label)


def _transcript(aid: str) -> str:
    p = OUT / f"{aid}.txt"
    if not p.exists():
        return ""
    try:
        return p.read_text(encoding="utf-8")
    except Exception:
        return ""


def _meta(aid: str) -> dict:
    p = OUT / f"{aid}.meta.json"
    if not p.exists():
        return {}
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def pending_groups(include_all: bool = False, date_filter: str = "",
                   ids_override: list = None) -> list[tuple[str, list[str]]]:
    """返回 [(日期, [aweme_id...]), ...]，口径与出报脚本一致。"""
    if ids_override:
        return [(date_filter or datetime.now().strftime("%Y-%m-%d"), ids_override)]

    sess = _load_json(SESSION, "_fav_session.json")
    if not sess:
        return []
    top_date = str(sess.get("date") or datetime.now().strftime("%Y-%m-%d"))
    batches = [b for b in (sess.get("batches") or []) if isinstance(b, dict)]
    if not batches:
        legacy_id = "legacy-" + hashlib.sha256(SESSION.read_bytes()).hexdigest()[:12]
        batches = [{"batch_id": legacy_id, "date": top_date,
                    "ids": sess.get("ids", [])}]

    if not include_all:
        reported = _load_json(REPORTED_FILE, "出报账本") or set()
        if isinstance(reported, dict):
            reported = set(reported.get("batch_ids", []))
        batches = [b for b in batches
                   if b.get("batch_id") not in reported
                   and b.get("reported") is not True
                   and b.get("ids")]

    groups = {}
    for b in batches:
        d = str(b.get("date") or top_date)
        if date_filter and d != date_filter:
            continue
        bucket = groups.setdefault(d, [])
        for aid in b.get("ids", []):
            aid = str(aid)
            if aid and aid not in bucket:
                bucket.append(aid)
    return sorted(groups.items())


def _next_path(base: Path) -> Path:
    if not base.exists():
        return base
    i = 2
    while True:
        p = base.with_name(f"{base.stem}-{i}{base.suffix}")
        if not p.exists():
            return p
        i += 1


def _md_cell(value) -> str:
    """表格单元格转义：竖线会切断列，换行会切断行。"""
    return str(value or "").replace("|", "\\|").replace("\r", " ").replace("\n", " ")


def _stats_line(meta: dict) -> str:
    st = meta.get("stats") or {}
    if not isinstance(st, dict):
        st = {}
    return (f"👍{st.get('digg_count', 0)} 💬{st.get('comment_count', 0)} "
            f"⭐{st.get('collect_count', 0)} 🔗{st.get('share_count', 0)}")


def build_feed(date: str, ids: list, max_chars: int) -> tuple[str, list]:
    rows, items = [], []
    for i, aid in enumerate(ids, 1):
        meta = _meta(aid)
        text = _transcript(aid)
        truncated = bool(max_chars and len(text) > max_chars)
        shown = text[:max_chars] if truncated else text
        rows.append({
            "index": i, "id": aid,
            "title": (meta.get("desc") or "")[:60] or aid,
            "author": meta.get("author", ""),
            "url": meta.get("url", f"https://www.douyin.com/video/{aid}"),
            "stats": meta.get("stats") or {},
            "method": meta.get("method", ""),
            "chars": len(text),
            "missing": not bool(text.strip()),
            "degraded": bool(meta.get("degraded") or
                             meta.get("transcript_status") == "failed" or
                             meta.get("method") == "desc_fallback"),
        })
        items.append((rows[-1], shown, truncated))

    lines = [
        f"# 解析喂料 · {date}",
        f"> 生成于 {datetime.now().strftime('%H:%M')} · 共 {len(ids)} 条 · "
        f"把整份文件发给 WorkBuddy，说「按 report_template.md 生成解析式早报」即可。",
        "",
        "## 概览",
        "| # | 标题 | 作者 | 赞 | 评 | 藏 | 转 | 方式 | 字数 |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        st = r["stats"] if isinstance(r["stats"], dict) else {}
        flag = " ⚠️" if r["degraded"] or r["missing"] else ""
        lines.append(
            f"| {r['index']} | {_md_cell(r['title'])} | {_md_cell(r['author'])} | "
            f"{st.get('digg_count', 0)} | {st.get('comment_count', 0)} | "
            f"{st.get('collect_count', 0)} | {st.get('share_count', 0)} | "
            f"{r['method']}{flag} | {r['chars']} |")

    lines += ["", "## 逐条素材", ""]
    for r, shown, truncated in items:
        lines.append(f"### {r['index']}. {r['title']}")
        lines.append(f"- ID：{r['id']}")
        lines.append(f"- 链接：{r['url']}")
        lines.append(f"- 作者：{r['author']} · 互动：{_stats_line(r)}")
        lines.append(f"- 提取方式：{r['method']} · 字数：{r['chars']}")
        if r["degraded"]:
            lines.append("- ⚠️ 降级稿（非真实口播），解析时请标注待听核")
        if r["missing"]:
            lines.append("- ⚠️ 逐字稿缺失，本条无法解析")
        lines.append("")
        lines.append("**逐字稿全文**" if not truncated else
                     f"**逐字稿（前 {max_chars} 字，共 {r['chars']} 字）**")
        lines.append("")
        lines.append(shown or "（无逐字稿）")
        lines.append("")
        lines.append("---")
        lines.append("")
    return "\n".join(lines) + "\n", rows


def build_skeleton(date: str, rows: list) -> str:
    lines = [
        f"# 视频收藏早报 · {date}",
        "",
        "> 解析卡骨架：AI 只需替换 {{...}} 占位符，保持结构；"
        "逐字稿见同日 *-feed.md。",
        "",
        "## 今日新增 " + str(len(rows)) + " 条",
        "",
        "| # | 标题 | 作者 | 赞 | 藏 | 评 | 转 | 状态 |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        st = r["stats"] if isinstance(r["stats"], dict) else {}
        lines.append(
            f"| {r['index']} | {_md_cell(r['title'])} | {_md_cell(r['author'])} | "
            f"{st.get('digg_count', 0)} | {st.get('collect_count', 0)} | "
            f"{st.get('comment_count', 0)} | {st.get('share_count', 0)} | ⏳ 待补充 |")
    for r in rows:
        st = r["stats"] if isinstance(r["stats"], dict) else {}
        lines += [
            "", "---", "",
            f"## {r['index']}. {r['title']}", "",
            f"- **作者**：{r['author']}",
            f"- **链接**：[🔗 打开原视频]({r['url']})",
            f"- **互动**：👍{st.get('digg_count', 0)} 💬{st.get('comment_count', 0)} "
            f"⭐{st.get('collect_count', 0)} 🔗{st.get('share_count', 0)}",
            "",
            "**一句话速览**",
            "> {{用一句话说清这条视频在讲什么、为什么值得收藏}}",
            "",
            "**核心看点**",
            "- {{看点1}}",
            "- {{看点2}}",
            "",
            "**可借鉴角度**",
            "- {{从内容创作 / 选题 / 商业 / 方法论角度，这条能怎么为你所用}}",
            "",
            "**选题钩子（给 insight-alchemy 的草料）**",
            "- 角度A：{{一句钩子}}",
            "- 角度B：{{一句钩子}}",
            "",
            "**⚠️ 边界提示**",
            "{{这条的局限 / 不适用的场景 / 需要验证的点}}",
            "",
            "> 关联卡片：[[{{若有对应 WY/NY 知识卡则填，否则留空}}]]",
        ]
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description="解析式早报喂料 + 骨架生成（只读状态文件）")
    ap.add_argument("--all", action="store_true", help="包含已出报批次（复盘用）")
    ap.add_argument("--date", help="只处理指定日期 YYYY-MM-DD")
    ap.add_argument("--ids", help="显式指定 aweme_id，逗号分隔")
    ap.add_argument("--out-dir", help="输出目录（默认 _brief）")
    ap.add_argument("--max-chars", type=int, default=0, help="每条逐字稿截断字数，0=全文")
    ap.add_argument("--json", action="store_true", help="输出 JSON 摘要")
    args = ap.parse_args()

    if args.max_chars < 0:
        print(json.dumps({"ok": False, "error": "--max-chars 不能为负数"},
                         ensure_ascii=False))
        return 2
    ids_override = [x.strip() for x in (args.ids or "").split(",") if x.strip()]
    groups = pending_groups(include_all=args.all, date_filter=args.date or "",
                            ids_override=ids_override)
    if not groups:
        out = {"ok": True, "status": "skipped",
               "skip_reason": "无未出报批次；如需复盘加 --all 或 --ids"}
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 4

    out_dir = Path(args.out_dir) if args.out_dir else BRIEF_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    results = []
    for date, ids in groups:
        feed, rows = build_feed(date, ids, args.max_chars)
        skeleton = build_skeleton(date, rows)
        feed_path = _next_path(out_dir / f"{date}-feed.md")
        skel_path = _next_path(out_dir / f"{date}-cards-skeleton.md")
        ledger.atomic_write_text(feed_path, feed)
        ledger.atomic_write_text(skel_path, skeleton)
        results.append({
            "date": date, "total": len(ids),
            "transcript_missing": sum(1 for r in rows if r["missing"]),
            "degraded": sum(1 for r in rows if r["degraded"]),
            "chars": sum(r["chars"] for r in rows),
            "feed": str(feed_path), "skeleton": str(skel_path),
        })

    summary = {"ok": True, "status": "success", "groups": results}
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        for r in results:
            print(f"[ok] {r['date']}: {r['total']} 条 · 逐字稿 {r['chars']} 字 · "
                  f"缺稿 {r['transcript_missing']} · 降级 {r['degraded']}")
            print(f"     喂料:   {r['feed']}")
            print(f"     骨架:   {r['skeleton']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
