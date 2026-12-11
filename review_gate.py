#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
review_gate.py - 人工审核闸门的唯一判定实现（v1.2.0 新增）
==========================================================
背景：v1.1.1 中 run_daily.py 只检查批准文件「存在且有 review_sha256 字段」，
而 build_morning_report.py 会真正重算 review 文件哈希；两者口径不一致，
伪造 / 过期的批准文件能骗过编排器（实测漏洞 V2）。

本模块把判定收敛到一处，任何调用方都得到同一答案：
  1. review.required 未开启 -> 直接放行；
  2. 必须同时存在 _fav_review.json / _fav_approved.json / _fav_session.json；
  3. 重算当前 _fav_review.json 的 SHA-256，与批准凭据逐字节比对；
  4. v1.2.0 双绑定：若凭据含 review_id，还须与当前 review 的 review_id 一致；
  5. v1.3.0 批次绑定（N1）：review 与批准凭据都必须带 session_sha256，
     且等于当前 _fav_session.json 的字节哈希。新收藏入队会重写 session，
     旧批准因此自动作废，杜绝「批准批 A、出报批 B」。

只读模块：不写任何文件、不修改配置。旧凭据缺 session_sha256 时 fail-closed，
提示重新 scan / approve / promote。
"""
import hashlib
import json
from pathlib import Path

import safe_state


def config_error(cfg=None) -> str:
    """v1.4.0 A4：配置损坏时不允许把闸门当成关闭。"""
    return safe_state.config_error(cfg or {})


def review_gate_ok(skill_dir, cfg=None, *, verbose: bool = False):
    """返回 (ok: bool, reason: str)。cfg 传 paths.CFG 或等价 dict。"""
    cfg = cfg or {}
    # v1.4.0 A4：config.json 存在但损坏 → 强制 fail-closed，即使看起来「没开闸门」
    bad_cfg = config_error(cfg)
    if bad_cfg:
        reason = (f"config.json 损坏，闸门强制关闭（fail-closed）：{bad_cfg}；"
                  "修复：python safe_state.py repair config")
        if verbose:
            print(f"[abort] {reason}", flush=True)
        return False, reason
    if not (cfg.get("review") or {}).get("required"):
        return True, "review.required 未开启"

    root = Path(skill_dir)
    review = root / "_fav_review.json"
    approved = root / "_fav_approved.json"
    session = root / "_fav_session.json"
    if not review.exists():
        reason = "缺少 _fav_review.json，先跑 python review.py scan"
        if verbose:
            print(f"[abort] {reason}", flush=True)
        return False, reason
    if not approved.exists():
        reason = ("review.required=true 但无 _fav_approved.json；"
                  "请先跑 python review.py scan / approve / promote")
        if verbose:
            print(f"[abort] {reason}", flush=True)
        return False, reason
    if not session.exists():
        reason = "缺少 _fav_session.json，先跑 python fetch_favorites.py --apply"
        if verbose:
            print(f"[abort] {reason}", flush=True)
        return False, reason

    try:
        review_bytes = review.read_bytes()
        actual = hashlib.sha256(review_bytes).hexdigest()
        data = json.loads(approved.read_text(encoding="utf-8"))
        given = str(data.get("review_sha256") or "").lower()
        if given != actual:
            reason = (f"批准凭据 hash 失配（凭据={given[:12]}… "
                      f"当前={actual[:12]}…），review 已被改动或批准已过期")
            if verbose:
                print(f"[abort] {reason}", flush=True)
            return False, reason

        # v1.2.0 V8 双绑定：hash 一致但 review_id 不一致也判失效
        review_data = json.loads(review_bytes.decode("utf-8"))
        if not isinstance(review_data, dict):
            raise ValueError("review 文件顶层不是对象")
        expected_id = str(data.get("review_id") or "")
        if expected_id:
            current_id = str(review_data.get("review_id") or "")
            if current_id != expected_id:
                reason = (f"批准凭据 review_id 不一致（凭据={expected_id} "
                          f"当前={current_id or '缺失'}），批准已作废")
                if verbose:
                    print(f"[abort] {reason}", flush=True)
                return False, reason

        # v1.3.0 N1 批次绑定：review 与批准凭据都必须锁定当前 session 字节
        actual_session = hashlib.sha256(session.read_bytes()).hexdigest()
        for label, holder in (("review", review_data), ("批准凭据", data)):
            bound = str(holder.get("session_sha256") or "").lower()
            if not bound:
                reason = (f"{label}缺 session_sha256（v1.3.0 起必须重跑 "
                          f"python review.py scan / approve / promote）")
                if verbose:
                    print(f"[abort] {reason}", flush=True)
                return False, reason
            if bound != actual_session:
                reason = (f"{label}绑定的批次已变更（凭据={bound[:12]}… "
                          f"当前={actual_session[:12]}…），"
                          "批准作废；新收藏入队后需重新审核本批")
                if verbose:
                    print(f"[abort] {reason}", flush=True)
                return False, reason
    except Exception as exc:  # noqa: BLE001 - 任何损坏都 fail-closed
        reason = f"闸门凭据损坏：{exc}"
        if verbose:
            print(f"[abort] {reason}", flush=True)
        return False, reason

    if verbose:
        print(f"[ok] review 闸门通过（review_sha256={actual[:12]}…）", flush=True)
    return True, "ok"
