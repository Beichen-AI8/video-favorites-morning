#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
build_morning_report.py - 视频收藏早报拼装（零操作闭环·汇总层）
==============================================================
读 _fav_session.json 的 id 列表，到 _out 取文案 + meta，
生成一份 markdown 早报，落 _morning/<日期>.md。

说明：全自动只到「提取素材早报」。选题/口播稿/知识卡属于 AI skill，
需主人在 WorkBuddy 里点一下让我跑（下方「下一步」已列清）。
"""
import sys, json
from pathlib import Path
from datetime import datetime

SKILL_DIR = Path(__file__).resolve().parent
OUT = SKILL_DIR / "_out"
SESSION = SKILL_DIR / "_fav_session.json"
REPORT_DIR = SKILL_DIR / "_morning"
REPORT_DIR.mkdir(parents=True, exist_ok=True)


def _next_report_path(date: str) -> Path:
    """同日重跑不覆盖历史：文件已存在时按 <日期>-2 / -3 ... 顺延。"""
    candidate = REPORT_DIR / f"{date}.md"
    suffix = 2
    while candidate.exists():
        candidate = REPORT_DIR / f"{date}-{suffix}.md"
        suffix += 1
    return candidate


def main():
    if not SESSION.exists():
        print(json.dumps(
            {"ok": False, "error": "无 _fav_session.json，先跑 fetch_favorites.py"},
            ensure_ascii=False))
        sys.exit(1)
    sess = json.loads(SESSION.read_text(encoding="utf-8"))
    ids = sess.get("ids", [])
    date = sess.get("date", datetime.now().strftime("%Y-%m-%d"))
    if not ids:
        # 无新增时不产出空早报，也不覆盖历史日期文件
        print(json.dumps({"ok": True, "skipped": "无新增收藏，跳过早报生成"},
                         ensure_ascii=False))
        return

    lines = []
    lines.append(f"# 视频收藏早报 · {date}\n")
    lines.append(f"> 自动生成于 {datetime.now().strftime('%H:%M')} · "
                 f"来源：手机抖音收藏（自动增量同步）\n")
    lines.append(f"## 今日新增 {len(ids)} 条\n")

    ok = 0
    for aid in ids:
        txt = OUT / f"{aid}.txt"
        meta = OUT / f"{aid}.meta.json"
        if not txt.exists():
            lines.append(f"\n### ⚠️ {aid}\n- 文案未提取（可能提取失败），"
                         f"请检查 run_daily 日志\n")
            continue
        content = txt.read_text(encoding="utf-8")
        m = {}
        if meta.exists():
            try:
                m = json.loads(meta.read_text(encoding="utf-8"))
            except Exception:
                pass
        author = m.get("author", "")
        desc = m.get("desc", "")
        url = m.get("url", "")
        stats = m.get("stats", {})
        method = m.get("method", "")
        lines.append(f"\n### {desc[:50] or aid}\n")
        lines.append(f"- 作者：{author}")
        lines.append(f"- 链接：{url}")
        lines.append(f"- 互动：👍{stats.get('digg_count', 0)} "
                     f"💬{stats.get('comment_count', 0)} "
                     f"⭐{stats.get('collect_count', 0)} "
                     f"🔗{stats.get('share_count', 0)}")
        lines.append(f"- 提取方式：{method} · 字数：{len(content)}")
        lines.append("\n**文案预览（前 500 字）**：\n")
        lines.append(content[:500])
        ok += 1

    lines.append("\n---\n## 下一步（在 WorkBuddy 里点一下让我做）\n")
    lines.append("- 用 `insight-alchemy` 为每条出选题 + 前 3 秒钩子（4 类型）")
    lines.append("- 用 `spoken-script-forge` 出完整口播逐字稿")
    lines.append("- 用 `knowledge-forge` 沉淀成 WY/NY 标准知识卡（进 06-Wikis 双链网络）")

    if ok == 0:
        # 本批 ids 全部提取失败时不产出带占位条目的早报（与「不产空文件」口径一致）
        print(json.dumps({"ok": True, "skipped": "本批逐字稿全部缺失，跳过早报生成"},
                         ensure_ascii=False))
        return

    report = ("\n".join(lines)) + "\n"
    report_path = _next_report_path(date)
    report_path.write_text(report, encoding="utf-8")
    print(json.dumps({"ok": True, "extracted": ok, "total": len(ids),
                      "report": str(report_path)}, ensure_ascii=False, indent=2))
    print("\n===== 早报预览 =====\n")
    print(report[:1200])


if __name__ == "__main__":
    main()
