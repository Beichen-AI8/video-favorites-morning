#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
review.py - 写 Vault 前的人工审核闸门（v1.1.0 新增）
======================================================
scan   -> review -> approve -> promote
只读       只读     写批准      校验后写批准凭据

【契约】
  * scan 生成 _fav_review.json，内含本批条目与 review_id。
  * approve 必须显式传入 scan 输出的 review_sha256（文件字节哈希）。
  * promote 重新计算 review 文件哈希，与批准文件不一致就 fail-closed（exit 3），
    不写 _fav_approved.json。review 文件被改动 = 批准自动作废。
  * v1.3.0：review 与批准凭据都绑定当前 _fav_session.json 的字节哈希
    （session_sha256）。新收藏入队改写 session = 批准自动作废，必须重走闸门。
  * AI 写 Vault 前必须读到 _fav_approved.json，且 review_sha256 / review_id /
    session_sha256 三者都与当前文件一致。
    run_daily.py 在 config.json 的 review.required=true 时会强制这道闸门。

用法：
  python review.py scan
  python review.py show
  python review.py approve --review <scan 输出的 64 位 sha256> [--note "已逐条看过"]
  python review.py promote
  python review.py status
  python review.py migrate --aweme-id <id> --accept-new
"""
import sys
import json
import uuid
import hashlib
from datetime import datetime
from pathlib import Path

import ledger
import safe_state

SKILL_DIR = Path(__file__).resolve().parent
CAND_FILE = SKILL_DIR / "_fav_review_candidate.json"
REVIEW_FILE = SKILL_DIR / "_fav_review.json"
APPROVE_FILE = SKILL_DIR / "_fav_approve.json"
APPROVED_FILE = SKILL_DIR / "_fav_approved.json"
SESSION_FILE = SKILL_DIR / "_fav_session.json"


def _session_sha256() -> str:
    """v1.3.0 N1：当前批次身份 = _fav_session.json 的字节哈希。"""
    return hashlib.sha256(SESSION_FILE.read_bytes()).hexdigest() if SESSION_FILE.exists() else ""


def out(obj, code=0):
    print(json.dumps(obj, ensure_ascii=False, indent=2))
    return code


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _read_json(path: Path, default=None):
    """v1.4.0：状态文件损坏一律 fail-closed（不存在仍返回 default）。

    v1.3.1 的 except→default 会让损坏的 review / 批准凭据 / session 被当成空对象，
    在 scan / status / migrate 里表现成「闸门没开」或「无历史」，属于同类 fail-open。
    """
    try:
        data = safe_state.load_state(path, expected=dict)
    except safe_state.StateCorruptError as exc:
        safe_state.abort_corrupt(exc, stage=path.stem)
    return data if data is not None else default


def _print_list(items):
    if not items:
        print("  （本批无条目）")
        return
    for i, it in enumerate(items, 1):
        print(f"  {i:>2}. [{it.get('aweme_id', '')}] "
              f"{(it.get('desc') or '')[:52]}")
        print(f"      {it.get('url', '')}")


def cmd_scan():
    session_sha = _session_sha256()
    if not session_sha:
        return out({"ok": False, "stage": "scan",
                    "error": "无 _fav_session.json，无法绑定批次；"
                             "先跑 python fetch_favorites.py --apply",
                    "retry": "python fetch_favorites.py --apply"}, code=2)
    sess = _read_json(SESSION_FILE, {}) or {}
    cand = _read_json(CAND_FILE, {})
    items = cand.get("items", []) if isinstance(cand, dict) else []
    truncated = False
    total_new = None
    if not items and ledger.DB_PATH.exists():
        # 兜底：候选文件缺失时从账本的 new 状态读（仍是只读）
        with ledger.connect() as conn:
            total_new = conn.execute(
                "SELECT COUNT(*) FROM favorites WHERE last_status='new'"
            ).fetchone()[0]
            rows = conn.execute(
                """SELECT aweme_id, desc, author, content_hash
                   FROM favorites WHERE last_status='new'
                   ORDER BY first_seen_at DESC LIMIT 200"""
            ).fetchall()
        items = [{
            "aweme_id": r["aweme_id"], "desc": r["desc"],
            "author": r["author"], "content_sha256": r["content_hash"],
            "url": f"https://www.douyin.com/video/{r['aweme_id']}",
        } for r in rows]
        # v1.3.1 N9：超 200 条必须显式警告，否则用户以为审完了全部
        truncated = total_new > len(items)

    # v1.3.1 N7：秒级时间戳同秒重复 scan 会重号，追加 6 位随机后缀保证唯一。
    review_id = ("rev-" + datetime.now().strftime("%Y%m%d-%H%M%S")
                 + "-" + uuid.uuid4().hex[:6])
    review = {
        "schema_version": 2,
        "review_id": review_id,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "source": cand.get("source", "ledger:new"),
        # v1.3.0 N1：审核对象绑定到具体批次
        "batch_id": (sess.get("batch_id") or "") if isinstance(sess, dict) else "",
        "session_sha256": session_sha,
        "items": items,
    }
    # v1.2.0 V8：先原子写新 review，再删除旧批准。
    # 旧版先删批准再写 review，中间崩溃会留下「旧批准已消失 + 新 review 未写」
    # 的不可恢复状态；现在中间崩溃最坏是「旧批准 + 新 review」hash 失配，
    # 闸门会 fail-closed，用户重跑 scan 即可恢复。
    ledger.atomic_write_text(
        REVIEW_FILE, json.dumps(review, ensure_ascii=False, indent=2))
    for p in (APPROVE_FILE, APPROVED_FILE):
        if p.exists():
            try:
                p.unlink()
            except OSError:
                pass

    sha = file_sha256(REVIEW_FILE)
    print(f"===== REVIEW {review['review_id']} · {len(items)} 条 =====")
    _print_list(items)
    if truncated:
        print(f"[WARN] 账本 new 状态共 {total_new} 条，本次仅收录前 200 条"
              f"（truncated=true）；剩余条目需处理后再 scan，勿误以为已审完。")
    print(f"\nREVIEW_SHA256={sha}")
    print("\n确认后执行：")
    print(f"  python review.py approve --review {sha} --note \"已逐条看过\"")
    return out({"ok": True, "review_id": review["review_id"],
                "count": len(items), "review_sha256": sha,
                "truncated": truncated, "total_new": total_new,
                "review_file": str(REVIEW_FILE)})


def cmd_show():
    review = _read_json(REVIEW_FILE)
    if review is None:
        return out({"ok": False, "error": "无 _fav_review.json，先跑 scan"},
                   code=2)
    sha = file_sha256(REVIEW_FILE)
    approve = _read_json(APPROVE_FILE, {}) or {}
    print(f"===== REVIEW {review.get('review_id', '')} · "
          f"{len(review.get('items', []))} 条 =====")
    _print_list(review.get("items", []))
    print(f"\nREVIEW_SHA256={sha}")
    valid = _credential_valid(approve, review, sha, _session_sha256())
    print(f"APPROVED={valid}")
    return out({"ok": True, "review_sha256": sha, "approved": valid})


def cmd_approve(argv):
    review = _read_json(REVIEW_FILE)
    if review is None:
        return out({"ok": False, "error": "无 _fav_review.json，先跑 scan"},
                   code=2)
    actual = file_sha256(REVIEW_FILE)
    given = ""
    if "--review" in argv:
        i = argv.index("--review")
        if i + 1 < len(argv):
            given = argv[i + 1].strip()
    if not given:
        return out({"ok": False, "error": "必须显式传 --review <sha256>",
                    "expected": actual}, code=2)
    if given.lower() != actual.lower():
        return out({"ok": False, "stage": "approve",
                    "error": "review hash 不匹配，拒绝批准（review 已被改动或复制了旧 hash）",
                    "expected": actual, "given": given,
                    "retry": f"python review.py show  # 取最新 sha 后重新 approve"},
                   code=3)
    # v1.3.0 N1：scan 之后若新收藏入队改写了 session，批准必须作废
    bound_session = str(review.get("session_sha256") or "").lower()
    current_session = _session_sha256()
    if not bound_session:
        return out({"ok": False, "stage": "approve",
                    "error": "旧 review 未绑定 session_sha256（v1.3.0 起必须重跑 scan）",
                    "retry": "python review.py scan"}, code=3)
    if bound_session != current_session:
        return out({"ok": False, "stage": "approve",
                    "error": "scan 之后批次已变更（新收藏入队），批准作废",
                    "expected": bound_session[:12] + "…",
                    "current": current_session[:12] + "…",
                    "retry": "python review.py scan  # 重新审核新批次"}, code=3)
    note = ""
    if "--note" in argv:
        i = argv.index("--note")
        if i + 1 < len(argv):
            note = argv[i + 1]
    # v1.2.0 V8：批准文件双绑定 review_id，防止换批后旧凭据被复用
    approve = {"schema_version": 2,
               "review_sha256": actual,
               "review_id": review.get("review_id", ""),
               "session_sha256": current_session,
               "batch_id": review.get("batch_id", ""),
               "approved_at": datetime.now().isoformat(
                   timespec="seconds"), "note": note}
    ledger.atomic_write_text(
        APPROVE_FILE, json.dumps(approve, ensure_ascii=False, indent=2))
    return out({"ok": True, "approved": approve,
                "next": "python review.py promote"})


def cmd_promote():
    review = _read_json(REVIEW_FILE)
    approve = _read_json(APPROVE_FILE)
    if review is None or approve is None:
        return out({"ok": False, "stage": "promote",
                    "error": "缺少 review 或 approve 文件，先跑 scan / approve",
                    "retry": "python review.py scan"}, code=3)
    expected = file_sha256(REVIEW_FILE)
    if approve.get("review_sha256", "").lower() != expected.lower():
        # fail-closed：不写批准凭据，不覆盖旧文件
        return out({"ok": False, "stage": "promote",
                    "error": "review 文件自批准后被改动，批准作废（fail-closed）",
                    "expected": expected,
                    "approved_hash": approve.get("review_sha256"),
                    "retry": f"python review.py show && python review.py approve --review {expected}"},
                   code=3)
    # v1.2.0 V8 双绑定：hash 对但 review_id 对不上也拒绝 promote
    if approve.get("review_id") and review.get("review_id") \
            and approve["review_id"] != review["review_id"]:
        return out({"ok": False, "stage": "promote",
                    "error": "批准凭据 review_id 与当前 review 不一致，批准作废",
                    "approved_review_id": approve["review_id"],
                    "current_review_id": review.get("review_id"),
                    "retry": "python review.py scan && python review.py approve --review <新 sha>"},
                   code=3)
    # v1.3.0 N1：promote 时再核一次批次身份，防止中途有新收藏入队
    current_session = _session_sha256()
    if (str(review.get("session_sha256") or "").lower() != current_session
            or str(approve.get("session_sha256") or "").lower() != current_session):
        return out({"ok": False, "stage": "promote",
                    "error": "批次已变更或凭据未绑定 session（v1.3.0 起必须重跑闸门）",
                    "retry": "python review.py scan && python review.py approve "
                             "--review <新 sha> && python review.py promote"}, code=3)
    payload = {
        "schema_version": 2,
        "review_sha256": expected,
        "review_id": review.get("review_id", ""),
        "session_sha256": current_session,
        "batch_id": review.get("batch_id", ""),
        "promoted_at": datetime.now().isoformat(timespec="seconds"),
        "approved_at": approve.get("approved_at", ""),
        "note": approve.get("note", ""),
        "items": review.get("items", []),
    }
    ledger.atomic_write_text(
        APPROVED_FILE, json.dumps(payload, ensure_ascii=False, indent=2))
    return out({"ok": True, "promoted": len(payload["items"]),
                "review_sha256": expected,
                "approved_file": str(APPROVED_FILE),
                "hint": "AI 写 Vault 前须校验 _fav_approved.json 的 review_sha256 "
                        "与当前 _fav_review.json 一致"})


def _credential_valid(cred: dict, review: dict, actual: str,
                      actual_session: str) -> bool:
    """v1.3.0：hash + review_id + session_sha256 三重绑定，旧凭据 fail-closed。"""
    if not isinstance(cred, dict):
        return False
    if str(cred.get("review_sha256") or "").lower() != actual.lower():
        return False
    rid = str(cred.get("review_id") or "")
    if rid and rid != str((review or {}).get("review_id") or ""):
        return False
    return str(cred.get("session_sha256") or "").lower() == actual_session


def cmd_status():
    review = _read_json(REVIEW_FILE)
    approve = _read_json(APPROVE_FILE)
    promoted = _read_json(APPROVED_FILE)
    actual = file_sha256(REVIEW_FILE) if REVIEW_FILE.exists() else ""
    actual_session = _session_sha256()
    return out({
        "ok": True,
        "review_sha256": actual,
        "session_sha256": actual_session,
        "batch_id": (review or {}).get("batch_id", ""),
        "review_id": (review or {}).get("review_id", ""),
        "approved": _credential_valid(approve, review, actual, actual_session),
        "promoted": _credential_valid(promoted, review, actual, actual_session),
        "valid_for_vault": _credential_valid(promoted, review, actual, actual_session),
        "ledger": ledger.stats(),
    })


def main():
    argv = sys.argv[1:]
    cmd = argv[0] if argv else "status"
    if cmd == "scan":
        return cmd_scan()
    if cmd == "show":
        return cmd_show()
    if cmd == "approve":
        return cmd_approve(argv[1:])
    if cmd == "promote":
        return cmd_promote()
    if cmd == "status":
        return cmd_status()
    if cmd == "migrate":
        apply = "--accept-new" in argv
        aid = ""
        if "--aweme-id" in argv:
            i = argv.index("--aweme-id")
            if i + 1 < len(argv):
                aid = argv[i + 1]
        if not aid:
            return out({"ok": False, "error": "必须传 --aweme-id <id>"}, code=2)
        if not apply:
            return out({"ok": True, "dry_run": True,
                        "hint": "确认后加 --accept-new 才真正迁移"})
        return out(ledger.migrate(aid, apply=True))
    return out({"ok": False, "error": f"未知命令: {cmd}",
                "usage": "scan | show | approve | promote | status | migrate"},
               code=2)


if __name__ == "__main__":
    raise SystemExit(main())
