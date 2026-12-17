#!/usr/bin/env python3
"""
live_video_studio.py — HQ-2 + HQ-4 Simplified 6-Step Live Video Studio & HTML Tracker.

Replaces the legacy 12-committee + Whisper/OCR false-positive maze with a clean 6-step system:
  Step 1: Brief, Hook & Script         (HQ-2 Creative · Gemini 4 Neon XHigh)
  Step 2: Fast Compliance & Pre-Flight (HQ-4 Safety + HQ-2 · Tier-0 Deterministic)
  Step 3: Generate Clip 1 (0-8s)       (Mechanical Flow Driver · Omni 1.2 Flash · 24 cr)
  Step 4: Generate Clip 2 (8-16s)      (Mechanical Flow Driver · Omni 1.2 Flash · 24 cr)
  Step 5: Stitch, Master & Physics     (Tier-0 FFmpeg · 0 cr · NO Whisper/OCR False Judge)
  Step 6: Real-MP4 Blind QA Verdict    (HQ-2 + HQ-4 Unified · Gemini 4 Neon XHigh)

Updates `outputs/live_video_studio/state.json` and renders `outputs/live_video_studio/index.html`
so the CEO and Soufiane can watch every step live, side-by-side, with playable media & receipts.
"""
from __future__ import annotations

import datetime
import html
import json
import os
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
STUDIO_DIR = REPO_ROOT / "outputs" / "live_video_studio"
STATE_PATH = STUDIO_DIR / "state.json"
HTML_PATH = STUDIO_DIR / "index.html"


def utc_now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def _esc(val: Any) -> str:
    return html.escape(str(val if val is not None else ""))


def _rel_media(path_str: str | None) -> str | None:
    if not path_str:
        return None
    p = Path(path_str)
    if not p.is_absolute():
        p = REPO_ROOT / p
    try:
        return os.path.relpath(p, STUDIO_DIR).replace("\\", "/")
    except Exception:
        return path_str


def _status_badge(status: str) -> str:
    s = (status or "PENDING").upper()
    cls = {
        "DONE": "badge-done",
        "PASS": "badge-done",
        "SHIP": "badge-done",
        "RUNNING": "badge-running",
        "IN_PROGRESS": "badge-running",
        "PENDING": "badge-pending",
        "FAILED": "badge-fail",
        "FIX": "badge-fail",
        "BLOCKED": "badge-fail",
    }.get(s, "badge-pending")
    label = {
        "DONE": "DONE",
        "RUNNING": "IN PROGRESS...",
        "IN_PROGRESS": "IN PROGRESS...",
        "PENDING": "PENDING",
        "FAILED": "FAILED",
        "BLOCKED": "BLOCKED",
    }.get(s, s)
    return f'<span class="badge {cls}">{_esc(label)}</span>'


def _render_kv_grid(items: list[tuple[str, Any]]) -> str:
    cells = []
    for k, v in items:
        cells.append(
            f'<div class="kv-cell"><div class="kv-k">{_esc(k)}</div>'
            f'<div class="kv-v">{_esc(v)}</div></div>'
        )
    return f'<div class="kv-grid">{"".join(cells)}</div>'


