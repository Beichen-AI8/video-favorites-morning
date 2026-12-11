#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ledger.py - 收藏项 SQLite 防重账本（v1.1.0 新增）
==================================================
只负责「内容身份 + 去重 + 漂移判定 + 原子落盘」，不碰浏览器、不碰 Vault。

设计契约
--------
1. 内容哈希 = SHA256(canonical_json({aweme_id, desc}))。
   作者昵称、互动数、抓取时间（observed_at）**不参与哈希**：
   - 昵称变化 = metadata_drift，可自动更新元数据，不重新入队；
   - 文案变化 = content_conflict，fail-closed，必须人工迁移。
2. `ingest(apply=False)` 是纯只读预演：不写数据库、不写队列、不写状态文件。
3. 所有文件写走临时文件 + os.replace，进程被杀不会留下半截文件。
4. 数据库用 WAL + busy_timeout，避免与外部只读观察器互相阻塞。

被谁调用
--------
  fetch_favorites.py  -> ingest() 产出 new / drift / conflict 三分类
  review.py           -> list_pending() 读取待审项
"""
import hashlib
import json
import os
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent
DB_PATH = SKILL_DIR / "_fav_ledger.sqlite3"

# 内容身份字段：只有这些字段变了才算「内容冲突」
CONTENT_FIELDS = ("aweme_id", "desc")
# 元数据字段：变化只记漂移，按策略更新，不改变内容身份
META_FIELDS = ("author", "digg", "comment", "collect", "share")


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def canonical_json(obj) -> str:
    """稳定序列化：键排序、无多余空白，保证跨次运行哈希一致。"""
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def content_hash(item: dict) -> str:
    """内容身份哈希。observed_at / 互动数 / 昵称一律不参与。"""
    payload = {k: (item.get(k) or "") for k in CONTENT_FIELDS}
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def _atomic_write_text(path: Path, text: str) -> None:
    """临时文件 + 原子替换：要么整份写入，要么原文件不动。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


# 公开别名：供 fetch_favorites.py / review.py 复用同一套原子写
atomic_write_text = _atomic_write_text


def atomic_write_many(pairs) -> None:
    """v1.2.0 V6：一组文本文件的原子批次写。

    先把所有临时文件写完整，再逐个 os.replace。崩溃时要么全部是旧内容，
    要么全部是新内容（replace 之间极短窗口除外），不会留下任一文件的半截
    内容或残留临时文件被当成正式产物。
    """
    prepared = []
    try:
        for path, text in pairs:
            path = Path(path)
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
            tmp.write_text(text, encoding="utf-8")
            prepared.append((tmp, path))
        for tmp, path in prepared:
            os.replace(tmp, path)
    finally:
        for tmp, _path in prepared:
            if tmp.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass


def connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=10000")
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db() -> None:
    with connect() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS favorites (
                aweme_id        TEXT PRIMARY KEY,
                content_hash    TEXT NOT NULL,
                author          TEXT NOT NULL DEFAULT '',
                desc            TEXT NOT NULL DEFAULT '',
                stats_json      TEXT NOT NULL DEFAULT '{}',
                first_seen_at   TEXT NOT NULL,
                last_seen_at    TEXT NOT NULL,
                last_status     TEXT NOT NULL DEFAULT 'new',
                conflict_at     TEXT,
                migrate_hint    TEXT NOT NULL DEFAULT '',
                pending_hash    TEXT NOT NULL DEFAULT '',
                pending_desc    TEXT NOT NULL DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS sync_runs (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                started_at      TEXT NOT NULL,
                finished_at     TEXT NOT NULL,
                scanned         INTEGER NOT NULL DEFAULT 0,
                new_count       INTEGER NOT NULL DEFAULT 0,
                drift_count     INTEGER NOT NULL DEFAULT 0,
                conflict_count  INTEGER NOT NULL DEFAULT 0,
                applied         INTEGER NOT NULL DEFAULT 0
            );
            CREATE INDEX IF NOT EXISTS idx_fav_status ON favorites(last_status);
            """
        )
        # v1.1.2：旧账本（v1.1.0/v1.1.1）已存在但缺新列，就地补齐，保留 36 条历史
        cols = {r["name"] for r in conn.execute(
            "PRAGMA table_info(favorites)").fetchall()}
        if "pending_hash" not in cols:
            conn.execute(
                "ALTER TABLE favorites ADD COLUMN pending_hash TEXT NOT NULL DEFAULT ''")
        if "pending_desc" not in cols:
            conn.execute(
                "ALTER TABLE favorites ADD COLUMN pending_desc TEXT NOT NULL DEFAULT ''")


def _stats_of(item: dict) -> dict:
    return {
        k: item.get(k, 0) for k in ("digg", "comment", "collect", "share")
    }


def _meta_diff(row: sqlite3.Row, item: dict) -> dict:
    old_stats = {}
    try:
        old_stats = json.loads(row["stats_json"] or "{}")
    except Exception:
        pass
    diff = {}
    if (row["author"] or "") != (item.get("author") or ""):
        diff["author"] = {"old": row["author"], "new": item.get("author") or ""}
    for k in ("digg", "comment", "collect", "share"):
        if old_stats.get(k) != item.get(k, 0):
            diff[k] = {"old": old_stats.get(k), "new": item.get(k, 0)}
    return diff


def dedupe_items(items: list[dict]) -> list[dict]:
    """v1.2.0 V7：按 aweme_id 去重，保留首次出现（防止 dry-run 重复计数）。"""
    seen = set()
    out = []
    for it in items or []:
        if not isinstance(it, dict):
            continue
        aid = str(it.get("aweme_id") or "")
        if aid and aid in seen:
            continue
        if aid:
            seen.add(aid)
        out.append(it)
    return out


def ingest(items: list[dict], *, apply: bool = False,
           auto_update_metadata: bool = True) -> dict:
    """把本轮抓到的收藏项与账本比对。

    返回：
      new       本轮可入队的条目（原 dict）
      unchanged 内容+元数据都没变
      drift     元数据漂移（author / 互动数变化）
      conflict  内容哈希变化，fail-closed，不重新入队

    v1.2.0：入口按 aweme_id 去重（保留首条），避免同一条被重复计为新增。

    apply=False 时绝不写任何状态；apply=True 时：
      - new -> 插入账本，status='new'
      - unchanged / drift -> 更新 last_seen_at；drift 按策略更新元数据
      - conflict -> 只更新 last_status / conflict_at / migrate_hint，保留旧 hash
    """
    # v1.2.0 V7：去重后再比对，dry-run 与 apply 共用同一口径
    items = dedupe_items(items)
    stamp = now_iso()
    result = {"new": [], "unchanged": 0, "drift": [], "conflict": [], "apply": apply}

    # dry-run 且账本尚不存在：全部视为新增，绝不创建数据库文件
    if not apply and not DB_PATH.exists():
        result["new"] = [it for it in items if str(it.get("aweme_id") or "")]
        return result

    init_db()
    with connect() as conn:
        for item in items:
            aid = str(item.get("aweme_id") or "")
            if not aid:
                continue
            h = content_hash(item)
            row = conn.execute(
                "SELECT * FROM favorites WHERE aweme_id=?", (aid,)).fetchone()

            if row is None:
                result["new"].append(item)
                if apply:
                    conn.execute(
                        """INSERT INTO favorites
                           (aweme_id, content_hash, author, desc, stats_json,
                            first_seen_at, last_seen_at, last_status)
                           VALUES (?,?,?,?,?,?,?,'new')""",
                        (aid, h, item.get("author") or "", item.get("desc") or "",
                         canonical_json(_stats_of(item)), stamp, stamp))
                continue

            if row["content_hash"] == h:
                diff = _meta_diff(row, item)
                if not diff:
                    result["unchanged"] += 1
                    if apply:
                        conn.execute(
                            "UPDATE favorites SET last_seen_at=? WHERE aweme_id=?",
                            (stamp, aid))
                    continue

                entry = {"aweme_id": aid, "url": item.get("url", ""),
                         "desc": item.get("desc", ""), "diff": diff,
                         "policy": "auto_update_metadata" if auto_update_metadata
                                   else "report_only"}
                result["drift"].append(entry)
                if apply and auto_update_metadata:
                    conn.execute(
                        """UPDATE favorites
                           SET author=?, desc=?, stats_json=?, last_seen_at=?,
                               last_status='metadata_drift'
                           WHERE aweme_id=?""",
                        (item.get("author") or "", item.get("desc") or "",
                         canonical_json(_stats_of(item)), stamp, aid))
                continue

            # 内容哈希不同：绝不静默覆盖，给出可复制的人工迁移指引
            hint = (
                f"内容已变更（{row['content_hash'][:12]}… → {h[:12]}…）。"
                f"确认是作者改稿后，用 "
                f"`python review.py migrate --aweme-id {aid} --accept-new` "
                f"显式接受新内容；未确认前该条保持 conflict，不会重复入队。"
            )
            result["conflict"].append({
                "aweme_id": aid, "url": item.get("url", ""),
                "desc": item.get("desc", ""),
                "old_desc": row["desc"], "new_desc": item.get("desc") or "",
                "old_hash": row["content_hash"], "new_hash": h,
                "migrate_hint": hint,
            })
            if apply:
                # v1.1.2：把待迁移的新 hash / 新文案落库。旧版没存这两项，
                # 导致 migrate 只改 status 不写 hash，条目下次抓取又判冲突、永久卡死。
                conn.execute(
                    """UPDATE favorites
                       SET last_seen_at=?, last_status='conflict',
                           conflict_at=?, migrate_hint=?,
                           pending_hash=?, pending_desc=?
                       WHERE aweme_id=?""",
                    (stamp, stamp, hint, h, item.get("desc") or "", aid))

        if apply:
            conn.execute(
                """INSERT INTO sync_runs
                   (started_at, finished_at, scanned, new_count, drift_count,
                    conflict_count, applied)
                   VALUES (?,?,?,?,?,?,1)""",
                (stamp, now_iso(), len(items), len(result["new"]),
                 len(result["drift"]), len(result["conflict"])))

    return result


def list_drift(limit: int = 50) -> list[dict]:
    """只读列出历史 drift / conflict，不写任何状态。"""
    if not DB_PATH.exists():
        return []
    with connect() as conn:
        rows = conn.execute(
            """SELECT aweme_id, desc, last_status, conflict_at, migrate_hint,
                      last_seen_at
               FROM favorites
               WHERE last_status IN ('metadata_drift','conflict')
               ORDER BY last_seen_at DESC LIMIT ?""", (limit,)).fetchall()
    return [dict(r) for r in rows]


def migrate(aweme_id: str, *, apply: bool = False) -> dict:
    """人工确认后接受新内容哈希。必须显式带 --accept-new 调用。

    v1.1.2：真正把 ingest 冲突时持久化的 pending_hash / pending_desc 写成
    当前内容身份，避免「只改 status 不改 hash」导致下次抓取又判冲突的死循环。
    旧账本无 pending 数据时 fail-closed，提示重新同步生成可迁移状态。
    """
    if not DB_PATH.exists():
        return {"ok": False, "error": "账本不存在，先跑 fetch_favorites.py --apply"}
    with connect() as conn:
        # 兼容旧库：缺列时先补齐，避免 ethereal "no such column"
        cols = {r["name"] for r in conn.execute(
            "PRAGMA table_info(favorites)").fetchall()}
        for c in ("pending_hash", "pending_desc"):
            if c not in cols:
                conn.execute(
                    f"ALTER TABLE favorites ADD COLUMN {c} TEXT NOT NULL DEFAULT ''")
        row = conn.execute(
            "SELECT * FROM favorites WHERE aweme_id=?", (aweme_id,)).fetchone()
        if row is None:
            return {"ok": False, "error": f"账本中无此 aweme_id: {aweme_id}"}
        if row["last_status"] != "conflict":
            return {"ok": True, "skipped": "该条目不是 conflict，无需迁移",
                    "aweme_id": aweme_id}
        pending_hash = row["pending_hash"] or ""
        pending_desc = row["pending_desc"] or ""
        if not pending_hash:
            return {
                "ok": False, "stage": "migrate",
                "error": "旧账本缺待迁移内容哈希（v1.1.1 及以前未持久化），"
                         "拒绝盲迁移；请先重跑一次同步让该条重新判为 conflict",
                "aweme_id": aweme_id,
                "retry": "python fetch_favorites.py --apply --force  # 重新生成 conflict 记录",
            }
        if apply:
            conn.execute(
                """UPDATE favorites
                   SET content_hash=?, desc=?, last_status='migrated',
                       conflict_at=NULL, migrate_hint='',
                       pending_hash='', pending_desc='', last_seen_at=?
                   WHERE aweme_id=?""",
                (pending_hash, pending_desc, now_iso(), aweme_id))
    return {"ok": True, "aweme_id": aweme_id, "applied": apply,
            "new_hash": pending_hash[:12] + "…",
            "hint": "已接受新内容身份；该条不会重复入队，"
                    "若需按新稿出报请手动 python run_extract.py <url>"}


def stats() -> dict:
    if not DB_PATH.exists():
        return {"by_status": {}, "sync_runs": 0, "db": str(DB_PATH)}
    with connect() as conn:
        rows = conn.execute(
            "SELECT last_status, COUNT(*) n FROM favorites GROUP BY last_status"
        ).fetchall()
        runs = conn.execute("SELECT COUNT(*) n FROM sync_runs").fetchone()["n"]
    return {"by_status": {r["last_status"]: r["n"] for r in rows},
            "sync_runs": runs, "db": str(DB_PATH)}


if __name__ == "__main__":
    print(json.dumps(stats(), ensure_ascii=False, indent=2))
    sys.exit(0)
