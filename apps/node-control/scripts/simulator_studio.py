#!/usr/bin/env python3
"""
simulator_studio.py — Mac-Only Interactive Web Studio for the Pre-Publish Video & 6-Family Simulator

Runs locally on macOS (0 phone bloat, $0 cloud tokens) and connects live to pre_publish_simulator.py:
  - Tab 1: Single Reel Lab (test caption + 8s script + optional .mp4 across all 6 US Hispanic families + Pairwise Tournament vs Frozen Anchors)
  - Tab 2: Best-of-3 Tournament (Take A vs Take B vs Take C -> crowns highest-EV winner)
  - Tab 3: Empirical Backtest (real 18-Reel calibration scatter plot + Spearman rho + Anchor Law status)
"""
from __future__ import annotations

import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import pre_publish_simulator as sim  # noqa: E402

DEFAULT_BACKTEST_FILE = Path(
    "/Users/rocket/.gemini/antigravity/brain/f8dd7a7c-ca51-4ac4-b540-7972d8949370/scratch/live_dec10_telemetry.json"
)


HTML_PAGE = r"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
  <meta name="color-scheme" content="dark light">
  <title>Pre-Publish Video &amp; 6-Family Simulator · Station v2 (Mac Local)</title>
  <style>
    :root {
      color-scheme: dark light;
      --bg: #070b14;
      --surface: #0f172a;
      --surface2: #162033;
      --border: rgba(148, 163, 184, 0.22);
      --text: #f1f5f9;
      --muted: #94a3b8;
      --cyan: #22d3ee;
      --emerald: #34d399;
      --amber: #fbbf24;
      --rose: #fb7185;
      --violet: #a78bfa;
      --accent-text: #04131a;
      --mono: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, monospace;
      --sans: "Instrument Sans", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    }
    @media (prefers-color-scheme: light) {
      :root {
        --bg: #f1f5f9;
        --surface: #ffffff;
        --surface2: #e2e8f0;
        --border: rgba(15, 23, 42, 0.14);
        --text: #0f172a;
        --muted: #475569;
        --cyan: #0891b2;
        --emerald: #059669;
        --amber: #d97706;
        --rose: #e11d48;
        --violet: #7c3aed;
        --accent-text: #ffffff;
      }
    }
    *, *::before, *::after { box-sizing: border-box; }
    body { margin: 0; background: var(--bg); color: var(--text); font-family: var(--sans); -webkit-font-smoothing: antialiased; }
    .topbar { position: sticky; top: 0; z-index: 20; background: color-mix(in srgb, var(--bg) 92%, transparent); backdrop-filter: blur(12px); border-bottom: 1px solid var(--border); padding: 12px 16px; }
    .topbar-inner { max-width: 1040px; margin: 0 auto; display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
    .brand { display: flex; align-items: center; gap: 10px; }
    .dot { width: 10px; height: 10px; border-radius: 50%; background: var(--emerald); box-shadow: 0 0 10px var(--emerald); }
    h1 { margin: 0; font-size: 1.05rem; font-weight: 700; }
    .sub { margin: 2px 0 0; font-size: 0.74rem; color: var(--muted); }
    .container { max-width: 1040px; margin: 0 auto; padding: 14px 16px 48px; }
    .tablist { display: flex; gap: 4px; border-bottom: 1px solid var(--border); margin-bottom: 14px; overflow-x: auto; }
    .tab-btn { position: relative; min-height: 42px; padding: 0 14px; border: none; background: transparent; color: var(--muted); font: 600 0.85rem var(--sans); cursor: pointer; white-space: nowrap; }
    .tab-btn[aria-selected="true"] { color: var(--cyan); }
    .tab-btn[aria-selected="true"]::after { content: ""; position: absolute; inset: auto 8px 0; border-block-end: 3px solid var(--cyan); }
    .grid-2 { display: grid; grid-template-columns: minmax(0, 1fr); gap: 14px; }
    @media (min-width: 780px) { .grid-2 { grid-template-columns: 1fr 1.15fr; } }
    .card { background: var(--surface); border: 1px solid var(--border); border-radius: 14px; padding: 14px; display: flex; flex-direction: column; gap: 10px; }
    .card h2 { margin: 0; font-size: 0.92rem; display: flex; align-items: center; justify-content: space-between; gap: 8px; }
    label { display: flex; flex-direction: column; gap: 5px; font-size: 0.76rem; font-weight: 600; color: var(--muted); }
    select, input, textarea { width: 100%; border-radius: 10px; border: 1px solid var(--border); background: var(--bg); color: var(--text); font: 500 0.86rem var(--sans); padding: 9px 11px; }
    textarea { min-height: 88px; resize: vertical; line-height: 1.4; }
    .row { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }
    .btn { min-height: 40px; padding: 0 16px; border-radius: 10px; border: 1px solid var(--border); background: var(--surface2); color: var(--text); font: 600 0.84rem var(--sans); cursor: pointer; }
    .btn-primary { background: var(--cyan); color: var(--accent-text); border-color: transparent; }
    .btn-mini { min-height: 30px; padding: 0 10px; font-size: 0.73rem; border-radius: 8px; }
    .chip { display: inline-flex; align-items: center; gap: 4px; padding: 3px 8px; border-radius: 999px; font: 700 0.7rem var(--mono); border: 1px solid var(--border); background: var(--bg); color: var(--muted); }
    .chip-emerald { color: var(--emerald); border-color: color-mix(in srgb, var(--emerald) 45%, transparent); }
    .chip-amber { color: var(--amber); border-color: color-mix(in srgb, var(--amber) 45%, transparent); }
    .chip-rose { color: var(--rose); border-color: color-mix(in srgb, var(--rose) 45%, transparent); }
    .chip-cyan { color: var(--cyan); border-color: color-mix(in srgb, var(--cyan) 45%, transparent); }
    .kpi-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; }
    @media (min-width: 540px) { .kpi-grid { grid-template-columns: repeat(4, minmax(0, 1fr)); } }
    .kpi { background: var(--bg); border: 1px solid var(--border); border-radius: 10px; padding: 9px 10px; }
    .kpi .k { font-size: 0.65rem; text-transform: uppercase; color: var(--muted); }
    .kpi .v { margin-top: 3px; font: 700 1.05rem var(--mono); }
    .fam-list { display: flex; flex-direction: column; gap: 8px; }
    .fam-card { background: var(--bg); border: 1px solid var(--border); border-radius: 10px; padding: 10px; display: flex; flex-direction: column; gap: 5px; }
    .fam-head { display: flex; justify-content: space-between; align-items: center; gap: 8px; font-size: 0.82rem; font-weight: 700; }
    .fam-quote { margin: 0; font-size: 0.8rem; color: var(--text); line-height: 1.38; }
    .fam-meta { font-size: 0.7rem; color: var(--muted); font-family: var(--mono); }
    .fix-item { font: 500 0.77rem var(--mono); padding: 7px 9px; border-radius: 8px; background: color-mix(in srgb, var(--amber) 11%, var(--bg)); border: 1px solid color-mix(in srgb, var(--amber) 35%, transparent); }
    .tourn-row { display: flex; justify-content: space-between; align-items: center; gap: 8px; padding: 7px 0; border-bottom: 1px solid var(--border); font-size: 0.78rem; }
    .tourn-row:last-child { border-bottom: none; }
    .takes-grid { display: grid; grid-template-columns: minmax(0, 1fr); gap: 10px; }
    @media (min-width: 780px) { .takes-grid { grid-template-columns: repeat(3, minmax(0, 1fr)); } }
    .bt-table { display: flex; flex-direction: column; gap: 6px; }
    .bt-row { background: var(--bg); border: 1px solid var(--border); border-radius: 9px; padding: 8px 10px; display: flex; justify-content: space-between; align-items: center; gap: 10px; font-size: 0.76rem; flex-wrap: wrap; }
    .mono { font-family: var(--mono); }
  </style>