def _render_step_body(step: dict[str, Any]) -> str:
    sid = step.get("id")
    data = step.get("data") or {}
    if not data:
        return '<p class="muted">Waiting for previous step to finish...</p>'

    parts: list[str] = []

    if sid == 1:
        # Reference images + script + above-fold caption + clip prompts
        refs = data.get("refs") or []
        if refs:
            img_cards = []
            for r in refs:
                rel = _rel_media(r.get("path"))
                img_cards.append(
                    f'<div class="ref-card">'
                    f'<img src="{_esc(rel)}" alt="{_esc(r.get("label"))}">'
                    f'<div class="ref-cap">{_esc(r.get("label"))}</div>'
                    f'</div>'
                )
            parts.append(f'<div class="ref-row">{"".join(img_cards)}</div>')

        parts.append(
            _render_kv_grid([
                ("Persona / Page", f'{data.get("persona")} · {data.get("page_name")}'),
                ("Phone & Runway", data.get("target_info")),
                ("Hook DNA", data.get("hook_dna")),
                ("Budget Cap", f'{data.get("credit_cap")} cr · $0.00 cash'),
            ])
        )

        sc = data.get("script") or {}
        parts.append(
            '<div class="box">'
            '<div class="box-title">Spoken Script (Native Spanish · 16s Total)</div>'
            f'<div class="script-line"><strong>Clip 1 (0–8s):</strong> {_esc(sc.get("clip1"))}</div>'
            f'<div class="script-line"><strong>Clip 2 (8–16s):</strong> {_esc(sc.get("clip2"))}</div>'
            '</div>'
        )

        cap = str(data.get("caption") or "")
        fold = cap[:110]
        rest = cap[110:]
        parts.append(
            '<div class="box">'
            '<div class="box-title">Above-the-Fold Facebook Caption (Green = First 110 Chars Visible Before "... See more")</div>'
            f'<div class="caption-preview"><span class="above-fold">{_esc(fold)}</span><span class="below-fold">{_esc(rest)}</span></div>'
            f'<div class="meta-note">Pinned Comment: {_esc(data.get("pinned_comment"))}</div>'
            '</div>'
        )

        prompts = data.get("clip_prompts") or []
        if prompts:
            p_html = "".join(
                f'<details><summary>Flow Prompt — {_esc(p.get("clip_id"))} ({_esc(p.get("duration_s"))}s)</summary>'
                f'<pre class="prompt-pre">{_esc(p.get("prompt"))}</pre></details>'
                for p in prompts
            )
            parts.append(p_html)

    elif sid == 2:
        checks = data.get("checks") or []
        rows = []
        for c in checks:
            ok = bool(c.get("ok"))
            icon = "✅" if ok else "❌"
            rows.append(
                f'<tr class="{"row-ok" if ok else "row-bad"}">'
                f'<td>{icon}</td>'
                f'<td><strong>{_esc(c.get("gate"))}</strong></td>'
                f'<td>{_esc(c.get("owner"))}</td>'
                f'<td>{_esc(c.get("detail"))}</td>'
                f'</tr>'
            )
        parts.append(
            '<table class="check-table"><thead><tr><th></th><th>Check</th><th>HQ Owner</th><th>Live Receipt</th></tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table>'
        )

    elif sid in (3, 4):
        mp4_rel = _rel_media(data.get("mp4_path"))
        metrics = [
            ("Status", data.get("status") or step.get("status")),
            ("Model", data.get("model_label") or "Omni 1.2 Flash (9:16 · 720p · 8s · x1)"),
            ("Credits Spent", f'{data.get("credits_spent", 0)} cr'),
            ("Render Time", f'{data.get("elapsed_sec", "—")}s'),
            ("Anti-Bot Clean", "YES (0 banners)" if data.get("antibot_banner_seen") is False else str(data.get("antibot_banner_seen", "—"))),
            ("Resolution / Dur", data.get("probe_summary") or "Pending"),
        ]
        parts.append(_render_kv_grid(metrics))

        media_blocks = []
        if mp4_rel and (STUDIO_DIR / mp4_rel).exists():
            media_blocks.append(
                '<div class="video-wrap">'
                f'<video controls playsinline preload="metadata" src="{_esc(mp4_rel)}"></video>'
                f'<div class="media-cap">Raw Flow Clip ({_esc(Path(mp4_rel).name)})</div>'
                '</div>'
            )
        for shot_key, shot_lbl in [("presubmit_png", "Pre-Submit UI"), ("postsubmit_png", "Post-Submit UI")]:
            shot_rel = _rel_media(data.get(shot_key))
            if shot_rel and (STUDIO_DIR / shot_rel).exists():
                media_blocks.append(
                    '<div class="shot-wrap">'
                    f'<img src="{_esc(shot_rel)}" alt="{_esc(shot_lbl)}">'
                    f'<div class="media-cap">{_esc(shot_lbl)}</div>'
                    '</div>'
                )
        if media_blocks:
            parts.append(f'<div class="media-row">{"".join(media_blocks)}</div>')
        if data.get("error"):
            parts.append(f'<div class="err-box">{_esc(data.get("error"))}</div>')

    elif sid == 5:
        mp4_rel = _rel_media(data.get("master_mp4"))
        phys = data.get("physics") or {}
        parts.append(
            _render_kv_grid([
                ("Output Resolution", phys.get("resolution") or "1080x1920 @ 30fps"),
                ("Total Duration", f'{phys.get("duration_s", "—")}s'),
                ("Broadcast Loudness", f'{phys.get("lufs", "—")} LUFS (target -14)'),
                ("True Peak", f'{phys.get("true_peak_db", "—")} dBTP'),
                ("Black / Freeze Frames", f'{phys.get("black_frames", 0)} / {phys.get("freeze_frames", 0)}'),
                ("Whisper/OCR False Judge", "DISABLED (Neon XHigh judges Step 6)"),
            ])
        )
        if mp4_rel and (STUDIO_DIR / mp4_rel).exists():
            parts.append(
                '<div class="master-wrap">'
                f'<video controls playsinline preload="metadata" src="{_esc(mp4_rel)}"></video>'
                f'<div class="media-cap">FINAL MASTER 9:16 — {_esc(Path(mp4_rel).name)}</div>'
                '</div>'
            )

    elif sid == 6:
        verdict = str(data.get("verdict") or "PENDING").upper()
        v_cls = "verdict-ship" if verdict == "SHIP" else "verdict-fix"
        parts.append(
            f'<div class="verdict-banner {v_cls}">'
            f'<div class="verdict-tag">GEMINI 4 NEON (XHIGH) BLIND MP4 VERDICT: {_esc(verdict)}</div>'
            f'<div class="verdict-sub">{_esc(data.get("summary") or "")}</div>'
            '</div>'
        )
        vetoes = data.get("vetoes") or []
        if vetoes:
            rows = []
            for v in vetoes:
                ok = bool(v.get("pass"))
                rows.append(
                    f'<tr class="{"row-ok" if ok else "row-bad"}">'
                    f'<td>{"✅" if ok else "❌"}</td>'
                    f'<td><strong>{_esc(v.get("name"))}</strong></td>'
                    f'<td>{_esc(v.get("score") or ("PASS" if ok else "FAIL"))}</td>'
                    f'<td>{_esc(v.get("note"))}</td>'
                    f'</tr>'
                )
            parts.append(
                '<table class="check-table"><thead><tr><th></th><th>Real Human / Platform Veto</th><th>Score</th><th>Neon XHigh Evidence (Watched Actual MP4)</th></tr></thead>'
                f'<tbody>{"".join(rows)}</tbody></table>'
            )
        if data.get("schedule_ready_note"):
            parts.append(f'<div class="box"><div class="box-title">Next Action</div><div>{_esc(data.get("schedule_ready_note"))}</div></div>')

    return "\n".join(parts)


