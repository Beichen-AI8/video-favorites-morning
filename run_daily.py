#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
run_daily.py - 视频收藏早报每日编排器（替代 bat，避免中文路径编码问题）
==============================================================
统一调度：确保 CDP（单浏览器） -> 收藏同步 -> 队列批量提取 -> 拼早报。
关键设计：
  * 同步与提取共用同一个 profile + 同一个端口（paths.PROFILE_DIR /
    paths.CDP_PORT），只需一个抖音账号、一次登录、一个浏览器窗口；
  * 每条提取前 self-heal：端口不可达则自动重启；
  * 提取全部失败时不产早报，避免生成带占位条目的空文件。
所有路径来自 paths.py，不写死任何本机用户名 / 盘符 / 端口。
运行：
  python run_daily.py
"""
import sys
import os
import json
import subprocess
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent
PY = sys.executable
sys.path.insert(0, str(SKILL_DIR))
import paths
import cdp_boot as cdp
import review_gate
import ledger
import safe_state
import filter_rules

PORT = paths.CDP_PORT
PROFILE = paths.PROFILE_DIR
CONSUMED_FILE = SKILL_DIR / "_fav_consumed.json"

# v1.3.1 N4：出报脚本用独立码表示「正常跳过」，不能打印纯 ALL DONE 冒充已出报。
SKIP_REASONS = {4: "无新增/无未出报批次", 5: "本批逐字稿全部缺失"}
# v1.3.1 N5：提取有失败时默认中止；显式 ALLOW_PARTIAL=1 才继续并让早报标注缺失。
ALLOW_PARTIAL = (os.environ.get("ALLOW_PARTIAL") == "1"
                 or os.environ.get("VFM_ALLOW_PARTIAL") == "1")


def _load_consumed() -> set:
    """已成功提取的链接集合（v1.4.0 A2：损坏一律 fail-closed）。

    v1.3.1 在 except 里 return set()，账本写坏会让 36 条队列整批重提（约 28 分钟
    ASR 白跑）。现在统一走 safe_state：不存在→空集合（正常冷启动），
    存在但损坏→StateCorruptError，由调用方中止并给修复命令。
    """
    data = safe_state.load_state(
        CONSUMED_FILE, label="消费账本", expected=dict,
        validate=lambda d: safe_state.require_str_list(d, "done", "消费账本"))
    if data is None:
        return set()
    return set(data.get("done", []))


def _mark_consumed(url: str) -> None:
    """单条提取成功后记账，崩溃最多重提一条，不会漏提。"""
    done = _load_consumed()
    done.add(url)
    ledger.atomic_write_text(
        CONSUMED_FILE, json.dumps({"done": sorted(done)}, ensure_ascii=False, indent=2))


def ensure_cdp():
    if cdp.cdp_up(PORT):
        print(f"[ok] CDP {PORT} alive, reuse", flush=True)
        return
    print(f"[boot] launching single browser on {PORT}...", flush=True)
    rc = cdp.boot(PORT, PROFILE)
    if rc != 0:
        print("[FAIL] browser boot failed", flush=True)
        sys.exit(1)


def sync_favorites():
    print(f"[2/4] sync favorites (same browser, port {PORT})...", flush=True)
    # v1.1.0: fetch_favorites 默认 dry-run，流水线必须显式 --apply 才落盘
    r = subprocess.run([PY, str(SKILL_DIR / "fetch_favorites.py"), "--apply"])
    print(f"       sync rc={r.returncode}", flush=True)
    return r.returncode


def review_gate_ok() -> bool:
    """可选闸门：与 build_morning_report.py 共用 review_gate 判定（v1.2.0 V2）。

    v1.1.1 这里只查批准文件「存在且有字段」，不重算 review hash；伪造 hash
    会被放行，而出报脚本会拒绝，两个口径不一致。现在统一走 review_gate.py：
    重算当前 review 文件哈希 + review_id 双绑定，任何异常一律 fail-closed。
    """
    ok, _reason = review_gate.review_gate_ok(
        SKILL_DIR, getattr(paths, "CFG", {}) or {}, verbose=True)
    return ok


def extract_queue():
    q = SKILL_DIR / "_fav_queue.txt"
    if not q.exists() or not q.read_text(encoding="utf-8").strip():
        print("[skip] queue empty, nothing to extract", flush=True)
        return 0, 0, 0
    links = [l.strip() for l in q.read_text(encoding="utf-8").splitlines() if l.strip()]
    # v1.3.0 N3：只提取未消费行，成功后立即记账；失败留在队列下次重试
    # v1.4.0 A2：账本损坏时中止，绝不把整批当成「未消费」重提
    try:
        done = _load_consumed()
    except safe_state.StateCorruptError as exc:
        safe_state.abort_corrupt(exc, stage="consumed")
    pending = [u for u in links if u not in done]
    # v1.5.0 功能 2：互动量筛选接进主链路（默认 enabled=false，行为与旧版一致）。
    # 被过滤的条目只跳过本轮提取，不写 consumed / filtered 账：阈值放宽后自动复活。
    try:
        rules = filter_rules.load_rules(getattr(paths, "CFG", {}) or {})
    except ValueError as exc:
        print(f"[abort] 筛选规则配置错误：{exc}（python safe_state.py repair config）",
              flush=True)
        sys.exit(3)
    if rules["enabled"] and pending:
        kept, filtered = filter_rules.filter_pending(pending, rules)
        if filtered:
            print(f"[filter] 互动量规则过滤 {len(filtered)}/{len(pending)} 条："
                  f"赞>={rules['min_digg']} 且 "
                  f"(评>={rules['min_comment']} 或 转>={rules['min_share']})",
                  flush=True)
            for f in filtered:
                print(f"       [filtered] {f['aweme_id']} "
                      f"{'; '.join(f['_filter']['reasons'])} — "
                      f"{(f['desc'] or '')[:40]}", flush=True)
            pending = kept
    if not pending:
        print(f"[skip] 队列 {len(links)} 条均已消费或被规则过滤，无待提取项", flush=True)
        return 0, 0, 0
    print(f"[3/4] extract {len(pending)} queued links "
          f"(queue={len(links)}, consumed={len(done)}, self-heal {PORT} per item)...",
          flush=True)
    ok = fail = 0
    for i, url in enumerate(pending, 1):
        if not cdp.cdp_up(PORT):
            print(f"       [heal] {PORT} down, restarting browser...", flush=True)
            cdp.boot(PORT, PROFILE)
        print(f"   [{i}/{len(pending)}] -> {url[:55]}", flush=True)
        r = subprocess.run([PY, str(SKILL_DIR / "run_extract.py"), url])
        if r.returncode == 0:
            ok += 1
            _mark_consumed(url)
        else:
            fail += 1
            print(f"       [warn] rc={r.returncode}, 见 run_extract 日志", flush=True)
    print(f"       extract done: ok={ok} fail={fail}", flush=True)
    return ok, fail, len(pending)


def build_report() -> int:
    """出报失败必须把退出码透传给主流程（v1.2.0 V3）。

    v1.1.1 不检查 returncode，出报脚本因闸门失配 exit 3 时主流程仍打印
    ALL DONE，而 SKILL.md 要求 AI 靠 ALL DONE 判断闭环——会直接误导。
    """
    print("[4/4] build morning report...", flush=True)
    r = subprocess.run([PY, str(SKILL_DIR / "build_morning_report.py")])
    if r.returncode in SKIP_REASONS:
        # v1.3.1 N4：正常跳过必须说清楚，不能让 AI 误以为早报已生成
        print(f"ALL DONE (SKIPPED: {SKIP_REASONS[r.returncode]})", flush=True)
        return r.returncode
    if r.returncode != 0:
        print(f"[abort] 出报失败 rc={r.returncode}，不打印 ALL DONE", flush=True)
        sys.exit(r.returncode)
    return r.returncode


def abort_bad_config():
    """v1.4.0 A4：配置损坏在碰浏览器 / 同步之前就中止，避免白跑。"""
    cfg = getattr(paths, "CFG", {}) or {}
    err = review_gate.config_error(cfg)
    if not err:
        return
    print(json.dumps({
        "ok": False, "status": "corrupt", "stage": "config",
        "error": f"config.json 损坏：{err}",
        "repair": "python safe_state.py repair config",
    }, ensure_ascii=False, indent=2))
    sys.exit(3)


if __name__ == "__main__":
    abort_bad_config()
    print(f"[1/4] ensure single browser on {PORT}", flush=True)
    ensure_cdp()
    if sync_favorites() != 0:
        # 同步失败时队列可能仍是上一次的残留，必须中止，避免重复提取 / 覆盖旧早报
        print("[abort] 收藏同步失败，跳过提取与出报", flush=True)
        print("[retry] python fetch_favorites.py --apply --max-scroll 6", flush=True)
        sys.exit(1)
    if not review_gate_ok():
        sys.exit(3)
    ok, fail, total = extract_queue()
    if total and ok == 0:
        print("[abort] 本批逐字稿全部提取失败，跳过早报生成（不产空文件）", flush=True)
        sys.exit(2)
    if total and fail > 0 and not ALLOW_PARTIAL:
        # v1.3.1 N5：部分失败曾照样出报，早报里混进「文案未提取」占位条目，
        # 与 SKILL.md 的 fail=0 成功判据矛盾。默认 fail-closed。
        print(f"[abort] 本批 {fail}/{total} 条提取失败，默认不出报；"
              "确认可接受占位条目后加 ALLOW_PARTIAL=1 重跑", flush=True)
        sys.exit(2)
    if total and fail > 0:
        print(f"[warn] ALLOW_PARTIAL=1 生效：{fail}/{total} 条提取失败，"
              "早报将标注缺失条目（待听核）", flush=True)
    report_rc = build_report()
    if report_rc in SKIP_REASONS:
        sys.exit(0)  # 已打印 ALL DONE (SKIPPED: ...)，绝不再打印纯 ALL DONE
    if report_rc != 0:
        sys.exit(1)  # 双保险：正常路径 rc=0，失败在 build_report 内已 exit
    print("ALL DONE", flush=True)