</head>
<body>
  <header class="topbar">
    <div class="topbar-inner">
      <div class="brand">
        <span class="dot" aria-hidden="true"></span>
        <div>
          <h1>Pre-Publish Video &amp; 6-Family Simulator</h1>
          <p class="sub">Mac-Local ($0 Cloud Tokens · 0 Phone Bloat) · Grounded in 47 Live Reels &amp; 261 Buyer DMs</p>
        </div>
      </div>
      <div class="row">
        <span id="calBadge" class="chip chip-emerald">Loading calibration…</span>
        <a class="btn btn-mini" href="http://localhost:8788/reels" style="text-decoration:none;display:inline-flex;align-items:center;">Reels Inspector v2 ↗</a>
      </div>
    </div>
  </header>

  <main class="container">
    <div id="tablist" class="tablist" role="tablist" focusgroup="tablist nomemory" aria-label="Simulator modes">
      <button type="button" id="t-single" class="tab-btn" role="tab" data-tab="single" aria-selected="true" focusgroupstart>Single Reel Lab (6 Families)</button>
      <button type="button" id="t-tourn" class="tab-btn" role="tab" data-tab="tourn" aria-selected="false">Best-of-3 Tournament</button>
      <button type="button" id="t-backtest" class="tab-btn" role="tab" data-tab="backtest" aria-selected="false">Empirical 18-Reel Backtest</button>
    </div>

    <section id="p-single" role="tabpanel" aria-labelledby="t-single" tabindex="0">
      <div class="grid-2">
        <div class="card">
          <h2>Candidate Reel Input <span class="chip chip-cyan">Stages 1–4</span></h2>
          <div class="row">
            <button type="button" class="btn btn-mini" data-preset="gold">Load Gold Anchor (#5)</button>
            <button type="button" class="btn btn-mini" data-preset="silver">Load Silver (#7)</button>
            <button type="button" class="btn btn-mini" data-preset="trap">Load Trap (#1)</button>
            <button type="button" class="btn btn-mini" data-preset="mexico">Load Carlos Mexico Trap</button>
          </div>
          <label>Account Persona
            <select id="pageKey">
              <option value="sofia">Sofía Bienestar (P1)</option>
              <option value="carlos">Carlos Rutina Real (P1)</option>
              <option value="lupita">Doña Lupita Sin Filtro (P1)</option>
              <option value="elena">Elena En Turno (P2 4G)</option>
              <option value="hector">Héctor En Ruta (P2 4G)</option>
              <option value="marisol">Marisol Al Día (P2 4G)</option>
            </select>
          </label>
          <label>8s Spoken Veo Script (max 19 words)
            <textarea id="scriptInput" placeholder="Optional spoken script (<= 19 words for 8s Veo clip)…"></textarea>
          </label>
          <label>Facebook Reel Caption
            <textarea id="captionInput" placeholder="Paste candidate Spanish Reel caption (#ad, 0 links, 🇺🇸)…"></textarea>
          </label>
          <label>Optional Local .MP4 Path (runs real FFprobe/FFmpeg scene-cut + LUFS probe!)
            <input id="mp4Input" type="text" placeholder="/path/to/video.mp4 (leave blank for instant pre-generation script mode)">
          </label>
          <div class="row">
            <button id="runSimBtn" type="button" class="btn btn-primary">Simulate Across 6 Families ▶</button>
            <span id="simLatency" class="mono" style="font-size:0.74rem;color:var(--muted);"></span>
          </div>
        </div>

        <div class="card">
          <h2>Simulation Scorecard <span id="verdictChip" class="chip">Ready</span></h2>
          <div id="kpiGrid" class="kpi-grid"></div>
          <div id="fixesBox"></div>
          <h2 style="margin-top:4px;">6 Grounded US Hispanic Families</h2>
          <div id="famList" class="fam-list"></div>
          <h2 style="margin-top:4px;">Pairwise Tournament vs Frozen Anchors</h2>
          <div id="tournBox"></div>
        </div>
      </div>
    </section>

    <section id="p-tourn" role="tabpanel" aria-labelledby="t-tourn" hidden="until-found">
      <div class="card">
        <h2>Best-of-3 Take Tournament (Take A vs B vs C) <button id="runTournBtn" type="button" class="btn btn-primary btn-mini">Run Tournament ▶</button></h2>
        <div class="takes-grid">
          <div class="fam-card">
            <div class="fam-head">Take A · Ritual Curiosity</div>
            <textarea id="takeA">Lo único que sí mantuve cada noche con mi cena (nunca en ayunas) 🍓🇺🇸 0g de azúcar y canela de Ceilán solo en Amazon EE. UU. 👇 Comenta "PRECIO" #ad #LatinosEnUSA #AmazonUSA</textarea>
          </div>
          <div class="fam-card">
            <div class="fam-head">Take B · US Store Contrast</div>
            <textarea id="takeB">¿$120 dólares en Walgreens o Costco USA por 4 frascos distintos? 🇺🇸 Cambié a 2 gomitas sin azúcar con canela de Ceilán en Amazon EE. UU. Toca el enlace azul en mi bio 👇 #ad #HispanosEnUSA #AmazonUSA</textarea>
          </div>
          <div class="fam-card">
            <div class="fam-head">Take C · Passive Spoiler</div>
            <textarea id="takeC">2 gomitas cero azúcar con mi cena y adiós antojos nocturnos. Toca el enlace en mi bio #ad #bienestar</textarea>
          </div>
        </div>
        <div id="tournResult"></div>
      </div>
    </section>

    <section id="p-backtest" role="tabpanel" aria-labelledby="t-backtest" hidden="until-found">
      <div class="card">
        <h2>Blind Empirical Calibration Gate (Live Dec 10 Reels ≥ 500 views) <span id="btSummaryChip" class="chip chip-emerald">—</span></h2>
        <div id="btKpis" class="kpi-grid"></div>
        <div id="btRows" class="bt-table"></div>
      </div>
    </section>
  </main>

  <script>
  (function () {
    'use strict';
    const $ = (id) => document.getElementById(id);

    function el(tag, attrs, ...children) {
      const n = document.createElement(tag);
      if (attrs) {
        Object.entries(attrs).forEach(([k, v]) => {
          if (v === undefined || v === null || v === false) return;
          if (k === 'className') n.className = String(v);
          else if (k === 'textContent') n.textContent = String(v);
          else if (k === 'style' && typeof v === 'object') Object.assign(n.style, v);
          else if (k.startsWith('on') && typeof v === 'function') n.addEventListener(k.slice(2).toLowerCase(), v);
          else n.setAttribute(k, v === true ? '' : String(v));
        });
      }
      children.flat().forEach((c) => {
        if (c === undefined || c === null || c === false) return;
        n.appendChild(typeof c === 'string' || typeof c === 'number' ? document.createTextNode(String(c)) : c);
      });
      return n;
    }
    function clear(n) { while (n && n.firstChild) n.removeChild(n.firstChild); }

    const PRESETS = {
      gold: {
        page: 'sofia',
        script: 'Lo único que sí mantuve con mi cena, nunca en ayunas: dos gomitas sin azúcar. ¿A qué hora cenas?',
        caption: 'Lo único que sí mantuve cada noche con mi cena (nunca en ayunas) 🍓🇺🇸 👇 Comenta "PRECIO" y te mando el enlace de Amazon EE. UU. #ad #LatinosEnUSA #AmazonUSA',
      },
      silver: {
        page: 'sofia',
        script: 'Dejé cuatro botes caros en dólares aquí en USA por sesenta gomitas sin azúcar en Amazon. ¿Cuántos olvidas?',
        caption: '4 frascos en Costco y Walmart vs 2 gomitas cero azúcar 🍓🇺🇸 👇 Comenta "PRECIO" y te mando el enlace en Amazon EE. UU. #ad #LatinosEnUSA #AmazonUSA',
      },
      trap: {
        page: 'sofia',
        script: 'Dos gomitas cero azúcar con mi cena y adiós antojos nocturnos.',
        caption: '2 gomitas cero azúcar con mi cena y adiós antojos nocturnos 🍓🇺🇸 👇 Comenta "PRECIO" y te mando el enlace #ad #bienestar',
      },
      mexico: {
        page: 'carlos',
        script: 'Compa, mira el recibo de Costco y el antojo de las nueve.',
        caption: 'Del recibo de Costco directo al antojo de las 9 PM 😅 Yo freno esa ansiedad con mi rutina diaria: 2 gomitas sin azúcar de berberina y canela de Ceilán con la cena (en Amazon EE. UU.). ¿Precio y dónde pedir? Toca el enlace azul en mi bio / perfil 👇 #ad #BienestarDiario #HabitosSaludables #RutinaReal',
      },
    };

    function selectTab(id) {
      ['single', 'tourn', 'backtest'].forEach((t) => {
        const b = $('t-' + t);
        const p = $('p-' + t);
        const on = t === id;
        b.setAttribute('aria-selected', on ? 'true' : 'false');
        b.toggleAttribute('focusgroupstart', on);
        p.hidden = on ? false : 'until-found';
        if (on) p.setAttribute('tabindex', '0'); else p.removeAttribute('tabindex');
      });
    }

    function verdictCls(v) {
      if (v === 'SHIP') return 'chip-emerald';
      if (v === 'REVISE') return 'chip-amber';
      return 'chip-rose';
    }

    function renderScorecard(d) {
      const vc = $('verdictChip');
      vc.textContent = d.verdict + ' · Tier ' + d.tier + ' (' + d.composite_score + '/100)';
      vc.className = 'chip ' + verdictCls(d.verdict);
      $('simLatency').textContent = d.latency_ms + ' ms · mode=' + (d.stage1_media || {}).mode;

      const kg = $('kpiGrid');
      clear(kg);
      [
        ['Composite Score', d.composite_score + '/100', d.verdict === 'SHIP' ? 'var(--emerald)' : (d.verdict === 'REVISE' ? 'var(--amber)' : 'var(--rose)')],
        ['Pred Cmt Rate', d.predicted_comment_rate_pct + '%', 'var(--cyan)'],
        ['Pred US Share', d.predicted_us_share_pct + '%', d.predicted_us_share_pct >= 70 ? 'var(--emerald)' : 'var(--amber)'],
        ['Mexico Risk', d.mexico_spillover_risk_pct + '%', d.mexico_spillover_risk_pct <= 35 ? 'var(--emerald)' : 'var(--rose)'],
      ].forEach(([k, v, col]) => {
        kg.appendChild(el('div', { className: 'kpi' }, el('div', { className: 'k', textContent: k }), el('div', { className: 'v', style: { color: col }, textContent: v })));
      });

      const fb = $('fixesBox');
      clear(fb);
      (d.fixes || []).forEach((fx) => fb.appendChild(el('div', { className: 'fix-item', textContent: 'FIX: ' + fx })));

      const fl = $('famList');
      clear(fl);
      (d.stage3_families || []).forEach((f) => {
        const cls = (f.action === 'comment' || f.action === 'click_bio') ? 'chip-emerald' : ((f.action === 'flag_block' || f.action === 'spillover_trap') ? 'chip-rose' : 'chip-amber');
        fl.appendChild(
          el('div', { className: 'fam-card' },
            el('div', { className: 'fam-head' },
              el('span', { textContent: f.name + ' · ' + f.persona }),
              el('span', { className: 'chip ' + cls, textContent: f.action + ' · ' + f.score })
            ),
            el('p', { className: 'fam-quote', textContent: f.reaction_es }),
            el('div', { className: 'fam-meta', textContent: 'Drivers: ' + (f.drivers || []).join(' · ') })
          )
        );
      });

      const tb = $('tournBox');
      clear(tb);
      (d.stage4_tournament || []).forEach((t) => {
        const oc = t.outcome === 'WIN' ? 'chip-emerald' : (t.outcome === 'TIE' ? 'chip-amber' : 'chip-rose');
        tb.appendChild(
          el('div', { className: 'tourn-row' },
            el('span', { textContent: t.anchor_label }),
            el('span', { className: 'chip ' + oc, textContent: t.outcome + ' (' + (t.candidate_delta >= 0 ? '+' : '') + t.candidate_delta + ')' })
          )
        );
      });
    }

    async function runSingle() {
      const resp = await fetch('/api/simulate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          page_key: $('pageKey').value,
          script: $('scriptInput').value,
          caption: $('captionInput').value,
          mp4_path: $('mp4Input').value.trim() || null,
        }),
      });
      renderScorecard(await resp.json());
    }

    async function runTournament() {
      const resp = await fetch('/api/compare', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          candidates: [
            { id: 'Take A (Ritual)', page_key: 'carlos', caption: $('takeA').value },
            { id: 'Take B (US Store)', page_key: 'carlos', caption: $('takeB').value },
            { id: 'Take C (Passive)', page_key: 'carlos', caption: $('takeC').value },
          ],
        }),
      });
      const d = await resp.json();
      const box = $('tournResult');
      clear(box);
      (d.ranked || []).forEach((r, idx) => {
        box.appendChild(
          el('div', { className: 'bt-row' },
            el('strong', { textContent: '#' + (idx + 1) + ' ' + r.candidate_id }),
            el('span', { className: 'chip ' + verdictCls(r.verdict), textContent: r.verdict + ' · Score ' + r.composite_score + ' · CmtIdx ' + r.comment_intent_index + ' · MX Risk ' + r.mexico_spillover_risk_pct + '%' })
          )
        );
      });
    }

    async function loadBacktest() {
      const d = await fetch('/api/backtest').then((r) => r.json());
      const badge = $('calBadge');
      badge.textContent = 'Spearman ρ = ' + d.spearman_rho + (d.calibration_gate_passed ? ' · GATE PASS' : ' · CALIBRATING');
      badge.className = 'chip ' + (d.calibration_gate_passed ? 'chip-emerald' : 'chip-amber');
      $('btSummaryChip').textContent = d.reels_evaluated + ' live Reels · ρ = ' + d.spearman_rho;

      const bk = $('btKpis');
      clear(bk);
      [
        ['Spearman ρ', String(d.spearman_rho), 'var(--emerald)'],
        ['Reels Tested', String(d.reels_evaluated), 'var(--cyan)'],
        ['Anchor Law', d.anchor_law_ok ? 'PASS' : 'FAIL', d.anchor_law_ok ? 'var(--emerald)' : 'var(--rose)'],
        ['Calibration Gate', d.calibration_gate_passed ? 'PASS (>=0.60)' : 'FAIL', d.calibration_gate_passed ? 'var(--emerald)' : 'var(--rose)'],
      ].forEach(([k, v, c]) => bk.appendChild(el('div', { className: 'kpi' }, el('div', { className: 'k', textContent: k }), el('div', { className: 'v', style: { color: c }, textContent: v }))));

      const br = $('btRows');
      clear(br);
      (d.rows || []).forEach((r) => {
        br.appendChild(
          el('div', { className: 'bt-row' },
            el('span', { textContent: r.page_key.toUpperCase() + ' · ' + r.views + 'v · ' + r.caption }),
            el('span', { className: 'chip ' + verdictCls(r.verdict), textContent: 'Real ' + r.actual_rate_pct + '% · PredIdx ' + r.pred_comment_index + ' · MX ' + r.mexico_risk_pct + '%' })
          )
        );
      });
    }

    document.querySelectorAll('#tablist [role="tab"]').forEach((b) => b.addEventListener('click', () => selectTab(b.dataset.tab)));
    document.querySelectorAll('[data-preset]').forEach((b) => {
      b.addEventListener('click', () => {
        const p = PRESETS[b.dataset.preset];
        $('pageKey').value = p.page;
        $('scriptInput').value = p.script;
        $('captionInput').value = p.caption;
        runSingle();
      });
    });
    $('runSimBtn').addEventListener('click', runSingle);
    $('runTournBtn').addEventListener('click', runTournament);

    // Boot with Gold Anchor + Backtest
    $('pageKey').value = PRESETS.gold.page;
    $('scriptInput').value = PRESETS.gold.script;
    $('captionInput').value = PRESETS.gold.caption;
    runSingle();
    runTournament();
    loadBacktest();
  })();
  </script>