def render_html(state: dict[str, Any]) -> str:
    steps: list[dict[str, Any]] = state.get("steps") or []
    total = len(steps) or 6
    done_cnt = sum(1 for s in steps if str(s.get("status", "")).upper() == "DONE")
    pct = int(round((done_cnt / total) * 100)) if total else 0
    credits_spent = sum(int(s.get("credits_spent") or 0) for s in steps)
    credit_cap = int(state.get("credit_cap") or 48)
    is_complete = done_cnt == total

    overview_rows = []
    for s in steps:
        overview_rows.append(
            f'<tr>'
            f'<td class="step-num">#{_esc(s.get("id"))}</td>'
            f'<td><strong>{_esc(s.get("title"))}</strong><div class="darija-sub">{_esc(s.get("darija"))}</div></td>'
            f'<td><span class="pill pill-hq">{_esc(s.get("hq_owner"))}</span></td>'
            f'<td><span class="pill pill-model">{_esc(s.get("model"))}</span></td>'
            f'<td>{_esc(s.get("budget"))}</td>'
            f'<td>{_status_badge(s.get("status", "PENDING"))}</td>'
            f'</tr>'
        )

    step_cards = []
    for s in steps:
        st = str(s.get("status") or "PENDING").upper()
        card_cls = {
            "DONE": "card-done",
            "RUNNING": "card-running",
            "IN_PROGRESS": "card-running",
            "FAILED": "card-fail",
            "BLOCKED": "card-fail",
        }.get(st, "card-pending")
        step_cards.append(
            f'<section class="step-card {card_cls}" id="step-{_esc(s.get("id"))}">'
            f'<div class="step-head">'
            f'  <div class="step-head-left">'
            f'    <span class="step-circle">{_esc(s.get("id"))}</span>'
            f'    <div>'
            f'      <h2>{_esc(s.get("title"))}</h2>'
            f'      <div class="darija-sub">{_esc(s.get("darija"))}</div>'
            f'    </div>'
            f'  </div>'
            f'  <div class="step-head-right">'
            f'    <span class="pill pill-hq">{_esc(s.get("hq_owner"))}</span>'
            f'    <span class="pill pill-model">{_esc(s.get("model"))}</span>'
            f'    {_status_badge(st)}'
            f'  </div>'
            f'</div>'
            f'<div class="step-meta">Updated: {_esc(s.get("updated_at") or "—")} · Credits: {_esc(s.get("credits_spent", 0))} cr</div>'
            f'<div class="step-body">{_render_step_body(s)}</div>'
            f'</section>'
        )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{_esc(state.get("title") or "Rootation Live 6-Step Video Studio")}</title>
