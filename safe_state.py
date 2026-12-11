#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
safe_state.py - 状态文件统一安全读取契约（v1.4.0 新增）
====================================================
背景：v1.3.1 有三处 fail-open
  * paths._load_cfg()          config.json 损坏 → {} → 人工闸门静默关闭
  * run_daily._load_consumed() 消费账损坏 → set() → 整批 ASR 重跑
  * build_morning_report._load_reported() 出报账损坏 → set() → 历史批次重出
三者根因相同：except 里把「文件损坏」当成「空状态」。本模块把口径收敛为一处：

  文件不存在      → 返回 None（正常冷启动，调用方按需用空值）
  文件存在但损坏  → 抛 StateCorruptError（调用方必须 fail-closed，绝不静默降级）

「损坏」包括：读不出、非法 JSON、根节点类型错误、关键字段类型错误。
修复必须显式执行：python safe_state.py doctor / repair <name>
本模块只读状态文件；repair 子命令是唯一写路径，且写前先备份。

退出码：RC_CORRUPT=1（状态损坏），RC_USAGE=2（命令用法错误）。
"""
import hashlib
import json
import os
import sys
from datetime import datetime
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent
RC_CORRUPT = 1
RC_USAGE = 2

CONFIG_FILE = "config.json"
CONSUMED_FILE = "_fav_consumed.json"
REPORTED_FILE = "_fav_reported.json"
SESSION_FILE = "_fav_session.json"
STATE_FILE = "_fav_state.json"

TRACKED_FILES = (CONFIG_FILE, CONSUMED_FILE, REPORTED_FILE, SESSION_FILE,
                 STATE_FILE)

REPAIR_HINTS = {
    CONFIG_FILE:
        "python safe_state.py repair config（先备份坏文件，再写入安全的 required=true 配置，需手工改回）",
    CONSUMED_FILE:
        "python safe_state.py repair consumed（从 _out/*.meta.json 的 url 重建）",
    REPORTED_FILE:
        "python safe_state.py repair reported（把 session 现有批次保守标记为已出报）",
    SESSION_FILE:
        "python safe_state.py repair session（先备份坏文件，再做空批次重启；需重走闸门）",
    STATE_FILE:
        "python safe_state.py repair state（备份坏游标并复位，下次同步全量扫但账本仍防重）",
}


class StateCorruptError(Exception):
    """状态文件存在但不可用。调用方必须 catch 后 fail-closed。"""

    def __init__(self, path, label, reason, hint=None):
        self.path = Path(path)
        self.label = label
        self.reason = reason
        self.hint = hint or REPAIR_HINTS.get(self.path.name, "检查文件内容后重试")
        super().__init__(f"{label}损坏：{reason}")

    def as_dict(self, stage=None):
        return {
            "ok": False,
            "status": "corrupt",
            "stage": stage or self.path.stem,
            "file": self.path.name,
            "error": f"{self.label}损坏：{self.reason}",
            "repair": self.hint,
        }


def _typename(expected) -> str:
    if isinstance(expected, tuple):
        return " / ".join(t.__name__ for t in expected)
    return getattr(expected, "__name__", str(expected))


def load_state(path, *, label=None, expected=dict, validate=None, hint=None):
    """安全读取一个 JSON 状态文件。

    - 不存在 → None（不是错误）
    - 损坏 / 类型不符 / validate 返回错误串 → StateCorruptError
    - 正常 → 解析后的对象
    """
    p = Path(path)
    label = label or p.name
    if not p.exists():
        return None
    try:
        raw = p.read_text(encoding="utf-8")
    except Exception as exc:  # noqa: BLE001 - 权限/编码问题等同损坏
        raise StateCorruptError(p, label, f"无法读取文件：{exc}", hint) from exc
    try:
        data = json.loads(raw)
    except Exception as exc:  # noqa: BLE001
        raise StateCorruptError(p, label, f"JSON 解析失败：{exc}", hint) from exc
    if not isinstance(data, expected):
        raise StateCorruptError(
            p, label,
            f"根节点必须是对象（{_typename(expected)}），实际 {type(data).__name__}",
            hint)
    if validate is not None:
        problem = validate(data)
        if problem:
            raise StateCorruptError(p, label, str(problem), hint)
    return data


def require_str_list(data: dict, key: str, label: str):
    """校验 data[key] 是字符串数组；返回 None 或错误描述。"""
    value = data.get(key, [])
    if not isinstance(value, list):
        return f"{label}.{key} 必须是数组，实际 {type(value).__name__}"
    bad = [x for x in value if not isinstance(x, str)]
    if bad:
        return f"{label}.{key} 含非字符串元素（{len(bad)} 个）"
    return None


def abort_corrupt(exc: StateCorruptError, stage=None):
    """统一输出结构化 corrupt 错误并以 RC_CORRUPT 退出。"""
    print(json.dumps(exc.as_dict(stage), ensure_ascii=False, indent=2))
    sys.exit(RC_CORRUPT)


def config_error(cfg) -> str:
    """供 gates 读取：CFG 带 __config_error__ 即配置损坏。"""
    if not isinstance(cfg, dict):
        return "配置对象类型异常"
    return str(cfg.get("__config_error__") or "")


def _atomic_write(path: Path, data: dict) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                   encoding="utf-8")
    os.replace(tmp, path)


def _backup(path: Path) -> Path:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    bak = path.with_name(f"{path.name}.corrupt-{stamp}")
    counter = 2
    while bak.exists():
        bak = path.with_name(f"{path.name}.corrupt-{stamp}-{counter}")
        counter += 1
    os.replace(path, bak)
    return bak


def doctor(root=None) -> int:
    """只读体检：列出每个状态文件 ok / missing / corrupt。"""
    base = Path(root) if root else SKILL_DIR
    files = {}
    bad = []
    for name in TRACKED_FILES:
        p = base / name
        if not p.exists():
            files[name] = {"status": "missing"}
            continue
        try:
            expected = dict
            load_state(p, label=name, expected=expected)
            files[name] = {"status": "ok",
                           "sha256": hashlib.sha256(p.read_bytes()).hexdigest()[:12]}
        except StateCorruptError as exc:
            files[name] = {"status": "corrupt", "error": exc.reason,
                           "repair": exc.hint}
            bad.append(name)
    print(json.dumps({"ok": not bad, "files": files, "corrupt": bad},
                     ensure_ascii=False, indent=2))
    return RC_CORRUPT if bad else 0


def repair_consumed(root=None) -> int:
    """从已提取素材的 meta.url 重建消费账（保守：只记有 meta 的）。"""
    base = Path(root) if root else SKILL_DIR
    out = base / "_out"
    urls = set()
    if out.is_dir():
        for meta in out.glob("*.meta.json"):
            try:
                data = json.loads(meta.read_text(encoding="utf-8"))
                url = data.get("url") if isinstance(data, dict) else ""
                if isinstance(url, str) and url.strip():
                    urls.add(url.strip())
            except Exception:  # noqa: BLE001 - 单个坏 meta 跳过，不阻塞重建
                continue
    target = base / CONSUMED_FILE
    if target.exists():
        backup = _backup(target)
    else:
        backup = ""
    _atomic_write(target, {"done": sorted(urls)})
    print(json.dumps({"ok": True, "repaired": "consumed", "count": len(urls),
                      "backup": str(backup) if backup else "",
                      "file": str(target)}, ensure_ascii=False, indent=2))
    return 0


def repair_reported(root=None) -> int:
    """从 session 现有批次重建出报账（保守：全部视为已出报，宁漏不重）。"""
    base = Path(root) if root else SKILL_DIR
    session = base / SESSION_FILE
    try:
        data = load_state(session, label=SESSION_FILE, expected=dict)
    except StateCorruptError as exc:
        abort_corrupt(exc, stage="session")
    if data is None:
        print(json.dumps({"ok": False, "stage": "reported",
                          "error": "无 _fav_session.json，无法推断已出报批次；"
                                   "先跑 fetch_favorites.py --apply"},
                         ensure_ascii=False, indent=2))
        return RC_CORRUPT
    ids = set()
    for b in (data.get("batches") or []):
        if isinstance(b, dict) and b.get("batch_id"):
            ids.add(str(b["batch_id"]))
    if not ids:
        import hashlib as _h
        ids.add("legacy-" + _h.sha256(session.read_bytes()).hexdigest()[:12])
        ids.add("legacy")
    target = base / REPORTED_FILE
    if target.exists():
        backup = _backup(target)
    else:
        backup = ""
    _atomic_write(target, {"batch_ids": sorted(ids)})
    print(json.dumps({"ok": True, "repaired": "reported", "count": len(ids),
                      "backup": str(backup) if backup else "",
                      "note": "保守策略：现有批次全部标记已出报，避免重复早报",
                      "file": str(target)}, ensure_ascii=False, indent=2))
    return 0


def repair_config(root=None) -> int:
    """备份损坏配置，写入安全默认（闸门保持开启，等用户手工修回）。"""
    base = Path(root) if root else SKILL_DIR
    target = base / CONFIG_FILE
    if not target.exists():
        print(json.dumps({"ok": True, "repaired": "config",
                          "note": "config.json 不存在，无需修复（闸门默认关）"},
                         ensure_ascii=False, indent=2))
        return 0
    try:
        load_state(target, label=CONFIG_FILE, expected=dict)
    except StateCorruptError as exc:
        backup = _backup(target)
        _atomic_write(target, {"review": {"required": True},
                               "_repair_note": f"原文件损坏已备份为 {backup.name}；"
                                               "请手工恢复自己的配置项"})
        print(json.dumps({"ok": True, "repaired": "config",
                          "backup": str(backup),
                          "safe_default": "review.required=true（不静默关闭闸门）",
                          "error": exc.reason}, ensure_ascii=False, indent=2))
        return 0
    print(json.dumps({"ok": True, "repaired": "config",
                      "note": "config.json 合法，无需修复"}, ensure_ascii=False))
    return 0


def repair_session(root=None) -> int:
    """备份损坏 session，写入空批次骨架（保守：宁漏不重，需重走闸门）。"""
    base = Path(root) if root else SKILL_DIR
    target = base / SESSION_FILE
    if not target.exists():
        print(json.dumps({"ok": True, "repaired": "session",
                          "note": "session 不存在，无需修复"}, ensure_ascii=False))
        return 0
    try:
        load_state(target, label=SESSION_FILE, expected=dict)
    except StateCorruptError as exc:
        backup = _backup(target)
        today = datetime.now().strftime("%Y-%m-%d")
        _atomic_write(target, {"date": today, "batch_id": "", "ids": [],
                               "batches": []})
        print(json.dumps({"ok": True, "repaired": "session",
                          "backup": str(backup),
                          "note": "空批次重启；历史未出报批次不会自动恢复，"
                                  "批准凭据需重走 scan/approve/promote",
                          "error": exc.reason}, ensure_ascii=False, indent=2))
        return 0
    print(json.dumps({"ok": True, "repaired": "session",
                      "note": "session 合法，无需修复"}, ensure_ascii=False))
    return 0


def repair_state(root=None) -> int:
    """备份损坏同步游标并复位（账本仍按内容哈希防重，不会重复入队）。"""
    base = Path(root) if root else SKILL_DIR
    target = base / STATE_FILE
    if not target.exists():
        print(json.dumps({"ok": True, "repaired": "state",
                          "note": "游标不存在，无需修复"}, ensure_ascii=False))
        return 0
    try:
        load_state(target, label=STATE_FILE, expected=dict)
    except StateCorruptError as exc:
        backup = _backup(target)
        _atomic_write(target, {})
        print(json.dumps({"ok": True, "repaired": "state",
                          "backup": str(backup),
                          "note": "游标已复位，下次同步全量扫描（账本仍防重）",
                          "error": exc.reason}, ensure_ascii=False, indent=2))
        return 0
    print(json.dumps({"ok": True, "repaired": "state",
                      "note": "游标合法，无需修复"}, ensure_ascii=False))
    return 0


def repair_all(root=None) -> int:
    rc = 0
    for fn in (repair_config, repair_consumed, repair_reported,
               repair_session, repair_state):
        try:
            rc |= fn(root)
        except SystemExit as exc:  # abort_corrupt
            rc |= int(exc.code or 0)
    return rc


def main() -> int:
    argv = sys.argv[1:]
    if not argv or argv[0] in ("doctor", "check"):
        return doctor()
    if argv[0] != "repair":
        print("用法: python safe_state.py doctor | "
              "python safe_state.py repair config|consumed|reported|session|state|all",
              file=sys.stderr)
        return RC_USAGE
    what = argv[1] if len(argv) > 1 else "all"
    handlers = {
        "config": repair_config,
        "consumed": repair_consumed,
        "reported": repair_reported,
        "session": repair_session,
        "state": repair_state,
        "all": repair_all,
    }
    if what not in handlers:
        print(f"未知修复目标: {what}（可选: {', '.join(handlers)}）",
              file=sys.stderr)
        return RC_USAGE
    return handlers[what]()


if __name__ == "__main__":
    sys.exit(main())