</body>
</html>
"""


class StudioHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args) -> None:
        return

    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path in ("/", "/simulator", "/simulator/"):
            self._send(200, HTML_PAGE.encode("utf-8"), "text/html; charset=utf-8")
            return
        if path == "/api/backtest":
            data = sim.run_empirical_backtest(DEFAULT_BACKTEST_FILE) if DEFAULT_BACKTEST_FILE.is_file() else {"ok": False, "error": "telemetry file missing"}
            self._send(200, json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json")
            return
        self._send(404, b'{"error":"not_found"}', "application/json")

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n).decode("utf-8")) if n > 0 else {}
        if path == "/api/simulate":
            res = sim.simulate_reel(
                caption=str(body.get("caption") or ""),
                script=str(body.get("script") or ""),
                page_key=str(body.get("page_key") or "sofia"),
                mp4_path=body.get("mp4_path") or None,
            )
            self._send(200, json.dumps(res, ensure_ascii=False).encode("utf-8"), "application/json")
            return
        if path == "/api/compare":
            res = sim.compare_takes(list(body.get("candidates") or []))
            self._send(200, json.dumps(res, ensure_ascii=False).encode("utf-8"), "application/json")
            return
        self._send(404, b'{"error":"not_found"}', "application/json")


if __name__ == "__main__":
    if "--check" in sys.argv:
        bt = sim.run_empirical_backtest(DEFAULT_BACKTEST_FILE)
        print("STUDIO_CHECK_OK rho=", bt["spearman_rho"], "gate=", bt["calibration_gate_passed"])
        sys.exit(0)
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8790
    srv = ThreadingHTTPServer(("0.0.0.0", port), StudioHandler)
    print(f"Pre-Publish Simulator Studio listening on http://0.0.0.0:{port}/simulator", flush=True)
    srv.serve_forever()
