#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
build_morning_report.py - 视频收藏早报拼装（零操作闭环·汇总层）
==============================================================
读 _fav_session.json 的批次，到 _out 取文案 + meta，按批次 date 分组
生成 markdown 早报，各落 _morning/<批次日期>.md。

说明：全自动只到「提取素材早报」。选题/口播稿/知识卡属于 AI skill，
需主人在 WorkBuddy 里点一下让我跑（下方「下一步」已列清）。
"""
import sys, os, json, hashlib
from pathlib import Path
from datetime import datetime

import paths
import ledger
import review_gate
import safe_state

SKILL_DIR = Path(__file__).resolve().parent
OUT = SKILL_DIR / "_out"
SESSION = SKILL_DIR / "_fav_session.json"
REPORTED_FILE = SKILL_DIR / "_fav_reported.json"
REPORT_DIR = SKILL_DIR / "_morning"
REPORT_DIR.mkdir(parents=True, exist_ok=True)

# v1.3.1 N4：跳过不是失败，但也不能伪装成「早报已生成」。
# 用独立退出码让 run_daily 能区分三态：0=已生成 / 4=无批次 / 5=逐字稿全缺。
RC_SKIP_NO_NEW = 4
RC_SKIP_ALL_MISSING = 5
# v1.3.1 N5：默认部分提取失败即 fail-closed；显式开启才出带占位的早报。
ALLOW_PARTIAL = (os.environ.get("ALLOW_PARTIAL") == "1"
                 or os.environ.get("VFM_ALLOW_PARTIAL") == "1")


def _skip(reason: str, code: int, **extra) -> None:
    """输出结构化跳过结果并以独立码退出，绝不返回 rc=0。"""
    print(json.dumps({"ok": True, "status": "skipped", "skip_reason": reason,
                      "exit_code": code, **extra}, ensure_ascii=False, indent=2))
    sys.exit(code)


def _next_report_path(date: str) -> Path:
    """同日重跑不覆盖历史：文件已存在时按 <日期>-2 / -3 ... 顺延。"""
    candidate = REPORT_DIR / f"{date}.md"
    suffix = 2
    while candidate.exists():
        candidate = REPORT_DIR / f"{date}-{suffix}.md"
        suffix += 1
    return candidate


def _load_reported() -> set:
    """已出报批次标记（v1.4.0 A3：损坏一律 fail-closed）。"""
    data = safe_state.load_state(
        REPORTED_FILE, label="出报账本", expected=dict,
        validate=lambda d: safe_state.require_str_list(d, "batch_ids", "出报账本"))
    if data is None:
        return set()
    return set(data.get("batch_ids", []))


def _mark_reported(batch_ids) -> None:
    done = _load_reported() | set(batch_ids)
    ledger.atomic_write_text(
        REPORTED_FILE,
        json.dumps({"batch_ids": sorted(done)}, ensure_ascii=False, indent=2))


def _review_gate_ok():
    """review.required=true 时，早报也必须走完批准闸门（与 run_daily 同口径）。"""
    return review_gate.review_gate_ok(
        SKILL_DIR, getattr(paths, "CFG", {}) or {})


def _transcript_of(aid: str) -> str:
    """读取逐字稿文本（v1.4.1 A5：空文件 / 纯空白等同缺失）。"""
    p = OUT / f"{aid}.txt"
    if not p.exists():
        return ""
    try:
        return p.read_text(encoding="utf-8")
    except Exception:  # noqa: BLE001 - 读不出视为缺失，交由 N5 缺失策略处理
        return ""


def _render_group(group_date: str, ids: list, missing: list) -> tuple[str, int]:
    """渲染单个日期分组的早报正文，返回 (report_text, extracted_count)。"""
    lines = []
    lines.append(f"# 视频收藏早报 · {group_date}\n")
    lines.append(f"> 自动生成于 {datetime.now().strftime('%H:%M')} · "
                 f"来源：手机抖音收藏（自动增量同步）\n")
    if missing:
        lines.append(f"> ⚠️ **本批 {len(missing)}/{len(ids)} 条逐字稿缺失（部分提取失败），"
                     "以下为占位条目，请结合 run_daily 日志复核（待听核）**\n")
    lines.append(f"## 今日新增 {len(ids)} 条\n")

    ok = 0
    for aid in ids:
        content = _transcript_of(aid)
        meta = OUT / f"{aid}.meta.json"
        if not content.strip():
            # v1.4.1 A5：空 / 纯空白 txt 不再伪装成"字数 0 的成功条目"
            lines.append(f"\n### ⚠️ {aid}\n- 逐字稿为空或缺失（提取可能失败），"
                         "请检查 run_daily 日志（待听核）\n")
            continue
        m = {}
        if meta.exists():
            try:
                m = json.loads(meta.read_text(encoding="utf-8"))
            except Exception:
                pass
        if not isinstance(m, dict):
            m = {}
        author = m.get("author", "")
        desc = m.get("desc", "")
        url = m.get("url", "")
        stats = m.get("stats", {}) if isinstance(m.get("stats"), dict) else {}
        method = m.get("method", "")
        lines.append(f"\n### {desc[:50] or aid}\n")
        lines.append(f"- 作者：{author}")
        lines.append(f"- 链接：{url}")
        lines.append(f"- 互动：👍{stats.get('digg_count', 0)} "
                     f"💬{stats.get('comment_count', 0)} "
                     f"⭐{stats.get('collect_count', 0)} "
                     f"🔗{stats.get('share_count', 0)}")
        lines.append(f"- 提取方式：{method} · 字数：{len(content)}")
        if m.get("degraded") or method == "desc_fallback":
            lines.append("- ⚠️ **降级：仅 desc 兜底，非真实逐字稿（待听核）**")
        # v1.4.1 A5：meta 明确标 failed 或低置信度都提示待听核
        if m.get("low_confidence") or m.get("transcript_status") == "failed":
            lines.append("- ⚠️ **低置信：逐字稿字数过少或提取失败，"
                         "内容不足（待听核）**")
        lines.append("\n**文案预览（前 500 字）**：\n")
        lines.append(content[:500])
        ok += 1

    lines.append("\n---\n## 下一步（在 WorkBuddy 里点一下让我做）\n")
    lines.append("- 用 `insight-alchemy` 为每条出选题 + 前 3 秒钩子（4 类型）")
    lines.append("- 用 `spoken-script-forge` 出完整口播逐字稿")
    lines.append("- 用 `knowledge-forge` 沉淀成 WY/NY 标准知识卡（进 06-Wikis 双链网络）")
    return "\n".join(lines) + "\n", ok


def main():
    gate_ok, gate_reason = _review_gate_ok()
    if not gate_ok:
        payload = {"ok": False, "stage": "review_gate", "error": gate_reason}
        if safe_state.config_error(getattr(paths, "CFG", {}) or {}):
            payload["status"] = "corrupt"
        payload["repair"] = ("python safe_state.py doctor 查看状态文件；"
                             "若为审核凭据问题则 python review.py scan / approve / promote")
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        sys.exit(3)
    if not SESSION.exists():
        print(json.dumps(
            {"ok": False, "error": "无 _fav_session.json，先跑 fetch_favorites.py"},
            ensure_ascii=False))
        sys.exit(1)
    try:
        sess = safe_state.load_state(SESSION, label="_fav_session.json",
                                     expected=dict)
    except safe_state.StateCorruptError as exc:
        print(json.dumps({"ok": False, "stage": "session",
                          "error": f"_fav_session.json 损坏：{exc.reason}",
                          "repair": exc.hint}, ensure_ascii=False))
        sys.exit(1)
    if sess is None:
        print(json.dumps(
            {"ok": False, "error": "无 _fav_session.json，先跑 fetch_favorites.py"},
            ensure_ascii=False))
        sys.exit(1)
    date = sess.get("date", datetime.now().strftime("%Y-%m-%d"))

    try:
        reported = _load_reported()
    except safe_state.StateCorruptError as exc:
        safe_state.abort_corrupt(exc, stage="reported")

    batches = [b for b in (sess.get("batches") or []) if isinstance(b, dict)]
    if not batches:
        legacy_id = "legacy-" + hashlib.sha256(SESSION.read_bytes()).hexdigest()[:12]
        batches = [{"batch_id": legacy_id, "date": date,
                    "ids": sess.get("ids", [])}]
    # v1.4.1 A6：session 批次自带的 reported=true 也视为已出报（双轨互认），
    # 并把该 id 写回 _fav_reported.json，避免两本账长期漂移。
    # 注意回写必须在 pending 判空之前——全批次已报时下面会直接 _skip()。
    self_reported = [b.get("batch_id") for b in batches
                     if b.get("reported") is True and b.get("batch_id")]
    if self_reported:
        _mark_reported(self_reported)
        reported = _load_reported()
    pending = [b for b in batches
               if b.get("batch_id") not in reported
               and b.get("reported") is not True
               and b.get("ids")]
    if not pending:
        _skip("无未出报批次，跳过早报生成", RC_SKIP_NO_NEW,
              reported_batches=len(reported))

    # v1.4.1 A1：按批次自己的 date 分组，昨天的批次落昨天的文件，
    # 不再用 session 顶层 date 把昨天的条目写成"今日新增"。
    groups = {}
    for b in pending:
        bdate = str(b.get("date") or date)
        groups.setdefault(bdate, []).append(b)

    group_info = []
    for gdate, gbatches in sorted(groups.items()):
        gids = []
        for b in gbatches:
            for aid in b["ids"]:
                if aid not in gids:
                    gids.append(aid)
        gmissing = [aid for aid in gids if not _transcript_of(aid).strip()]
        group_info.append((gdate, gbatches, gids, gmissing))

    all_ids = []
    for _, _, gids, _ in group_info:
        for aid in gids:
            if aid not in all_ids:
                all_ids.append(aid)
    all_missing = []
    for _, _, _, gmissing in group_info:
        for aid in gmissing:
            if aid not in all_missing:
                all_missing.append(aid)

    # v1.3.1 N5：全缺跳过；部分缺默认 fail-closed，只有 ALLOW_PARTIAL=1 才出报。
    if all_ids and len(all_missing) == len(all_ids):
        _skip("本批逐字稿全部缺失，跳过早报生成", RC_SKIP_ALL_MISSING,
              total=len(all_ids))
    if all_missing and not ALLOW_PARTIAL:
        print(json.dumps({
            "ok": False, "stage": "partial",
            "error": f"本批 {len(all_missing)}/{len(all_ids)} 条逐字稿缺失，"
                     "默认拒绝出带占位条目的早报",
            "missing_ids": all_missing,
            "retry": "ALLOW_PARTIAL=1 python run_daily.py（允许部分早报并标注缺失）",
        }, ensure_ascii=False, indent=2))
        sys.exit(2)

    results = []
    marked = []
    for gdate, gbatches, gids, gmissing in group_info:
        if not gids:
            continue
        if gmissing and len(gmissing) == len(gids):
            # 组内全缺（其他组正常时）：跳过该组，不写文件也不标记已出报，
            # 下次补上逐字稿后仍可重试。
            results.append({"date": gdate, "status": "skipped",
                            "skip_reason": "组内逐字稿全部缺失",
                            "total": len(gids), "report": ""})
            continue
        report, ok = _render_group(gdate, gids, gmissing)
        report_path = _next_report_path(gdate)
        ledger.atomic_write_text(report_path, report)
        results.append({"date": gdate, "status": "success",
                        "total": len(gids), "extracted": ok,
                        "missing": len(gmissing),
                        "report": str(report_path),
                        "batches": [b.get("batch_id") for b in gbatches]})
        marked.extend(b.get("batch_id") for b in gbatches if b.get("batch_id"))

    if not any(r.get("status") == "success" for r in results):
        _skip("所有分组逐字稿全部缺失，跳过早报生成", RC_SKIP_ALL_MISSING,
              total=len(all_ids))

    if marked:
        _mark_reported(marked)

    first = next(r for r in results if r.get("status") == "success")
    print(json.dumps({
        "ok": True, "status": "success",
        "extracted": sum(r.get("extracted", 0) for r in results),
        "total": sum(r.get("total", 0) for r in results
                     if r.get("status") == "success"),
        "missing": sum(r.get("missing", 0) for r in results),
        "report": first["report"],
        "reports": results,
        "batches": marked,
    }, ensure_ascii=False, indent=2))
    print("\n===== 早报预览 =====\n")
    print(first["report"] and Path(first["report"]).read_text(
        encoding="utf-8")[:1200])


if __name__ == "__main__":
    main()
