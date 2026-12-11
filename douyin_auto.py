#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
抖音全自动提取器 v1
===================
一条命令完成：接管带调试端口的 Chrome（复用登录态） → 导航视频页 →
拦截 aweme/detail 登录态响应（失败则回退解析页面 RENDER_DATA） →
取口播文案（API 字幕优先，无字幕则下载视频走 faster-whisper ASR）。

前置：独立干净 profile 的浏览器需以 --remote-debugging-port 启动
      （端口取自 paths.CDP_PORT，由 run_daily.py / cdp_boot.py 自动拉起；
       首次登录走 fetch_favorites.py --setup，与同步环节是同一个窗口）。

用法:
  python douyin_auto.py <video_id 或 分享链接>
选项:
  --outdir DIR   输出目录（默认脚本同级 _out/）
  --no-asr       禁用 ASR 兜底（只走 API 字幕）
  --save-raw     保存拦截到的原始 JSON

依赖: playwright / httpx / faster-whisper / ffmpeg
"""
import sys
import re
import json
import hashlib
import asyncio
import importlib.util
from pathlib import Path
from urllib.parse import unquote
from datetime import datetime

from playwright.sync_api import sync_playwright

import paths
import ledger

SKILL_DIR = Path(__file__).resolve().parent
FETCH_SCRIPT = SKILL_DIR / "douyin_fetch.py"
CDP_URL = f"http://127.0.0.1:{paths.CDP_PORT}"

# 抖音 detail 接口的多个可能形态，任一命中即可
API_PATTERNS = (
    "aweme/v1/web/aweme/detail",
    "aweme/detail",
    "aweme/v1/web/aweme",
)


def load_fetch_module():
    """动态加载 douyin_fetch.py，复用其解析/下载/ASR 能力，避免重复实现。"""
    spec = importlib.util.spec_from_file_location("df_module", FETCH_SCRIPT)
    df = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(df)
    return df


def full_length_config(df):
    """关键：config 默认 max_length=200 会截断文案，口播稿必须取全文，故置 0。"""
    cfg = df.load_config()
    cfg.setdefault("subtitle", {})["max_length"] = 0
    cfg["subtitle"]["method"] = "api_first"
    return cfg


def resolve_video_id(arg: str) -> str:
    """支持裸 id、/video/<id>、/note/<id> 链接、分享文本。
    抖音图文笔记(note)与视频(video)的 id 形态不同，故字符集放宽到 [0-9A-Za-z_-]。"""
    for pat in (r"/video/([0-9A-Za-z_\-]{8,30})",
                r"/note/([0-9A-Za-z_\-]{8,30})"):
        m = re.search(pat, arg)
        if m:
            return m.group(1)
    m = re.search(r"\b(\d{15,25})\b", arg)
    if m:
        return m.group(1)
    raise SystemExit(f"[ERROR] 无法从参数解析 video_id: {arg!r}\n"
                     f"        请传完整 http(s) 链接（短链可直接用）、/video/<id> 或纯数字 id")


def _get_cdp_ws_url():
    """直连本地 CDP 端口取 ws 地址，避免代理与尾斜杠导致的连接失败。"""
    import urllib.request
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(CDP_URL + "/json/version", timeout=5) as r:
        data = json.loads(r.read().decode())
    return data["webSocketDebuggerUrl"]


def capture_via_cdp(target_url: str, video_id: str, save_raw: bool):
    """
    通过 CDP 接管用户已登录的 Chrome，导航笔记页并拦截详情接口。
    返回 (api_data | None, page_html_len)
    """
    url = target_url
    captured = {}

    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp(_get_cdp_ws_url())
        ctx = browser.contexts[0] if browser.contexts else browser.new_context()

        page = ctx.new_page()
        page.set_default_timeout(60000)

        def on_response(resp):
            u = resp.url
            if any(pat in u for pat in API_PATTERNS):
                try:
                    data = resp.json()
                except Exception:
                    return
                # 只收含真实视频明细的响应，避免空壳覆盖有效数据
                if isinstance(data, dict) and (
                    data.get("aweme_detail")
                    or data.get("aweme_list")
                    or data.get("item_list")
                ):
                    captured.setdefault("items", []).append(data)

        page.on("response", on_response)

        # 先落地域名再跳详情页，模拟正常浏览顺序以降低页面加载异常
        try:
            page.goto("https://www.douyin.com/", wait_until="domcontentloaded", timeout=45000)
            page.wait_for_timeout(1500)
        except Exception:
            pass

        page.goto(url, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(7000)

        html_len = 0
        try:
            html = page.content()
            html_len = len(html)
            captured["html"] = html
        except Exception:
            pass

        page.close()  # 只关自己开的标签页，不动用户的浏览器

    if save_raw and captured.get("items"):
        # v1.3.1 N8：短链进来时 video_id 还是空串，直接拼会生成 `_raw.json`。
        # 先用目标 URL 的短哈希做临时名，main 解析出真实 id 后规范化重命名。
        raw_key = video_id or ("url-" + hashlib.sha256(
            target_url.encode("utf-8")).hexdigest()[:12])
        raw_path = SKILL_DIR / f"{raw_key}_raw.json"
        # v1.2.0 V6：原子写，避免中断留下半截 JSON
        ledger.atomic_write_text(
            raw_path, json.dumps(captured["items"][0], ensure_ascii=False, indent=2))
        print(f"  [raw] 已保存 {raw_path}")

    if captured.get("items"):
        return captured["items"][0], html_len

    # 回退：从页面 HTML 里挖 RENDER_DATA（该页面已带登录态，与纯 httpx 路径不同）
    html = captured.get("html", "")
    if html:
        m = re.search(r'id="RENDER_DATA"[^>]*>(.*?)</script>', html, re.S)
        if m:
            try:
                payload = json.loads(unquote(m.group(1)))
                # RENDER_DATA 常见形态：{"app": {...}}，逐层找视频明细
                for key in ("aweme", "video", "detail"):
                    node = payload.get(key) or {}
                    for sub in ("detail", "awemeDetail", "videoInfo"):
                        if isinstance(node.get(sub), dict):
                            return {"aweme_detail": node[sub]}, html_len
                return payload, html_len
            except Exception as e:
                print(f"  [warn] RENDER_DATA 解析失败: {e}")

    return None, html_len


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not args:
        print(__doc__)
        sys.exit(2)

    raw_arg = args[0]
    save_raw = "--save-raw" in sys.argv
    no_asr = "--no-asr" in sys.argv

    # 短视频/图文/分享短链均直接导航，由浏览器跳转 + 拦截响应取真实 id；
    # 仅裸 id（非 http）才提前解析并补 /video/ 前缀。
    if raw_arg.startswith("http"):
        video_id = ""
        target_url = raw_arg
    else:
        video_id = resolve_video_id(raw_arg)
        target_url = f"https://www.douyin.com/video/{video_id}"

    outdir = SKILL_DIR / "_out"
    if "--outdir" in sys.argv:
        outdir = Path(sys.argv[sys.argv.index("--outdir") + 1])

    print(f"[1/5] 解析链接 = {raw_arg[:60]}...")
    df = load_fetch_module()
    cfg = full_length_config(df)

    print(f"[2/5] CDP 接管 Chrome ({CDP_URL}) 并导航...")
    api_data, html_len = capture_via_cdp(target_url, video_id, save_raw)
    if not api_data:
        print(json.dumps({
            "ok": False,
            "stage": "capture",
            "error": "未拦截到 aweme/detail，且 RENDER_DATA 回退也失败",
            "hint": f"确认独立浏览器已启动、页面显示已登录；确认 {paths.CDP_PORT} 端口可访问",
            "html_len": html_len,
        }, ensure_ascii=False, indent=2))
        sys.exit(1)

    print(f"[3/5] 解析视频信息 (页面 HTML {html_len} 字节)...")
    info = df.parse_aweme_api_response(api_data)
    # 短链/图文场景 video_id 为空，从响应补全（后续落盘与 raw 命名依赖）
    if not video_id:
        video_id = str(info.get("aweme_id") or "")
    # v1.3.1 N8：短链 --save-raw 的临时文件改回规范名，避免留下 url-* 垃圾
    if save_raw and video_id:
        tmp_key = "url-" + hashlib.sha256(
            target_url.encode("utf-8")).hexdigest()[:12]
        tmp_raw = SKILL_DIR / f"{tmp_key}_raw.json"
        if tmp_raw.exists():
            try:
                tmp_raw.replace(SKILL_DIR / f"{video_id}_raw.json")
            except OSError:
                pass
    print(f"      作者: {info.get('author')} | 时长: {info.get('duration')}s | "
          f"字幕轨: {len(info.get('subtitle_infos') or [])}")

    print("[4/5] 提取口播文案（API 字幕优先）...")
    transcript = ""
    video_path = None
    method = "none"

    # 图文笔记：无视频轨（duration≈0 且无 video_url），直接取文案(desc)作为底稿，
    # 不触发 ASR（ASR 对图文轮播只会转出无意义噪音）。
    is_image_note = (not info.get("video_url")) and (info.get("duration", 0) in (0, None))
    if is_image_note:
        desc = (info.get("desc") or "").strip()
        if desc:
            transcript = desc
            method = "text"
            print(f"      图文笔记：取 desc 作为底稿 ({len(transcript)} 字)")
    else:
        transcript = asyncio.run(df.extract_transcript(info, video_path=None, config=cfg))
        if transcript:
            method = "api_subtitle"
        elif not no_asr:
            url = info.get("video_url")
            if url:
                outdir.mkdir(parents=True, exist_ok=True)
                video_path = str(outdir / f"{video_id}.mp4")
                print(f"      字幕为空，下载视频走 ASR: {video_path}")
                ok = asyncio.run(df.download_video(url, video_path, cfg))
                if ok:
                    transcript = asyncio.run(df.extract_transcript(info, video_path=video_path, config=cfg))
                    if transcript:
                        method = "asr"
                else:
                    print("      [warn] 视频下载失败，跳过 ASR")

    # 兜底：上述均未产出，再退回 desc（极少见）
    # v1.1.1：这是"伪成功"——视频在但没拿到真逐字稿，标记为降级，避免出报侧误用。
    # 注意与上方"图文笔记 method=text"区分：图文笔记本就无视频轨，desc 是合法底稿。
    if not transcript:
        desc = (info.get("desc") or "").strip()
        if desc:
            print("      兜底：取 desc 作为口播底稿（降级：非真实逐字稿）")
            transcript = desc
            method = "desc_fallback"

    degraded = (method == "desc_fallback")
    # v1.2.0 V9：低置信不再只覆盖 ASR。API 字幕过短、desc 兜底过短同样可疑，
    # 统一标记"待听核"；图文笔记 method=text 的 desc 是合法底稿，单独豁免。
    # 不篡改内容本身，只提示出报侧按"内容不足"处理。
    low_confidence = (method != "text"
                      and 0 < len((transcript or "").strip()) < 20)

    print("[5/5] 落盘...")
    outdir.mkdir(parents=True, exist_ok=True)
    txt_path = outdir / f"{video_id}.txt"
    meta_path = outdir / f"{video_id}.meta.json"

    # v1.4.1 A5：无逐字稿时不再落空 txt。旧版先写空 txt 再 exit 1，
    # 出报侧只判 exists() 就把空文件当"已提取，字数 0"。现在只写失败 meta，
    # txt 若存在（旧版残留）则清掉；出报侧同时用内容判定兜底。
    meta_data = {
        "video_id": video_id,
        "url": target_url,
        "author": info.get("author", ""),
        "desc": info.get("desc", ""),
        "duration_sec": info.get("duration", 0),
        "stats": info.get("stats", {}),
        "create_time": info.get("create_time", 0),
        "subtitle_tracks": len(info.get("subtitle_infos") or []),
        "transcript_chars": len(transcript or ""),
        "method": method,
        "degraded": degraded,  # desc 兜底为 true，非真实逐字稿
        "low_confidence": low_confidence,  # v1.2.0：任意来源短稿均标记
        "transcript_status": "ok" if transcript else "failed",  # v1.4.1 A5
        "fetched_at": datetime.now().isoformat(timespec="seconds"),
    }
    # v1.2.0 V6：txt + meta 作为一批原子写（先写齐临时文件再替换），
    # 进程被打断时不会出现「有 txt 无 meta」或半截 JSON。
    if transcript:
        ledger.atomic_write_many([
            (txt_path, transcript),
            (meta_path, json.dumps(meta_data, ensure_ascii=False, indent=2)),
        ])
    else:
        try:
            txt_path.unlink(missing_ok=True)
        except OSError:
            pass
        ledger.atomic_write_text(
            meta_path, json.dumps(meta_data, ensure_ascii=False, indent=2))

    print(json.dumps({
        "ok": bool(transcript),
        "video_id": video_id,
        "author": info.get("author", ""),
        "desc": info.get("desc", ""),
        "duration_sec": info.get("duration", 0),
        "transcript_chars": len(transcript or ""),
        "transcript_path": str(txt_path),
        "meta_path": str(meta_path),
        "method": method,       # v1.1.1：api_subtitle / asr / text / desc_fallback
        "degraded": degraded,   # v1.1.1：true 时出报侧必须按"待听核"处理，不当真逐字稿
        "low_confidence": low_confidence,  # v1.2.0：任意来源<20字（图文 text 除外）
        "preview": (transcript or "")[:300],
    }, ensure_ascii=False, indent=2))

    if not transcript:
        sys.exit(1)


if __name__ == "__main__":
    main()