<style>
  :root {{
    --bg: #0b0e14;
    --panel: #131924;
    --panel2: #1a2232;
    --border: #273247;
    --text: #edf2f7;
    --muted: #93a3b8;
    --accent: #38bdf8;
    --green: #22c55e;
    --amber: #f59e0b;
    --red: #ef4444;
    --purple: #a78bfa;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    background: var(--bg);
    color: var(--text);
    font-family: -apple-system, BlinkMacSystemFont, "SF Pro Text", "Segoe UI", Roboto, sans-serif;
    line-height: 1.5;
  }}
  .wrap {{ max-width: 1120px; margin: 0 auto; padding: 24px 20px 64px; }}
  header {{
    background: linear-gradient(135deg, #131c2e 0%, #101622 100%);
    border: 1px solid var(--border);
    border-radius: 16px;
    padding: 22px 24px;
    margin-bottom: 20px;
  }}
  .top-row {{ display: flex; justify-content: space-between; align-items: flex-start; gap: 16px; flex-wrap: wrap; }}
  h1 {{ margin: 0 0 6px; font-size: 22px; letter-spacing: -0.02em; }}
  .subtitle {{ color: var(--muted); font-size: 14px; }}
  .controls {{ display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }}
  button {{
    background: var(--panel2);
    color: var(--text);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 8px 12px;
    font-size: 13px;
    font-weight: 600;
    cursor: pointer;
  }}
  button:hover {{ border-color: var(--accent); }}
  button.active {{ background: rgba(56,189,248,0.16); border-color: var(--accent); color: var(--accent); }}
  .stats-row {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(170px, 1fr));
    gap: 10px;
    margin-top: 16px;
  }}
  .stat-box {{
    background: rgba(11,14,20,0.6);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 10px 14px;
  }}
  .stat-k {{ font-size: 11px; text-transform: uppercase; color: var(--muted); letter-spacing: 0.05em; }}
  .stat-v {{ font-size: 18px; font-weight: 700; margin-top: 2px; }}
  .prog-track {{
    height: 10px;
    background: #0d121b;
    border: 1px solid var(--border);
    border-radius: 999px;
    overflow: hidden;
    margin-top: 14px;
  }}
  .prog-fill {{
    height: 100%;
    width: {pct}%;
    background: linear-gradient(90deg, var(--accent), var(--green));
    transition: width 0.3s ease;
  }}
  .overview {{
    background: var(--panel);
    border: 1px solid var(--border);
    border-radius: 14px;
    padding: 16px 18px;
    margin-bottom: 22px;
    overflow-x: auto;
  }}
  .overview h3 {{ margin: 0 0 10px; font-size: 15px; color: var(--accent); }}
  table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
  th, td {{ text-align: left; padding: 9px 10px; border-bottom: 1px solid var(--border); vertical-align: middle; }}
  th {{ color: var(--muted); font-size: 11px; text-transform: uppercase; letter-spacing: 0.05em; }}
  .step-num {{ font-weight: 800; color: var(--accent); width: 40px; }}
  .darija-sub {{ color: var(--muted); font-size: 12.5px; direction: rtl; text-align: left; margin-top: 2px; }}
  .pill {{
    display: inline-block;
    padding: 3px 8px;
    border-radius: 999px;
    font-size: 11px;
    font-weight: 600;
    white-space: nowrap;
  }}
  .pill-hq {{ background: rgba(167,139,250,0.14); color: #c4b5fd; border: 1px solid rgba(167,139,250,0.3); }}
  .pill-model {{ background: rgba(56,189,248,0.12); color: #7dd3fc; border: 1px solid rgba(56,189,248,0.3); }}
  .badge {{
    display: inline-block;
    padding: 4px 10px;
    border-radius: 999px;
    font-size: 11px;
    font-weight: 800;
    letter-spacing: 0.04em;
    white-space: nowrap;
  }}
  .badge-done {{ background: rgba(34,197,94,0.18); color: #4ade80; border: 1px solid rgba(34,197,94,0.45); }}
  .badge-running {{ background: rgba(245,158,11,0.18); color: #fbbf24; border: 1px solid rgba(245,158,11,0.5); animation: pulse 1.4s infinite; }}
  .badge-pending {{ background: rgba(147,163,184,0.12); color: var(--muted); border: 1px solid var(--border); }}
  .badge-fail {{ background: rgba(239,68,68,0.18); color: #f87171; border: 1px solid rgba(239,68,68,0.5); }}
  @keyframes pulse {{ 0%,100% {{ opacity: 1; }} 50% {{ opacity: 0.55; }} }}
  .step-card {{
    background: var(--panel);
    border: 1px solid var(--border);
    border-radius: 14px;
    padding: 18px 20px;
    margin-bottom: 18px;
  }}
  .card-done {{ border-left: 4px solid var(--green); }}
  .card-running {{ border-left: 4px solid var(--amber); }}
  .card-pending {{ border-left: 4px solid var(--border); opacity: 0.85; }}
  .card-fail {{ border-left: 4px solid var(--red); }}
  .step-head {{ display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; }}
  .step-head-left {{ display: flex; align-items: center; gap: 12px; }}
  .step-head-right {{ display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }}
  .step-circle {{
    width: 32px; height: 32px; border-radius: 50%;
    background: var(--panel2); border: 1px solid var(--accent); color: var(--accent);
    display: inline-flex; align-items: center; justify-content: center; font-weight: 800; font-size: 14px; flex-shrink: 0;
  }}
  .step-card h2 {{ margin: 0; font-size: 17px; }}
  .step-meta {{ color: var(--muted); font-size: 12px; margin: 8px 0 14px; }}
  .kv-grid {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
    gap: 10px;
    margin-bottom: 14px;
  }}
  .kv-cell {{ background: var(--panel2); border: 1px solid var(--border); border-radius: 10px; padding: 9px 12px; }}
  .kv-k {{ font-size: 11px; color: var(--muted); text-transform: uppercase; }}
  .kv-v {{ font-size: 13.5px; font-weight: 600; margin-top: 2px; word-break: break-word; }}
  .ref-row {{ display: flex; gap: 14px; flex-wrap: wrap; margin-bottom: 14px; }}
  .ref-card {{
    background: var(--panel2); border: 1px solid var(--border); border-radius: 10px; padding: 8px; width: 170px; text-align: center;
  }}
  .ref-card img {{ width: 100%; height: 210px; object-fit: cover; border-radius: 6px; }}
  .ref-cap {{ font-size: 12px; color: var(--muted); margin-top: 6px; font-weight: 600; }}
  .box {{
    background: var(--panel2); border: 1px solid var(--border); border-radius: 10px; padding: 12px 14px; margin-bottom: 12px;
  }}
  .box-title {{ font-size: 11.5px; text-transform: uppercase; color: var(--accent); font-weight: 700; margin-bottom: 6px; letter-spacing: 0.04em; }}
  .script-line {{ margin: 6px 0; font-size: 14.5px; }}
  .caption-preview {{ font-size: 14px; line-height: 1.55; }}
  .above-fold {{ background: rgba(34,197,94,0.16); border-bottom: 2px solid var(--green); padding: 1px 2px; border-radius: 3px; }}
  .below-fold {{ color: var(--muted); }}
  .meta-note {{ font-size: 12.5px; color: var(--muted); margin-top: 8px; padding-top: 8px; border-top: 1px dashed var(--border); }}
  details {{ background: var(--panel2); border: 1px solid var(--border); border-radius: 10px; padding: 8px 12px; margin-bottom: 8px; }}
  summary {{ cursor: pointer; font-size: 13px; font-weight: 600; color: var(--accent); }}
  .prompt-pre {{ white-space: pre-wrap; font-size: 12.5px; color: #cbd5e1; margin: 10px 0 2px; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; }}
  .check-table tr.row-ok td:first-child {{ color: var(--green); }}
  .check-table tr.row-bad td:first-child {{ color: var(--red); }}
  .media-row {{ display: flex; gap: 16px; flex-wrap: wrap; align-items: flex-start; }}
  .video-wrap, .master-wrap {{
    background: #07090d; border: 1px solid var(--border); border-radius: 12px; padding: 10px; text-align: center;
  }}
  .video-wrap video {{ width: 260px; max-height: 460px; border-radius: 8px; background: #000; }}
  .master-wrap video {{ width: 320px; max-height: 560px; border-radius: 8px; background: #000; border: 2px solid var(--green); }}
  .shot-wrap {{ background: var(--panel2); border: 1px solid var(--border); border-radius: 10px; padding: 8px; width: 220px; text-align: center; }}
  .shot-wrap img {{ width: 100%; height: 150px; object-fit: cover; border-radius: 6px; }}
  .media-cap {{ font-size: 12px; color: var(--muted); margin-top: 6px; font-weight: 600; }}
  .verdict-banner {{ border-radius: 12px; padding: 14px 16px; margin-bottom: 12px; }}
  .verdict-ship {{ background: rgba(34,197,94,0.14); border: 1px solid rgba(34,197,94,0.5); }}
  .verdict-fix {{ background: rgba(239,68,68,0.14); border: 1px solid rgba(239,68,68,0.5); }}
  .verdict-tag {{ font-size: 16px; font-weight: 800; }}
  .verdict-sub {{ font-size: 13.5px; color: #dbeafe; margin-top: 4px; }}
  .err-box {{ background: rgba(239,68,68,0.14); border: 1px solid var(--red); color: #fecaca; border-radius: 10px; padding: 10px 12px; font-family: monospace; font-size: 12.5px; margin-top: 10px; }}
  .muted {{ color: var(--muted); font-size: 13px; }}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div class="top-row">
      <div>
        <h1>{_esc(state.get("title") or "Rootation Simplified 6-Step Video Studio")}</h1>
        <div class="subtitle">{_esc(state.get("subtitle") or "HQ-2 Creative + HQ-4 Safety · Gemini 4 Neon (XHigh) Brain & QA · Mechanical Flow Hands · Zero Whisper/OCR False Judge")}</div>
      </div>
      <div class="controls">
        <button onclick="location.reload()">↻ Refresh Now</button>
        <button id="autoBtn" onclick="toggleAuto()">⏱ Auto-Refresh (5s): OFF</button>
      </div>
    </div>
    <div class="stats-row">
      <div class="stat-box"><div class="stat-k">Pipeline Progress</div><div class="stat-v">{done_cnt} / {total} Steps ({pct}%)</div></div>
      <div class="stat-box"><div class="stat-k">Credits Spent</div><div class="stat-v">{credits_spent} / {credit_cap} cr</div></div>
      <div class="stat-box"><div class="stat-k">Cash Spend</div><div class="stat-v">$0.00</div></div>
      <div class="stat-box"><div class="stat-k">Last Updated</div><div class="stat-v" style="font-size:13px;">{_esc(state.get("updated_at") or utc_now())}</div></div>
    </div>
    <div class="prog-track"><div class="prog-fill"></div></div>
  </header>

  <section class="overview">
    <h3>The 6-Step Simplified System (شحال من ستيب وشنو هما)</h3>
    <table>
      <thead>
        <tr><th>#</th><th>Step</th><th>HQ Owner</th><th>Model / Engine</th><th>Cost</th><th>Status</th></tr>
      </thead>
      <tbody>{"".join(overview_rows)}</tbody>
    </table>
  </section>

  {"".join(step_cards)}
</div>
<script>
  const COMPLETE = {"true" if is_complete else "false"};
  let timer = null;
  function applyAuto(on) {{
    const btn = document.getElementById('autoBtn');
    if (timer) {{ clearInterval(timer); timer = null; }}
    if (on && !COMPLETE) {{
      btn.textContent = '⏱ Auto-Refresh (5s): ON';
      btn.classList.add('active');
      localStorage.setItem('live_studio_auto', '1');
      timer = setInterval(() => {{
        const vids = Array.from(document.querySelectorAll('video'));
        if (vids.some(v => !v.paused && !v.ended)) return; // never interrupt while watching!
        location.reload();
      }}, 5000);
    }} else {{
      btn.textContent = COMPLETE ? '✅ Pipeline Complete' : '⏱ Auto-Refresh (5s): OFF';
      btn.classList.remove('active');
      localStorage.setItem('live_studio_auto', '0');
    }}
  }}
  function toggleAuto() {{
    const cur = localStorage.getItem('live_studio_auto') === '1';
    applyAuto(!cur);
  }}
  // Default ON while running (pauses automatically if any video is playing!)
  const saved = localStorage.getItem('live_studio_auto');
  applyAuto(saved === null ? !COMPLETE : saved === '1');
</script>
</body>
</html>
"""


def save_and_render(state: dict[str, Any]) -> Path:
    STUDIO_DIR.mkdir(parents=True, exist_ok=True)
    state["updated_at"] = utc_now()
    STATE_PATH.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")
    HTML_PATH.write_text(render_html(state), encoding="utf-8")
    return HTML_PATH


def update_step(
    step_id: int,
    *,
    status: str | None = None,
    credits_spent: int | None = None,
    data_update: dict[str, Any] | None = None,
) -> Path:
    state = json.loads(STATE_PATH.read_text(encoding="utf-8"))
    for s in state.get("steps") or []:
        if int(s.get("id")) == int(step_id):
            if status is not None:
                s["status"] = status
            if credits_spent is not None:
                s["credits_spent"] = int(credits_spent)
            if data_update:
                s.setdefault("data", {}).update(data_update)
            s["updated_at"] = utc_now()
            break
    return save_and_render(state)


if __name__ == "__main__":
    if STATE_PATH.exists():
        st = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        out = save_and_render(st)
        print(f"RENDERED: {out}")
    else:
        print(f"No state file at {STATE_PATH}")
