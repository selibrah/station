/* Station Node Control — Live Block 1 Client (Mobile-First Easy Peek + Full Control) */
(() => {
  if (!('switch' in HTMLInputElement.prototype)) {
    document.documentElement.classList.add('no-native-switch');
  }

  // Light-dismiss fallback for <dialog closedby="any">
  if (!('closedBy' in HTMLDialogElement.prototype)) {
    const isOutside = (e, dlg) => {
      const r = dlg.getBoundingClientRect();
      return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
    };
    for (const dlg of document.querySelectorAll('dialog[closedby="any"]')) {
      let downOut = false;
      dlg.addEventListener('pointerdown', (e) => { downOut = isOutside(e, dlg); });
      dlg.addEventListener('pointerup', (e) => { if (downOut && isOutside(e, dlg)) dlg.close(); });
    }
  }

  let latestRuntime = null;
  let latestSetup = null;
  let latestBlock2 = null;
  let latestBlock3 = null;
  let latestBlock4 = null;
  let latestBlock5 = null;
  let latestBlock6 = null;
  let latestBlock7 = null;
  let latestBlock8 = null;
  let latestBlock9 = null;
  let latestBlock10 = null;
  let latestBlock11 = null;
  let latestBlock12 = null;
  let latestProfilesOverview = null;
  let profilesOverviewInFlight = false;
  let b11ProvisionInitialized = false;
  let b12Window = '7d';
  let b12PackFmt = 'md';
  let b12ActionOnly = false;
  let b8Scope = 'all';
  let b6PreviewBeats = [];
  let b5FilterMode = 'all';
  let activeCharacter = 'all';
  let lastGeneratedDnaHook = null;
  let b0TunnelDirty = false;
  let b0FbActionMsg = null;
  let b0FlowActionMsg = null;
  let b0ActivateActionMsg = null;
  let activeBlock = 1;
  let activeWorkspace = 'today';
  let currentMode = 'peek';
  let pendingConfirmAction = null;
  let confirmInFlight = false;
  let pollTimer = null;
  let inFlight = false;
  let latestTodayBrief = null;
  let latestAlertsConfig = null;
  let todayCountdownTimer = null;
  let profileDeepDiveState = { pageKey: '', data: null, sortBy: 'views', search: '', selectedVideo: null };
  let buyerCrmState = { actor: '', pageKey: '', data: null };
  let inboxSearchState = { q: '', channel: 'all', items: [], loading: false };
  const blockInFlight = new Map();
  const engExpandedTraces = new Map();

  function formatBatteryTemp(temp) {
    if (temp == null || temp === '') return 'N/A';
    const s = String(temp).trim();
    if (!s || /^(none|null|undefined|nan)$/i.test(s)) return 'N/A';
    return `${s}°C`;
  }

  function stripNoneTemp(str) {
    return String(str || '')
      .replace(/\s*\((?:None|null|undefined)°C\)/gi, '')
      .replace(/\b(?:None|null|undefined)°C\b/gi, 'N/A');
  }

  function renderSvgTrendChart(container, points, opts = {}) {
    if (!container) return;
    container.replaceChildren();
    const list = Array.isArray(points) ? points.filter((p) => p && typeof p === 'object') : [];
    if (!list.length) {
      container.appendChild(safeEl('div', {
        className: 'mono',
        style: { fontSize: '12px', color: 'var(--ink-muted)', padding: '16px 8px', textAlign: 'center' },
        textContent: opts.emptyText || 'No trend data synced yet.',
      }));
      return;
    }

    const valKey = opts.valueKey || 'value';
    const labelKey = opts.labelKey || 'label';
    const pickVal = (p) => Number(p[valKey] ?? p.sales_usd ?? p.views ?? p.clicks ?? p.y ?? 0) || 0;
    const pickLbl = (p, idx) => String(p[labelKey] ?? p.date ?? p.day ?? p.time ?? `#${idx + 1}`);

    const vals = list.map(pickVal);
    const maxV = Math.max(...vals, 1);
    const minV = Math.min(...vals, 0);
    const span = Math.max(maxV - minV, 1);

    const W = 520;
    const H = 136;
    const padL = 12;
    const padR = 12;
    const padT = 14;
    const padB = 24;
    const innerW = W - padL - padR;
    const innerH = H - padT - padB;

    const coords = list.map((p, i) => {
      const x = list.length === 1 ? padL + innerW / 2 : padL + (i / (list.length - 1)) * innerW;
      const v = pickVal(p);
      const y = padT + innerH - ((v - minV) / span) * innerH;
      return { x: Number(x.toFixed(1)), y: Number(y.toFixed(1)), v, lbl: pickLbl(p, i) };
    });

    const ns = 'http://www.w3.org/2000/svg';
    const svg = document.createElementNS(ns, 'svg');
    svg.setAttribute('viewBox', `0 0 ${W} ${H}`);
    svg.setAttribute('width', '100%');
    svg.setAttribute('height', String(opts.height || 136));
    svg.setAttribute('role', 'img');
    svg.setAttribute('aria-label', opts.ariaLabel || 'Performance trend chart');
    svg.style.display = 'block';
    svg.style.overflow = 'visible';

    const gradId = 'snc-grad-' + Math.random().toString(36).slice(2, 8);
    const defs = document.createElementNS(ns, 'defs');
    const grad = document.createElementNS(ns, 'linearGradient');
    grad.setAttribute('id', gradId);
    grad.setAttribute('x1', '0');
    grad.setAttribute('y1', '0');
    grad.setAttribute('x2', '0');
    grad.setAttribute('y2', '1');
    const s1 = document.createElementNS(ns, 'stop');
    s1.setAttribute('offset', '0%');
    s1.setAttribute('stop-color', opts.color || 'var(--accent, #22d3ee)');
    s1.setAttribute('stop-opacity', '0.32');
    const s2 = document.createElementNS(ns, 'stop');
    s2.setAttribute('offset', '100%');
    s2.setAttribute('stop-color', opts.color || 'var(--accent, #22d3ee)');
    s2.setAttribute('stop-opacity', '0.02');
    grad.append(s1, s2);
    defs.appendChild(grad);
    svg.appendChild(defs);

    const gridLine = document.createElementNS(ns, 'line');
    gridLine.setAttribute('x1', String(padL));
    gridLine.setAttribute('x2', String(W - padR));
    gridLine.setAttribute('y1', String(padT + innerH));
    gridLine.setAttribute('y2', String(padT + innerH));
    gridLine.setAttribute('stroke', 'currentColor');
    gridLine.setAttribute('stroke-opacity', '0.12');
    svg.appendChild(gridLine);

    const linePath = coords.map((c, idx) => `${idx === 0 ? 'M' : 'L'}${c.x},${c.y}`).join(' ');
    const areaPath = `${linePath} L${coords[coords.length - 1].x},${padT + innerH} L${coords[0].x},${padT + innerH} Z`;

    const areaEl = document.createElementNS(ns, 'path');
    areaEl.setAttribute('d', areaPath);
    areaEl.setAttribute('fill', `url(#${gradId})`);
    svg.appendChild(areaEl);

    const pathEl = document.createElementNS(ns, 'path');
    pathEl.setAttribute('d', linePath);
    pathEl.setAttribute('fill', 'none');
    pathEl.setAttribute('stroke', opts.color || 'var(--accent, #22d3ee)');
    pathEl.setAttribute('stroke-width', '2.4');
    pathEl.setAttribute('stroke-linecap', 'round');
    pathEl.setAttribute('stroke-linejoin', 'round');
    svg.appendChild(pathEl);

    for (const c of coords) {
      const dot = document.createElementNS(ns, 'circle');
      dot.setAttribute('cx', String(c.x));
      dot.setAttribute('cy', String(c.y));
      dot.setAttribute('r', coords.length > 20 ? '2.5' : '3.6');
      dot.setAttribute('fill', opts.color || 'var(--accent, #22d3ee)');
      const title = document.createElementNS(ns, 'title');
      title.textContent = `${c.lbl}: ${opts.prefix || ''}${c.v.toLocaleString()}${opts.suffix || ''}`;
      dot.appendChild(title);
      svg.appendChild(dot);
    }

    const firstLbl = document.createElementNS(ns, 'text');
    firstLbl.setAttribute('x', String(padL));
    firstLbl.setAttribute('y', String(H - 6));
    firstLbl.setAttribute('font-size', '10');
    firstLbl.setAttribute('fill', 'currentColor');
    firstLbl.setAttribute('opacity', '0.6');
    firstLbl.textContent = coords[0].lbl;
    svg.appendChild(firstLbl);

    const lastLbl = document.createElementNS(ns, 'text');
    lastLbl.setAttribute('x', String(W - padR));
    lastLbl.setAttribute('y', String(H - 6));
    lastLbl.setAttribute('text-anchor', 'end');
    lastLbl.setAttribute('font-size', '10');
    lastLbl.setAttribute('fill', 'currentColor');
    lastLbl.setAttribute('opacity', '0.6');
    lastLbl.textContent = `${coords[coords.length - 1].lbl} (${opts.prefix || ''}${coords[coords.length - 1].v.toLocaleString()}${opts.suffix || ''})`;
    svg.appendChild(lastLbl);

    container.appendChild(svg);
  }

  async function withBtnLock(btn, fn) {
    if (!btn || btn.disabled) return;
    btn.disabled = true;
    try {
      return await fn(btn);
    } finally {
      btn.disabled = false;
    }
  }

  async function runWithInFlight(key, fn) {
    if (blockInFlight.get(key)) return;
    blockInFlight.set(key, true);
    try {
      return await fn();
    } finally {
      blockInFlight.delete(key);
    }
  }

  function updateContainerWithSig(el, sig, renderFn) {
    if (!el || hasActiveFormFocus(el)) return false;
    if (el.dataset.sig === sig) return false;
    const prevScroll = el.scrollTop;
    el.dataset.sig = sig;
    renderFn(el);
    if (prevScroll > 0) el.scrollTop = prevScroll;
    return true;
  }

  const PERSONA_META = {
    sofia: { key: 'sofia', label: 'Sofía', fullName: 'Sofía Bienestar', accent: 'sofia' },
    carlos: { key: 'carlos', label: 'Carlos', fullName: 'Carlos Rutina Real', accent: 'carlos' },
    lupita: { key: 'lupita', label: 'Doña Lupita', fullName: 'Doña Lupita Sin Filtro', accent: 'lupita' },
    maya: { key: 'maya', label: 'Maya', fullName: 'Maya', accent: 'maya' },
    elena: { key: 'elena', label: 'Elena', fullName: 'Elena En Turno', accent: 'sofia' },
    hector: { key: 'hector', label: 'Héctor', fullName: 'Héctor En Ruta', accent: 'carlos' },
    marisol: { key: 'marisol', label: 'Marisol', fullName: 'Marisol Al Día', accent: 'lupita' },
  };

  // ---- WORKSTREAM D: DEEP PER-ACCOUNT ENGAGEMENT MONITOR STATE & RENDERING ----
  const ENG_ACCOUNT_ORDER = ['sofia', 'carlos', 'lupita'];
  const ENG_ACCOUNT_META = {
    sofia: { key: 'sofia', short: 'Sofía', fullName: 'Sofía Bienestar' },
    carlos: { key: 'carlos', short: 'Carlos', fullName: 'Carlos Rutina Real' },
    lupita: { key: 'lupita', short: 'Doña Lupita', fullName: 'Doña Lupita Sin Filtro' },
  };
  const engState = {
    b3: { pageKey: 'all', subtab: 'waiting', overview: null, loading: false, error: '', inFlight: false },
    b4: { pageKey: 'all', subtab: 'waiting', overview: null, loading: false, error: '', inFlight: false },
  };
  let activeB3DraftPageKey = '';
  let activeB4DraftPageKey = '';

  try {
    for (const blk of ['b3', 'b4']) {
      const spk = localStorage.getItem(`snc_${blk}_eng_page`);
      if (spk && ['all', 'sofia', 'carlos', 'lupita'].includes(spk)) engState[blk].pageKey = spk;
      const stb = localStorage.getItem(`snc_${blk}_eng_tab`);
      if (stb && ['waiting', 'replied', 'effort', 'locked'].includes(stb)) engState[blk].subtab = stb;
    }
  } catch (_) {}

  function getEngPageKey(blockKey) {
    return engState[blockKey]?.pageKey || 'all';
  }

  function engChannelsForBlock(blockKey) {
    return blockKey === 'b3' ? ['direct_dm'] : ['public_comment', 'c2dm'];
  }

  function engAccountFullName(pageKey, perAccountList = []) {
    const k = String(pageKey || '').toLowerCase();
    const hit = (perAccountList || []).find((a) => String(a.page_key || '').toLowerCase() === k);
    if (hit?.page_name) return hit.page_name;
    return ENG_ACCOUNT_META[k]?.fullName || pageKey || 'Unknown';
  }

  function engAccountShort(pageKey) {
    const k = String(pageKey || '').toLowerCase();
    return ENG_ACCOUNT_META[k]?.short || pageKey || 'Fleet';
  }

  function createEngAccountBadge(pageKey, labelOverride = '') {
    const k = ENG_ACCOUNT_META[String(pageKey || '').toLowerCase()] ? String(pageKey).toLowerCase() : 'sofia';
    return safeEl(
      'span',
      { className: `eng-acct-badge eng-acct-badge--${k}` },
      safeEl('span', { className: `eng-dot eng-dot--${k}`, 'aria-hidden': 'true' }),
      labelOverride || engAccountShort(k)
    );
  }

  function formatEngTime(ts) {
    const raw = Number(ts);
    if (!Number.isFinite(raw) || raw <= 0) return '—';
    const ms = raw > 1e12 ? raw : raw * 1000;
    const d = new Date(ms);
    if (Number.isNaN(d.getTime())) return '—';
    const diffSec = Math.max(0, Math.floor((Date.now() - ms) / 1000));
    const ago = diffSec < 60 ? `${diffSec}s ago` : diffSec < 3600 ? `${Math.floor(diffSec / 60)}m ago` : diffSec < 86400 ? `${Math.floor(diffSec / 3600)}h ago` : `${Math.floor(diffSec / 86400)}d ago`;
    const clock = d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    return `${ago} · ${clock}`;
  }

  function engChannelLabel(channel, confirmed = false) {
    if (channel === 'direct_dm') return confirmed ? 'DM ✅' : 'DM';
    if (channel === 'public_comment') return confirmed ? 'Public ✅' : 'Public';
    if (channel === 'c2dm') return confirmed ? 'C2DM ✅' : 'C2DM';
    return String(channel || 'Channel');
  }

  function explainSkipReasonClient(rawReason = '', status = '') {
    const raw = String(rawReason || '').trim();
    const low = raw.toLowerCase();
    const st = String(status || '').trim().toLowerCase();
    if (low.includes("no 'send message'") || low.includes('no send message')) {
      return {
        badge: '🔒 Meta Privacy / No DM Button',
        explanation: "Facebook did not show a 'Send message' button on this comment (user restricts DMs or Meta's 7-day window expired).",
        explanation_ar: "فيسبوك ما عطاش زر 'Send message' على هاد الكومونطير (المستخدم ساد الميساجات أو فاتت 7 أيام).",
        raw,
      };
    }
    if (low.includes('already sent') || low.includes('already replied') || low.includes('24h dedup') || low.includes('duplicate') || (low.includes('replied') && st === 'skipped')) {
      return {
        badge: '🛡️ Anti-Duplicate Protection',
        explanation: 'Already answered on this thread/channel — skipped automatically so the bot never double-replies or spams the buyer.',
        explanation_ar: 'ديجا تجاوب عليه فهاد الثريد — تـ skipـا أوتوماتيكياً باش البوت ما يعاودش يصيفط نفس الميساج جوج مرات.',
        raw,
      };
    }
    if (low.includes('our page') || low.includes('own reply') || low.includes('page already') || low.includes('you:') || low.includes('waiting for buyer')) {
      return {
        badge: '↩️ Waiting on Buyer',
        explanation: 'Our page already sent the last message in this DM thread — waiting for the customer to reply before sending again.',
        explanation_ar: 'الصفحة ديالنا هي اللي صيفطات آخر ميساج فهاد الـ DM — كنتسناو الكليان يرد عاد نجاوبوه.',
        raw,
      };
    }
    if (low.includes('interrupted') || low.includes('could not confirm') || low.includes('ambiguous') || st === 'unconfirmed_locked') {
      return {
        badge: '⏸️ Unconfirmed Send (Fail-Closed)',
        explanation: 'Facebook lagged right after tapping Send. Locked safely so the bot never risks a duplicate DM — check Meta once and tap Mark Confirmed or Unlock.',
        explanation_ar: 'فيسبوك تعطل مورا زر Send. البوت قفلو بـ أمان باش ما يدوبلش الميساج — شوف Meta مرة وحدة وكليكي Mark Confirmed أو Unlock.',
        raw,
      };
    }
    if (low.includes('placeholder only') || low.includes('did not receive text') || low.includes('paste')) {
      return {
        badge: '⚠️ Safe Abort Before Send',
        explanation: "Text paste into Brave's reply box wasn't confirmed, so the bot aborted cleanly before tapping Send (zero broken messages sent).",
        explanation_ar: 'ما تأكدش البوت باللي النص تلصق مزيان فـ Brave، داكشي علاش وقف قبل ما يضغط Send.',
        raw,
      };
    }
    if (low.includes('sleep') || low.includes('circadian')) {
      return {
        badge: '🌙 US Night Sleep Window',
        explanation: 'Deferred during 01:00–07:00 EST anti-ban sleep hours; resumes automatically at 07:00 EST (13:00 Morocco).',
        explanation_ar: 'تأجل حيت داخلين فـ نافذة النوم المضاد للحظر (01:00–07:00 EST) وكيرجع مع 13:00 بتوقيت المغرب.',
        raw,
      };
    }
    if (low.includes('rate') || low.includes('cap') || low.includes('limit') || low.includes('quota')) {
      return {
        badge: '⏱️ Anti-Ban Quota Cap',
        explanation: 'Safe hourly or daily sending cap reached — queued safely for the next window.',
        explanation_ar: 'وصل للحد الآمن ديال الساعة/اليوم باش ما يكونش حظر.',
        raw,
      };
    }
    if (low.includes('operator') || low.includes('ignore') || low.includes('lock_never') || st === 'locked_never') {
      return {
        badge: '✋ Skipped by Operator',
        explanation: 'Manually skipped or marked Ignore Forever from the dashboard.',
        explanation_ar: 'تحيّد يدوياً من الداشبورد.',
        raw,
      };
    }
    if (low.includes('low') || low.includes('casual') || low.includes('non-buy') || low.includes('spam') || low.includes('gracias') || low.includes('thanks')) {
      return {
        badge: '🎯 Low Buying Intent',
        explanation: 'Casual reaction or non-buying message — skipped to save hourly anti-ban quota for hot buyers.',
        explanation_ar: 'رسالة عادية بلا نية شراء واضحة — تـ skipـات باش نحافظو على الكوطا للكليان الجاهزين للشراء.',
        raw,
      };
    }
    if (low.includes('buying/product intent') && st === 'skipped') {
      return {
        badge: '🛡️ Already Handled / Own Reply',
        explanation: 'Detected our own page reply or an already-handled comment — skipped to prevent replying to ourselves.',
        explanation_ar: 'هاد النص راه رد صفحتنا أو كومونطير ديجا تعالج — تـ skipـا باش ما نجاوبوش على راسنا.',
        raw,
      };
    }
    return {
      badge: 'ℹ️ Why Skipped',
      explanation: raw || 'Skipped automatically during inbox triage (already handled or no active buyer question).',
      explanation_ar: raw ? `السبب المسجّل: ${raw}` : 'تـ skipـا أوتوماتيكياً حيت ما كاينش سؤال جديد أو ديجا تجاوب عليه.',
      raw,
    };
  }

  function renderSkipReasonBox(item, opts = {}) {
    if (!item) return null;
    const info = (item.skip_explanation && typeof item.skip_explanation === 'object')
      ? item.skip_explanation
      : explainSkipReasonClient(item.reason || item.skip_reason || '', item.status || (item.needs_reply === false ? 'skipped' : ''));
    return safeEl(
      'div',
      { className: 'eng-skip-why', role: 'note' },
      safeEl(
        'div',
        { className: 'eng-skip-why-head' },
        safeEl('span', { className: 'state-chip warn', textContent: info.badge || 'Why Skipped' }),
        info.raw && info.raw !== info.explanation
          ? safeEl('span', { className: 'eng-skip-why-raw mono', textContent: `(${info.raw})` })
          : null
      ),
      safeEl('p', { className: 'eng-skip-why-en', textContent: info.explanation }),
      !opts.compact && info.explanation_ar
        ? safeEl('p', { className: 'eng-skip-why-ar', dir: 'rtl', lang: 'ar', textContent: info.explanation_ar })
        : null
    );
  }

  function engOutcomeChipClass(outcome) {
    const s = String(outcome || '').toLowerCase();
    if (s === 'replied' || s === 'sent' || s === 'ok') return 'ok';
    if (s.includes('locked') || s.includes('warn') || s === 'skipped' || s === 'waiting') return 'warn';
    if (s.includes('fail') || s.includes('error') || s.includes('blocked')) return 'fault';
    return '';
  }

  function renderEngStepsChain(steps = []) {
    if (!Array.isArray(steps) || !steps.length) return null;
    const row = safeEl('div', { className: 'eng-steps-row' });
    const notes = [];
    steps.forEach((st, idx) => {
      if (idx > 0) row.appendChild(safeEl('span', { className: 'eng-step-arrow', textContent: '→', 'aria-hidden': 'true' }));
      const name = String(st.step || 'step').toUpperCase();
      const ok = Boolean(st.ok);
      const msTxt = st.ms != null ? ` ${Math.round(Number(st.ms))}ms` : '';
      row.appendChild(
        safeEl(
          'span',
          {
            className: `eng-step-pill ${ok ? 'ok' : 'fail'}`,
            title: st.note ? `${name}: ${st.note}` : name,
            textContent: `${name} ${ok ? '✓' : '✕'}${msTxt}`,
          }
        )
      );
      if (st.note) notes.push(`${name}: ${st.note}`);
    });
    const wrap = safeEl('div', { style: { display: 'flex', flexDirection: 'column', gap: '6px' } }, row);
    if (notes.length) {
      wrap.appendChild(safeEl('div', { className: 'eng-trace-notes', textContent: notes.join(' · ') }));
    }
    return wrap;
  }

  async function refreshEngagementOverview(blockKey, silent = true) {
    const st = engState[blockKey];
    if (!st || st.inFlight) return;
    st.inFlight = true;
    if (!st.overview) {
      st.loading = true;
      renderEngagementMonitor(blockKey);
    }
    const pk = st.pageKey || 'all';
    const chParam = blockKey === 'b3' ? 'direct_dm' : 'all';
    try {
      const data = await api(
        'GET',
        `api/v1/engagement/overview?page_key=${encodeURIComponent(pk)}&channel=${encodeURIComponent(chParam)}&queue=all&limit=60`
      );
      st.overview = data;
      st.error = '';
    } catch (err) {
      if (err.message !== 'AUTH_REQUIRED') {
        st.error = err.message || 'Unavailable';
        if (!silent) notify(`Monitor refresh error: ${err.message}`);
      }
    } finally {
      st.loading = false;
      st.inFlight = false;
      renderEngagementMonitor(blockKey);
      updateCharBarUI();
    }
  }

  async function toggleEngagementPagePause(blockKey, pageKey, nextPaused, btnEl) {
    if (btnEl) btnEl.disabled = true;
    const blockParam = blockKey === 'b3' ? 'dm' : 'comments';
    try {
      await api('POST', 'api/v1/engagement/page-pause', {
        page_key: pageKey,
        block: blockParam,
        paused: Boolean(nextPaused),
      });
      notify(`${engAccountShort(pageKey)} ${blockKey === 'b3' ? 'DMs' : 'Comments'} ${nextPaused ? 'PAUSED' : 'ACTIVE'}`);
      await refreshEngagementOverview(blockKey, true);
      if (blockKey === 'b3') refreshBlock3(true);
      else refreshBlock4(true);
    } catch (err) {
      if (err.message !== 'AUTH_REQUIRED') notify(`Page pause failed: ${err.message}`);
    } finally {
      if (btnEl) btnEl.disabled = false;
    }
  }

  async function runEngagementItemAction(blockKey, itemId, action, reason, btnEl) {
    if (btnEl) btnEl.disabled = true;
    try {
      await api('POST', 'api/v1/engagement/item-action', {
        item_id: Number(itemId),
        action,
        reason: reason || '',
      });
      const labels = {
        lock_never: 'Item skipped permanently',
        unlock: 'Item unlocked for retry',
        mark_confirmed: 'Item marked confirmed ✅',
      };
      notify(labels[action] || 'Item updated');
      await refreshEngagementOverview(blockKey, true);
    } catch (err) {
      if (err.message !== 'AUTH_REQUIRED') notify(`Action failed: ${err.message}`);
    } finally {
      if (btnEl) btnEl.disabled = false;
    }
  }

  function setEngagementPageKey(blockKey, pageKey) {
    const clean = ['all', 'sofia', 'carlos', 'lupita'].includes(pageKey) ? pageKey : 'all';
    setActiveCharacter(clean);
    if (blockKey === 'b3') refreshBlock3(true);
    else refreshBlock4(true);
  }

  function setEngagementSubtab(blockKey, subtab) {
    const clean = ['waiting', 'replied', 'skipped', 'effort', 'locked'].includes(subtab) ? subtab : 'waiting';
    engState[blockKey].subtab = clean;
    try { localStorage.setItem(`snc_${blockKey}_eng_tab`, clean); } catch (_) {}
    renderEngagementMonitor(blockKey);
  }

  function renderEngagementMonitor(blockKey) {
    const st = engState[blockKey];
    if (!st) return;
    const ov = st.overview || null;
    const perAccountRaw = Array.isArray(ov?.per_account) ? ov.per_account : [];
    const perAccountMap = new Map();
    for (const acc of perAccountRaw) {
      const k = String(acc.page_key || '').toLowerCase();
      if (k) perAccountMap.set(k, acc);
    }
    const orderedAccounts = [];
    for (const k of ENG_ACCOUNT_ORDER) {
      if (perAccountMap.has(k)) orderedAccounts.push(perAccountMap.get(k));
    }
    for (const acc of perAccountRaw) {
      const k = String(acc.page_key || '').toLowerCase();
      if (!ENG_ACCOUNT_ORDER.includes(k)) orderedAccounts.push(acc);
    }

    // 1. Sync Scope Bar Pills (both Peek & Full Control)
    const waitByAcct = { all: 0, sofia: 0, carlos: 0, lupita: 0 };
    const lockedByAcct = { all: 0, sofia: 0, carlos: 0, lupita: 0 };
    for (const acc of orderedAccounts) {
      const k = String(acc.page_key || '').toLowerCase();
      const w = Number(blockKey === 'b3' ? acc.waiting_dm : acc.waiting_comment) || 0;
      const lk = Number(acc.locked_review_count) || 0;
      if (Object.hasOwn(waitByAcct, k)) waitByAcct[k] = w;
      if (Object.hasOwn(lockedByAcct, k)) lockedByAcct[k] = lk;
      waitByAcct.all += w;
      lockedByAcct.all += lk;
    }

    for (const barId of [`${blockKey}-peek-scope-bar`, `${blockKey}-scope-bar`]) {
      const bar = document.getElementById(barId);
      if (!bar) continue;
      bar.querySelectorAll('.eng-scope-pill[data-page-key]').forEach((btn) => {
        const pk = btn.dataset.pageKey;
        const active = pk === st.pageKey;
        btn.classList.toggle('active', active);
        btn.setAttribute('aria-pressed', String(active));
        const cntEl = btn.querySelector('[data-eng-wait]');
        if (cntEl && Object.hasOwn(waitByAcct, pk)) cntEl.textContent = String(waitByAcct[pk]);
        const warnEl = btn.querySelector('[data-eng-warn]');
        if (warnEl && Object.hasOwn(lockedByAcct, pk)) warnEl.hidden = !(lockedByAcct[pk] > 0);
      });
    }

    const peekReviewBtn = document.getElementById(`${blockKey}-peek-goto-locked`);
    const peekLockedNum = document.getElementById(`${blockKey}-peek-locked-num`);
    const activeLocked = st.pageKey === 'all' ? lockedByAcct.all : (lockedByAcct[st.pageKey] || 0);
    if (peekReviewBtn && peekLockedNum) {
      peekLockedNum.textContent = String(activeLocked);
      peekReviewBtn.hidden = !(activeLocked > 0);
    }

    const syncNote = document.getElementById(`${blockKey}-eng-sync-note`);
    if (syncNote) {
      if (st.error) syncNote.textContent = `Scope: ${engAccountShort(st.pageKey)} · Retry pending (${st.error})`;
      else if (st.loading) syncNote.textContent = `Loading ${engAccountShort(st.pageKey)}...`;
      else syncNote.textContent = `Scope: ${st.pageKey === 'all' ? 'All Fleet' : engAccountShort(st.pageKey)} · ${orderedAccounts.length} accounts`;
    }

    // 2. Per-Account Performance Strip (diffed by signature)
    const strip = document.getElementById(`${blockKey}-perf-strip`);
    if (strip) {
      const stripSig = `${st.pageKey}:${st.loading}:${st.error}:${orderedAccounts.map((a) => `${a.page_key}:${a.enabled}:${a.dm_paused}:${a.comments_paused}:${a.attempts_24h}:${a.replied_dm_24h}:${a.replied_comment_24h}:${a.replied_c2dm_24h}:${a.waiting_dm}:${a.waiting_comment}:${a.skipped_count}:${a.locked_review_count}`).join('|')}`;
      updateContainerWithSig(strip, stripSig, () => {
        strip.replaceChildren();
        if (!orderedAccounts.length) {
          strip.appendChild(
            safeEl('div', {
              className: 'eng-empty',
              textContent: st.loading
                ? 'Loading per-account performance comparison...'
                : st.error
                ? `Could not load per-account comparison (${st.error}).`
                : 'No account telemetry reported yet.',
            })
          );
          return;
        }
        for (const acc of orderedAccounts) {
          const k = String(acc.page_key || '').toLowerCase();
          const isSelected = st.pageKey === k;
          const isDimmed = st.pageKey !== 'all' && !isSelected;
          const isPaused = blockKey === 'b3' ? Boolean(acc.dm_paused) : Boolean(acc.comments_paused);
          const pausedLabel = blockKey === 'b3'
            ? (isPaused ? 'Resume DM' : 'Pause DM')
            : (isPaused ? 'Resume Comments' : 'Pause Comments');

          const statusChip = acc.enabled === false
            ? safeEl('span', { className: 'state-chip fault', textContent: 'Disabled' })
            : isPaused
            ? safeEl('span', { className: 'state-chip warn', textContent: 'Paused' })
            : safeEl('span', { className: 'state-chip ok', textContent: 'Active' });

          const card = safeEl(
            'article',
            {
              className: `eng-acct-card eng-acct-card--${k}${isSelected ? ' is-selected' : ''}${isDimmed ? ' is-dimmed' : ''}`,
            },
            safeEl(
              'div',
              { className: 'eng-acct-head' },
              safeEl(
                'button',
                {
                  type: 'button',
                  className: 'eng-acct-id-btn',
                  dataset: { engSelectPage: k, engBlock: blockKey },
                  title: `Filter ${blockKey.toUpperCase()} to ${acc.page_name || engAccountFullName(k)}`,
                },
                safeEl('span', { className: `eng-dot eng-dot--${k}`, 'aria-hidden': 'true' }),
                safeEl('span', { textContent: acc.page_name || engAccountFullName(k) })
              ),
              safeEl('button', {
                type: 'button',
                className: `btn btn-sm eng-acct-pause-btn${isPaused ? ' is-paused' : ''}`,
                dataset: { engPausePage: k, engPauseNext: isPaused ? '0' : '1', engBlock: blockKey },
                textContent: pausedLabel,
              })
            ),
            safeEl(
              'div',
              { className: 'eng-acct-sub' },
              statusChip,
              safeEl('span', { className: 'mono', textContent: `${acc.attempts_24h ?? 0} attempts/24h` })
            )
          );

          const metricsGrid = safeEl('div', { className: 'eng-acct-metrics' });
          const addMetric = (label, value, cls = '', titleText = '', targetTab = '') => {
            const cell = safeEl(
              'div',
              { className: `eng-metric-cell ${targetTab ? 'is-clickable' : ''}`.trim(), title: titleText || (targetTab ? `Open ${label} list` : undefined) },
              safeEl('span', { className: 'eng-metric-label', textContent: label }),
              safeEl('span', { className: `eng-metric-val ${cls}`.trim(), textContent: value })
            );
            if (targetTab) {
              cell.addEventListener('click', () => {
                engState[blockKey].pageKey = k;
                engState[blockKey].subtab = targetTab;
                renderEngagementView(blockKey);
              });
            }
            metricsGrid.appendChild(cell);
          };

          const replied24h = blockKey === 'b3'
            ? Number(acc.replied_dm_24h ?? acc.replied_total ?? 0)
            : Number((acc.replied_comment_24h ?? 0) + (acc.replied_c2dm_24h ?? 0));
          const waitingCnt = Number(blockKey === 'b3' ? acc.waiting_dm : acc.waiting_comment) || 0;
          const skippedCnt = Number(acc.skipped_count) || 0;
          const lockedCnt = Number(acc.locked_review_count) || 0;
          const respPct = acc.response_rate_pct != null ? `${Number(acc.response_rate_pct).toFixed(1)}%` : '—';
          const avgMs = acc.avg_latency_ms ? `${Math.round(Number(acc.avg_latency_ms))} ms` : '—';

          addMetric(
            'Replied (24h)',
            String(replied24h),
            replied24h > 0 ? 'is-ok' : '',
            blockKey === 'b4' ? `${acc.replied_comment_24h ?? 0} Public · ${acc.replied_c2dm_24h ?? 0} C2DM` : '',
            'replied'
          );
          addMetric('Waiting', String(waitingCnt), waitingCnt > 0 ? 'is-warn' : '', '', 'waiting');
          addMetric('Skipped', String(skippedCnt), skippedCnt > 0 ? 'is-warn' : '', 'Click to see WHY items were skipped', 'skipped');
          addMetric('Locked ⚠️', String(lockedCnt), lockedCnt > 0 ? 'is-fault' : '', '', 'locked');
          addMetric('Resp %', respPct);
          if (blockKey === 'b4') {
            const c2Pct = acc.c2dm_conv_pct != null ? `${Number(acc.c2dm_conv_pct).toFixed(1)}%` : '—';
            addMetric('C2DM Conv %', c2Pct);
          }
          addMetric('Avg ms', avgMs);

          card.appendChild(metricsGrid);
          strip.appendChild(card);
        }
      });
    }

    // 3. Filter Items & Effort Log for this block + active account pill
    const validChannels = engChannelsForBlock(blockKey);
    const matchesScope = (row) => {
      if (!row) return false;
      if (row.channel && !validChannels.includes(row.channel)) return false;
      if (st.pageKey !== 'all' && String(row.page_key || '').toLowerCase() !== st.pageKey) return false;
      return true;
    };

    const allItems = (ov?.items || []).filter(matchesScope);
    const waitingItems = allItems
      .filter((it) => it.status === 'waiting')
      .sort((a, b) => (Number(b.score) || 0) - (Number(a.score) || 0) || (Number(b.updated_ts) || 0) - (Number(a.updated_ts) || 0));
    const repliedItems = allItems
      .filter((it) => it.status === 'replied')
      .sort((a, b) => (Number(b.updated_ts) || 0) - (Number(a.updated_ts) || 0));
    const skippedItems = allItems
      .filter((it) => it.status === 'skipped')
      .sort((a, b) => (Number(b.updated_ts) || 0) - (Number(a.updated_ts) || 0));
    const lockedItems = allItems
      .filter((it) => it.status === 'unconfirmed_locked' || it.status === 'locked_never' || it.status === 'failed_before_send')
      .sort((a, b) => (Number(b.updated_ts) || 0) - (Number(a.updated_ts) || 0));
    const effortItems = (ov?.effort_log || [])
      .filter(matchesScope)
      .sort((a, b) => (Number(b.created_at) || 0) - (Number(a.created_at) || 0));

    // Update 5 Sub-Tabs state & badges
    const tabCounts = {
      waiting: waitingItems.length,
      replied: repliedItems.length,
      skipped: skippedItems.length,
      effort: effortItems.length,
      locked: lockedItems.length,
    };
    for (const tabKey of ['waiting', 'replied', 'skipped', 'effort', 'locked']) {
      const tabBtn = document.getElementById(`${blockKey}-tab-${tabKey}`);
      const cntEl = document.getElementById(`${blockKey}-cnt-${tabKey}`);
      const isAct = st.subtab === tabKey;
      if (tabBtn) {
        tabBtn.classList.toggle('active', isAct);
        tabBtn.setAttribute('aria-selected', String(isAct));
      }
      if (cntEl) {
        cntEl.textContent = String(tabCounts[tabKey]);
        if (tabKey === 'locked') cntEl.classList.toggle('has-alerts', lockedItems.length > 0);
      }
    }

    // 4. Render Active Sub-Tab Body (diffed + scroll-preserving + expandable item traces)
    const body = document.getElementById(`${blockKey}-eng-body`);
    if (!body) return;

    const renderTraceDrawer = (itemId) => {
      const trState = engExpandedTraces.get(String(itemId));
      if (!trState || !trState.open) return null;
      const box = safeEl('div', {
        className: 'eng-trace-drawer',
        style: { marginTop: '8px', paddingTop: '8px', borderTop: '1px dashed var(--border)', display: 'flex', flexDirection: 'column', gap: '6px' },
      });
      if (trState.loading) {
        box.appendChild(safeEl('div', { className: 'mono', style: { fontSize: '11.5px', color: 'var(--ink-muted)' }, textContent: 'Loading full retry trace...' }));
        return box;
      }
      if (trState.error) {
        box.appendChild(safeEl('div', { className: 'mono', style: { fontSize: '11.5px', color: 'var(--fault)' }, textContent: `Trace error: ${trState.error}` }));
        return box;
      }
      const traces = Array.isArray(trState.traces) ? trState.traces : [];
      if (!traces.length) {
        box.appendChild(safeEl('div', { className: 'mono', style: { fontSize: '11.5px', color: 'var(--ink-muted)' }, textContent: 'No attempt traces recorded for this item yet.' }));
        return box;
      }
      for (const tr of traces) {
        const outLvl = engOutcomeChipClass(tr.outcome);
        box.appendChild(
          safeEl(
            'div',
            { style: { padding: '6px 8px', borderRadius: '6px', background: 'var(--bg-subtle, rgba(255,255,255,0.03))', border: '1px solid var(--border)' } },
            safeEl(
              'div',
              { style: { display: 'flex', flexWrap: 'wrap', gap: '6px', alignItems: 'center', justifyContent: 'space-between', marginBottom: '4px' } },
              safeEl(
                'div',
                { style: { display: 'flex', flexWrap: 'wrap', gap: '6px', alignItems: 'center' } },
                safeEl('span', { className: `state-chip ${outLvl}`.trim(), textContent: String(tr.outcome || 'attempt') }),
                tr.trigger ? safeEl('span', { className: 'state-chip', textContent: String(tr.trigger).toUpperCase() }) : null,
                tr.error_code ? safeEl('span', { className: 'state-chip fault', textContent: tr.error_code }) : null
              ),
              safeEl('span', { className: 'mono', style: { fontSize: '11px', color: 'var(--ink-muted)' }, textContent: `${tr.total_ms != null ? `${Math.round(Number(tr.total_ms))} ms · ` : ''}${formatEngTime(tr.created_at)}` })
            ),
            renderEngStepsChain(tr.steps)
          )
        );
      }
      return box;
    };

    const traceButtonFor = (itemId) => {
      if (itemId == null || itemId === '') return null;
      const trState = engExpandedTraces.get(String(itemId));
      const isOpen = Boolean(trState?.open);
      return safeEl('button', {
        type: 'button',
        className: `btn btn-sm${isOpen ? ' btn-primary' : ''}`,
        dataset: { engTrace: '1', engBlock: blockKey, itemId: String(itemId) },
        textContent: isOpen ? 'Hide Trace' : 'Trace',
      });
    };

    const activeListForSig =
      st.subtab === 'waiting' ? waitingItems.map((x) => `${x.id}:${x.updated_ts}:${x.score}:${x.status}:${engExpandedTraces.get(String(x.id))?.open ? (engExpandedTraces.get(String(x.id))?.loading ? 'L' : (engExpandedTraces.get(String(x.id))?.traces?.length ?? 0)) : 'C'}`)
      : st.subtab === 'replied' ? repliedItems.map((x) => `${x.id}:${x.updated_ts}:${x.outbound_text?.length || 0}:${engExpandedTraces.get(String(x.id))?.open ? (engExpandedTraces.get(String(x.id))?.loading ? 'L' : (engExpandedTraces.get(String(x.id))?.traces?.length ?? 0)) : 'C'}`)
      : st.subtab === 'effort' ? effortItems.map((x) => `${x.id}:${x.created_at}:${x.outcome}:${x.error_code || ''}`)
      : lockedItems.map((x) => `${x.id}:${x.updated_ts}:${x.status}:${x.attempt_count}:${engExpandedTraces.get(String(x.id))?.open ? (engExpandedTraces.get(String(x.id))?.loading ? 'L' : (engExpandedTraces.get(String(x.id))?.traces?.length ?? 0)) : 'C'}`);
    const bodySig = `${Boolean(ov)}:${st.loading}:${st.error}:${st.pageKey}:${st.subtab}:${activeListForSig.join('|')}`;

    updateContainerWithSig(body, bodySig, () => {
      body.replaceChildren();

      if (!ov && st.loading) {
        body.appendChild(safeEl('div', { className: 'eng-empty', textContent: 'Loading live engagement telemetry...' }));
        return;
      }
      if (!ov && st.error) {
        body.appendChild(safeEl('div', { className: 'eng-empty', textContent: `Overview unavailable (${st.error}). Will retry on next refresh.` }));
        return;
      }

      if (st.subtab === 'waiting') {
        if (!waitingItems.length) {
          body.appendChild(safeEl('div', { className: 'eng-empty', textContent: `No waiting / unanswered items${st.pageKey !== 'all' ? ` for ${engAccountShort(st.pageKey)}` : ''}.` }));
          return;
        }
        const list = safeEl('div', { className: 'eng-cards-list' });
        for (const it of waitingItems) {
          const tierLvl = it.tier === 'hot' ? 'warn' : 'ok';
          const card = safeEl(
            'article',
            { className: 'eng-item-card' },
            safeEl(
              'div',
              { className: 'eng-item-top' },
              safeEl(
                'div',
                { className: 'eng-item-meta-left' },
                createEngAccountBadge(it.page_key),
                safeEl('button', {
                  type: 'button',
                  className: 'eng-actor-name btn-link',
                  dataset: { openBuyerCrm: '1', actor: it.actor_name || 'Unknown', pageKey: it.page_key || 'sofia' },
                  title: 'Open Buyer CRM & Manual Reply',
                  textContent: it.actor_name || 'Unknown',
                }),
                safeEl('span', { className: 'state-chip', textContent: engChannelLabel(it.channel, false) }),
                safeEl('span', { className: `state-chip ${tierLvl}`, textContent: `${String(it.tier || 'lead').toUpperCase()} ${it.score ?? 0}` })
              ),
              safeEl(
                'div',
                { className: 'eng-item-meta-right' },
                safeEl('span', { className: 'mono eng-sync-note', textContent: formatEngTime(it.updated_ts) })
              )
            ),
            blockKey === 'b4' && it.post_title
              ? safeEl('div', { className: 'eng-post-title', textContent: `Post: ${it.post_title}` })
              : null,
            safeEl(
              'div',
              { className: 'eng-quote-box' },
              safeEl('span', { className: 'eng-quote-label', textContent: 'Inbound message' }),
              it.inbound_text || '(empty message)',
              renderTranslateBar(it.inbound_text)
            ),
            safeEl(
              'div',
              { className: 'eng-item-actions' },
              safeEl('span', { className: 'eng-item-reason', textContent: `Waiting reason: ${it.reason || 'Awaiting reply'}` }),
              safeEl(
                'div',
                { className: 'eng-btn-row' },
                traceButtonFor(it.id),
                safeEl('button', {
                  type: 'button',
                  className: 'btn btn-sm btn-primary',
                  dataset: {
                    engReply: '1',
                    engBlock: blockKey,
                    pageKey: it.page_key || 'sofia',
                    actor: it.actor_name || '',
                    text: it.inbound_text || '',
                  },
                  textContent: 'Reply Now',
                }),
                safeEl('button', {
                  type: 'button',
                  className: 'btn btn-sm',
                  dataset: {
                    engItemAction: 'lock_never',
                    engBlock: blockKey,
                    itemId: String(it.id),
                  },
                  textContent: 'Skip Forever',
                })
              )
            ),
            renderTraceDrawer(it.id)
          );
          list.appendChild(card);
        }
        body.appendChild(list);
        return;
      }

      if (st.subtab === 'replied') {
        if (!repliedItems.length) {
          body.appendChild(safeEl('div', { className: 'eng-empty', textContent: `No confirmed replies yet${st.pageKey !== 'all' ? ` for ${engAccountShort(st.pageKey)}` : ''}.` }));
          return;
        }
        const grouped = new Map();
        for (const k of ENG_ACCOUNT_ORDER) grouped.set(k, []);
        for (const it of repliedItems) {
          const k = String(it.page_key || 'sofia').toLowerCase();
          if (!grouped.has(k)) grouped.set(k, []);
          grouped.get(k).push(it);
        }
        for (const [k, itemsInGroup] of grouped.entries()) {
          if (!itemsInGroup.length) continue;
          const groupWrap = safeEl(
            'div',
            { className: 'eng-acct-group' },
            safeEl(
              'div',
              { className: 'eng-acct-group-head' },
              safeEl('div', { style: { display: 'flex', alignItems: 'center', gap: '8px' } }, createEngAccountBadge(k, engAccountFullName(k, orderedAccounts))),
              safeEl('span', { className: 'mono', textContent: `${itemsInGroup.length} confirmed` })
            )
          );
          const list = safeEl('div', { className: 'eng-cards-list' });
          for (const it of itemsInGroup) {
            const latencyMs = it.latest_trace?.total_ms;
            const card = safeEl(
              'article',
              { className: 'eng-item-card' },
              safeEl(
                'div',
                { className: 'eng-item-top' },
                safeEl(
                  'div',
                  { className: 'eng-item-meta-left' },
                  createEngAccountBadge(it.page_key),
                  safeEl('button', {
                    type: 'button',
                    className: 'eng-actor-name btn-link',
                    dataset: { openBuyerCrm: '1', actor: it.actor_name || 'Customer', pageKey: it.page_key || k || 'sofia' },
                    title: 'Open Buyer CRM & Manual Reply',
                    textContent: it.actor_name || 'Customer',
                  }),
                  safeEl('span', { className: 'state-chip ok', textContent: engChannelLabel(it.channel, true) }),
                  latencyMs ? safeEl('span', { className: 'state-chip', textContent: `${Math.round(Number(latencyMs))} ms` }) : null
                ),
                safeEl(
                  'div',
                  { className: 'eng-item-meta-right', style: { display: 'flex', alignItems: 'center', gap: '6px' } },
                  traceButtonFor(it.id),
                  safeEl('span', { className: 'mono eng-sync-note', textContent: formatEngTime(it.updated_ts) })
                )
              ),
              it.post_title ? safeEl('div', { className: 'eng-post-title', textContent: `Post: ${it.post_title}` }) : null,
              safeEl(
                'div',
                { className: 'eng-quote-pair' },
                safeEl(
                  'div',
                  { className: 'eng-quote-box' },
                  safeEl('span', { className: 'eng-quote-label', textContent: 'Customer' }),
                  `"${it.inbound_text || '—'}"`,
                  renderTranslateBar(it.inbound_text)
                ),
                safeEl(
                  'div',
                  { className: 'eng-quote-box eng-quote-box--reply' },
                  safeEl('span', { className: 'eng-quote-label', textContent: 'Reply Sent' }),
                  `"${it.outbound_text || it.reason || 'Confirmed sent'}"`,
                  renderTranslateBar(it.outbound_text)
                )
              ),
              renderTraceDrawer(it.id)
            );
            list.appendChild(card);
          }
          groupWrap.appendChild(list);
          body.appendChild(groupWrap);
        }
        return;
      }

      if (st.subtab === 'effort') {
        if (!effortItems.length) {
          body.appendChild(safeEl('div', { className: 'eng-empty', textContent: `No agent attempt traces logged yet${st.pageKey !== 'all' ? ` for ${engAccountShort(st.pageKey)}` : ''}.` }));
          return;
        }
        const list = safeEl('div', { className: 'eng-cards-list' });
        for (const ev of effortItems) {
          const outcomeLvl = engOutcomeChipClass(ev.outcome);
          const card = safeEl(
            'article',
            { className: 'eng-item-card' },
            safeEl(
              'div',
              { className: 'eng-item-top' },
              safeEl(
                'div',
                { className: 'eng-item-meta-left' },
                createEngAccountBadge(ev.page_key),
                safeEl('span', { className: 'eng-actor-name', textContent: ev.actor_name || 'System Sweep' }),
                safeEl('span', { className: 'state-chip', textContent: engChannelLabel(ev.channel, false) }),
                ev.trigger ? safeEl('span', { className: 'state-chip', textContent: String(ev.trigger).toUpperCase() }) : null,
                safeEl('span', { className: `state-chip ${outcomeLvl}`.trim(), textContent: String(ev.outcome || 'unknown') }),
                ev.error_code ? safeEl('span', { className: 'state-chip fault', textContent: ev.error_code }) : null
              ),
              safeEl(
                'div',
                { className: 'eng-item-meta-right' },
                ev.total_ms != null ? safeEl('span', { className: 'mono state-chip', textContent: `${Math.round(Number(ev.total_ms))} ms` }) : null,
                safeEl('span', { className: 'mono eng-sync-note', textContent: formatEngTime(ev.created_at) })
              )
            ),
            ev.post_title ? safeEl('div', { className: 'eng-post-title', textContent: `Post: ${ev.post_title}` }) : null,
            renderEngStepsChain(ev.steps)
          );
          list.appendChild(card);
        }
        body.appendChild(list);
        return;
      }

      if (st.subtab === 'skipped') {
        body.appendChild(
          safeEl(
            'div',
            { className: 'eng-review-banner', role: 'note', 'aria-label': 'Why some DMs and comments are skipped' },
            safeEl('div', { className: 'eng-review-banner-title', textContent: 'Why the Bot Skips Some DMs & Comments (Anti-Ban & Zero-Duplicate Rules)' }),
            safeEl('p', {
              className: 'eng-review-banner-en',
              textContent: 'Station skips messages only to protect your pages: (1) Already answered on this thread (anti-duplicate), (2) Our page sent the last message (waiting for buyer), (3) Meta hid the "Send message" button (privacy / >7 days), (4) Low-intent casual/emoji comment (saving quota for hot buyers), or (5) Manually skipped. Tap "Unlock & Reply" on any card to override.',
            }),
            safeEl('p', {
              className: 'eng-review-banner-ar',
              dir: 'rtl',
              lang: 'ar',
              textContent: 'البوت كيـ skipـي بعض الميساجات غير باش يحمي الصفحات ديالك: (1) ديجا تجاوب عليه باش ما يكونش دوبل، (2) صفحتنا هي آخر وحدة صيفطات، (3) فيسبوك ما عطاش زر Send message، (4) تعليق عادي بلا نية شراء باش نحافظو على الكوطا للـ hot buyers. تقدر تكليكي Unlock إلا بغيتي تجاوب عليه بالزز.',
            })
          )
        );
        if (!skippedItems.length) {
          body.appendChild(safeEl('div', { className: 'eng-empty', textContent: 'No skipped items in this scope.' }));
          return;
        }
        const list = safeEl('div', { className: 'eng-cards-list' });
        for (const it of skippedItems) {
          const card = safeEl(
            'article',
            { className: 'eng-item-card' },
            safeEl(
              'div',
              { className: 'eng-item-top' },
              safeEl(
                'div',
                { className: 'eng-item-meta-left' },
                createEngAccountBadge(it.page_key),
                safeEl('button', {
                  type: 'button',
                  className: 'eng-actor-name btn-link',
                  dataset: { openBuyerCrm: '1', actor: it.actor_name || 'Unknown', pageKey: it.page_key || 'sofia' },
                  title: 'Open Buyer CRM & Manual Reply',
                  textContent: it.actor_name || 'Unknown',
                }),
                safeEl('span', { className: 'state-chip', textContent: engChannelLabel(it.channel, false) }),
                safeEl('span', { className: 'state-chip warn', textContent: 'SKIPPED' })
              ),
              safeEl('span', { className: 'mono eng-sync-note', textContent: formatEngTime(it.updated_ts) })
            ),
            it.post_title ? safeEl('div', { className: 'eng-post-title', textContent: `Post: ${it.post_title}` }) : null,
            safeEl(
              'div',
              { className: 'eng-quote-box' },
              safeEl('span', { className: 'eng-quote-label', textContent: 'Inbound Message' }),
              it.inbound_text || '—',
              renderTranslateBar(it.inbound_text)
            ),
            renderSkipReasonBox(it),
            safeEl(
              'div',
              { className: 'eng-item-actions' },
              safeEl('span', { className: 'eng-item-reason', textContent: it.attempt_count ? `${it.attempt_count} attempt(s) logged` : 'Skipped at scan triage (0 taps wasted)' }),
              safeEl(
                'div',
                { className: 'eng-btn-row' },
                traceButtonFor(it.id),
                safeEl('button', {
                  type: 'button',
                  className: 'btn btn-sm',
                  dataset: { engItemAction: 'unlock', engBlock: blockKey, itemId: String(it.id) },
                  textContent: 'Unlock & Reply 🔓',
                })
              )
            ),
            renderTraceDrawer(it.id)
          );
          list.appendChild(card);
        }
        body.appendChild(list);
        return;
      }

      if (st.subtab === 'locked') {
        body.appendChild(
          safeEl(
            'div',
            { className: 'eng-review-banner', role: 'note', 'aria-label': 'Why Needs Review exists' },
            safeEl('div', { className: 'eng-review-banner-title', textContent: '100% Autonomous — Why Needs Review Exists' }),
            safeEl('p', {
              className: 'eng-review-banner-en',
              textContent: "The bot already replies 100% automatically without your approval. Items ONLY land here (~1–2%) when Facebook's UI lagged right after clicking Send — locked safely so the bot never double-sends spam to the same buyer. You can ignore this tab and autopilot keeps running!",
            }),
            safeEl('p', {
              className: 'eng-review-banner-ar',
              dir: 'rtl',
              lang: 'ar',
              textContent: 'السيستيم راه كيجاوب 100% أوتو بلا موافقة ديالك. كيوقف هنا غير ~1–2% ملي فيسبوك كيتعطل مورا Send، باش البوت ما يعاودش يصيفط نفس الميساج جوج مرات — تقدر تخليه وراه كلشي لخر خدام أوتو!',
            })
          )
        );
        if (!lockedItems.length) {
          body.appendChild(safeEl('div', { className: 'eng-empty', textContent: 'All clear — no unconfirmed, locked, or failed items needing review.' }));
          return;
        }
        const list = safeEl('div', { className: 'eng-cards-list' });
        for (const it of lockedItems) {
          const isFault = it.status === 'locked_never' || it.status === 'failed_before_send';
          const statusChipCls = isFault ? 'fault' : 'warn';
          const card = safeEl(
            'article',
            { className: `eng-item-card ${isFault ? 'eng-item-card--fault' : 'eng-item-card--locked'}` },
            safeEl(
              'div',
              { className: 'eng-item-top' },
              safeEl(
                'div',
                { className: 'eng-item-meta-left' },
                createEngAccountBadge(it.page_key),
                safeEl('button', {
                  type: 'button',
                  className: 'eng-actor-name btn-link',
                  dataset: { openBuyerCrm: '1', actor: it.actor_name || 'Unknown', pageKey: it.page_key || 'sofia' },
                  title: 'Open Buyer CRM & Manual Reply',
                  textContent: it.actor_name || 'Unknown',
                }),
                safeEl('span', { className: 'state-chip', textContent: engChannelLabel(it.channel, false) }),
                safeEl('span', { className: `state-chip ${statusChipCls}`, textContent: String(it.status || 'locked').toUpperCase() }),
                it.attempt_count ? safeEl('span', { className: 'mono state-chip', textContent: `${it.attempt_count}x attempts` }) : null
              ),
              safeEl('span', { className: 'mono eng-sync-note', textContent: formatEngTime(it.updated_ts) })
            ),
            it.post_title ? safeEl('div', { className: 'eng-post-title', textContent: `Post: ${it.post_title}` }) : null,
            safeEl(
              'div',
              { className: 'eng-quote-pair' },
              safeEl(
                'div',
                { className: 'eng-quote-box' },
                safeEl('span', { className: 'eng-quote-label', textContent: 'Inbound' }),
                it.inbound_text || '—',
                renderTranslateBar(it.inbound_text)
              ),
              it.outbound_text
                ? safeEl(
                    'div',
                    { className: 'eng-quote-box' },
                    safeEl('span', { className: 'eng-quote-label', textContent: 'Pending / Attempted Reply' }),
                    it.outbound_text,
                    renderTranslateBar(it.outbound_text)
                  )
                : null
            ),
            renderSkipReasonBox(it),
            it.latest_trace?.steps?.length ? renderEngStepsChain(it.latest_trace.steps) : null,
            safeEl(
              'div',
              { className: 'eng-item-actions' },
              safeEl('span', { className: 'eng-item-reason', textContent: `Reason: ${it.reason || 'Locked for operator review'}` }),
              safeEl(
                'div',
                { className: 'eng-btn-row' },
                traceButtonFor(it.id),
                safeEl('button', {
                  type: 'button',
                  className: 'btn btn-sm btn-primary',
                  dataset: { engItemAction: 'mark_confirmed', engBlock: blockKey, itemId: String(it.id) },
                  textContent: 'Mark Confirmed ✅',
                }),
                safeEl('button', {
                  type: 'button',
                  className: 'btn btn-sm',
                  dataset: { engItemAction: 'unlock', engBlock: blockKey, itemId: String(it.id) },
                  textContent: 'Unlock & Retry 🔓',
                }),
                safeEl('button', {
                  type: 'button',
                  className: 'btn btn-sm',
                  dataset: { engItemAction: 'lock_never', engBlock: blockKey, itemId: String(it.id) },
                  textContent: 'Ignore Forever',
                })
              )
            ),
            renderTraceDrawer(it.id)
          );
          list.appendChild(card);
        }
        body.appendChild(list);
      }
    });
  }

  function safeEl(tag, attrs = {}, ...children) {
    const node = document.createElement(tag);
    if (attrs) {
      for (const [k, v] of Object.entries(attrs)) {
        if (v === undefined || v === null || v === false) continue;
        if (k === 'className') node.className = v;
        else if (k === 'textContent') node.textContent = String(v);
        else if (k === 'dataset' && typeof v === 'object') {
          for (const [dk, dv] of Object.entries(v)) {
            if (dv !== undefined && dv !== null) node.dataset[dk] = String(dv);
          }
        } else if (k === 'style' && typeof v === 'object') {
          Object.assign(node.style, v);
        } else if (k === 'hidden') {
          node.hidden = Boolean(v);
        } else if (k === 'disabled') {
          node.disabled = Boolean(v);
        } else {
          node.setAttribute(k, String(v));
        }
      }
    }
    for (const ch of children) {
      if (ch === undefined || ch === null || ch === false) continue;
      node.append(typeof ch === 'string' || typeof ch === 'number' ? document.createTextNode(String(ch)) : ch);
    }
    return node;
  }

  function safeAssetUrl(url) {
    const s = String(url || '').trim();
    if (!s) return '';
    if (/^(api\/|static\/|\/api\/|\/static\/|https?:\/\/)/i.test(s)) return s;
    return '';
  }

  function thumbUrlForFile(name) {
    const clean = String(name || '').trim();
    if (!clean) return '';
    return `api/v1/block6/thumb?file=${encodeURIComponent(clean)}&name=${encodeURIComponent(clean)}`;
  }

  function inferCharKey(item, defaultKey = 'sofia') {
    if (item && typeof item === 'object') {
      const explicit = String(item.page_key || item.persona || item.character || '').trim().toLowerCase();
      if (PERSONA_META[explicit]) return explicit;
    }
    const raw = typeof item === 'string'
      ? item
      : `${item?.name || ''} ${item?.filename || ''} ${item?.title || ''} ${item?.label || ''} ${item?.creative_id || ''} ${item?.shorturl || ''}`;
    const low = raw.toLowerCase();
    if (low.includes('carlos') || low.includes('slgfhg') || low.includes('pjciir')) return 'carlos';
    if (low.includes('lupita') || low.includes('donalupita') || low.includes('abuela') || low.includes('lab_') || low.includes('zrpgtq') || low.includes('dfmzia') || low.includes('ajgvfa')) return 'lupita';
    if (low.includes('maya')) return 'maya';
    if (low.includes('sofia') || low.includes('lpsneg') || item?.is_sofia === true) return 'sofia';
    return defaultKey;
  }

  function createPersonaBadge(charKey) {
    const meta = PERSONA_META[charKey] || PERSONA_META.sofia;
    return safeEl(
      'span',
      { className: `persona-badge persona-badge--${meta.accent}` },
      safeEl('span', { className: `char-dot char-dot--${meta.accent}`, 'aria-hidden': 'true' }),
      meta.label
    );
  }

  function hasActiveFormFocus(container) {
    if (!container) return false;
    const active = document.activeElement;
    if (!active || !container.contains(active)) return false;
    return ['INPUT', 'TEXTAREA', 'SELECT'].includes(active.tagName);
  }

  // Clone desktop rail content into mobile drawer so fleet & 11-block roadmap stay synced
  const navSrc = document.getElementById('rail-nav-source');
  const navClone = document.getElementById('drawer-nav-clone');
  if (navSrc && navClone) {
    navClone.innerHTML = navSrc.innerHTML;
    navClone.querySelectorAll('[id]').forEach((el) => el.removeAttribute('id'));
  }

  // Mobile Swipeable Drawer setup (Modern Web Guidance)
  const drawer = document.getElementById('mobile-drawer');
  const drawerOpenBtn = document.getElementById('drawer-open');
  const drawerCloseBtn = document.getElementById('drawer-close');
  const drawerScroller = drawer?.querySelector('.Drawer-scroller');
  const drawerSheet = drawer?.querySelector('.Drawer-sheet');

  async function openDrawer() {
    if (!drawer || !drawerScroller) return;
    drawer.showModal();
    if (!CSS.supports('scroll-initial-target', 'nearest')) {
      drawerScroller.scrollTo({ left: drawerScroller.offsetWidth, behavior: 'instant' });
      await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
    }
    drawerScroller.scrollTo({ left: 0, behavior: 'auto' });
  }

  function closeDrawer() {
    if (!drawer || !drawerScroller) return;
    drawerScroller.scrollTo({ left: drawerScroller.offsetWidth, behavior: 'auto' });
  }

  if (drawer && drawerScroller && drawerSheet) {
    if (!CSS.supports('animation-timeline: scroll()')) {
      drawerScroller.addEventListener('scroll', () => {
        const w = drawerSheet.offsetWidth || 1;
        drawer.style.setProperty('--drawer-backdrop', String(Math.max(0, Math.min(1, 1 - drawerScroller.scrollLeft / w))));
      });
    }
    const visibleThreshold = 1 / Math.max(320, window.innerWidth);
    const observer = new IntersectionObserver(
      (entries) => {
        const entry = entries.at(-1);
        if (!entry) return;
        if (entry.intersectionRatio < visibleThreshold && drawer.open) {
          drawer.close();
          drawerOpenBtn?.setAttribute('aria-expanded', 'false');
          document.getElementById('bottom-more-btn')?.setAttribute('aria-expanded', 'false');
        }
        if (entry.intersectionRatio === 1) {
          drawerOpenBtn?.setAttribute('aria-expanded', 'true');
          document.getElementById('bottom-more-btn')?.setAttribute('aria-expanded', 'true');
        }
      },
      { root: drawer, threshold: [visibleThreshold, 1] }
    );
    observer.observe(drawerSheet);

    drawerOpenBtn?.addEventListener('click', openDrawer);
    drawerCloseBtn?.addEventListener('click', closeDrawer);
    drawer.addEventListener('click', (e) => {
      if (!drawerSheet.contains(e.target)) closeDrawer();
    });
    drawer.addEventListener('cancel', (e) => {
      if (e.cancelable) {
        e.preventDefault();
        closeDrawer();
      }
    });
  }

  // Toast notifications (native popover="manual" + ariaNotify/live fallback)
  function notify(message, actionOpts = null) {
    const region = document.getElementById('toast-region');
    if (!region) return;
    if (window.innerWidth <= 640) {
      const existing = Array.from(region.querySelectorAll('.toast-item'));
      while (existing.length >= 2) {
        const oldest = existing.shift();
        try { oldest.hidePopover?.(); } catch (_) {}
        oldest.remove();
      }
    }
    const toast = document.createElement('div');
    toast.className = 'toast-item';
    toast.setAttribute('popover', 'manual');
    const id = 'toast-' + Math.random().toString(36).slice(2, 8);
    toast.id = id;

    const text = document.createElement('span');
    text.textContent = message;
    toast.appendChild(text);

    if (actionOpts && typeof actionOpts.onClick === 'function' && actionOpts.label) {
      const actBtn = document.createElement('button');
      actBtn.type = 'button';
      actBtn.className = 'btn btn-sm btn-primary toast-action';
      actBtn.textContent = actionOpts.label;
      actBtn.addEventListener('click', () => {
        try { toast.hidePopover(); } catch (_) {}
        toast.remove();
        actionOpts.onClick();
      });
      toast.appendChild(actBtn);
    }

    const closeBtn = document.createElement('button');
    closeBtn.type = 'button';
    closeBtn.className = 'toast-close';
    closeBtn.textContent = 'Close';
    closeBtn.setAttribute('popovertarget', id);
    closeBtn.setAttribute('popovertargetaction', 'hide');
    closeBtn.addEventListener('click', () => {
      try { toast.hidePopover(); } catch (_) {}
      toast.remove();
    });

    toast.appendChild(closeBtn);
    region.appendChild(toast);

    if (typeof toast.showPopover === 'function') {
      try { toast.showPopover(); } catch (_) { toast.classList.add(':popover-open'); }
    } else {
      toast.classList.add(':popover-open');
    }

    if (typeof document.ariaNotify === 'function') {
      document.ariaNotify(message);
    } else {
      const live = document.getElementById('aria-live-fallback');
      if (live) {
        live.textContent = '';
        requestAnimationFrame(() => { live.textContent = message; });
      }
    }

    setTimeout(() => {
      if (!toast.isConnected || toast.contains(document.activeElement)) return;
      try { toast.hidePopover(); } catch (_) {}
      toast.remove();
    }, actionOpts ? 6500 : 4500);
  }

  const WORKSPACES = {
    today: { key: 'today', label: 'Today', defaultBlock: null, subBlocks: [] },
    profiles: { key: 'profiles', label: 'Profiles', defaultBlock: 13, subBlocks: [13] },
    inbox: { key: 'inbox', label: 'Inbox', defaultBlock: 3, subBlocks: [3, 4] },
    studio: { key: 'studio', label: 'Studio', defaultBlock: 6, subBlocks: [6, 7, 9] },
    system: { key: 'system', label: 'System', defaultBlock: 1, subBlocks: [1, 8, 10, 5, 11, 12, 2, 0] },
  };

  function workspaceForBlock(num) {
    for (const ws of Object.values(WORKSPACES)) {
      if (ws.subBlocks.includes(num)) return ws.key;
    }
    return 'system';
  }

  // Mode Switcher (Easy Peek vs Full Control) + Workspace + Active Block (0..13)
  function syncVisibility() {
    const isPeek = currentMode === 'peek';
    const tabPeek = document.getElementById('tab-peek');
    const tabCtrl = document.getElementById('tab-control');
    tabPeek?.setAttribute('aria-selected', String(isPeek));
    tabCtrl?.setAttribute('aria-selected', String(!isPeek));

    const isToday = activeWorkspace === 'today';
    const todayView = document.getElementById('view-today');
    if (todayView) todayView.hidden = !isToday;

    for (let i = 0; i <= 13; i++) {
      const v = document.getElementById(`block-${i}-view`);
      if (v) v.hidden = isToday || activeBlock !== i;
    }

    const panelPeek = document.getElementById('panel-peek');
    const panelCtrl = document.getElementById('panel-control');
    if (panelPeek) panelPeek.hidden = !isPeek;
    if (panelCtrl) panelCtrl.hidden = isPeek;
    for (let i = 2; i <= 12; i++) {
      const pk = document.getElementById(`panel-b${i}-peek`);
      const ct = document.getElementById(`panel-b${i}-control`);
      if (pk) pk.hidden = !isPeek;
      if (ct) ct.hidden = isPeek;
    }

    const wsCfg = WORKSPACES[activeWorkspace] || WORKSPACES.today;
    const strip = document.querySelector('.block-strip');
    if (strip) {
      strip.hidden = isToday || wsCfg.subBlocks.length === 0;
      strip.querySelectorAll('[data-block]').forEach((el) => {
        const blk = Number(el.dataset.block);
        el.classList.toggle('ws-hidden', isToday || !wsCfg.subBlocks.includes(blk));
      });
    }

    const unifiedPanel = document.getElementById('inbox-unified-panel');
    if (unifiedPanel && !unifiedPanel.closest('[id^="block-"][id$="-view"]')) {
      unifiedPanel.hidden = activeWorkspace !== 'inbox';
    }

    document.querySelectorAll('.ws-tab[data-ws], .mobile-bottom-nav [data-ws]').forEach((el) => {
      const isAct = el.dataset.ws === activeWorkspace;
      el.classList.toggle('active', isAct);
      if (el.hasAttribute('aria-selected')) el.setAttribute('aria-selected', String(isAct));
      if (isAct) el.setAttribute('aria-current', 'page');
      else el.removeAttribute('aria-current');
    });

    document.querySelectorAll('[data-block]').forEach((el) => {
      el.classList.toggle('active', !isToday && Number(el.dataset.block) === activeBlock);
    });
    syncBottomNav();
  }

  function syncBottomNav() {
    const nav = document.querySelector('.mobile-bottom-nav');
    if (!nav) return;
    if (nav.querySelector('[data-ws]')) {
      nav.querySelectorAll('[data-ws]').forEach((btn) => {
        const active = btn.dataset.ws === activeWorkspace;
        btn.classList.toggle('active', active);
        if (active) btn.setAttribute('aria-current', 'page');
        else btn.removeAttribute('aria-current');
      });
      return;
    }
    const isInbox = activeWorkspace === 'inbox' || activeBlock === 3 || activeBlock === 4;
    const isReels = activeWorkspace === 'studio' || activeBlock === 6 || activeBlock === 7 || activeBlock === 9;
    const isMoney = activeBlock === 5 || activeBlock === 8;
    const isHome = activeWorkspace === 'today' || activeBlock === 1;
    const isMore = [0, 2, 10, 11, 12, 13].includes(activeBlock);

    nav.querySelectorAll('[data-bottom-block]').forEach((btn) => {
      const b = Number(btn.dataset.bottomBlock);
      const active =
        (b === 1 && isHome) ||
        (b === 3 && isInbox) ||
        (b === 9 && isReels) ||
        (b === 8 && isMoney);
      btn.classList.toggle('active', active);
      if (active) btn.setAttribute('aria-current', 'page');
      else btn.removeAttribute('aria-current');
    });

    const moreBtn = document.getElementById('bottom-more-btn');
    if (moreBtn) {
      moreBtn.classList.toggle('active', isMore);
      if (isMore) moreBtn.setAttribute('aria-current', 'page');
      else moreBtn.removeAttribute('aria-current');
    }
  }

  function updateCharBarUI() {
    const bar = document.getElementById('global-char-bar');
    if (!bar) return;
    bar.querySelectorAll('.char-pill').forEach((btn) => {
      const isMatch = btn.dataset.char === activeCharacter;
      btn.classList.toggle('active', isMatch);
      btn.setAttribute('aria-pressed', String(isMatch));
    });

    const reelCounts = { all: 0, sofia: 0, carlos: 0, lupita: 0 };
    if (latestProfilesOverview?.profiles?.length) {
      for (const p of latestProfilesOverview.profiles) {
        const k = String(p.page_key || '').toLowerCase();
        const cnt = Number(p.metrics?.ready_reels_count ?? p.reels?.length ?? 0);
        if (Object.hasOwn(reelCounts, k)) reelCounts[k] = cnt;
        reelCounts.all += cnt;
      }
    } else if (latestBlock6?.reels?.length) {
      for (const r of latestBlock6.reels) {
        const k = inferCharKey(r);
        if (Object.hasOwn(reelCounts, k)) reelCounts[k] += 1;
        reelCounts.all += 1;
      }
    }

    const waitCounts = { all: 0, sofia: 0, carlos: 0, lupita: 0 };
    let hasInboxData = false;
    const accumulateOv = (ov, field) => {
      if (!ov) return;
      if (Array.isArray(ov.per_account) && ov.per_account.length) {
        hasInboxData = true;
        for (const acc of ov.per_account) {
          const k = String(acc.page_key || '').toLowerCase();
          const w = Number(acc[field] ?? 0);
          if (Object.hasOwn(waitCounts, k)) waitCounts[k] += w;
          waitCounts.all += w;
        }
      } else if (Array.isArray(ov.items)) {
        hasInboxData = true;
        for (const it of ov.items) {
          if (it.status !== 'waiting') continue;
          const k = String(it.page_key || '').toLowerCase();
          if (Object.hasOwn(waitCounts, k)) waitCounts[k] += 1;
          waitCounts.all += 1;
        }
      }
    };
    accumulateOv(engState.b3.overview, 'waiting_dm');
    accumulateOv(engState.b4.overview, 'waiting_comment');
    if (!hasInboxData && latestProfilesOverview?.profiles?.length) {
      for (const p of latestProfilesOverview.profiles) {
        const k = String(p.page_key || '').toLowerCase();
        const w = Number(p.metrics?.waiting_inbox ?? p.metrics?.waiting_count ?? 0);
        if (p.metrics?.waiting_inbox != null || p.metrics?.waiting_count != null) hasInboxData = true;
        if (Object.hasOwn(waitCounts, k)) waitCounts[k] += w;
        waitCounts.all += w;
      }
    }

    const badgeCounts = hasInboxData ? waitCounts : reelCounts;
    bar.querySelectorAll('[data-char-count]').forEach((el) => {
      const k = el.dataset.charCount;
      if (Object.hasOwn(badgeCounts, k)) el.textContent = String(badgeCounts[k]);
    });
    bar.querySelectorAll('.char-pill[data-char]').forEach((btn) => {
      const k = btn.dataset.char;
      if (Object.hasOwn(waitCounts, k)) {
        btn.title = `${waitCounts[k]} Waiting inbox items · ${reelCounts[k]} Ready Reels`;
      }
    });
  }

  function syncGlobalCharacterTargets() {
    const engClean = ['all', 'sofia', 'carlos', 'lupita'].includes(activeCharacter) ? activeCharacter : 'all';
    engState.b3.pageKey = engClean;
    engState.b4.pageKey = engClean;
    b8Scope = engClean;
    try {
      localStorage.setItem('snc_b3_eng_page', engClean);
      localStorage.setItem('snc_b4_eng_page', engClean);
    } catch (_) {}

    const openInboxBtn = document.getElementById('btn-open-inbox');
    if (openInboxBtn) {
      openInboxBtn.textContent = activeCharacter === 'all'
        ? 'Open Active Inbox'
        : `Open ${PERSONA_META[activeCharacter]?.label || activeCharacter} Inbox`;
    }
    const cloneSel = document.getElementById('b6-clone-page');
    if (cloneSel && ['sofia', 'carlos', 'lupita'].includes(activeCharacter) && document.activeElement !== cloneSel) {
      if (Array.from(cloneSel.options).some((o) => o.value === activeCharacter)) {
        cloneSel.value = activeCharacter;
      }
    }
    for (const barId of ['b8-scope-bar', 'b8-scope-tabs', 'b8-peek-scope-bar']) {
      const bar = document.getElementById(barId);
      if (!bar) continue;
      bar.querySelectorAll('[data-b8-scope],[data-page-key],[data-char]').forEach((btn) => {
        const val = btn.dataset.b8Scope || btn.dataset.pageKey || btn.dataset.char || '';
        const isAct = val === engClean;
        btn.classList.toggle('active', isAct);
        if (btn.hasAttribute('aria-selected')) btn.setAttribute('aria-selected', String(isAct));
        if (btn.hasAttribute('aria-pressed') || !btn.hasAttribute('aria-selected')) btn.setAttribute('aria-pressed', String(isAct));
      });
    }
  }

  function setActiveCharacter(charKey) {
    const clean = ['all', 'sofia', 'carlos', 'lupita', 'maya'].includes(charKey) ? charKey : 'all';
    activeCharacter = clean;
    try { localStorage.setItem('snc_active_char', activeCharacter); } catch (_) {}
    updateCharBarUI();
    syncGlobalCharacterTargets();
    renderEngagementMonitor('b3');
    renderEngagementMonitor('b4');
    if (latestBlock3) renderBlock3(latestBlock3);
    if (latestBlock4) renderBlock4(latestBlock4);
    if (latestProfilesOverview) renderProfilesOverview(latestProfilesOverview);
    if (latestBlock5) renderBlock5(latestBlock5);
    if (latestBlock6) renderBlock6(latestBlock6);
    if (latestBlock7) renderBlock7(latestBlock7);
    if (latestBlock8) renderBlock8(latestBlock8);
    if (latestBlock9) renderBlock9(latestBlock9);
    if (latestBlock11) renderBlock11(latestBlock11);
    if (latestBlock12) renderBlock12(latestBlock12);
    if (activeBlock === 3) refreshBlock3(true);
    if (activeBlock === 4) refreshBlock4(true);
  }

  document.getElementById('global-char-bar')?.addEventListener('click', (e) => {
    const pill = e.target.closest('.char-pill[data-char]');
    if (pill) setActiveCharacter(pill.dataset.char);
  });

  function setMode(mode) {
    currentMode = mode;
    syncVisibility();
    try { localStorage.setItem('snc_mode', mode); } catch (_) {}
  }

  function refreshBlockByNum(num, silent = true) {
    if (num === 0) return refreshSetupWizard(silent);
    if (num === 2) return refreshBlock2(silent);
    if (num === 3) return refreshBlock3(silent);
    if (num === 4) return refreshBlock4(silent);
    if (num === 5) return refreshBlock5(silent);
    if (num === 6) return refreshBlock6(silent);
    if (num === 7) return refreshBlock7(silent);
    if (num === 8) return refreshBlock8(silent);
    if (num === 9) return refreshBlock9(silent);
    if (num === 10) return refreshBlock10(silent);
    if (num === 11) return refreshBlock11(silent);
    if (num === 12) return refreshBlock12(silent);
    if (num === 13) return refreshProfilesOverview(silent);
    return Promise.resolve();
  }

  function selectWorkspace(ws, opts = {}) {
    const cleanWs = Object.hasOwn(WORKSPACES, ws) ? ws : 'today';
    activeWorkspace = cleanWs;
    const cfg = WORKSPACES[cleanWs];
    if (cleanWs === 'today') {
      syncVisibility();
      if (drawer?.open) closeDrawer();
      document.querySelector('.mobile-bottom-nav')?.classList.remove('is-hidden');
      if (!opts.suppressHash) {
        try { history.replaceState(null, '', '#today'); } catch (_) {}
      }
      try { localStorage.setItem('snc_workspace', 'today'); } catch (_) {}
      refreshTodayBrief(true);
      return;
    }
    const targetBlock = opts.block != null && cfg.subBlocks.includes(opts.block)
      ? opts.block
      : cfg.defaultBlock;
    activeBlock = targetBlock >= 0 && targetBlock <= 13 ? targetBlock : 1;
    syncVisibility();
    try {
      localStorage.setItem('snc_workspace', activeWorkspace);
      localStorage.setItem('snc_block', String(activeBlock));
    } catch (_) {}
    if (!opts.suppressHash) {
      const hashTarget = opts.hash || (opts.block != null ? `#block-${activeBlock}` : `#${cleanWs}`);
      try { history.replaceState(null, '', hashTarget); } catch (_) {}
    }
    if (drawer?.open) closeDrawer();
    document.querySelector('.mobile-bottom-nav')?.classList.remove('is-hidden');
    refreshBlockByNum(activeBlock, true);
    if (cleanWs === 'inbox') refreshInboxUnifiedSearch();
  }

  function selectBlock(num, opts = {}) {
    const n = num >= 0 && num <= 13 ? num : 1;
    activeBlock = n;
    activeWorkspace = workspaceForBlock(n);
    syncVisibility();
    try {
      localStorage.setItem('snc_workspace', activeWorkspace);
      localStorage.setItem('snc_block', String(activeBlock));
    } catch (_) {}
    if (!opts.suppressHash) {
      try { history.replaceState(null, '', opts.hash || `#block-${n}`); } catch (_) {}
    }
    if (drawer?.open) closeDrawer();
    document.querySelector('.mobile-bottom-nav')?.classList.remove('is-hidden');
    refreshBlockByNum(activeBlock, true);
    if (activeWorkspace === 'inbox') refreshInboxUnifiedSearch();
  }

  function setBlock(num, opts = {}) {
    return selectBlock(num, opts);
  }

  function applyHashRoute(rawHash, opts = {}) {
    const clean = String(rawHash || '').replace(/^#/, '').trim().toLowerCase();
    if (!clean || clean === 'today') {
      selectWorkspace('today', { suppressHash: true, ...opts });
      return true;
    }
    if (clean === 'profiles') {
      selectWorkspace('profiles', { suppressHash: true, ...opts });
      return true;
    }
    if (clean.startsWith('profiles/')) {
      const pk = clean.slice('profiles/'.length).split('/')[0];
      selectWorkspace('profiles', { suppressHash: true, ...opts });
      if (pk) openProfileDeepDive(pk, { suppressHash: true });
      return true;
    }
    if (clean === 'inbox' || clean === 'studio' || clean === 'system') {
      selectWorkspace(clean, { suppressHash: true, ...opts });
      return true;
    }
    const blkMatch = clean.match(/^block-(\d+)$/);
    if (blkMatch) {
      const n = Number(blkMatch[1]);
      if (n >= 0 && n <= 13) {
        selectBlock(n, { suppressHash: true, ...opts });
        return true;
      }
    }
    return false;
  }

  window.addEventListener('hashchange', () => {
    applyHashRoute(window.location.hash, { suppressHash: true });
  });

  function setHeadingText(id, text) {
    const h = document.getElementById(id);
    if (!h) return;
    const t = h.querySelector('.prog-panel-title');
    (t || h).textContent = text;
  }

  function expandPanelFor(el) {
    const panel = el?.closest?.('.panel[data-prog-panel-init="1"]');
    if (!panel || panel.dataset.panelOpen === 'true') return;
    panel.classList.remove('is-collapsed');
    panel.dataset.panelOpen = 'true';
    panel.querySelector(':scope > .panel-head .prog-panel-btn')?.setAttribute('aria-expanded', 'true');
    panel.querySelector(':scope > .panel-collapse-body')?.removeAttribute('hidden');
    const container = panel.closest('.control-wrap, #block-0-view');
    const toggleAllBtn = container?.querySelector(':scope > .prog-toolbar .prog-toggle-all');
    if (container && toggleAllBtn) {
      const visiblePanels = Array.from(container.querySelectorAll('.panel[data-prog-panel-init="1"]')).filter((p) => !p.hidden);
      const allOpen = visiblePanels.length > 0 && visiblePanels.every((p) => p.dataset.panelOpen === 'true');
      toggleAllBtn.setAttribute('aria-expanded', String(allOpen));
      toggleAllBtn.textContent = allOpen ? 'Collapse all' : 'Expand all';
    }
  }

  function initProgressiveDisclosure() {
    const mobileMq = window.matchMedia('(max-width: 860px)');
    const isMobile = () => mobileMq.matches;

    const setPeekCardExpanded = (card, open) => {
      card.dataset.expanded = open ? 'true' : 'false';
      const btn = card.querySelector('.prog-peek-btn');
      const lbl = btn?.querySelector('.prog-peek-lbl');
      const wrap = card.querySelector('.prog-why-wrap');
      if (btn) btn.setAttribute('aria-expanded', open ? 'true' : 'false');
      if (lbl) lbl.textContent = open ? 'Hide details' : 'Explain & details';
      if (wrap) wrap.setAttribute('aria-hidden', open ? 'false' : 'true');
    };

    document.querySelectorAll('.peek-card').forEach((card) => {
      if (card.dataset.progInit === '1') return;
      const human = card.querySelector('.peek-card-human');
      const why = card.querySelector('.peek-card-why');
      if (!human || !why) return;

      card.dataset.progInit = '1';
      const extraChildren = Array.from(card.children).filter(
        (ch) => !ch.classList.contains('peek-card-top') && !ch.classList.contains('peek-card-human') && !ch.classList.contains('prog-peek-btn') && !ch.classList.contains('prog-why-wrap')
      );

      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'prog-peek-btn';
      btn.setAttribute('aria-expanded', 'false');
      const chev = document.createElement('span');
      chev.className = 'prog-chev';
      chev.setAttribute('aria-hidden', 'true');
      const lbl = document.createElement('span');
      lbl.className = 'prog-peek-lbl';
      lbl.textContent = 'Explain & details';
      btn.append(chev, lbl);

      const wrap = document.createElement('div');
      wrap.className = 'prog-why-wrap';
      const inner = document.createElement('div');
      inner.className = 'prog-why-inner';
      extraChildren.forEach((el) => {
        if (el.classList.contains('peek-card-why')) el.classList.add('prog-why');
        inner.appendChild(el);
      });
      wrap.appendChild(inner);
      card.append(btn, wrap);

      setPeekCardExpanded(card, !isMobile());

      btn.addEventListener('click', (e) => {
        e.stopPropagation();
        card.dataset.progUserToggled = '1';
        setPeekCardExpanded(card, card.dataset.expanded !== 'true');
      });
      card.addEventListener('click', (e) => {
        if (e.target.closest('a, button, input, select, textarea, label, details, summary')) return;
        if (window.getSelection?.()?.toString()) return;
        card.dataset.progUserToggled = '1';
        setPeekCardExpanded(card, card.dataset.expanded !== 'true');
      });
    });

    const containers = Array.from(document.querySelectorAll('.control-wrap, #block-0-view'));
    const containerStates = [];

    containers.forEach((container) => {
      const panels = Array.from(container.querySelectorAll('.panel')).filter((p) => p.querySelector(':scope > .panel-head'));
      if (!panels.length) return;

      let toolbar = container.querySelector(':scope > .prog-toolbar');
      let toggleAllBtn = toolbar?.querySelector('.prog-toggle-all');
      if (!toolbar) {
        toolbar = document.createElement('div');
        toolbar.className = 'prog-toolbar';
        toolbar.setAttribute('role', 'region');
        toolbar.setAttribute('aria-label', 'Section controls');

        const hint = document.createElement('span');
        hint.className = 'prog-toolbar-hint';
        hint.textContent = 'Tap any section to expand';

        toggleAllBtn = document.createElement('button');
        toggleAllBtn.type = 'button';
        toggleAllBtn.className = 'prog-toggle-all';
        toggleAllBtn.setAttribute('aria-expanded', 'false');
        toggleAllBtn.textContent = 'Expand all';

        toolbar.append(hint, toggleAllBtn);
        if (container.id === 'block-0-view') {
          const firstPanel = panels[0];
          firstPanel.parentNode.insertBefore(toolbar, firstPanel);
        } else {
          container.prepend(toolbar);
        }
      }

      const setPanelOpen = (panel, open) => {
        const bodyWrap = panel.querySelector(':scope > .panel-collapse-body');
        const btn = panel.querySelector(':scope > .panel-head .prog-panel-btn');
        panel.dataset.panelOpen = open ? 'true' : 'false';
        panel.classList.toggle('is-collapsed', !open);
        if (btn) btn.setAttribute('aria-expanded', open ? 'true' : 'false');
        if (bodyWrap) {
          if (open) bodyWrap.removeAttribute('hidden');
          else bodyWrap.setAttribute('hidden', 'until-found');
        }
      };

      const syncToolbar = () => {
        if (!toggleAllBtn) return;
        const visiblePanels = panels.filter((p) => !p.hidden);
        const allOpen = visiblePanels.length > 0 && visiblePanels.every((p) => p.dataset.panelOpen === 'true');
        toggleAllBtn.setAttribute('aria-expanded', String(allOpen));
        toggleAllBtn.textContent = allOpen ? 'Collapse all' : 'Expand all';
      };

      panels.forEach((panel) => {
        if (panel.dataset.progPanelInit === '1') return;
        panel.dataset.progPanelInit = '1';

        const head = panel.querySelector(':scope > .panel-head');
        const bodyWrap = document.createElement('div');
        bodyWrap.className = 'panel-collapse-body';
        const siblings = [];
        let sib = head.nextElementSibling;
        while (sib) {
          siblings.push(sib);
          sib = sib.nextElementSibling;
        }
        siblings.forEach((el) => bodyWrap.appendChild(el));
        panel.appendChild(bodyWrap);

        const heading = head.querySelector('h2, h3');
        if (heading) {
          const pBtn = document.createElement('button');
          pBtn.type = 'button';
          pBtn.className = 'prog-panel-btn';
          pBtn.setAttribute('aria-expanded', 'true');

          const pChev = document.createElement('span');
          pChev.className = 'prog-chev';
          pChev.setAttribute('aria-hidden', 'true');

          const pTitle = document.createElement('span');
          pTitle.className = 'prog-panel-title';
          while (heading.firstChild) pTitle.appendChild(heading.firstChild);

          pBtn.append(pChev, pTitle);
          heading.appendChild(pBtn);

          pBtn.addEventListener('click', (e) => {
            e.stopPropagation();
            panel.dataset.progUserToggled = '1';
            setPanelOpen(panel, panel.dataset.panelOpen !== 'true');
            syncToolbar();
          });
        }

        head.addEventListener('click', (e) => {
          if (e.target.closest('button, a, input, select, textarea, label, [role="tab"]')) return;
          panel.dataset.progUserToggled = '1';
          setPanelOpen(panel, panel.dataset.panelOpen !== 'true');
          syncToolbar();
        });

        bodyWrap.addEventListener('beforematch', () => {
          setPanelOpen(panel, true);
          syncToolbar();
        });
      });

      const applyDefaultPanelStates = (respectUser) => {
        const mobile = isMobile();
        let firstVisibleOpened = false;
        panels.forEach((panel) => {
          if (respectUser && panel.dataset.progUserToggled === '1') {
            if (!panel.hidden) firstVisibleOpened = true;
            return;
          }
          if (panel.hidden) {
            setPanelOpen(panel, true);
          } else if (!firstVisibleOpened) {
            setPanelOpen(panel, true);
            firstVisibleOpened = true;
          } else {
            setPanelOpen(panel, !mobile);
          }
        });
        syncToolbar();
      };

      applyDefaultPanelStates(false);
      containerStates.push(applyDefaultPanelStates);

      if (toggleAllBtn && !toggleAllBtn.dataset.progWired) {
        toggleAllBtn.dataset.progWired = '1';
        toggleAllBtn.addEventListener('click', () => {
          const expand = toggleAllBtn.getAttribute('aria-expanded') !== 'true';
          panels.forEach((p) => {
            if (!p.hidden) {
              p.dataset.progUserToggled = '1';
              setPanelOpen(p, expand);
            }
          });
          syncToolbar();
        });
      }
    });

    if (!document.documentElement.dataset.progMqWired) {
      document.documentElement.dataset.progMqWired = '1';
      mobileMq.addEventListener('change', () => {
        const mobile = isMobile();
        document.querySelectorAll('.peek-card[data-prog-init="1"]').forEach((card) => {
          if (card.dataset.progUserToggled !== '1') setPeekCardExpanded(card, !mobile);
        });
        containerStates.forEach((fn) => fn(true));
      });
    }
  }

  document.getElementById('tab-peek').addEventListener('click', () => setMode('peek'));
  document.getElementById('tab-control').addEventListener('click', () => setMode('control'));
  document.getElementById('peek-open-control').addEventListener('click', () => setMode('control'));
  document.getElementById('peek-goto-control-2').addEventListener('click', () => setMode('control'));
  for (let i = 2; i <= 12; i++) {
    document.getElementById(`b${i}-peek-open-control`)?.addEventListener('click', () => setMode('control'));
    document.getElementById(`b${i}-peek-goto-ctrl-2`)?.addEventListener('click', () => setMode('control'));
  }

  document.addEventListener('click', (e) => {
    const wsBtn = e.target.closest('.ws-tab[data-ws], .mobile-bottom-nav [data-ws]');
    if (wsBtn) {
      selectWorkspace(wsBtn.dataset.ws);
      return;
    }
    const crmBtn = e.target.closest('[data-open-buyer-crm]');
    if (crmBtn) {
      const actor = crmBtn.dataset.actor || '';
      const pk = crmBtn.dataset.pageKey || activeCharacter || 'sofia';
      if (actor) openBuyerCrm(actor, pk === 'all' ? 'sofia' : pk);
      return;
    }
    const bottomBlkBtn = e.target.closest('[data-bottom-block]');
    if (bottomBlkBtn) {
      selectBlock(Number(bottomBlkBtn.dataset.bottomBlock));
      return;
    }
    const blkBtn = e.target.closest('[data-block]');
    if (blkBtn) selectBlock(Number(blkBtn.dataset.block));
  });

  // Dark Mode (#btn-theme-toggle)
  function applyTheme(theme) {
    const clean = theme === 'dark' ? 'dark' : 'light';
    document.documentElement.dataset.theme = clean;
    const btn = document.getElementById('btn-theme-toggle');
    if (btn) {
      btn.textContent = clean === 'dark' ? '☀️' : '🌙';
      btn.setAttribute('aria-pressed', String(clean === 'dark'));
      btn.title = clean === 'dark' ? 'Switch to Light Mode' : 'Switch to Dark Mode';
    }
    try { localStorage.setItem('station_theme', clean); } catch (_) {}
  }

  (() => {
    let initial = 'light';
    try {
      const saved = localStorage.getItem('station_theme');
      if (saved === 'dark' || saved === 'light') {
        initial = saved;
      } else if (window.matchMedia?.('(prefers-color-scheme: dark)').matches) {
        initial = 'dark';
      }
    } catch (_) {}
    applyTheme(initial);
    document.getElementById('btn-theme-toggle')?.addEventListener('click', () => {
      applyTheme(document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark');
    });
  })();

  // Clickable Safety Badge (#hero-safety-pill / #b10-score-pill / #hero-badge)
  function navigateFromSafetyBadge() {
    const countLocked = (ov) => (ov?.items || []).filter(
      (it) => it.status === 'unconfirmed_locked' || it.status === 'locked_never' || it.status === 'failed_before_send'
    ).length;
    const b4Locked = countLocked(engState.b4.overview);
    const b3Locked = countLocked(engState.b3.overview);
    const totalLocked = b4Locked + b3Locked + Number(latestBlock10?.safety_state?.locked_count || 0);
    if (totalLocked > 0) {
      const targetBlk = b4Locked > 0 ? 4 : 3;
      const targetKey = targetBlk === 4 ? 'b4' : 'b3';
      selectWorkspace('inbox', { block: targetBlk });
      setEngagementSubtab(targetKey, 'locked');
      notify(`Showing ${totalLocked} item(s) in Needs Review`);
      return;
    }
    selectBlock(10);
  }
  for (const sid of ['hero-safety-pill', 'b10-score-pill', 'hero-badge']) {
    const sEl = document.getElementById(sid);
    if (sEl) {
      sEl.style.cursor = 'pointer';
      sEl.addEventListener('click', navigateFromSafetyBadge);
    }
  }

  document.getElementById('bottom-more-btn')?.addEventListener('click', () => {
    openDrawer();
  });

  // Smooth scroll-direction auto-hide for mobile thumb-zone bottom bar
  (() => {
    const bottomNav = document.querySelector('.mobile-bottom-nav');
    if (!bottomNav) return;
    let lastY = Math.max(0, window.scrollY);
    window.addEventListener('scroll', () => {
      const maxY = Math.max(0, document.documentElement.scrollHeight - window.innerHeight);
      const y = Math.max(0, Math.min(window.scrollY, maxY));
      if (y === lastY) return;
      if (y <= 60) {
        bottomNav.classList.remove('is-hidden');
      } else if (y > lastY) {
        bottomNav.classList.add('is-hidden');
      } else {
        bottomNav.classList.remove('is-hidden');
      }
      lastY = y;
    }, { passive: true });
  })();

  try {
    const savedMode = localStorage.getItem('snc_mode');
    if (savedMode === 'control' || savedMode === 'peek') currentMode = savedMode;
    const rawBlk = localStorage.getItem('snc_block');
    if (rawBlk !== null) {
      const savedBlk = Number(rawBlk);
      if (Number.isInteger(savedBlk) && savedBlk >= 0 && savedBlk <= 13) activeBlock = savedBlk;
    }
    const savedChar = localStorage.getItem('snc_active_char');
    if (savedChar && ['all', 'sofia', 'carlos', 'lupita', 'maya'].includes(savedChar)) {
      activeCharacter = savedChar;
    }
  } catch (_) {}
  syncVisibility();
  updateCharBarUI();
  syncGlobalCharacterTargets();

  // Confirmation Dialog
  const confirmDialog = document.getElementById('confirm-dialog');
  function openConfirm(title, message, confirmLabel, onConfirm) {
    if (!confirmDialog || confirmInFlight) return;
    document.getElementById('confirm-title').textContent = title;
    document.getElementById('confirm-message').textContent = message;
    const okBtn = document.getElementById('confirm-ok-btn');
    if (okBtn) {
      okBtn.textContent = confirmLabel;
      okBtn.disabled = false;
    }
    pendingConfirmAction = onConfirm;
    if (!confirmDialog.open) confirmDialog.showModal();
  }

  confirmDialog?.addEventListener('close', async () => {
    const val = confirmDialog.returnValue;
    confirmDialog.returnValue = '';
    const fn = pendingConfirmAction;
    pendingConfirmAction = null;
    if (val === 'confirm' && typeof fn === 'function' && !confirmInFlight) {
      confirmInFlight = true;
      try {
        await fn();
      } catch (err) {
        if (err?.message !== 'AUTH_REQUIRED') notify(`Action error: ${err?.message || err}`);
      } finally {
        confirmInFlight = false;
      }
    }
  });

  // Auth Lock Modal (protects remote Funnel & LAN sessions)
  const authDialog = document.getElementById('auth-dialog');
  const authForm = document.getElementById('auth-form');
  const authPass = document.getElementById('auth-pass');
  const authErr = document.getElementById('auth-error');

  function showAuthGate(message) {
    if (!authDialog) return;
    if (message) {
      authErr.textContent = message;
      authErr.hidden = false;
    } else {
      authErr.hidden = true;
    }
    if (!authDialog.open) authDialog.showModal();
    setTimeout(() => authPass?.focus(), 40);
  }

  // Auth Password Eye Toggle (#auth-pass-toggle)
  document.getElementById('auth-pass-toggle')?.addEventListener('click', (e) => {
    const btn = e.currentTarget;
    if (!authPass) return;
    const nextType = authPass.type === 'password' ? 'text' : 'password';
    authPass.type = nextType;
    btn.setAttribute('aria-pressed', String(nextType === 'text'));
    btn.textContent = nextType === 'text' ? '🙈' : '👁️';
  });

  authDialog?.addEventListener('cancel', (e) => { e.preventDefault(); });

  authForm?.addEventListener('submit', async (e) => {
    e.preventDefault();
    const btn = document.getElementById('auth-submit');
    btn.disabled = true;
    authErr.hidden = true;
    try {
      const resp = await fetch('api/v1/auth/login', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ passphrase: authPass.value }),
      });
      const data = await resp.json();
      if (!resp.ok) {
        authErr.textContent = data.error || 'Invalid access code';
        authErr.hidden = false;
        authPass.select();
        return;
      }
      authPass.value = '';
      authDialog.close();
      if (!applyHashRoute(window.location.hash, { suppressHash: true })) {
        selectWorkspace('today');
      } else if (window.location.hash === '') {
        selectWorkspace('today');
      }
      await refreshRuntime(true, true);
      refreshProfilesOverview(true);
      refreshActiveBlockNow(true);
      startPolling();
      notify('Session unlocked');
    } catch (err) {
      authErr.textContent = err.message;
      authErr.hidden = false;
    } finally {
      btn.disabled = false;
    }
  });

  document.getElementById('btn-logout')?.addEventListener('click', async () => {
    try { await fetch('api/v1/auth/logout', { method: 'POST' }); } catch (_) {}
    showAuthGate('Session locked. Enter code to continue.');
  });

  // API helpers (relative URLs work identically on /node-control/ and /)
  async function api(method, url, body) {
    const cleanUrl = url.replace(/^\/+/, '');
    const opts = { method, headers: {}, credentials: 'same-origin' };
    if (typeof AbortSignal !== 'undefined' && typeof AbortSignal.timeout === 'function') {
      opts.signal = AbortSignal.timeout(12000);
    }
    if (body !== undefined) {
      opts.headers['Content-Type'] = 'application/json';
      opts.body = JSON.stringify(body);
    }
    const resp = await fetch(cleanUrl, opts);
    const rawText = await resp.text();
    let data = {};
    if (rawText) {
      try {
        data = JSON.parse(rawText);
      } catch (_) {
        if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
        throw new Error(`Invalid JSON response (HTTP ${resp.status})`);
      }
    }
    if (resp.status === 401 && data.auth_required) {
      showAuthGate('');
      throw new Error('AUTH_REQUIRED');
    }
    if (!resp.ok) throw new Error(data.error || `HTTP ${resp.status}`);
    return data;
  }

  function renderBlock1FleetStrip() {
    const strip = document.getElementById('b1-fleet-strip');
    if (!strip) return;
    const profiles = latestProfilesOverview?.profiles || [];
    const summary = latestProfilesOverview?.summary || {};
    const activePages = summary.active_profiles ?? (profiles.length ? profiles.filter((p) => p.enabled).length : null);
    const totalPages = profiles.length || (activePages != null ? activePages : null);
    const replies24h = summary.dms_today != null || summary.c2dms_today != null || summary.public_today != null
      ? Number(summary.dms_today || 0) + Number(summary.c2dms_today || 0) + Number(summary.public_today || 0)
      : profiles.length
      ? profiles.reduce((acc, p) => acc + Number(p.metrics?.dms_day || 0) + Number(p.metrics?.c2dm_day || 0) + Number(p.metrics?.public_day || 0), 0)
      : null;
    const sc = latestBlock10?.score;
    const rtLvl = latestRuntime?.humanized?.level || 'ok';
    const safetyTxt = sc ? `Safety ${sc.score}/100 · ${sc.threat}` : (rtLvl === 'ok' ? 'Safety: Protected' : `Safety: ${rtLvl.toUpperCase()}`);
    const safetyLvl = sc?.level || rtLvl;
    const nodes = Array.isArray(latestProfilesOverview?.nodes) ? latestProfilesOverview.nodes : [];
    const nodesOnline = summary.nodes_online ?? nodes.filter((n) => n.ok).length;
    const nodesTotal = summary.nodes_total ?? nodes.length;
    const phonesTxt = nodesTotal > 1 ? `${nodesOnline}/${nodesTotal} Phones Online` : '';
    const pagesTxt = activePages != null ? `${activePages}/${totalPages} Active Pages` : 'Pages: syncing...';
    const repliesTxt = replies24h != null ? `${replies24h} replies (24h)` : '24h replies: —';
    const sig = `${phonesTxt}|${pagesTxt}|${repliesTxt}|${safetyTxt}|${safetyLvl}`;
    updateContainerWithSig(strip, sig, () => {
      const chips = [];
      if (phonesTxt) {
        chips.push(safeEl('span', { className: `state-chip ${nodesOnline === nodesTotal ? 'ok' : 'warn'}`.trim(), textContent: phonesTxt }));
      }
      chips.push(
        safeEl('span', { className: `state-chip ${activePages > 0 ? 'ok' : ''}`.trim(), textContent: pagesTxt }),
        safeEl('span', { className: 'state-chip', textContent: repliesTxt }),
        safeEl('span', { className: `state-chip ${safetyLvl}`.trim(), textContent: safetyTxt })
      );
      strip.replaceChildren(...chips);
    });
  }

  function renderRuntime(rt) {
    latestRuntime = rt;
    document.getElementById('offline-banner').hidden = true;

    const h = rt.humanized;
    const node = rt.node;
    const ps = rt.phone_station;
    const batt = rt.hardware.battery;
    const ram = rt.hardware.ram;

    // Header & Rail sync (updates BOTH desktop rail AND cloned mobile drawer)
    const nodeNameText = `${node.name} · ${node.page_name}`;
    const nodeIpText = `${node.tailscale_ip} · ${node.id.split('-')[0]}`;
    document.getElementById('mobile-node-name').textContent = `${node.name} · ${node.page_name.split(' ')[0]}`;
    document.getElementById('mobile-led').className = `led ${h.level}`;
    document.getElementById('mobile-live-pill').textContent = 'Live';
    document.querySelectorAll('[data-role="rail-node-led"]').forEach((el) => { el.className = `led ${h.level}`; });
    document.querySelectorAll('[data-role="rail-node-name"]').forEach((el) => { el.textContent = nodeNameText; });
    document.querySelectorAll('[data-role="rail-node-ip"]').forEach((el) => { el.textContent = nodeIpText; });
    document.querySelectorAll('[data-role="rail-node-badge"]').forEach((el) => {
      el.textContent = h.level === 'ok' ? 'Live' : h.level === 'warn' ? 'Warn' : 'Alert';
    });
    document.getElementById('sync-status').textContent = `Live · ${new Date().toTimeString().slice(0, 8)}`;

    // VIEW 1: EASY PEEK
    document.getElementById('peek-hero').className = `peek-hero ${h.level}`;
    document.getElementById('peek-badge').className = `status-badge ${h.level}`;
    document.getElementById('peek-led').className = `led ${h.level}`;
    document.getElementById('peek-badge-text').textContent = h.badge;
    document.getElementById('peek-verdict').textContent = stripNoneTemp(h.verdict);
    document.getElementById('peek-explain').textContent = stripNoneTemp(h.explain);

    const quickFixBtn = document.getElementById('peek-quick-fix');
    if (h.cta) {
      quickFixBtn.hidden = false;
      quickFixBtn.textContent = h.cta;
      quickFixBtn.dataset.action = h.cta_action;
    } else {
      quickFixBtn.hidden = true;
    }

    for (const key of ['power', 'brave', 'independence', 'speed']) {
      const c = h.cards[key];
      const chip = document.getElementById(`pk-${key}-chip`);
      chip.textContent = c.chip;
      chip.className = `state-chip ${c.level}`;
      document.getElementById(`pk-${key}-human`).textContent = stripNoneTemp(c.headline);
      document.getElementById(`pk-${key}-why`).textContent = stripNoneTemp(c.detail);
    }
    document.getElementById('peek-last-check').textContent = stripNoneTemp(h.footer);
    renderBlock1FleetStrip();

    // VIEW 2: FULL CONTROL
    const alertStrip = document.getElementById('alert-strip');
    if (h.level !== 'ok') {
      alertStrip.hidden = false;
      alertStrip.className = `alert-strip ${h.level}`;
      document.getElementById('alert-title').textContent = stripNoneTemp(h.verdict);
      document.getElementById('alert-desc').textContent = stripNoneTemp(h.explain);
      const fixBtn = document.getElementById('btn-alert-fix');
      fixBtn.textContent = h.cta || 'Run Auto-Heal';
      fixBtn.dataset.action = h.cta_action || 'auto_heal';
    } else {
      alertStrip.hidden = true;
    }

    document.getElementById('node-heading').textContent = `${node.name} · Runtime & 24/7 Control`;
    document.getElementById('hero-badge').className = `status-badge ${h.level}`;
    document.getElementById('hero-led').className = `led ${h.level}`;
    document.getElementById('hero-badge-text').textContent = h.badge;
    document.getElementById('spec-device-id').textContent = node.id;
    document.getElementById('spec-apk-ver').textContent = ps.version;
    document.getElementById('spec-uptime').textContent = node.uptime_human;
    document.getElementById('spec-ts-ip').textContent = node.tailscale_ip;
    document.getElementById('spec-recoveries').textContent = String(rt.watchdog.recoveries || 0);

    // Physical Phone Twin
    const twinBox = document.getElementById('twin-app-box');
    const twinLevel = !ps.reachable || !ps.a11y_connected || ps.device_locked ? 'fault' : ps.brave_focused ? 'ok' : 'warn';
    twinBox.className = `phone-app-state ${twinLevel}`;
    document.getElementById('twin-clock').textContent = `${new Date().toTimeString().slice(0, 5)} · ${batt.plugged === 'PLUGGED_AC' ? 'AC' : batt.plugged}`;
    document.getElementById('twin-batt').textContent = batt.available ? `${batt.percentage}% · ${formatBatteryTemp(batt.temperature)}` : 'n/a';
    document.getElementById('twin-screen-title').textContent = !ps.reachable
      ? 'Phone Station unreachable'
      : ps.device_locked
      ? 'Screen locked (fail-closed)'
      : ps.brave_focused
      ? `Brave · ${node.page_name}`
      : 'Brave is in background';
    document.getElementById('twin-pkg').textContent = `pkg: ${ps.foreground_pkg || 'unknown'}`;
    document.getElementById('twin-lock').textContent = `${ps.device_locked ? 'LOCKED' : 'Unlocked'} · ${ps.screen_interactive ? 'Awake' : 'Asleep'}`;

    // Vitals
    const setVital = (prefix, chipText, level, val, pct, sub) => {
      const chipEl = document.getElementById(`${prefix}-chip`);
      chipEl.textContent = chipText;
      chipEl.className = `state-chip ${level}`;
      document.getElementById(`${prefix}-val`).textContent = val;
      const bar = document.getElementById(`${prefix}-bar`);
      bar.style.width = `${Math.max(4, Math.min(100, pct))}%`;
      bar.className = `meter-fill ${level === 'ok' ? '' : level}`.trim();
      document.getElementById(`${prefix}-sub`).textContent = sub;
    };

    const battCard = h.cards.power;
    setVital(
      'v-batt',
      battCard.chip,
      battCard.level,
      batt.available ? `${batt.percentage}% · ${formatBatteryTemp(batt.temperature)}` : 'Sensor n/a',
      batt.percentage ?? 50,
      batt.available ? `${batt.plugged} · ${batt.voltage || 0} mV · ${batt.health}` : 'Termux battery unavailable'
    );

    const ramUsedPct = ram.total_mb ? Math.round(((ram.total_mb - ram.available_mb) / ram.total_mb) * 100) : 0;
    setVital(
      'v-ram',
      h.cards.speed.chip,
      h.cards.speed.level,
      `${ram.available_mb.toLocaleString()} MB`,
      ramUsedPct,
      `of ${ram.total_mb.toLocaleString()} MB · APK ${ps.pss_mb ?? '?'} MB · Swap ${ram.swap_free_mb} MB free`
    );

    const braveCard = h.cards.brave;
    setVital(
      'v-a11y',
      braveCard.chip,
      braveCard.level,
      ps.reachable ? `${ps.latency_ms} ms` : 'Offline',
      ps.brave_focused ? 96 : ps.a11y_connected ? 65 : 12,
      `A11y ${ps.a11y_connected ? 'OK' : 'OFF'} · WS drops: ${ps.ws_reconnects} · Up ${ps.uptime_human}`
    );

    const healthySvcs = rt.services.filter((s) => s.state === 'ok').length;
    setVital(
      'v-net',
      h.cards.independence.chip,
      h.cards.independence.level,
      `${healthySvcs} / ${rt.services.length} up`,
      Math.round((healthySvcs / Math.max(1, rt.services.length)) * 100),
      `Tailscale ${node.tailscale_ip} · Zero Mac needed`
    );

    // Services Table
    const tbody = document.getElementById('services-tbody');
    tbody.innerHTML = '';
    for (const svc of rt.services) {
      const tr = document.createElement('tr');
      const restartDisabled = svc.restartable ? '' : 'disabled title="Managed directly by Android/Tailscale"';
      tr.innerHTML = `
        <th scope="row"><span class="svc-name"></span><span class="svc-role"></span></th>
        <td class="mono" data-label="Endpoint"></td>
        <td data-label="Status"><span class="state-chip ${svc.state}"></span></td>
        <td class="mono" data-label="Footprint"></td>
        <td class="actions-cell">
          <div class="row-actions">
            <button type="button" class="btn btn-sm" data-ping="${svc.id}">Ping</button>
            <button type="button" class="btn btn-sm" data-restart="${svc.id}" ${restartDisabled}>${svc.id === 'brave' ? 'Focus' : 'Restart'}</button>
          </div>
        </td>
      `;
      tr.querySelector('.svc-name').textContent = svc.name;
      tr.querySelector('.svc-role').textContent = svc.role;
      tr.children[1].textContent = svc.endpoint;
      tr.querySelector('.state-chip').textContent = svc.label;
      tr.children[3].textContent = svc.metric;
      tbody.appendChild(tr);
    }
    document.getElementById('svc-summary').textContent = `${healthySvcs} / ${rt.services.length} healthy`;

    // Termux:Boot list
    const bootOl = document.getElementById('boot-list');
    bootOl.innerHTML = '';
    for (const b of rt.boot_scripts) {
      const li = document.createElement('li');
      li.className = 'boot-step';
      li.innerHTML = `
        <span class="boot-num"></span>
        <div><span class="boot-file"></span><span class="boot-desc"></span></div>
        <span class="state-chip ${b.state}"></span>
      `;
      li.querySelector('.boot-num').textContent = String(b.order);
      li.querySelector('.boot-file').textContent = b.name;
      li.querySelector('.boot-desc').textContent = b.description;
      li.querySelector('.state-chip').textContent = b.label;
      bootOl.appendChild(li);
    }

    // 24/7 Guards switches
    document.querySelectorAll('input[type="checkbox"][switch][data-guard]').forEach((sw) => {
      const k = sw.dataset.guard;
      if (k in rt.guards) sw.checked = Boolean(rt.guards[k]);
    });

    // Event log
    const logUl = document.getElementById('log-list');
    logUl.innerHTML = '';
    for (const ev of rt.events || []) {
      const li = document.createElement('li');
      li.className = 'log-entry';
      const cls = ev.level === 'fault' ? 'log-lvl-fault' : ev.level === 'warn' ? 'log-lvl-warn' : 'log-lvl-ok';
      const tag = ev.level === 'fault' ? '[FAULT]' : ev.level === 'warn' ? '[WARN]' : '[OK]';
      li.innerHTML = `<span class="log-time"></span><span class="${cls}">${tag}</span><span></span>`;
      li.children[0].textContent = ev.time || '--:--:--';
      li.children[2].textContent = ev.message || '';
      logUl.appendChild(li);
    }
  }

  function renderBlock2(b2) {
    latestBlock2 = b2;
    const h = b2.humanized;
    const ai = b2.pocket_ai;
    const fl = b2.flow;

    // Easy Peek
    document.getElementById('b2-peek-hero').className = `peek-hero ${h.level}`;
    document.getElementById('b2-peek-badge').className = `status-badge ${h.level}`;
    document.getElementById('b2-peek-led').className = `led ${h.level}`;
    document.getElementById('b2-peek-badge-text').textContent = h.badge;
    document.getElementById('b2-peek-verdict').textContent = h.verdict;
    document.getElementById('b2-peek-explain').textContent = h.explain;
    const cta = document.getElementById('b2-peek-cta');
    cta.textContent = h.cta || 'Test AI reply ($0)';
    cta.dataset.action = h.cta_action || 'test_ai_preset';

    const plBadge = document.getElementById('b2-product-lock-badge');
    if (plBadge) {
      const pl = b2.product_lock || {};
      const plReady = Boolean(pl.ready);
      const stagedCnt = pl.personas_staged
        ? Object.values(pl.personas_staged).filter(Boolean).length
        : (pl.persona_staged ? 1 : 0);
      const totalPersonas = pl.personas_staged ? Object.keys(pl.personas_staged).length : 1;
      plBadge.className = `state-chip ${plReady ? 'ok' : 'fault'}`;
      plBadge.textContent = plReady
        ? `Product Lock: READY (Jar + ${stagedCnt}/${totalPersonas} Personas)`
        : `Product Lock: MISSING (${pl.jar_staged ? 'Jar OK' : 'No Jar'})`;
    }

    for (const k of ['ai', 'lint', 'flow', 'guard']) {
      const c = h.cards[k];
      const chip = document.getElementById(`b2-pk-${k}-chip`);
      chip.textContent = c.chip;
      chip.className = `state-chip ${c.level}`;
      document.getElementById(`b2-pk-${k}-human`).textContent = c.headline;
      document.getElementById(`b2-pk-${k}-why`).textContent = c.detail;
    }
    document.getElementById('b2-peek-footer').textContent = h.footer;

    // Full Control Vitals
    const setV = (id, chipText, lvl, val, pct, sub) => {
      const chip = document.getElementById(`${id}-chip`);
      chip.textContent = chipText;
      chip.className = `state-chip ${lvl}`;
      document.getElementById(`${id}-val`).textContent = val;
      const bar = document.getElementById(`${id}-bar`);
      bar.style.width = `${Math.max(4, Math.min(100, pct))}%`;
      bar.className = `meter-fill ${lvl === 'ok' ? '' : lvl}`.trim();
      document.getElementById(`${id}-sub`).textContent = sub;
    };

    const lastMs = ai.stats?.last_latency_ms;
    setV(
      'b2-v-ai',
      ai.label,
      ai.state,
      ai.reachable ? (lastMs ? `${(lastMs / 1000).toFixed(1)} s` : `${ai.latency_ms} ms`) : 'Offline',
      ai.reachable ? 94 : 8,
      `${ai.model} · ${ai.cost_mode} · Tests: ${ai.stats?.tests_passed || 0}/${ai.stats?.tests_run || 0}`
    );

    setV(
      'b2-v-ck',
      ai.cookies_ready ? 'Fresh' : 'Missing',
      ai.cookies_ready ? ai.state : 'fault',
      ai.cookie_age_human,
      ai.cookies_ready ? 92 : 10,
      `${ai.cookie_size_bytes || 0} B · auto-synced by jazolino-pocket`
    );

    const floorPct = fl.starting_balance ? Math.round((fl.live_balance / fl.starting_balance) * 100) : 0;
    setV(
      'b2-v-fl',
      fl.label || 'Unknown',
      fl.state || 'warn',
      `${(fl.live_balance || 0).toLocaleString()} cr`,
      floorPct,
      `Hard floor ${(fl.hard_floor_balance || 0).toLocaleString()} cr · ${fl.total_clips || 0} clips made`
    );

    const remPct = fl.authorized_budget ? Math.round((fl.budget_remaining / fl.authorized_budget) * 100) : 0;
    setV(
      'b2-v-bg',
      `~${fl.clips_remaining_est || 0} clips`,
      fl.state || 'ok',
      `${(fl.budget_remaining || 0).toLocaleString()} cr`,
      remPct,
      `Spent ${(fl.spent_total || 0).toLocaleString()} / ${(fl.authorized_budget || 0).toLocaleString()} cr (24 cr/clip)`
    );

    document.getElementById('b2-flow-account').textContent = `${fl.account || 'Flow'} · ${(fl.project_url || '').replace('https://', '')}`;
    document.getElementById('b2-clips-count').textContent = `${fl.total_clips || 0} total clips`;

    // Flow Generate & Download Live Job Banner
    const job = b2.flow_job || {};
    const jBox = document.getElementById('b2-flow-job-box');
    const jBtn = document.getElementById('b2-btn-gen-flow');
    if (job.state && job.state !== 'idle') {
      jBox.hidden = false;
      jBox.className = `flow-job-banner ${job.state === 'done' ? 'ok' : job.state === 'error' ? 'fault' : ''}`.trim();
      document.getElementById('b2-flow-job-title').textContent =
        job.state === 'running' ? 'Generating 9:16 video on S20 FE...' :
        job.state === 'done' ? 'Video generated & downloaded!' : 'Flow job failed';
      document.getElementById('b2-flow-job-stage').textContent = job.error || job.stage || '';
      if (jBtn) jBtn.disabled = Boolean(job.running);
    } else {
      jBox.hidden = true;
      if (jBtn) jBtn.disabled = false;
    }

    // Recent Clips Table
    const tbody = document.getElementById('b2-clips-tbody');
    tbody.innerHTML = '';
    for (const c of fl.recent_clips || []) {
      const tr = document.createElement('tr');
      tr.innerHTML = `
        <th scope="row"><span class="svc-name mono"></span></th>
        <td data-label="Model"></td>
        <td class="mono" data-label="Credits"></td>
        <td class="mono" data-label="Balance after"></td>
        <td class="mono" data-label="Size &amp; date"></td>
      `;
      tr.querySelector('.svc-name').textContent = c.clip_id;
      tr.children[1].textContent = c.model;
      tr.children[2].textContent = `-${c.credits} cr`;
      tr.children[3].textContent = `${c.balance_after.toLocaleString()} cr`;
      tr.children[4].textContent = `${c.size_mb} MB · ${c.ts}`;
      tbody.appendChild(tr);
    }
  }

  async function refreshBlock2(silent = true) {
    return runWithInFlight('b2', async () => {
      try {
        const b2 = await api('GET', 'api/v1/block2/status');
        renderBlock2(b2);
        if (!silent) notify('AI & Flow status refreshed');
      } catch (err) {
        if (err.message !== 'AUTH_REQUIRED' && !silent) notify(`Block 2 refresh failed: ${err.message}`);
      }
    });
  }

  let b3FunnelActiveBucket = '';
  let b3FunnelListCollapsed = false;

  const B3_CLOSER_CHIPS = {
    gomitas: 'Son 2 gomitas sin azúcar con la cena como parte de tu rutina diaria de bienestar.',
    giftcard: 'Si no usas tarjeta, puedes pedirlas con una Gift Card de Amazon comprada en efectivo en Walmart, CVS o Walgreens.',
    amazon: 'Se vende únicamente en Amazon EE. UU. (~$32–$40 por 60 gomitas, aparece como Rootation Berberine Gummies).',
  };

  function detectB3BuyerIntents(lead) {
    if (!lead || typeof lead !== 'object') return [];
    const txt = [lead.preview, lead.last_message, lead.reason, lead.persona_badge, lead.vip_alert]
      .filter(Boolean)
      .join(' ')
      .toLowerCase();
    const intents = [];
    if (lead.vip_alert || /\b(vip|mayoreo|mayorista|distribui|reembolso|queja|estafa)\b/i.test(txt)) {
      intents.push({ label: 'VIP', tone: 'fault' });
    }
    if (/\b(sin tarjeta|no tengo tarjeta|efectivo|cash|gift\s*card|tarjeta|d[eé]bito|pago|pagar)\b/i.test(txt)) {
      intents.push({ label: 'Sin Tarjeta', tone: 'warn' });
    }
    if (/\b(precio|cuesta|cu[aá]nto|vale|costo|d[oó]lar|\$)\b/i.test(txt)) {
      intents.push({ label: 'Precio', tone: 'accent' });
    }
    if (/\b(link|enlace|amazon|d[oó]nde|c[oó]mo compro|como compro|pedir|comprar|tienda|p[aá]gina)\b/i.test(txt)) {
      intents.push({ label: 'Link', tone: 'ok' });
    }
    if (/(\?|ingredient|gomitas?|sirve|funciona|tomo|toma|c[oó]mo se|ingl[eé]s|espa[nñ]ol|env[ií]o|ayuda|duda)/i.test(txt)) {
      intents.push({ label: 'Duda', tone: 'neutral' });
    }
    return intents.slice(0, 3);
  }

  function renderB3IntentPills(lead) {
    const intents = detectB3BuyerIntents(lead);
    if (!intents.length) return null;
    return safeEl(
      'div',
      { className: 'b3-intent-strip' },
      ...intents.map((it) => safeEl('span', { className: `b3-intent-pill is-${it.tone}`, textContent: it.label }))
    );
  }

  function renderB3ScoreMeter(score, tier) {
    const num = Math.max(0, Math.min(100, Math.round(Number(score || 0))));
    const tone = tier === 'hot' ? 'is-hot' : tier === 'replied' ? 'is-replied' : 'is-warm';
    return safeEl(
      'div',
      { className: 'b3-score-meter', title: `Lead score ${num}/100` },
      safeEl('div', { className: `b3-score-fill ${tone}`, style: { width: `${Math.max(6, num)}%` } })
    );
  }

  function renderB3ChatBubbles(container, draft) {
    if (!container) return;
    container.classList.add('b3-chat-thread');
    container.replaceChildren();
    const buyerName = draft?.header_lock_buyer || 'Buyer';
    const pageShort = engAccountShort(draft?.page_key || getEngPageKey('b3') || 'sofia');
    const pageMsgs = Array.isArray(draft?.page_messages) ? draft.page_messages.filter(Boolean).slice(-3) : [];
    const buyerMsgs = Array.isArray(draft?.buyer_messages) ? draft.buyer_messages.filter(Boolean).slice(-5) : [];

    if (!pageMsgs.length && !buyerMsgs.length) {
      container.appendChild(safeEl('div', { className: 'b3-chat-empty', textContent: 'No message preview captured yet.' }));
      return;
    }

    for (const msg of pageMsgs) {
      container.appendChild(
        safeEl(
          'div',
          { className: 'b3-chat-row is-page' },
          safeEl(
            'div',
            { className: 'b3-chat-bubble is-page' },
            safeEl('span', { className: 'b3-chat-sender', textContent: `${pageShort} ` }),
            safeEl('span', { className: 'b3-chat-text', textContent: String(msg) })
          )
        )
      );
    }
    for (const msg of buyerMsgs) {
      container.appendChild(
        safeEl(
          'div',
          { className: 'b3-chat-row is-buyer' },
          safeEl(
            'div',
            { className: 'b3-chat-bubble is-buyer' },
            safeEl('span', { className: 'b3-chat-sender', textContent: `${buyerName} ` }),
            safeEl('span', { className: 'b3-chat-text', textContent: String(msg) })
          )
        )
      );
    }
  }

  function updateB3DraftCharCounter(textareaId, counterId) {
    const ta = document.getElementById(textareaId);
    const out = document.getElementById(counterId);
    if (!ta || !out) return;
    const len = (ta.value || '').length;
    out.textContent = len > 410 ? `${len} / 340 ideal · 410 max (over)` : `${len} / 340 ideal · 410 max`;
    out.classList.remove('is-ok', 'is-warn', 'is-fault');
    if (len > 410) out.classList.add('is-fault');
    else if (len > 340) out.classList.add('is-warn');
    else if (len > 0) out.classList.add('is-ok');
  }

  function syncAllB3DraftCounters() {
    updateB3DraftCharCounter('b3-peek-draft-text', 'b3-peek-draft-count');
    updateB3DraftCharCounter('b3-ctrl-draft-text', 'b3-ctrl-draft-count');
  }

  function appendB3CloserChip(chipKey, targetId) {
    const ta = document.getElementById(targetId);
    if (!ta) return;
    let phrase = '';
    if (chipKey === 'link') {
      const dmLink = String(latestBlock3?.active_draft?.dm_link || latestBlock3?.dm_link || '').trim();
      if (!dmLink) {
        notify('Active page DM link not loaded yet — scan or refresh first');
        return;
      }
      if ((ta.value || '').includes(dmLink)) {
        notify('Active page link is already in this draft');
        return;
      }
      phrase = `Aquí tienes el enlace directo en Amazon EE. UU.: ${dmLink}`;
    } else {
      phrase = B3_CLOSER_CHIPS[chipKey] || '';
    }
    if (!phrase) return;
    const cur = (ta.value || '').trimEnd();
    ta.value = cur ? `${cur} ${phrase}` : phrase;
    ta.dispatchEvent(new Event('input', { bubbles: true }));
    syncAllB3DraftCounters();
    ta.focus();
  }

  function openB3NudgeReviewModal(draft) {
    if (!draft || !draft.ok) return;
    let dlg = document.getElementById('b3-nudge-modal');
    if (!dlg) {
      dlg = safeEl('dialog', {
        id: 'b3-nudge-modal',
        className: 'modal-dialog',
        closedby: 'any',
        'aria-labelledby': 'b3-nudge-modal-title',
      });
      document.body.appendChild(dlg);
    }

    const buyerName = String(draft.buyer || '');
    const pageKey = String(draft.page_key || 'sofia');
    const roundNum = Number(draft.round || 1);
    const dmLink = String(draft.dm_link || '');
    const hoursSilent = draft.candidate?.hours_silent;

    const textarea = safeEl('textarea', {
      id: 'b3-nudge-modal-text',
      className: 'field-textarea',
      rows: '4',
    });
    textarea.value = String(draft.reply_text || '');

    const charCounter = safeEl('span', {
      className: 'b3-char-counter mono',
      textContent: `${textarea.value.length} chars`,
    });
    textarea.addEventListener('input', () => {
      charCounter.textContent = `${textarea.value.length} chars`;
    });

    const cancelBtn = safeEl('button', { type: 'button', className: 'btn btn-sm', textContent: 'Cancel' });
    cancelBtn.addEventListener('click', () => dlg.close());

    const sendBtn = safeEl('button', { type: 'button', className: 'btn btn-sm btn-primary', textContent: 'Send Nudge' });
    sendBtn.addEventListener('click', async () => {
      const replyText = String(textarea.value || '').trim();
      if (!replyText) {
        notify('Nudge text cannot be empty');
        return;
      }
      await withBtnLock(sendBtn, async () => {
        try {
          const res = await api('POST', 'api/v1/block3/nudges/send', {
            buyer_name: buyerName,
            round: roundNum,
            reply_text: replyText,
            page_key: pageKey,
          });
          if (res?.result?.sent) {
            notify(`Sent R${roundNum} nudge to ${res.result.buyer || buyerName}`);
            dlg.close();
            if (latestBlock3) {
              if (res.nudges) latestBlock3.nudges = { ...(latestBlock3.nudges || {}), ...res.nudges, rates: res.rates || latestBlock3.nudges?.rates };
              renderBlock3(latestBlock3);
            }
            refreshBlock3(true);
          } else if (res?.result?.nudge_cancelled_replied) {
            notify(`Cancelled nudge for ${buyerName} — buyer already replied live!`);
            dlg.close();
            refreshBlock3(true);
          } else {
            notify(res?.result?.error || 'Could not send nudge');
          }
        } catch (err) {
          if (err.message !== 'AUTH_REQUIRED') notify(`Nudge send failed: ${err.message}`);
        }
      });
    });

    const body = safeEl(
      'div',
      { className: 'dialog-body b3-nudge-modal-body' },
      safeEl(
        'div',
        { className: 'vd-head' },
        safeEl('h2', { id: 'b3-nudge-modal-title', textContent: `Review R${roundNum} Recovery Nudge` }),
        safeEl('button', { type: 'button', className: 'btn btn-ghost btn-sm', 'aria-label': 'Close nudge review', textContent: '✕' })
      ),
      safeEl(
        'div',
        { className: 'b3-nudge-modal-meta' },
        safeEl('strong', { textContent: buyerName }),
        safeEl('span', { className: 'state-chip', textContent: pageKey }),
        safeEl('span', { className: 'state-chip ok', textContent: `R${roundNum}` }),
        hoursSilent != null ? safeEl('span', { className: 'state-chip warn', textContent: `${hoursSilent}h silent` }) : null
      ),
      dmLink ? safeEl('div', { className: 'b3-nudge-modal-link mono', textContent: `Link: ${dmLink}` }) : null,
      safeEl(
        'div',
        { className: 'b3-nudge-modal-label-row' },
        safeEl('label', { className: 'field-label', for: 'b3-nudge-modal-text', textContent: 'Spanish Recovery Nudge (Editable)' }),
        charCounter
      ),
      textarea
    );
    const closeX = body.querySelector('.vd-head button');
    if (closeX) closeX.addEventListener('click', () => dlg.close());

    const actions = safeEl('div', { className: 'dialog-actions' }, cancelBtn, sendBtn);
    dlg.replaceChildren(body, actions);
    if (!dlg.open) dlg.showModal();
  }

  function renderBlock3(b3) {
    latestBlock3 = b3;
    const h = b3.humanized;
    const r = b3.rates;
    const leads = b3.leads || [];
    const pending = leads.filter((l) => l.needs_reply);
    const hot = pending.filter((l) => l.tier === 'hot');

    // Easy Peek
    document.getElementById('b3-peek-hero').className = `peek-hero ${h.level}`;
    document.getElementById('b3-peek-badge').className = `status-badge ${h.level}`;
    document.getElementById('b3-peek-led').className = `led ${h.level}`;
    document.getElementById('b3-peek-badge-text').textContent = h.badge;
    document.getElementById('b3-peek-verdict').textContent = h.verdict;
    document.getElementById('b3-peek-explain').textContent = h.explain;
    document.getElementById('b3-peek-scan').textContent = 'Scan Brave Inbox';
    const autoBtn = document.getElementById('b3-peek-auto-btn');
    if (autoBtn) {
      autoBtn.textContent = b3.paused ? 'Start 24/7 Auto-Closer' : 'Pause 24/7 Auto-Closer (Safe)';
      autoBtn.className = b3.paused ? 'btn btn-primary btn-lg' : 'btn btn-danger btn-lg';
    }
    document.getElementById('b3-peek-toggle-pause').textContent = b3.paused ? 'Start 24/7 Auto' : 'Pause Closer (Safe)';

    const autoSt = b3.auto_closer || {};
    const stLine = document.getElementById('b3-auto-status-line');
    if (stLine) {
      stLine.textContent = autoSt.running_sweep
        ? `WORKING NOW: ${autoSt.current_buyer || 'Scanning Brave Inbox'}...`
        : autoSt.paused
        ? `PAUSED (Safe Manual Mode) · ${autoSt.last_summary || 'Ready'}`
        : `ACTIVE 24/7 · Next sweep in ${autoSt.next_sweep_in_sec}s · Auto-sent: ${autoSt.auto_sent_total} · ${autoSt.last_summary || ''}`;
    }
    const sweepBtn = document.getElementById('b3-btn-auto-sweep');
    if (sweepBtn) sweepBtn.disabled = Boolean(autoSt.running_sweep);
    if (autoSt.config) {
      const iSel = document.getElementById('b3-cfg-interval');
      const sSel = document.getElementById('b3-cfg-score');
      const mSel = document.getElementById('b3-cfg-max');
      if (iSel && document.activeElement !== iSel) iSel.value = String(autoSt.config.sweep_interval_sec);
      if (sSel && document.activeElement !== sSel) sSel.value = String(autoSt.config.min_score);
      if (mSel && document.activeElement !== mSel) mSel.value = String(autoSt.config.max_per_sweep);
    }

    for (const k of ['leads', 'pace', 'safety', 'mode']) {
      const c = h.cards[k];
      const chip = document.getElementById(`b3-pk-${k}-chip`);
      chip.textContent = c.chip;
      chip.className = `state-chip ${c.level}`;
      document.getElementById(`b3-pk-${k}-human`).textContent = c.headline;
      document.getElementById(`b3-pk-${k}-why`).textContent = c.detail;
    }
    document.getElementById('b3-peek-footer').textContent = h.footer;

    // Easy Peek VIP Alert Banner
    const dna = b3.clientele_dna || { total_profiles: 0, vip_alerts: [], persona_breakdown: [], top_objections: [], top_cities: [] };
    const vipBanner = document.getElementById('b3-vip-banner');
    if (dna.vip_alerts && dna.vip_alerts.length) {
      vipBanner.hidden = false;
      const v = dna.vip_alerts[0];
      document.getElementById('b3-vip-title').textContent = `VIP Alert: ${v.buyer} — ${v.alert}`;
      document.getElementById('b3-vip-desc').textContent = `${dna.vip_alerts.length} conversation(s) flagged for personal owner attention.`;
    } else {
      vipBanner.hidden = true;
    }

    // Easy Peek Hot Buyers Mini-List (with Persona + City + Intent pills + Score bar)
    const hotPanel = document.getElementById('b3-peek-hot-panel');
    const hotList = document.getElementById('b3-peek-hot-list');
    if (pending.length) {
      hotPanel.hidden = false;
      document.getElementById('b3-peek-hot-count').textContent = `${hot.length} hot · ${pending.length} waiting`;
      hotList.replaceChildren();
      for (const ld of pending.slice(0, 6)) {
        const lvl = ld.tier === 'hot' ? 'warn' : 'ok';
        const bRow = safeEl('div', { className: 'hot-lead-badges' });
        if (ld.persona_badge) bRow.appendChild(safeEl('span', { className: 'state-chip ok', textContent: ld.persona_badge }));
        if (ld.city_state) bRow.appendChild(safeEl('span', { className: 'state-chip', textContent: ld.city_state }));
        if (ld.human_muted) bRow.appendChild(safeEl('span', { className: 'state-chip warn', textContent: 'Human Muted' }));
        const intentStrip = renderB3IntentPills(ld);
        const msgEl = safeEl('p', { className: 'hot-lead-msg', textContent: `"${ld.preview || ''}"` });
        const b3HotTr = renderTranslateBar(ld.preview);
        const draftBtn = safeEl('button', {
          type: 'button',
          className: 'btn btn-sm btn-primary',
          dataset: { b3Draft: '1', buyer: ld.buyer, preview: ld.preview || '' },
          textContent: 'Draft $0 reply',
        });
        const card = safeEl(
          'div',
          { className: 'hot-lead-card' },
          safeEl(
            'div',
            { className: 'hot-lead-top' },
            safeEl('strong', { className: 'svc-name', textContent: ld.buyer }),
            safeEl(
              'div',
              { className: 'b3-score-stack' },
              safeEl('span', { className: `state-chip ${lvl}`, textContent: `${String(ld.tier || '').toUpperCase()} ${ld.score}` }),
              renderB3ScoreMeter(ld.score, ld.tier)
            )
          ),
          bRow,
          intentStrip,
          msgEl,
          b3HotTr,
          draftBtn
        );
        hotList.appendChild(card);
      }
    } else {
      hotPanel.hidden = true;
    }

    // Easy Peek Clientele DNA Insight Card
    const dnaPanel = document.getElementById('b3-peek-dna-panel');
    const dnaBody = document.getElementById('b3-peek-dna-body');
    if (dna.total_profiles > 0 && (dna.top_objections.length || dna.persona_breakdown.length)) {
      dnaPanel.hidden = false;
      const topObj = dna.top_objections[0];
      const topPer = dna.persona_breakdown[0];
      document.getElementById('b3-peek-dna-sub').textContent = `${dna.total_profiles} buyer dossiers remembered in SQLite`;
      dnaBody.innerHTML = '';
      const p1 = document.createElement('p');
      p1.style.margin = '0';
      p1.style.fontSize = '14px';
      p1.textContent = topObj
        ? `#1 real buyer signal (${topObj.pct}% of audience): ${topObj.label}${topObj.sample_quotes?.[0] ? ` — e.g. "${topObj.sample_quotes[0]}"` : ''}`
        : `Top recurring persona: ${topPer.label} (${topPer.pct}% of audience).`;
      dnaBody.appendChild(p1);
    } else {
      dnaPanel.hidden = true;
    }

    // Active Draft (synced to BOTH Easy Peek Approval Card & Full Control Workbench)
    const d = b3.active_draft;
    const pCard = document.getElementById('b3-peek-draft-card');
    const cEmpty = document.getElementById('b3-ctrl-draft-empty');
    const cBody = document.getElementById('b3-ctrl-draft-body');
    const cLint = document.getElementById('b3-ctrl-draft-lint');
    if (d && d.ok) {
      pCard.hidden = false;
      setHeadingText('b3-peek-draft-buyer', `Draft for ${d.header_lock_buyer}`);
      document.getElementById('b3-peek-draft-meta').textContent = `Header-Lock verified · ${(d.ai_latency_ms / 1000).toFixed(1)}s ($0) · sent=false`;
      const pLint = document.getElementById('b3-peek-draft-lint');
      pLint.textContent = d.lint_ok ? 'Compliance PASS' : 'Needs edit';
      pLint.className = `state-chip ${d.lint_ok ? 'ok' : 'warn'}`;
      renderB3ChatBubbles(document.getElementById('b3-peek-draft-quote'), d);
      const pLabel = document.querySelector('label[for="b3-peek-draft-text"]');
      if (pLabel) pLabel.textContent = `${engAccountShort(d.page_key || 'sofia')}'s reply (editable before sending)`;
      const pTxt = document.getElementById('b3-peek-draft-text');
      if (pTxt.dataset.buyer !== d.header_lock_buyer || !pTxt.value) {
        pTxt.value = d.draft_text;
        pTxt.dataset.buyer = d.header_lock_buyer;
      }

      cEmpty.hidden = true;
      cBody.hidden = false;
      cLint.hidden = false;
      cLint.textContent = d.lint_ok ? 'Compliance PASS' : 'Needs edit';
      cLint.className = `state-chip ${d.lint_ok ? 'ok' : 'warn'}`;
      document.getElementById('b3-ctrl-draft-meta').textContent = `asset_id=${d.asset_id_verified} · ${d.ai_provider}`;
      document.getElementById('b3-ctrl-draft-buyer').textContent = d.header_lock_buyer;
      const prof = d.profile || {};
      document.getElementById('b3-ctrl-draft-persona').textContent = prof.persona_badge || 'Persona';
      const cityChip = document.getElementById('b3-ctrl-draft-city');
      if (prof.city_state) {
        cityChip.hidden = false;
        cityChip.textContent = prof.city_state;
      } else {
        cityChip.hidden = true;
      }
      const muteBtn = document.getElementById('b3-btn-mute-active');
      if (muteBtn) muteBtn.textContent = prof.human_muted ? 'Unmute AI' : 'Mute 30m';

      const memStrip = document.getElementById('b3-ctrl-draft-memory');
      const memItems = [...(prof.notes || [])];
      if (prof.handling_guide) memItems.push(`Owner Playbook: ${prof.handling_guide}`);
      if (prof.profile_bio) memItems.push(`Profile: ${prof.profile_bio}`);
      if (memItems.length) {
        memStrip.hidden = false;
        memStrip.textContent = `Remembered Memory: ${memItems.join(' · ')}`;
      } else {
        memStrip.hidden = true;
      }

      renderB3ChatBubbles(document.getElementById('b3-ctrl-draft-msgs'), d);
      const cTxt = document.getElementById('b3-ctrl-draft-text');
      if (cTxt.dataset.buyer !== d.header_lock_buyer || !cTxt.value) {
        cTxt.value = d.draft_text;
        cTxt.dataset.buyer = d.header_lock_buyer;
      }
      syncAllB3DraftCounters();
      const issUl = document.getElementById('b3-ctrl-draft-issues');
      if (d.lint_issues && d.lint_issues.length) {
        issUl.hidden = false;
        issUl.innerHTML = '';
        for (const msg of d.lint_issues) {
          const li = document.createElement('li');
          li.textContent = msg;
          issUl.appendChild(li);
        }
      } else {
        issUl.hidden = true;
      }
      syncTargetTranslateBoxes(pCard);
      syncTargetTranslateBoxes(cBody);
    } else {
      pCard.hidden = true;
      cEmpty.hidden = false;
      cBody.hidden = true;
      cLint.hidden = true;
    }

    const formatTtfrShort = (sec) => {
      if (sec == null || Number(sec) < 0) return 'n/a';
      const s = Math.round(Number(sec));
      if (s < 60) return `${s}s`;
      if (s < 3600) return `${Math.round(s / 60)}m`;
      return `${(s / 3600).toFixed(1)}h`;
    };

    const renderFunnelInto = (container, funnel, pageScope) => {
      if (!container) return;
      if (!funnel || !funnel.counts) {
        container.replaceChildren(
          safeEl('div', { className: 'eng-empty', textContent: 'No DM funnel data yet — run Scan Brave Inbox to populate.' })
        );
        return;
      }
      const c = funnel.counts;
      const rates = funnel.rates || {};
      const sla = funnel.sla || {};
      const buckets = funnel.buckets || {};
      const topObj = Array.isArray(funnel.objections_breakdown) && funnel.objections_breakdown.length ? funnel.objections_breakdown[0] : null;
      const breakersMap = b3.breakers?.channels || {};
      const cockpitPages = Array.isArray(b3.cockpit?.pages) ? b3.cockpit.pages : [];
      const nudgesObj = b3.nudges || {};
      const nudgeStats = nudgesObj.stats || {};
      const nudgeRates = nudgesObj.rates || {};
      const nudgeCandidates = Array.isArray(nudgesObj.candidates) ? nudgesObj.candidates : [];
      const nudgeByKey = new Map();
      for (const nc of nudgeCandidates) {
        if (nc?.buyer_key) nudgeByKey.set(String(nc.buyer_key).toLowerCase(), nc);
        if (nc?.display_name) nudgeByKey.set(String(nc.display_name).trim().toLowerCase(), nc);
      }

      if (!b3FunnelActiveBucket) {
        b3FunnelActiveBucket = c.stalled_24h > 0 ? 'stalled_24h' : (c.waiting_hot > 0 ? 'waiting_hot' : 'link_sent');
      }

      const stages = [
        {
          key: 'waiting_hot',
          icon: '🔥',
          label: 'Waiting / Hot',
          count: Number(c.waiting_hot || 0),
          sub: `${Number(c.inquiry || 0)} inquiry · ${Number(c.objection || 0)} objection`,
          tone: Number(c.waiting_hot || 0) > 0 ? 'warn' : 'ok',
        },
        {
          key: 'link_sent',
          icon: '🔗',
          label: 'Link Sent (<20h)',
          count: Number(c.link_sent || 0),
          sub: `${rates.link_delivery_pct ?? 0}% of buyers got link`,
          tone: 'info',
        },
        {
          key: 'stalled_24h',
          icon: '⏰',
          label: 'Stalled 24h+ (Follow-Up)',
          count: Number(c.stalled_24h || 0),
          sub: funnel.est_recoverable_usd > 0 ? `~$${Number(funnel.est_recoverable_usd).toFixed(0)} est. recoverable` : 'No silent link-receivers',
          tone: Number(c.stalled_24h || 0) > 0 ? 'fault' : 'ok',
        },
        {
          key: 'won_closed',
          icon: '💰',
          label: 'Won / Closed',
          count: Number(c.purchased || 0),
          sub: `${Number(c.purchased || 0)} won · ${Number(c.closed || 0)} closed (${rates.won_rate_pct ?? 0}%)`,
          tone: Number(c.purchased || 0) > 0 ? 'ok' : '',
        },
      ];

      const totalBuyers = Math.max(0, Number(c.total || 0));
      const activeItems = Array.isArray(buckets[b3FunnelActiveBucket]) ? buckets[b3FunnelActiveBucket] : [];

      container.replaceChildren();
      const collapseBtn = safeEl('button', {
        type: 'button',
        className: 'btn btn-sm b3-funnel-collapse-btn',
        'aria-expanded': String(!b3FunnelListCollapsed),
        textContent: b3FunnelListCollapsed ? `Show list (${activeItems.length})` : `Hide list (${activeItems.length})`,
      });
      collapseBtn.addEventListener('click', () => {
        b3FunnelListCollapsed = !b3FunnelListCollapsed;
        renderBlock3Funnel(b3);
      });

      const breakerDefs = [
        ['direct_dm', 'DM'],
        ['public_comment', 'Comments'],
        ['c2dm', 'C2DM'],
        ['direct_dm_nudge', 'Nudge'],
      ];
      const breakerPills = safeEl(
        'div',
        { className: 'b3-breaker-pills', role: 'group', 'aria-label': '4-channel live circuit breakers' },
        ...breakerDefs.map(([chKey, label]) => {
          const br = breakersMap[chKey] || {};
          const isOpen = Boolean(br.open);
          const fails = Number(br.consecutive_failures || 0);
          const remSec = Math.max(0, Math.ceil(Number(br.remaining_sec || 0)));
          const tone = isOpen ? 'is-fault' : (fails > 0 ? 'is-warn' : 'is-ok');
          const text = isOpen ? `${label} ${remSec}s` : (fails > 0 ? `${label} (${fails})` : label);
          const title = isOpen
            ? `${label} breaker OPEN (${remSec}s left): ${br.last_reason || 'cooldown active'}`
            : (fails > 0 ? `${label}: ${fails} recent failure(s)` : `${label}: Closed (0 failures)`);
          return safeEl(
            'span',
            { className: `b3-breaker-pill ${tone}`, title },
            safeEl('span', { className: 'b3-breaker-dot', 'aria-hidden': 'true' }),
            safeEl('span', { textContent: text })
          );
        })
      );

      const head = safeEl(
        'div',
        { className: 'panel-head b3-funnel-head' },
        safeEl(
          'div',
          {},
          safeEl('h2', { textContent: 'DM Sales Funnel & Recovery Radar' }),
          safeEl('span', {
            className: 'panel-sub',
            textContent: `${totalBuyers} tracked buyers (${(funnel.scope_page_key || pageScope || 'all').toUpperCase()}) · Tap any stage to inspect & mark Won/Follow-Up`,
          })
        ),
        safeEl(
          'div',
          { className: 'b3-funnel-head-actions' },
          breakerPills,
          safeEl('span', {
            className: `state-chip ${c.stalled_24h > 0 ? 'warn' : 'ok'}`,
            textContent: c.stalled_24h > 0 ? `${c.stalled_24h} need follow-up` : 'Funnel clear',
          }),
          collapseBtn
        )
      );
      container.appendChild(head);

      const grid = safeEl('div', { className: 'b3-funnel-grid', role: 'tablist', 'aria-label': 'DM sales funnel stages' });
      for (const st of stages) {
        const isActive = b3FunnelActiveBucket === st.key;
        const sharePct = totalBuyers > 0 ? Math.round((st.count / totalBuyers) * 100) : 0;
        const barWidth = st.count > 0 ? Math.max(6, Math.min(100, sharePct)) : 0;
        const btn = safeEl(
          'button',
          {
            type: 'button',
            role: 'tab',
            'aria-selected': String(isActive),
            className: `b3-funnel-tile ${st.tone ? `is-${st.tone}` : ''} ${isActive ? 'is-active' : ''}`.trim(),
          },
          safeEl('div', { className: 'b3-funnel-tile-top' }, safeEl('span', { textContent: `${st.icon} ${st.label}` }), safeEl('strong', { className: 'b3-funnel-count', textContent: String(st.count) })),
          safeEl('div', { className: 'b3-funnel-sub', textContent: st.sub }),
          safeEl(
            'div',
            { className: 'b3-funnel-share-row' },
            safeEl('div', { className: 'b3-funnel-share-track' }, safeEl('div', { className: 'b3-funnel-share-fill', style: { width: `${barWidth}%` } })),
            safeEl('span', { className: 'b3-funnel-share-pct', textContent: `${sharePct}%` })
          )
        );
        btn.addEventListener('click', () => {
          b3FunnelActiveBucket = st.key;
          renderBlock3Funnel(b3);
        });
        grid.appendChild(btn);
      }
      container.appendChild(grid);

      const perPage = funnel.per_page || {};
      const pageMeta = [
        { key: 'sofia', label: 'Sofía' },
        { key: 'carlos', label: 'Carlos' },
        { key: 'lupita', label: 'Doña Lupita' },
      ];
      const activePageScope = funnel.scope_page_key || pageScope || 'all';
      const pageStrip = safeEl(
        'div',
        { className: 'b3-funnel-pages', role: 'group', 'aria-label': 'Per-page waiting and stalled breakdown' },
        ...pageMeta.map((pg) => {
          const stats = perPage[pg.key] || { waiting_hot: 0, stalled_24h: 0, total: 0 };
          const wCount = Number(stats.waiting_hot || 0);
          const sCount = Number(stats.stalled_24h || 0);
          return safeEl(
            'button',
            {
              type: 'button',
              className: `b3-page-mini${activePageScope === pg.key ? ' is-active' : ''}${sCount > 0 ? ' has-stalled' : ''}`,
              dataset: { engBlock: 'b3', engSelectPage: pg.key },
              title: `Filter Block 3 to ${pg.label} (${stats.total || 0} tracked)`,
            },
            safeEl('span', { className: `eng-dot eng-dot--${pg.key}`, 'aria-hidden': 'true' }),
            safeEl('span', { className: 'b3-page-mini-name', textContent: pg.label }),
            safeEl('span', { className: 'b3-page-mini-stat', textContent: `${wCount} wait` }),
            safeEl('span', { className: `b3-page-mini-stat${sCount > 0 ? ' is-warn' : ''}`, textContent: `${sCount} stall` })
          );
        })
      );
      container.appendChild(pageStrip);

      // Strip 2: Per-Page LinkTw.in Attribution & 1-Click ManyChat Toggle
      const fallbackPages = pageMeta.map((pm) => {
        const stats = perPage[pm.key] || {};
        return {
          page_key: pm.key,
          page_name: pm.label,
          manychat_managed: false,
          linktwin_clicks: 0,
          dm_links_sent: Number(stats.link_sent || 0) + Number(stats.stalled_24h || 0) + Number(stats.purchased || 0),
          click_to_dm_pct: 0,
        };
      });
      const attrPages = cockpitPages.length ? cockpitPages : fallbackPages;
      const cockpitStrip = safeEl(
        'div',
        { className: 'b3-cockpit-strip', role: 'group', 'aria-label': 'LinkTw.in attribution and ManyChat controls' },
        ...attrPages.map((pg) => {
          const pk = String(pg.page_key || '').toLowerCase();
          const shortName = pk === 'sofia' ? 'Sofía' : (pk === 'carlos' ? 'Carlos' : (pk === 'lupita' ? 'Doña Lupita' : (pg.page_name || pk)));
          const ltClicks = Number(pg.linktwin_clicks || 0);
          const dmLinks = Number(pg.dm_links_sent || 0);
          const isMc = Boolean(pg.manychat_managed);
          const toggleBtn = safeEl('button', {
            type: 'button',
            className: `b3-mc-toggle ${isMc ? 'is-manychat' : 'is-brave'}`.trim(),
            'aria-pressed': String(isMc),
            title: isMc ? 'ManyChat handles this page — Brave yields. Click to return to Brave Auto.' : 'Brave Auto active. Click to yield this page to ManyChat.',
            textContent: isMc ? 'ManyChat ON' : 'Brave Auto',
          });
          toggleBtn.addEventListener('click', async () => {
            await withBtnLock(toggleBtn, async () => {
              try {
                const nextMc = !isMc;
                const res = await api('POST', 'api/v1/pages/update', {
                  page_key: pk,
                  manychat_managed: nextMc,
                });
                if (res && res.result?.ok !== false) {
                  notify(`${shortName}: ${nextMc ? 'ManyChat ON (Brave yielded)' : 'Brave Auto ON'}`);
                  if (res.block3) {
                    const curScope = getEngPageKey('b3');
                    if ((res.block3.scope_page_key || res.block3.page_key) === curScope) {
                      renderBlock3(res.block3);
                    } else if (latestBlock3) {
                      if (res.block3.cockpit) latestBlock3.cockpit = res.block3.cockpit;
                      if (res.block3.breakers) latestBlock3.breakers = res.block3.breakers;
                      renderBlock3(latestBlock3);
                    }
                  } else {
                    refreshBlock3(true);
                  }
                } else {
                  notify(res?.result?.error || 'Could not toggle ManyChat mode');
                }
              } catch (err) {
                if (err.message !== 'AUTH_REQUIRED') notify(`ManyChat toggle failed: ${err.message}`);
              }
            });
          });
          return safeEl(
            'div',
            { className: `b3-cockpit-card${isMc ? ' is-manychat' : ''}` },
            safeEl(
              'div',
              { className: 'b3-cockpit-card-info' },
              safeEl('span', { className: `eng-dot eng-dot--${pk}`, 'aria-hidden': 'true' }),
              safeEl('span', { className: 'b3-cockpit-name', textContent: shortName }),
              safeEl('span', {
                className: 'b3-cockpit-metric mono',
                title: `${pg.click_to_dm_pct ?? 0}% click/DM ratio`,
                textContent: `🔗 ${ltClicks} LT clicks · ${dmLinks} DMs`,
              })
            ),
            toggleBtn
          );
        })
      );
      container.appendChild(cockpitStrip);

      const pulse = safeEl(
        'div',
        { className: 'b3-funnel-pulse' },
        safeEl('span', { className: 'b3-pulse-pill', textContent: `Reply Coverage: ${rates.reply_coverage_pct ?? 0}%` }),
        safeEl('span', { className: 'b3-pulse-pill', textContent: `Link Sent: ${rates.link_delivery_pct ?? 0}%` }),
        safeEl('span', { className: 'b3-pulse-pill', textContent: `Multi-Turn: ${rates.multi_turn_pct ?? 0}%` }),
        safeEl('span', { className: 'b3-pulse-pill', textContent: `Median Speed: ${formatTtfrShort(sla.median_ttfr_sec)}` }),
        topObj
          ? safeEl('span', { className: 'b3-pulse-pill is-accent', textContent: `Top Objection: ${topObj.label} (${topObj.buyers} · ${topObj.reply_back_pct}% reply-back)` })
          : null
      );
      container.appendChild(pulse);

      // Strip 3: Safe Recovery Nudge KPI Bar
      const autoNudgeOn = Boolean(nudgesObj.auto_nudge_enabled);
      const r1Elig = Number(nudgeStats.r1_eligible || 0);
      const r2Elig = Number(nudgeStats.r2_eligible || 0);
      const nudgedTot = Number(nudgeStats.nudged_total || 0);
      const repliedAfter = Number(nudgeStats.replied_after_nudge || 0);
      const wonAfter = Number(nudgeStats.won_after_nudge || 0);
      const nHr = Number(nudgeRates.hr_count || 0);
      const nMaxHr = Number(nudgeRates.max_hr || 4);
      const nDay = Number(nudgeRates.day_count || 0);
      const nMaxDay = Number(nudgeRates.max_day || 15);
      const nudgeKpiBar = safeEl(
        'div',
        { className: 'b3-nudge-kpi-bar', role: 'region', 'aria-label': 'Recovery nudge controls and metrics' },
        safeEl('span', {
          className: `state-chip ${autoNudgeOn ? 'warn' : 'ok'}`,
          textContent: autoNudgeOn ? 'Auto-Nudge: ON' : 'Auto-Nudge: OFF (1-Tap Manual)',
        }),
        safeEl('span', {
          className: 'b3-nudge-kpi-flow',
          textContent: `Eligible (${r1Elig} R1 / ${r2Elig} R2) → ${nudgedTot} Nudged → ${repliedAfter} Replied → ${wonAfter} Won`,
        }),
        safeEl('span', {
          className: 'b3-pulse-pill mono',
          textContent: `Cap: ${nHr}/${nMaxHr} hr · ${nDay}/${nMaxDay} day`,
        })
      );
      container.appendChild(nudgeKpiBar);

      const listWrap = safeEl('div', { className: 'b3-funnel-list', hidden: b3FunnelListCollapsed });
      if (!activeItems.length) {
        listWrap.appendChild(safeEl('div', { className: 'eng-empty', textContent: 'No buyers currently in this stage.' }));
      } else {
        for (const buyer of activeItems.slice(0, 12)) {
          const row = safeEl('div', { className: 'b3-funnel-row' });
          const left = safeEl('div', { className: 'b3-funnel-row-main' });
          const titleLine = safeEl('div', { className: 'b3-funnel-row-head' });
          const nameBtn = safeEl('button', {
            type: 'button',
            className: 'svc-name btn-link',
            textContent: buyer.display_name,
          });
          nameBtn.dataset.openBuyerCrm = '1';
          nameBtn.dataset.actor = buyer.display_name;
          nameBtn.dataset.pageKey = buyer.page_key || pageScope || 'all';
          titleLine.appendChild(nameBtn);
          if (buyer.page_key) {
            titleLine.appendChild(safeEl('span', { className: 'state-chip', textContent: buyer.page_key }));
          }
          if (buyer.persona_badge) {
            titleLine.appendChild(safeEl('span', { className: 'state-chip', textContent: buyer.persona_badge }));
          }
          if (buyer.hours_silent > 0) {
            titleLine.appendChild(safeEl('span', {
              className: `state-chip ${buyer.hours_silent >= 20 ? 'warn' : ''}`.trim(),
              textContent: `${buyer.hours_silent}h silent`,
            }));
          }
          if (buyer.vip_alert) {
            titleLine.appendChild(safeEl('span', { className: 'state-chip fault', textContent: buyer.vip_alert }));
          }
          left.appendChild(titleLine);
          const fIntents = renderB3IntentPills(buyer);
          if (fIntents) left.appendChild(fIntents);
          if (buyer.last_message) {
            left.appendChild(safeEl('div', { className: 'b3-funnel-msg', textContent: buyer.last_message }));
          }
          row.appendChild(left);

          const actions = safeEl('div', { className: 'b3-funnel-actions' });
          const makeStageBtn = (label, stageVal, cls) => {
            const b = safeEl('button', { type: 'button', className: `btn btn-sm ${cls}`.trim(), textContent: label });
            b.addEventListener('click', async () => {
              b.disabled = true;
              try {
                const res = await api('POST', 'api/v1/block3/stage', {
                  buyer_name: buyer.display_name,
                  stage: stageVal,
                  page_key: buyer.page_key || getEngPageKey('b3'),
                });
                if (res && res.ok) {
                  notify(`${buyer.display_name} -> ${stageVal}`);
                  if (res.block3) renderBlock3(res.block3);
                } else {
                  notify(res?.result?.error || 'Could not update stage');
                }
              } catch (err) {
                notify(`Stage update failed: ${err.message}`);
              } finally {
                b.disabled = false;
              }
            });
            return b;
          };
          if (buyer.funnel_stage !== 'purchased') {
            actions.appendChild(makeStageBtn('✓ Won Sale', 'purchased', 'btn-primary'));
          }
          const matchedNudge = (b3FunnelActiveBucket === 'stalled_24h' || buyer.funnel_stage === 'stalled_24h')
            ? (nudgeByKey.get(String(buyer.buyer_key || '').toLowerCase()) || nudgeByKey.get(String(buyer.display_name || '').trim().toLowerCase()) || null)
            : null;
          if (matchedNudge) {
            const draftNudgeBtn = safeEl('button', {
              type: 'button',
              className: 'btn btn-sm btn-primary b3-nudge-draft-btn',
              textContent: '🔔 Draft Nudge',
            });
            draftNudgeBtn.addEventListener('click', async () => {
              await withBtnLock(draftNudgeBtn, async () => {
                try {
                  const res = await api('POST', 'api/v1/block3/nudges/draft', {
                    buyer_name: buyer.display_name,
                    round: matchedNudge.round || 1,
                    page_key: buyer.page_key || pageScope,
                  });
                  if (res?.ok && res.result?.ok) {
                    openB3NudgeReviewModal(res.result);
                  } else {
                    notify(res?.result?.error || 'Buyer not eligible for nudge');
                  }
                } catch (err) {
                  if (err.message !== 'AUTH_REQUIRED') notify(`Draft nudge error: ${err.message}`);
                }
              });
            });
            actions.appendChild(draftNudgeBtn);

            const dismissNudgeBtn = safeEl('button', {
              type: 'button',
              className: 'btn btn-sm b3-nudge-dismiss-btn',
              textContent: '✕ Dismiss',
            });
            dismissNudgeBtn.addEventListener('click', async () => {
              await withBtnLock(dismissNudgeBtn, async () => {
                try {
                  const res = await api('POST', 'api/v1/block3/nudges/dismiss', {
                    buyer_name: buyer.display_name,
                    page_key: buyer.page_key || pageScope,
                  });
                  if (res?.ok) {
                    notify(`Dismissed nudge for ${buyer.display_name}`);
                    if (latestBlock3) {
                      if (res.nudges) latestBlock3.nudges = { ...(latestBlock3.nudges || {}), ...res.nudges };
                      renderBlock3(latestBlock3);
                    }
                    refreshBlock3(true);
                  } else {
                    notify(res?.result?.error || 'Could not dismiss nudge');
                  }
                } catch (err) {
                  if (err.message !== 'AUTH_REQUIRED') notify(`Dismiss error: ${err.message}`);
                }
              });
            });
            actions.appendChild(dismissNudgeBtn);
          }
          if (buyer.funnel_stage !== 'stalled_24h') {
            actions.appendChild(makeStageBtn('🔔 Follow-Up', 'stalled_24h', ''));
          }
          if (buyer.funnel_stage !== 'closed') {
            actions.appendChild(makeStageBtn('✕ Close', 'closed', ''));
          }
          row.appendChild(actions);
          listWrap.appendChild(row);
        }
      }
      container.appendChild(listWrap);
    };

    const renderBlock3Funnel = (b3Data) => {
      const f = b3Data?.funnel || null;
      const scope = b3Data?.scope_page_key || getEngPageKey('b3');
      renderFunnelInto(document.getElementById('b3-top-funnel'), f, scope);
    };
    renderBlock3Funnel(b3);

    // Full Control Vitals
    const setV3 = (id, chipText, lvl, val, pct, sub) => {
      const chip = document.getElementById(`${id}-chip`);
      chip.textContent = chipText;
      chip.className = `state-chip ${lvl}`;
      document.getElementById(`${id}-val`).textContent = val;
      const bar = document.getElementById(`${id}-bar`);
      bar.style.width = `${Math.max(4, Math.min(100, pct))}%`;
      bar.className = `meter-fill ${lvl === 'ok' ? '' : lvl}`.trim();
      if (sub) document.getElementById(`${id}-sub`).textContent = sub;
    };

    setV3('b3-v-hot', hot.length ? `${hot.length} hot` : 'Clear', hot.length ? 'warn' : 'ok', `${pending.length} waiting`, Math.min(100, pending.length * 10), `${leads.length} visible in Brave Inbox`);
    setV3(
      'b3-v-hr',
      r.allowed && r.hr_count < r.max_hr ? 'Safe' : 'Cap hit',
      r.hr_count >= r.max_hr ? 'warn' : 'ok',
      `${r.hr_count} / ${r.max_hr} this hr`,
      Math.round((r.hr_count / Math.max(1, r.max_hr)) * 100),
      `Max ${r.max_hr} DMs/hr · Fleet ${r.fleet_hr_count ?? r.hr_count}/hr`
    );
    const b3DaySub = r.fleet_day_count != null && r.fleet_day_count !== r.day_count
      ? `${r.hr_count}/${r.max_hr} this hr · Fleet 24h: ${r.fleet_day_count} DMs`
      : `${r.hr_count}/${r.max_hr} this hr · Max ${r.max_day} DMs/24h`;
    setV3('b3-v-day', r.day_count < r.max_day ? 'Safe' : 'Cap hit', r.day_count >= r.max_day ? 'warn' : 'ok', `${r.day_count} / ${r.max_day} today`, Math.round((r.day_count / Math.max(1, r.max_day)) * 100), b3DaySub);
    setV3('b3-v-mode', b3.paused ? 'Paused' : (autoSt.running_sweep ? 'Working' : 'Auto 24/7'), b3.paused ? 'warn' : 'ok', b3.paused ? 'Manual Only' : (autoSt.running_sweep ? 'Replying' : 'Active 24/7'), 100);

    document.getElementById('b3-pause-switch').checked = Boolean(b3.paused);

    // Queue Table
    const qBody = document.getElementById('b3-queue-tbody');
    qBody.replaceChildren();
    document.getElementById('b3-queue-count').textContent = `${leads.length} threads`;
    if (!leads.length) {
      qBody.appendChild(
        safeEl('tr', {}, safeEl('td', { colspan: '4', style: { color: 'var(--ink-muted)' }, textContent: 'Tap Scan Brave Inbox to load waiting buyers.' }))
      );
    } else {
      for (const ld of leads) {
        const chipLvl = ld.tier === 'hot' ? 'warn' : ld.tier === 'replied' ? 'ok' : '';
        const bBtn = safeEl('button', {
          type: 'button',
          className: 'svc-name btn-link',
          dataset: { openBuyerCrm: '1', actor: ld.buyer, pageKey: ld.page_key || getEngPageKey('b3') },
          textContent: ld.buyer,
        });
        const roleEl = safeEl('span', {
          className: 'svc-role',
          textContent: `${ld.persona_badge || 'General'}${ld.city_state ? ' · ' + ld.city_state : ''} · ${ld.reason || ''}`,
        });
        const msgCell = safeEl(
          'td',
          { 'data-label': 'Message' },
          safeEl('div', { className: 'q-msg-text', textContent: ld.preview || '' }),
          renderB3IntentPills(ld),
          !ld.needs_reply
            ? renderSkipReasonBox({
                reason: ld.skip_reason || ld.reason || 'Already answered or waiting on buyer',
                status: 'skipped',
              }, { compact: true })
            : null,
          renderTranslateBar(ld.preview)
        );
        const scoreCell = safeEl(
          'td',
          { 'data-label': 'Score' },
          safeEl(
            'div',
            { className: 'b3-score-stack' },
            safeEl('span', { className: `state-chip ${chipLvl}`.trim(), textContent: `${String(ld.tier || '').toUpperCase()} ${ld.score}` }),
            renderB3ScoreMeter(ld.score, ld.tier)
          )
        );
        const draftBtn = safeEl('button', {
          type: 'button',
          className: ld.needs_reply ? 'btn btn-sm btn-primary' : 'btn btn-sm',
          dataset: { b3Draft: '1', buyer: ld.buyer, preview: ld.preview || '' },
          textContent: ld.needs_reply ? 'Open & Draft' : 'Re-open',
        });
        const tr = safeEl(
          'tr',
          {},
          safeEl('th', { scope: 'row' }, bBtn, roleEl),
          msgCell,
          scoreCell,
          safeEl('td', { className: 'actions-cell' }, safeEl('div', { className: 'row-actions' }, draftBtn))
        );
        qBody.appendChild(tr);
      }
    }

    // Clientele DNA Panels (Personas breakdown, Top Objections + Hook buttons, Top Cities)
    document.getElementById('b3-dna-total').textContent = `${dna.total_profiles || 0} buyer profiles`;
    const pBars = document.getElementById('b3-dna-personas');
    pBars.innerHTML = '';
    if (!dna.persona_breakdown.length) {
      pBars.textContent = 'Scan Brave Inbox to populate audience persona breakdown.';
    } else {
      for (const pb of dna.persona_breakdown) {
        const row = document.createElement('div');
        row.className = 'dna-bar-row';
        row.innerHTML = `<div class="dna-bar-head"><span></span><span class="mono"></span></div><div class="meter-track"><div class="meter-fill" style="width:${Math.max(6, pb.pct)}%"></div></div>`;
        row.querySelector('.dna-bar-head').children[0].textContent = pb.label;
        row.querySelector('.dna-bar-head').children[1].textContent = `${pb.count} (${pb.pct}%)`;
        pBars.appendChild(row);
      }
    }

    const objList = document.getElementById('b3-dna-objections');
    objList.innerHTML = '';
    if (!dna.top_objections.length) {
      objList.textContent = 'No objections extracted yet.';
    } else {
      for (const ob of dna.top_objections.slice(0, 4)) {
        const item = document.createElement('div');
        item.className = 'dna-obj-item';
        item.innerHTML = `
          <div class="dna-obj-top">
            <strong style="font-size:13.5px"></strong>
            <button type="button" class="btn btn-sm" data-dna-obj="${ob.code}">Make 8s Hook ($0)</button>
          </div>
          <span class="dna-quote"></span>
        `;
        item.querySelector('strong').textContent = `${ob.label} (${ob.count} · ${ob.pct}%)`;
        item.querySelector('.dna-quote').textContent = ob.sample_quotes?.[0] ? `Verbatim: "${ob.sample_quotes[0]}"` : '';
        objList.appendChild(item);
      }
    }

    const cityWrap = document.getElementById('b3-dna-cities');
    cityWrap.innerHTML = '';
    for (const c of dna.top_cities || []) {
      const chip = document.createElement('span');
      chip.className = 'state-chip';
      chip.textContent = `${c.city} (${c.count})`;
      cityWrap.appendChild(chip);
    }

    // Buyer Memory Dossiers Table
    const dosBody = document.getElementById('b3-dossiers-tbody');
    const profiles = b3.profiles || [];
    document.getElementById('b3-dossiers-count').textContent = `${profiles.length} dossiers`;
    dosBody.innerHTML = '';
    if (!profiles.length) {
      const tr = document.createElement('tr');
      tr.innerHTML = '<td colspan="4" style="color:var(--ink-muted)">Buyer memory dossiers populate automatically as you scan Brave Inbox.</td>';
      dosBody.appendChild(tr);
    } else {
      for (const p of profiles.slice(0, 15)) {
        const tr = document.createElement('tr');
        tr.innerHTML = `
          <th scope="row"><button type="button" class="svc-name btn-link" data-open-buyer-crm="1"></button><span class="svc-role"></span></th>
          <td data-label="Persona"><span class="state-chip ok"></span></td>
          <td data-label="Memory"></td>
          <td class="actions-cell"><div class="row-actions"><button type="button" class="btn btn-sm" data-edit-dossier="1">Edit</button></div></td>
        `;
        const dNameBtn = tr.querySelector('.svc-name');
        dNameBtn.textContent = p.display_name;
        dNameBtn.dataset.actor = p.display_name;
        dNameBtn.dataset.pageKey = p.page_key || getEngPageKey('b3');
        tr.querySelector('.svc-role').textContent = `${p.is_returning ? 'Returning' : 'New'} · ${p.total_inbound} in / ${p.total_outbound} out${p.human_muted ? ' · MUTED' : ''}`;
        tr.querySelector('.state-chip').textContent = p.persona_badge;
        const memTxt = [p.city_state, ...(p.notes || []).slice(0, 2), p.handling_guide ? `Guide: ${p.handling_guide}` : ''].filter(Boolean).join(' · ') || 'No notes yet';
        tr.children[2].textContent = memTxt;
        tr.querySelector('button').dataset.buyer = p.display_name;
        dosBody.appendChild(tr);
      }
    }

    // Editable Persona Playbooks dropdown sync
    const personas = b3.personas || [];
    const pbSel = document.getElementById('b3-pb-select');
    const dosSel = document.getElementById('dos-persona');
    if (pbSel && personas.length && pbSel.options.length !== personas.length) {
      const prev = pbSel.value;
      pbSel.innerHTML = '';
      dosSel.innerHTML = '';
      for (const per of personas) {
        const opt = new Option(`${per.label} (${per.buyer_count})`, per.persona_id);
        pbSel.add(opt);
        dosSel.add(new Option(per.label, per.persona_id));
      }
      if (prev) pbSel.value = prev;
      loadSelectedPlaybook();
    }

    // Sent History Table
    const sBody = document.getElementById('b3-sent-tbody');
    const sends = r.recent_sends || [];
    document.getElementById('b3-sent-count').textContent = `${sends.length} recent`;
    sBody.innerHTML = '';
    if (!sends.length) {
      const tr = document.createElement('tr');
      tr.innerHTML = '<td colspan="3" style="color:var(--ink-muted)">No DMs sent from Brave yet — 0 unsolicited sends.</td>';
      sBody.appendChild(tr);
    } else {
      for (const s of sends) {
        const tr = document.createElement('tr');
        tr.innerHTML = `<th scope="row"><button type="button" class="svc-name btn-link" data-open-buyer-crm="1"></button></th><td class="mono" data-label="Time"></td><td data-label="Reply"></td>`;
        const sBtn = tr.querySelector('.svc-name');
        sBtn.textContent = s.buyer;
        sBtn.dataset.actor = s.buyer;
        sBtn.dataset.pageKey = s.page_key || getEngPageKey('b3');
        tr.children[1].textContent = s.time;
        tr.children[2].textContent = s.reply_text;
        sBody.appendChild(tr);
      }
    }
  }

  async function refreshBlock3(silent = true) {
    return runWithInFlight('b3', async () => {
      const pk = getEngPageKey('b3');
      const url = pk !== 'all' ? `api/v1/block3/status?page_key=${encodeURIComponent(pk)}` : 'api/v1/block3/status';
      const [b3Res] = await Promise.allSettled([
        api('GET', url),
        refreshEngagementOverview('b3', silent),
      ]);
      if (b3Res.status === 'fulfilled') {
        renderBlock3(b3Res.value);
        if (!silent) notify('DM Closer status refreshed');
      } else if (b3Res.reason?.message !== 'AUTH_REQUIRED' && !silent) {
        notify(`Block 3 error: ${b3Res.reason?.message || 'Error'}`);
      }
    });
  }

  async function runBlock3Scan(btnEl) {
    if (btnEl) btnEl.disabled = true;
    const pk = getEngPageKey('b3');
    try {
      notify(`Scanning ${pk === 'all' ? 'Inbox' : engAccountShort(pk) + ' Inbox'} in Brave...`);
      const payload = { ensure_open: true };
      if (pk !== 'all') payload.page_key = pk;
      const res = await api('POST', 'api/v1/block3/scan-inbox', payload);
      renderBlock3(res.block3);
      refreshEngagementOverview('b3', true);
      if (res.result.ok) {
        notify(`Found ${res.result.hot_count} hot / ${res.result.pending_count} waiting buyers`);
      } else {
        notify(`Scan blocked: ${res.result.error}`);
      }
    } catch (err) {
      if (err.message !== 'AUTH_REQUIRED') notify(`Scan failed: ${err.message}`);
    } finally {
      if (btnEl) btnEl.disabled = false;
    }
  }

  async function runBlock3Draft(buyer, preview, btnEl, itemPageKey = '') {
    if (btnEl) btnEl.disabled = true;
    const pk = itemPageKey && itemPageKey !== 'all' ? itemPageKey : getEngPageKey('b3');
    try {
      notify(`Opening ${buyer} in Brave & drafting $0 reply...`);
      const payload = { buyer, preview };
      if (pk !== 'all') payload.page_key = pk;
      const res = await api('POST', 'api/v1/block3/open-and-draft', payload);
      renderBlock3(res.block3);
      refreshEngagementOverview('b3', true);
      if (res.result.ok) {
        activeB3DraftPageKey = res.result.page_key || res.block3?.active_draft?.page_key || (pk !== 'all' ? pk : '');
        document.getElementById('b3-peek-draft-text').value = res.result.draft_text;
        document.getElementById('b3-ctrl-draft-text').value = res.result.draft_text;
        syncAllB3DraftCounters();
        notify(`Header-Lock OK (${res.result.header_lock_buyer}) — review draft before sending`);
      } else {
        const msg = res.result.error || 'Brave / Phone Station offline';
        notify(`Draft unavailable (${msg}) — click ${buyer} to open Manual Reply in Buyer CRM`, {
          label: 'Manual Reply',
          onClick: () => openBuyerCrm(buyer, pk !== 'all' ? pk : 'sofia'),
        });
      }
    } catch (err) {
      if (err.message !== 'AUTH_REQUIRED') {
        notify(`Offline (${err.message}) — click ${buyer} to open Manual Reply in Buyer CRM`, {
          label: 'Manual Reply',
          onClick: () => openBuyerCrm(buyer, pk !== 'all' ? pk : 'sofia'),
        });
      }
    } finally {
      if (btnEl) btnEl.disabled = false;
    }
  }

  function confirmAndSendBlock3(buyer, text) {
    if (!buyer || !text.trim()) {
      notify('Missing buyer or reply text');
      return;
    }
    const pk = latestBlock3?.active_draft?.page_key || activeB3DraftPageKey || getEngPageKey('b3');
    openConfirm(
      `Send real Messenger DM to ${buyer}?`,
      `Will verify Header-Lock (${buyer}) in Brave and send: "${text.trim().slice(0, 180)}${text.length > 180 ? '...' : ''}"`,
      'Send DM now',
      async () => {
        try {
          const payload = { buyer, text: text.trim() };
          if (pk && pk !== 'all') payload.page_key = pk;
          const res = await api('POST', 'api/v1/block3/send-approved', payload);
          renderBlock3(res.block3);
          refreshEngagementOverview('b3', true);
          if (res.result.sent) {
            notify(`Sent DM to ${res.result.buyer} (${res.result.latency_ms} ms)`);
          } else {
            notify(`Not sent: ${res.result.error}`);
          }
        } catch (err) {
          notify(`Send error: ${err.message}`);
        }
      }
    );
  }

  async function runBlock2AiTest({ preset = '', prompt = '', target = 'control', btnEl = null }) {
    if (btnEl) btnEl.disabled = true;
    const metaEl = document.getElementById('b2-ai-meta');
    if (metaEl) metaEl.textContent = 'Generating on S20 FE ($0)...';
    try {
      const res = await api('POST', 'api/v1/block2/test-prompt', { preset, prompt });
      renderBlock2(res.block2);
      const r = res.result;
      if (!r.ok) {
        notify(`AI test failed: ${r.error}`);
        if (metaEl) metaEl.textContent = 'Error';
        return;
      }
      const sec = (r.latency_ms / 1000).toFixed(1);
      if (metaEl) metaEl.textContent = `Done in ${sec}s (${r.provider})`;

      // Update Easy Peek test box
      const peekBox = document.getElementById('b2-peek-test-result');
      peekBox.hidden = false;
      document.getElementById('b2-peek-test-meta').textContent = `${r.preset_label} · ${sec}s · $0 (${r.provider})`;
      const pLint = document.getElementById('b2-peek-test-lint');
      pLint.textContent = r.lint_ok ? 'Compliance PASS' : `${r.lint_issues.length} issue(s)`;
      pLint.className = `state-chip ${r.lint_ok ? 'ok' : 'warn'}`;
      document.getElementById('b2-peek-test-text').textContent = r.text;

      // Update Full Control result box
      const ctrlBox = document.getElementById('b2-ctrl-result');
      ctrlBox.hidden = false;
      document.getElementById('b2-ctrl-provider').textContent = `${r.preset_label} · ${r.latency_ms} ms · ${r.provider}`;
      const cLint = document.getElementById('b2-ctrl-lint');
      cLint.textContent = r.lint_ok ? 'Compliance PASS' : 'Needs review';
      cLint.className = `state-chip ${r.lint_ok ? 'ok' : 'warn'}`;
      document.getElementById('b2-ctrl-output').textContent = r.text;
      const issUl = document.getElementById('b2-ctrl-issues');
      if (r.lint_issues && r.lint_issues.length) {
        issUl.hidden = false;
        issUl.className = 'lint-issues';
        issUl.innerHTML = '';
        for (const msg of r.lint_issues) {
          const li = document.createElement('li');
          li.textContent = msg;
          issUl.appendChild(li);
        }
      } else {
        issUl.hidden = true;
      }
      notify(`Local $0 AI replied in ${sec}s (${r.lint_ok ? 'PASS' : 'Check lint'})`);
    } catch (err) {
      if (err.message !== 'AUTH_REQUIRED') notify(`AI request error: ${err.message}`);
      if (metaEl) metaEl.textContent = 'Error';
    } finally {
      if (btnEl) btnEl.disabled = false;
    }
  }

  async function refreshRuntime(force = false, silent = true) {
    if (inFlight) return;
    inFlight = true;
    try {
      const rt = await api('GET', `/api/v1/runtime${force ? '?force=1' : ''}`);
      renderRuntime(rt);
      if (!silent) notify('Phone telemetry updated');
    } catch (err) {
      if (err.message === 'AUTH_REQUIRED') return;
      const offBanner = document.getElementById('offline-banner');
      if (offBanner) offBanner.hidden = false;
      const offReason = document.getElementById('offline-reason');
      if (offReason) offReason.textContent = err.message;
      const syncEl = document.getElementById('sync-status');
      if (syncEl) syncEl.textContent = 'Disconnected';
      const mobPill = document.getElementById('mobile-live-pill');
      if (mobPill) mobPill.textContent = 'Offline';
      const heroTxt = document.getElementById('hero-badge-text');
      if (heroTxt) heroTxt.textContent = 'Offline';
      document.querySelectorAll('[data-role="rail-node-ip"]').forEach((el) => { el.textContent = 'Disconnected'; });
    } finally {
      inFlight = false;
    }
  }

  async function runAction(actionName, btnEl) {
    if (btnEl) btnEl.disabled = true;
    try {
      if (actionName === 'focus_brave') {
        const res = await api('POST', '/api/v1/actions/focus-brave');
        renderRuntime(res.runtime);
        notify(res.result.focused ? 'Brave is now focused on screen' : 'Focus sent — check phone screen');
      } else if (actionName === 'open_inbox') {
        const res = await api('POST', '/api/v1/actions/open-inbox');
        renderRuntime(res.runtime);
        notify('Opened Sofía Bienestar Inbox in Brave');
      } else if (actionName === 'auto_heal') {
        const res = await api('POST', '/api/v1/actions/auto-heal');
        renderRuntime(res.runtime);
        notify(`Auto-Heal: ${res.result.summary}`);
      } else if (actionName === 'verify_boot') {
        const res = await api('POST', '/api/v1/actions/verify-boot');
        renderRuntime(res.runtime);
        const okCount = res.boot_scripts.filter((b) => b.state === 'ok').length;
        notify(`Termux:Boot verified (${okCount}/${res.boot_scripts.length} scripts ready)`);
      } else if (actionName === 'snapshot') {
        const res = await api('POST', '/api/v1/actions/snapshot-preview');
        renderRuntime(res.runtime);
        const card = document.getElementById('snapshot-card');
        const body = document.getElementById('snap-body');
        card.hidden = false;
        const r = res.result;
        if (r.ok) {
          body.innerHTML = '';
          const lines = [
            `Foreground package: ${r.package}`,
            `Snapshot speed: ${r.latency_ms} ms (${r.elements_count} interactive elements)`,
            `Brave URL bar: ${r.url_bar || '(not on Brave tab)'}`,
            `Page asset_id verified: ${r.asset_verified ? 'YES (Sofía Bienestar)' : 'Not on Sofía Business Suite URL'}`
          ];
          for (const line of lines) {
            const div = document.createElement('div');
            div.textContent = line;
            body.appendChild(div);
          }
          notify(`Snapshot OK (${r.latency_ms} ms)`);
        } else {
          body.textContent = `Snapshot failed: ${r.error}`;
          notify('Snapshot check failed');
        }
      } else if (actionName === 'refresh') {
        await refreshRuntime(true, false);
      }
    } catch (err) {
      notify(`Action failed: ${err.message}`);
    } finally {
      if (btnEl) btnEl.disabled = false;
    }
  }

  // Wire buttons
  function refreshActiveBlockNow(silent = false) {
    if (!silent || !inFlight) refreshRuntime(true, silent);
    if (activeBlock !== 1) refreshBlockByNum(activeBlock, true);
  }
  document.getElementById('btn-top-refresh').addEventListener('click', () => refreshActiveBlockNow(false));
  document.getElementById('mobile-refresh').addEventListener('click', () => refreshActiveBlockNow(false));
  document.getElementById('btn-retry-conn').addEventListener('click', () => refreshRuntime(true, false));
  document.getElementById('peek-recheck').addEventListener('click', () => refreshRuntime(true, false));

  // Block 2 Generate & Download (24 cr) with mandatory confirmation, pre-flight lint & Persona+Jar Lock
  document.getElementById('b2-btn-gen-flow')?.addEventListener('click', () => {
    const role = document.getElementById('b2-flow-role').value;
    const page_key = document.getElementById('b2-flow-persona')?.value || 'sofia';
    const spoken_line = document.getElementById('b2-flow-spoken').value.trim();
    const visual_prompt = document.getElementById('b2-flow-visual').value.trim();
    if (!spoken_line || !visual_prompt) {
      notify('Enter both Spoken Spanish line and Visual prompt first');
      return;
    }
    openConfirm(
      `Generate Ingredients-locked 9:16 video for ${page_key.toUpperCase()} (24 credits)?`,
      'Locks the real matte-burgundy Rootation Jar + selected Persona Ingredient (fail-closed: 0 cr spent if Ingredients fail to attach), renders 9:16 8s 720p in Chrome, and returns focus to Brave automatically.',
      'Generate (24 cr)',
      async () => {
        try {
          const res = await api('POST', 'api/v1/block2/generate-flow', { role, page_key, spoken_line, visual_prompt });
          renderBlock2(res.block2);
          if (res.result.ok) {
            notify(`Ingredients-locked Flow started for ${page_key} (~70s)`);
          } else {
            notify(res.result.error || 'Pre-flight lint failed — 0 credits spent');
          }
        } catch (err) {
          notify(`Flow start error: ${err.message}`);
        }
      }
    );
  });

  // Block 3 Closer buttons
  document.getElementById('b3-peek-scan')?.addEventListener('click', (e) => runBlock3Scan(e.currentTarget));
  document.getElementById('b3-btn-scan')?.addEventListener('click', (e) => runBlock3Scan(e.currentTarget));
  document.getElementById('b3-btn-open-inbox')?.addEventListener('click', (e) => runAction('open_inbox', e.currentTarget));
  document.getElementById('b3-peek-auto-btn')?.addEventListener('click', () => {
    const currentlyPaused = latestBlock3?.paused ?? true;
    if (currentlyPaused) {
      openConfirm(
        'Enable 24/7 Safe Auto-Closer?',
        'S20 FE will automatically scan Sofía Inbox every 5 min and reply to Hot Leads (>=75) with Header-Lock, Compliance Linter, Human Auto-Mute, and max 2 buyers/sweep (<=12/hr). You can pause anytime in 1 tap.',
        'Start 24/7 Auto-Closer',
        () => toggleBlock3Pause(false)
      );
    } else {
      toggleBlock3Pause(true);
    }
  });

  document.getElementById('b3-btn-save-auto-cfg')?.addEventListener('click', (e) => {
    const btn = e.currentTarget;
    withBtnLock(btn, async () => {
      try {
        const res = await api('PUT', 'api/v1/block3/auto-config', {
          sweep_interval_sec: Number(document.getElementById('b3-cfg-interval').value),
          min_score: Number(document.getElementById('b3-cfg-score').value),
          max_per_sweep: Number(document.getElementById('b3-cfg-max').value),
        });
        renderBlock3(res.block3);
        notify('Saved 24/7 Auto-Closer pace settings');
      } catch (err) {
        if (err.message !== 'AUTH_REQUIRED') notify(`Save error: ${err.message}`);
      }
    });
  });

  document.getElementById('b3-btn-auto-sweep')?.addEventListener('click', () => {
    const pk = getEngPageKey('b3');
    openConfirm(
      'Run 1 safe autonomous sweep now?',
      `Will scan ${pk === 'all' ? 'Fleet' : engAccountShort(pk)} Inbox and auto-reply to up to ` + (latestBlock3?.auto_closer?.config?.max_per_sweep || 2) + ' Hot Leads using Header-Lock + $0 AI + verified delivery.',
      'Run sweep now',
      async () => {
        try {
          const res = await api('POST', 'api/v1/block3/auto-sweep', pk !== 'all' ? { page_key: pk } : undefined);
          renderBlock3(res.block3);
          refreshEngagementOverview('b3', true);
          notify(res.result.ok ? 'Autonomous sweep started on S20 FE!' : res.result.error);
        } catch (err) {
          notify(`Sweep error: ${err.message}`);
        }
      }
    );
  });

  async function toggleBlock3Pause(newState) {
    try {
      const res = await api('PUT', 'api/v1/block3/pause', { paused: newState });
      renderBlock3(res.block3);
      notify(res.paused ? 'DM Closer PAUSED (manual review only)' : 'DM Closer ACTIVE');
    } catch (err) {
      notify(`Could not update pause state: ${err.message}`);
    }
  }

  document.getElementById('b3-pause-switch')?.addEventListener('change', (e) => toggleBlock3Pause(e.currentTarget.checked));
  document.getElementById('b3-peek-toggle-pause')?.addEventListener('click', () => {
    toggleBlock3Pause(!(latestBlock3?.paused ?? true));
  });

  function loadSelectedPlaybook() {
    const sel = document.getElementById('b3-pb-select');
    const per = (latestBlock3?.personas || []).find((p) => p.persona_id === sel?.value);
    if (!per) return;
    document.getElementById('b3-pb-prompt').value = per.playbook_prompt || '';
    document.getElementById('b3-pb-angle').value = per.hook_angle || '';
  }

  async function generateHookFromDna({ persona_id = '', objection_code = '', btnEl = null }) {
    if (btnEl) btnEl.disabled = true;
    notify('Generating 8s Spanish Flow hook from real clientele ($0)...');
    try {
      const res = await api('POST', 'api/v1/block3/dna-to-hook', { persona_id, objection_code });
      const r = res.result;
      if (!r.ok) {
        notify(`Hook error: ${r.error}`);
        return;
      }
      lastGeneratedDnaHook = r;
      const box = document.getElementById('b3-dna-hook-result');
      box.hidden = false;
      document.getElementById('b3-dna-hook-topic').textContent = `8s Hook for "${r.topic}" (${(r.ai_latency_ms / 1000).toFixed(1)}s · $0)`;
      const lChip = document.getElementById('b3-dna-hook-lint');
      lChip.textContent = r.lint.ok ? `PASS (${r.lint.word_count}w · ~${r.lint.est_spoken_sec}s)` : `${r.lint.errors.length} lint issue(s)`;
      lChip.className = `state-chip ${r.lint.ok ? 'ok' : 'warn'}`;
      document.getElementById('b3-dna-hook-spoken').textContent = `"${r.spoken_line}"`;
      setMode('control');
      box.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
      notify('8s Flow hook ready — tap Open in Block 2 to generate!');
    } catch (err) {
      if (err.message !== 'AUTH_REQUIRED') notify(`Hook failed: ${err.message}`);
    } finally {
      if (btnEl) btnEl.disabled = false;
    }
  }

  document.getElementById('b3-vip-open-ctrl')?.addEventListener('click', () => setMode('control'));
  document.getElementById('b3-peek-dna-hook-btn')?.addEventListener('click', (e) => generateHookFromDna({ btnEl: e.currentTarget }));
  document.getElementById('b3-pb-select')?.addEventListener('change', loadSelectedPlaybook);
  document.getElementById('b3-btn-hook-from-persona')?.addEventListener('click', (e) => {
    generateHookFromDna({ persona_id: document.getElementById('b3-pb-select').value, btnEl: e.currentTarget });
  });
  document.getElementById('b3-btn-hide-hook')?.addEventListener('click', () => {
    document.getElementById('b3-dna-hook-result').hidden = true;
  });

  document.getElementById('b3-btn-send-to-flow')?.addEventListener('click', () => {
    if (!lastGeneratedDnaHook) return;
    document.getElementById('b2-flow-role').value = 'hook';
    document.getElementById('b2-flow-spoken').value = lastGeneratedDnaHook.spoken_line;
    document.getElementById('b2-flow-visual').value = lastGeneratedDnaHook.visual_prompt;
    document.getElementById('b2-word-counter').textContent = String(lastGeneratedDnaHook.lint?.word_count || 0);
    setBlock(2);
    setMode('control');
    notify('Hook loaded into Block 2 Google Flow Studio!');
  });

  document.getElementById('b3-btn-save-playbook')?.addEventListener('click', (e) => {
    const btn = e.currentTarget;
    withBtnLock(btn, async () => {
      try {
        const res = await api('PUT', 'api/v1/block3/persona', {
          persona_id: document.getElementById('b3-pb-select').value,
          playbook_prompt: document.getElementById('b3-pb-prompt').value,
          hook_angle: document.getElementById('b3-pb-angle').value,
        });
        renderBlock3(res.block3);
        notify('Persona Playbook saved to SQLite');
      } catch (err) {
        if (err.message !== 'AUTH_REQUIRED') notify(`Save error: ${err.message}`);
      }
    });
  });

  document.getElementById('b3-btn-enrich-active')?.addEventListener('click', (e) => {
    const btn = e.currentTarget;
    const buyer = latestBlock3?.active_draft?.header_lock_buyer;
    if (!buyer) return;
    withBtnLock(btn, async () => {
      try {
        const res = await api('POST', 'api/v1/block3/enrich-profile', { buyer });
        renderBlock3(res.block3);
        notify(res.result.ok ? `Profile enriched: ${res.result.extracted_bio.slice(0, 70)}` : res.result.error);
      } catch (err) {
        if (err.message !== 'AUTH_REQUIRED') notify(`Enrich error: ${err.message}`);
      }
    });
  });

  document.getElementById('b3-btn-mute-active')?.addEventListener('click', async (e) => {
    const prof = latestBlock3?.active_draft?.profile;
    const buyer = latestBlock3?.active_draft?.header_lock_buyer;
    if (!buyer) return;
    const nextMin = prof?.human_muted ? 0 : 30;
    try {
      const res = await api('PUT', 'api/v1/block3/profile', { buyer_name: buyer, human_mute_minutes: nextMin });
      renderBlock3(res.block3);
      notify(nextMin ? `Muted AI on ${buyer} for 30 min (human takeover)` : `Unmuted AI on ${buyer}`);
    } catch (err) {
      notify(`Mute error: ${err.message}`);
    }
  });

  // Dossier Edit Dialog
  const dossierDlg = document.getElementById('dossier-dialog');
  document.getElementById('dos-cancel-btn')?.addEventListener('click', () => dossierDlg?.close());
  document.getElementById('dossier-form')?.addEventListener('submit', async (e) => {
    e.preventDefault();
    const buyer_name = document.getElementById('dos-buyer-name').value;
    const notes = document.getElementById('dos-notes').value.split('\n').map((s) => s.trim()).filter(Boolean);
    try {
      const res = await api('PUT', 'api/v1/block3/profile', {
        buyer_name,
        persona_id: document.getElementById('dos-persona').value,
        city_state: document.getElementById('dos-city').value,
        notes,
        handling_guide: document.getElementById('dos-guide').value,
      });
      renderBlock3(res.block3);
      dossierDlg.close();
      notify(`Saved memory dossier for ${buyer_name}`);
    } catch (err) {
      notify(`Save failed: ${err.message}`);
    }
  });

  document.addEventListener('click', (e) => {
    const draftBtn = e.target.closest('[data-b3-draft]');
    if (draftBtn) {
      runBlock3Draft(draftBtn.dataset.buyer || '', draftBtn.dataset.preview || '', draftBtn);
      return;
    }
    const dnaObjBtn = e.target.closest('[data-dna-obj]');
    if (dnaObjBtn) {
      generateHookFromDna({ objection_code: dnaObjBtn.dataset.dnaObj, btnEl: dnaObjBtn });
      return;
    }
    const editBtn = e.target.closest('[data-edit-dossier]');
    if (editBtn) {
      const bname = editBtn.dataset.buyer;
      const prof = (latestBlock3?.profiles || []).find((p) => p.display_name === bname);
      if (!prof) return;
      document.getElementById('dossier-title').textContent = `Memory: ${prof.display_name}`;
      document.getElementById('dos-buyer-name').value = prof.display_name;
      document.getElementById('dos-persona').value = prof.persona_id;
      document.getElementById('dos-city').value = prof.city_state || '';
      document.getElementById('dos-notes').value = (prof.notes || []).join('\n');
      document.getElementById('dos-guide').value = prof.handling_guide || '';
      dossierDlg.showModal();
    }
  });

  document.getElementById('b3-peek-send-btn')?.addEventListener('click', () => {
    const d = latestBlock3?.active_draft;
    confirmAndSendBlock3(d?.header_lock_buyer || '', document.getElementById('b3-peek-draft-text').value);
  });

  document.getElementById('b3-ctrl-send-btn')?.addEventListener('click', () => {
    const d = latestBlock3?.active_draft;
    confirmAndSendBlock3(d?.header_lock_buyer || '', document.getElementById('b3-ctrl-draft-text').value);
  });

  document.getElementById('b3-ctrl-redraft-btn')?.addEventListener('click', (e) => {
    const d = latestBlock3?.active_draft;
    if (d?.header_lock_buyer) runBlock3Draft(d.header_lock_buyer, '', e.currentTarget);
  });

  document.getElementById('b3-peek-dismiss-draft')?.addEventListener('click', () => {
    document.getElementById('b3-peek-draft-card').hidden = true;
  });

  ['b3-peek-draft-text', 'b3-ctrl-draft-text'].forEach((id) => {
    document.getElementById(id)?.addEventListener('input', () => {
      syncAllB3DraftCounters();
      const card = document.getElementById(id)?.closest('#b3-peek-draft-card, #b3-ctrl-draft-body');
      if (card) syncTargetTranslateBoxes(card);
    });
  });

  document.addEventListener('click', (e) => {
    const chipBtn = e.target.closest('[data-b3-chip][data-b3-target]');
    if (chipBtn) {
      appendB3CloserChip(chipBtn.dataset.b3Chip, chipBtn.dataset.b3Target);
    }
  });

  // Block 2 actions
  document.getElementById('b2-peek-refresh')?.addEventListener('click', () => refreshBlock2(false));
  document.getElementById('b2-peek-cta')?.addEventListener('click', (e) => {
    const btn = e.currentTarget;
    const act = btn.dataset.action;
    if (act === 'restart_pocket_ai') {
      openConfirm('Restart Pocket AI Bridge?', 'Recycles local :19830 Gemini cookies engine.', 'Restart AI', async () => {
        try {
          await api('POST', 'api/v1/actions/restart-service', { service_id: 'pocket_ai' });
          await refreshBlock2(true);
          notify('Pocket AI Bridge restarted');
        } catch (err) {
          if (err.message !== 'AUTH_REQUIRED') notify(`Restart failed: ${err.message}`);
        }
      });
    } else {
      runBlock2AiTest({ preset: 'sofia_dm', target: 'peek', btnEl: btn });
    }
  });

  document.querySelectorAll('[data-ai-preset]').forEach((btn) => {
    btn.addEventListener('click', () => {
      runBlock2AiTest({ preset: btn.dataset.aiPreset, target: 'control', btnEl: btn });
    });
  });

  document.getElementById('b2-btn-run-prompt')?.addEventListener('click', (e) => {
    const val = document.getElementById('b2-custom-prompt').value.trim();
    if (!val) {
      notify('Type a prompt or tap one of the 3 quick presets');
      return;
    }
    runBlock2AiTest({ prompt: val, target: 'control', btnEl: e.currentTarget });
  });

  document.getElementById('b2-btn-restart-ai')?.addEventListener('click', () => {
    openConfirm(
      'Restart Pocket Station AI Bridge?',
      'Safely restarts :19830 on the S20 FE without deleting your Google cookies.',
      'Restart AI Bridge',
      async () => {
        try {
          await api('POST', 'api/v1/actions/restart-service', { service_id: 'pocket_ai' });
          await refreshBlock2(true);
          notify('Pocket AI Bridge restarted');
        } catch (err) {
          notify(`Restart failed: ${err.message}`);
        }
      }
    );
  });

  document.getElementById('b2-btn-open-flow-chrome')?.addEventListener('click', (e) => {
    const btn = e.currentTarget;
    withBtnLock(btn, async () => {
      try {
        const res = await api('POST', 'api/v1/block2/open-flow', { browser: 'chrome' });
        renderBlock2(res.block2);
        if (res.result.ok) {
          notify('Opened Google Flow project in Android Chrome (10m watchdog pause)');
        } else {
          notify(`Could not open Flow in Chrome: ${res.result.error || 'unknown error'}`);
        }
      } catch (err) {
        if (err.message !== 'AUTH_REQUIRED') notify(`Could not open Flow: ${err.message}`);
      }
    });
  });

  document.getElementById('b2-btn-open-flow-brave')?.addEventListener('click', (e) => {
    const btn = e.currentTarget;
    withBtnLock(btn, async () => {
      try {
        const res = await api('POST', 'api/v1/block2/open-flow', { browser: 'brave' });
        renderBlock2(res.block2);
        if (res.result.ok) {
          notify('Opened Google Flow project in Brave');
        } else {
          notify(`Could not open Flow in Brave: ${res.result.error || 'unknown error'}`);
        }
      } catch (err) {
        if (err.message !== 'AUTH_REQUIRED') notify(`Could not open Flow: ${err.message}`);
      }
    });
  });

  document.getElementById('b2-btn-return-brave')?.addEventListener('click', (e) => runAction('open_inbox', e.currentTarget));

  document.getElementById('b2-flow-spoken')?.addEventListener('input', (e) => {
    const words = (e.target.value.trim().match(/[A-Za-zÁÉÍÓÚÑáéíóúñ0-9'-]+/g) || []).length;
    document.getElementById('b2-word-counter').textContent = String(words);
  });

  document.getElementById('b2-btn-lint-flow')?.addEventListener('click', (e) => {
    const btn = e.currentTarget;
    withBtnLock(btn, async () => {
      try {
        const payload = {
          role: document.getElementById('b2-flow-role').value,
          spoken_line: document.getElementById('b2-flow-spoken').value,
          visual_prompt: document.getElementById('b2-flow-visual').value,
        };
        const res = await api('POST', 'api/v1/block2/lint-flow', payload);
        const r = res.result;
        const badge = document.getElementById('b2-flow-lint-badge');
        badge.hidden = false;
        badge.textContent = r.ok ? `PASS (${r.word_count}w · ~${r.est_spoken_sec}s)` : `${r.errors.length} issue(s)`;
        badge.className = `state-chip ${r.ok ? 'ok' : 'fault'}`;

        const list = document.getElementById('b2-flow-lint-list');
        list.hidden = false;
        list.innerHTML = '';
        if (r.ok && (!r.warnings || !r.warnings.length)) {
          list.className = 'lint-issues ok';
          const li = document.createElement('li');
          li.textContent = `Safe to generate (24 cr): ${r.word_count}/${r.max_words} words (~${r.est_spoken_sec}s), zero AI sheen, safe-zone framing confirmed.`;
          list.appendChild(li);
        } else {
          list.className = 'lint-issues';
          for (const msg of [...(r.errors || []), ...(r.warnings || [])]) {
            const li = document.createElement('li');
            li.textContent = msg;
            list.appendChild(li);
          }
        }
      } catch (err) {
        if (err.message !== 'AUTH_REQUIRED') notify(`Lint error: ${err.message}`);
      }
    });
  });

  document.getElementById('peek-quick-fix').addEventListener('click', (e) => {
    runAction(e.currentTarget.dataset.action || 'auto_heal', e.currentTarget);
  });
  document.getElementById('btn-alert-fix').addEventListener('click', (e) => {
    runAction(e.currentTarget.dataset.action || 'auto_heal', e.currentTarget);
  });

  document.getElementById('btn-focus-brave').addEventListener('click', (e) => runAction('focus_brave', e.currentTarget));
  document.getElementById('btn-open-inbox').addEventListener('click', (e) => runAction('open_inbox', e.currentTarget));
  document.getElementById('btn-snapshot').addEventListener('click', (e) => runAction('snapshot', e.currentTarget));
  document.getElementById('btn-auto-heal').addEventListener('click', (e) => runAction('auto_heal', e.currentTarget));
  document.getElementById('btn-test-boot').addEventListener('click', (e) => runAction('verify_boot', e.currentTarget));
  document.getElementById('btn-close-snap').addEventListener('click', () => {
    document.getElementById('snapshot-card').hidden = true;
  });

  document.getElementById('btn-restart-stack').addEventListener('click', () => {
    openConfirm(
      'Restart S20 FE Termux stack?',
      'Safely restarts MCP Gateway (:19829), Pocket AI (:19830), and Monitor (:8787) without touching Brave cookies or Tailscale.',
      'Restart stack',
      async () => {
        try {
          const res = await api('POST', '/api/v1/actions/restart-stack');
          renderRuntime(res.runtime);
          notify('Termux daemon stack restarted');
        } catch (err) {
          notify(`Restart failed: ${err.message}`);
        }
      }
    );
  });

  document.getElementById('btn-clear-log').addEventListener('click', async () => {
    try {
      await api('DELETE', '/api/v1/events');
      await refreshRuntime(false, true);
      notify('Event log cleared');
    } catch (err) {
      notify(`Failed: ${err.message}`);
    }
  });

  document.querySelectorAll('[data-action="add-node"]').forEach((btn) => {
    btn.addEventListener('click', () => {
      setBlock(11);
      setMode('control');
    });
  });

  // Delegated table Ping / Restart
  document.getElementById('services-tbody').addEventListener('click', async (e) => {
    const pingBtn = e.target.closest('[data-ping]');
    const restartBtn = e.target.closest('[data-restart]');
    if (pingBtn) {
      const sid = pingBtn.dataset.ping;
      pingBtn.disabled = true;
      try {
        const res = await api('POST', '/api/v1/actions/ping-service', { service_id: sid });
        renderRuntime(res.runtime);
        notify(`${res.service.name}: ${res.service.label} (${res.service.metric})`);
      } catch (err) {
        notify(`Ping failed: ${err.message}`);
      } finally {
        pingBtn.disabled = false;
      }
    } else if (restartBtn && !restartBtn.disabled) {
      const sid = restartBtn.dataset.restart;
      if (sid === 'brave') {
        runAction('focus_brave', restartBtn);
        return;
      }
      openConfirm(
        `Restart ${sid}?`,
        `Recycles ${sid} on the phone and immediately re-probes its health.`,
        'Restart service',
        async () => {
          try {
            const res = await api('POST', '/api/v1/actions/restart-service', { service_id: sid });
            renderRuntime(res.runtime);
            notify(res.result.ok ? `Restarted ${sid}` : res.result.error);
          } catch (err) {
            notify(`Restart failed: ${err.message}`);
          }
        }
      );
    }
  });

  // 24/7 Self-Healing Switches
  document.querySelectorAll('input[type="checkbox"][switch][data-guard]').forEach((sw) => {
    sw.addEventListener('change', async () => {
      const key = sw.dataset.guard;
      const val = sw.checked;
      try {
        const res = await api('PUT', '/api/v1/guards', { [key]: val });
        renderRuntime(res.runtime);
        notify(`Saved rule: ${val ? 'enabled' : 'disabled'}`);
      } catch (err) {
        sw.checked = !val;
        notify(`Could not save rule: ${err.message}`);
      }
    });
  });

  // ---- BLOCK 4: FACEBOOK COMMENTS & C2DM (0-LINK PUBLIC + HEADER-LOCKED C2DM) ----
  function renderIssuesList(ulEl, issues) {
    if (!ulEl) return;
    if (issues && issues.length) {
      ulEl.hidden = false;
      ulEl.className = 'lint-issues';
      ulEl.innerHTML = '';
      for (const msg of issues) {
        const li = document.createElement('li');
        li.textContent = msg;
        ulEl.appendChild(li);
      }
    } else {
      ulEl.hidden = true;
      ulEl.innerHTML = '';
    }
  }

  function renderBlock4(b4) {
    latestBlock4 = b4;
    const h = b4.humanized;
    const r = b4.rates || { c2dm: { hr_count: 0, max_hr: 6, day_count: 0, max_day: 60, allowed: true }, public_comment: { hr_count: 0, max_hr: 15, day_count: 0, max_day: 120, allowed: true }, recent_actions: [] };
    const posts = b4.posts || [];
    const comments = b4.comments || [];
    const hot = comments.filter((c) => c.tier === 'hot');
    const c2dmReady = comments.filter((c) => c.c2dm_eligible && c.has_c2dm);

    // Easy Peek Hero
    document.getElementById('b4-peek-hero').className = `peek-hero ${h.level}`;
    document.getElementById('b4-peek-badge').className = `status-badge ${h.level}`;
    document.getElementById('b4-peek-led').className = `led ${h.level}`;
    document.getElementById('b4-peek-badge-text').textContent = h.badge;
    document.getElementById('b4-peek-verdict').textContent = h.verdict;
    document.getElementById('b4-peek-explain').textContent = h.explain;
    document.getElementById('b4-peek-footer').textContent = h.footer;

    const b4Paused = Boolean(b4.paused);
    const b4AutoBtn = document.getElementById('b4-peek-auto-btn');
    if (b4AutoBtn) {
      b4AutoBtn.textContent = b4Paused ? 'Start 24/7 Auto-Comments' : 'Pause 24/7 Auto-Comments (Safe)';
      b4AutoBtn.className = b4Paused ? 'btn btn-primary btn-lg' : 'btn btn-danger btn-lg';
    }
    const b4FootBtn = document.getElementById('b4-peek-toggle-pause');
    if (b4FootBtn) b4FootBtn.textContent = b4Paused ? 'Start 24/7 Auto' : 'Pause Auto (Safe)';
    const b4CtrlToggle = document.getElementById('b4-ctrl-toggle-pause');
    if (b4CtrlToggle) {
      b4CtrlToggle.textContent = b4Paused ? 'Start 24/7 Auto' : 'Pause Auto';
      b4CtrlToggle.className = b4Paused ? 'btn btn-sm btn-primary' : 'btn btn-sm btn-danger';
    }

    const b4Auto = b4.auto_comments || {};
    const b4StLine = document.getElementById('b4-auto-status-line');
    if (b4StLine) {
      b4StLine.textContent = b4Auto.running_sweep
        ? `WORKING NOW: ${b4Auto.current_author || 'Scanning Reels'} (${b4Auto.state})...`
        : b4Auto.paused
        ? `PAUSED (Safe Manual Mode) · ${b4Auto.last_summary || 'Ready'}`
        : `ACTIVE 24/7 · Next check in ${Math.ceil((b4Auto.next_sweep_in_sec || 0) / 60)}m · Auto pub:${b4Auto.auto_public_total || 0} c2dm:${b4Auto.auto_c2dm_total || 0} · ${b4Auto.last_summary || ''}`;
    }
    const b4SweepBtn = document.getElementById('b4-btn-auto-sweep');
    if (b4SweepBtn) b4SweepBtn.disabled = Boolean(b4Auto.running_sweep);
    if (b4Auto.config) {
      const iSel = document.getElementById('b4-cfg-interval');
      const mSel = document.getElementById('b4-cfg-max');
      const modeSel = document.getElementById('b4-cfg-mode');
      if (iSel && document.activeElement !== iSel) iSel.value = String(b4Auto.config.sweep_interval_sec);
      if (mSel && document.activeElement !== mSel) mSel.value = String(b4Auto.config.max_per_sweep);
      if (modeSel && document.activeElement !== modeSel) modeSel.value = b4Auto.config.send_c2dm ? 'both' : 'public_only';
    }

    for (const k of ['comments', 'c2dm', 'public', 'sync']) {
      const c = h.cards[k];
      const chip = document.getElementById(`b4-pk-${k}-chip`);
      chip.textContent = c.chip;
      chip.className = `state-chip ${c.level}`;
      document.getElementById(`b4-pk-${k}-human`).textContent = c.headline;
      document.getElementById(`b4-pk-${k}-why`).textContent = c.detail;
    }

    // Easy Peek Hot Commenters Cards
    const hotPanel = document.getElementById('b4-peek-hot-panel');
    const hotList = document.getElementById('b4-peek-hot-list');
    const actionable = comments.filter((c) => c.tier !== 'page');
    if (actionable.length) {
      hotPanel.hidden = false;
      document.getElementById('b4-peek-hot-sub').textContent = b4.active_post_title
        ? `Active Reel: ${b4.active_post_title}`
        : 'Tap any commenter to draft both a 0-link public reply & a private C2DM at $0';
      document.getElementById('b4-peek-hot-count').textContent = `${hot.length} hot · ${c2dmReady.length} C2DM ready`;
      hotList.innerHTML = '';
      for (const cm of actionable.slice(0, 6)) {
        const card = document.createElement('div');
        card.className = 'hot-lead-card';
        const lvl = cm.tier === 'hot' ? 'warn' : 'ok';
        card.innerHTML = `
          <div class="hot-lead-top">
            <strong class="svc-name"></strong>
            <span class="state-chip ${lvl}"></span>
          </div>
          <div class="hot-lead-badges"></div>
          <p class="hot-lead-msg"></p>
          <button type="button" class="btn btn-sm btn-primary" data-b4-draft="1">Draft Public + C2DM ($0)</button>
        `;
        card.querySelector('.svc-name').textContent = `${cm.author}${cm.age ? ` · ${cm.age}` : ''}`;
        card.querySelector('.state-chip').textContent = `${cm.tier.toUpperCase()} ${cm.score}`;
        const bRow = card.querySelector('.hot-lead-badges');
        if (cm.persona_badge) {
          const sp = document.createElement('span');
          sp.className = 'state-chip ok';
          sp.textContent = cm.persona_badge;
          bRow.appendChild(sp);
        }
        if (cm.c2dm_eligible && cm.has_c2dm) {
          const sp = document.createElement('span');
          sp.className = 'state-chip warn';
          sp.textContent = 'C2DM Ready';
          bRow.appendChild(sp);
        }
        card.querySelector('.hot-lead-msg').textContent = `"${cm.text}"`;
        const b4HotTr = renderTranslateBar(cm.text);
        if (b4HotTr) card.querySelector('.hot-lead-msg').insertAdjacentElement('afterend', b4HotTr);
        const btn = card.querySelector('button');
        btn.dataset.author = cm.author;
        btn.dataset.text = cm.text;
        hotList.appendChild(card);
      }
    } else {
      hotPanel.hidden = true;
    }

    // Active Dual Draft (synced to BOTH Easy Peek & Full Control)
    const d = b4.active_draft;
    const pCard = document.getElementById('b4-peek-draft-card');
    const cEmpty = document.getElementById('b4-ctrl-draft-empty');
    const cBody = document.getElementById('b4-ctrl-draft-body');
    const cPer = document.getElementById('b4-ctrl-draft-persona');
    if (d && d.ok) {
      pCard.hidden = false;
      setHeadingText('b4-peek-draft-author', `Dual draft for ${d.author}`);
      document.getElementById('b4-peek-draft-meta').textContent =
        `${(d.ai_latency_ms / 1000).toFixed(1)}s ($0) · public=${d.public_sent ? 'SENT' : 'false'} · c2dm=${d.c2dm_sent ? 'SENT' : 'false'}`;
      document.getElementById('b4-peek-draft-persona').textContent = d.persona_badge || 'Buyer';
      document.getElementById('b4-peek-draft-quote').textContent = `${d.author}: "${d.comment_text}"`;

      const pPubLint = document.getElementById('b4-peek-pub-lint');
      pPubLint.textContent = d.public_sent ? 'Posted' : d.public_lint_ok ? '0-Link PASS' : 'Needs edit';
      pPubLint.className = `state-chip ${d.public_lint_ok || d.public_sent ? 'ok' : 'warn'}`;
      const pC2Lint = document.getElementById('b4-peek-c2dm-lint');
      pC2Lint.textContent = d.c2dm_sent ? 'C2DM Sent' : d.c2dm_lint_ok ? 'Compliance PASS' : 'Needs edit';
      pC2Lint.className = `state-chip ${d.c2dm_lint_ok || d.c2dm_sent ? 'ok' : 'warn'}`;

      const pPubTxt = document.getElementById('b4-peek-pub-text');
      const pC2Txt = document.getElementById('b4-peek-c2dm-text');
      if (pPubTxt.dataset.author !== d.author || !pPubTxt.value) {
        pPubTxt.value = d.public_reply || '';
        pPubTxt.dataset.author = d.author;
      }
      if (pC2Txt.dataset.author !== d.author || !pC2Txt.value) {
        pC2Txt.value = d.c2dm_reply || '';
        pC2Txt.dataset.author = d.author;
      }
      renderIssuesList(document.getElementById('b4-peek-pub-issues'), d.public_lint_issues);
      renderIssuesList(document.getElementById('b4-peek-c2dm-issues'), d.c2dm_lint_issues);
      document.getElementById('b4-peek-send-pub').disabled = Boolean(d.public_sent);
      document.getElementById('b4-peek-send-c2dm').disabled = Boolean(d.c2dm_sent);

      // Full Control Workbench sync
      cEmpty.hidden = true;
      cBody.hidden = false;
      cPer.hidden = false;
      cPer.textContent = d.persona_badge || 'Buyer';
      document.getElementById('b4-ctrl-draft-meta').textContent = `Drafted in ${(d.ai_latency_ms / 1000).toFixed(1)}s at $0 · 0-Link + Header-Lock`;
      document.getElementById('b4-ctrl-draft-author').textContent = d.author;
      document.getElementById('b4-ctrl-draft-status').textContent = `public=${d.public_sent ? 'SENT' : 'pending'} · c2dm=${d.c2dm_sent ? 'SENT' : 'pending'}`;
      document.getElementById('b4-ctrl-draft-quote').textContent = `${d.author}: "${d.comment_text}"`;

      const cPubLint = document.getElementById('b4-ctrl-pub-lint');
      cPubLint.textContent = d.public_sent ? 'Posted' : d.public_lint_ok ? '0-Link PASS' : 'Needs edit';
      cPubLint.className = `state-chip ${d.public_lint_ok || d.public_sent ? 'ok' : 'warn'}`;
      const cC2Lint = document.getElementById('b4-ctrl-c2dm-lint');
      cC2Lint.textContent = d.c2dm_sent ? 'C2DM Sent' : d.c2dm_lint_ok ? 'Compliance PASS' : 'Needs edit';
      cC2Lint.className = `state-chip ${d.c2dm_lint_ok || d.c2dm_sent ? 'ok' : 'warn'}`;

      const cPubTxt = document.getElementById('b4-ctrl-pub-text');
      const cC2Txt = document.getElementById('b4-ctrl-c2dm-text');
      if (cPubTxt.dataset.author !== d.author || !cPubTxt.value) {
        cPubTxt.value = d.public_reply || '';
        cPubTxt.dataset.author = d.author;
      }
      if (cC2Txt.dataset.author !== d.author || !cC2Txt.value) {
        cC2Txt.value = d.c2dm_reply || '';
        cC2Txt.dataset.author = d.author;
      }
      document.getElementById('b4-ctrl-pub-chars').textContent = String((cPubTxt.value || '').length);
      renderIssuesList(document.getElementById('b4-ctrl-pub-issues'), d.public_lint_issues);
      renderIssuesList(document.getElementById('b4-ctrl-c2dm-issues'), d.c2dm_lint_issues);
      document.getElementById('b4-ctrl-send-pub').disabled = Boolean(d.public_sent);
      document.getElementById('b4-ctrl-send-c2dm').disabled = Boolean(d.c2dm_sent);
      syncTargetTranslateBoxes(pCard);
      syncTargetTranslateBoxes(cBody);
    } else {
      pCard.hidden = true;
      cEmpty.hidden = false;
      cBody.hidden = true;
      cPer.hidden = true;
    }

    // Full Control 4 Vitals
    const setV = (id, chipText, lvl, val, pct, sub) => {
      const chip = document.getElementById(`${id}-chip`);
      chip.textContent = chipText;
      chip.className = `state-chip ${lvl}`;
      document.getElementById(`${id}-val`).textContent = val;
      const bar = document.getElementById(`${id}-bar`);
      bar.style.width = `${Math.max(4, Math.min(100, pct))}%`;
      bar.className = `meter-fill ${lvl === 'ok' ? '' : lvl}`.trim();
      document.getElementById(`${id}-sub`).textContent = sub;
    };

    setV(
      'b4-v-hot',
      hot.length ? `${hot.length} hot` : b4.last_scan_ts ? 'Checked' : 'Idle',
      hot.length ? 'warn' : 'ok',
      `${hot.length} / ${comments.length}`,
      comments.length ? Math.round((hot.length / comments.length) * 100) : 8,
      `${c2dmReady.length} C2DM eligible · ${posts.length} Reels visible`
    );

    const c2 = r.c2dm;
    setV(
      'b4-v-c2dm',
      c2.allowed && c2.day_count < c2.max_day ? 'Safe' : 'Cap hit',
      c2.allowed && c2.day_count < c2.max_day ? 'ok' : 'warn',
      `${c2.day_count} / ${c2.max_day} today`,
      Math.round((c2.day_count / Math.max(1, c2.max_day)) * 100),
      `${c2.hr_count}/${c2.max_hr} this hr (hard anti-spam limit)`
    );

    const pb = r.public_comment;
    setV(
      'b4-v-pub',
      pb.allowed && pb.day_count < pb.max_day ? 'Safe' : 'Cap hit',
      pb.allowed && pb.day_count < pb.max_day ? 'ok' : 'warn',
      `${pb.day_count} / ${pb.max_day} today`,
      Math.round((pb.day_count / Math.max(1, pb.max_day)) * 100),
      `${pb.hr_count}/${pb.max_hr} this hr · 0-Link Linter ON`
    );

    // Active Reel Comments Table
    document.getElementById('b4-active-post-sub').textContent = b4.active_post_title
      ? `Active Reel: ${b4.active_post_title}`
      : 'Scan Facebook Comments in Brave to inspect live commenters';
    const cBodyEl = document.getElementById('b4-comments-tbody');
    cBodyEl.innerHTML = '';
    if (!comments.length) {
      const tr = document.createElement('tr');
      tr.innerHTML = '<td colspan="4" style="color:var(--ink-muted)">Tap Scan Comments to load commenters from Brave Business Suite.</td>';
      cBodyEl.appendChild(tr);
    } else {
      for (const cm of comments) {
        const tr = document.createElement('tr');
        const lvl = cm.tier === 'hot' ? 'warn' : cm.tier === 'handled' ? 'ok' : 'ok';
        tr.innerHTML = `
          <th scope="row"><button type="button" class="svc-name btn-link" data-open-buyer-crm="1"></button><span class="svc-role"></span></th>
          <td data-label="Comment"></td>
          <td data-label="Intent"><span class="state-chip ${lvl}"></span></td>
          <td class="actions-cell"><button type="button" class="btn btn-sm btn-primary" data-b4-draft="1">Draft ($0)</button></td>
        `;
        const cBtn = tr.querySelector('.svc-name');
        cBtn.textContent = `${cm.author}${cm.age ? ` (${cm.age})` : ''}`;
        cBtn.dataset.actor = cm.author;
        cBtn.dataset.pageKey = cm.page_key || getEngPageKey('b4');
        tr.querySelector('.svc-role').textContent = `${cm.persona_badge || cm.reason}${cm.has_c2dm ? ' · C2DM' : ''}`;
        const cmCell = tr.children[1];
        cmCell.textContent = '';
        cmCell.appendChild(safeEl('div', { className: 'q-msg-text', textContent: cm.text || '' }));
        const cmTr = renderTranslateBar(cm.text);
        if (cmTr) cmCell.appendChild(cmTr);
        tr.querySelector('.state-chip').textContent = `${cm.tier.toUpperCase()} ${cm.score}`;
        const btn = tr.querySelector('button');
        btn.dataset.author = cm.author;
        btn.dataset.text = cm.text;
        if (cm.tier === 'page') btn.disabled = true;
        cBodyEl.appendChild(tr);
      }
    }

    // Facebook Reel Posts Table
    document.getElementById('b4-posts-count').textContent = `${posts.length} posts`;
    const pBodyEl = document.getElementById('b4-posts-tbody');
    pBodyEl.innerHTML = '';
    if (!posts.length) {
      const tr = document.createElement('tr');
      tr.innerHTML = '<td colspan="4" style="color:var(--ink-muted)">No Reel posts scanned yet. Tap Scan Comments above.</td>';
      pBodyEl.appendChild(tr);
    } else {
      for (const p of posts) {
        const tr = document.createElement('tr');
        tr.innerHTML = `
          <th scope="row"><span class="svc-name"></span></th>
          <td data-label="Latest activity"></td>
          <td class="mono" data-label="Day"></td>
          <td class="actions-cell"><button type="button" class="btn btn-sm" data-b4-open-post="1">Inspect</button></td>
        `;
        tr.querySelector('.svc-name').textContent = p.title;
        tr.children[1].textContent = p.snippet;
        tr.children[2].textContent = p.day || '—';
        tr.querySelector('button').dataset.postRef = p.ref;
        pBodyEl.appendChild(tr);
      }
    }

    // Recent Public Replies & C2DM History Table
    const acts = r.recent_actions || [];
    document.getElementById('b4-sent-count').textContent = `${acts.length} recent`;
    const sBodyEl = document.getElementById('b4-sent-tbody');
    sBodyEl.innerHTML = '';
    if (!acts.length) {
      const tr = document.createElement('tr');
      tr.innerHTML = '<td colspan="4" style="color:var(--ink-muted)">No public comment replies or C2DMs sent yet — 0 unsolicited sends.</td>';
      sBodyEl.appendChild(tr);
    } else {
      for (const a of acts) {
        const tr = document.createElement('tr');
        const isC2 = a.kind === 'c2dm';
        tr.innerHTML = `
          <th scope="row"><span class="state-chip ${isC2 ? 'warn' : 'ok'}"></span></th>
          <td data-label="Commenter"><button type="button" class="btn-link" data-open-buyer-crm="1"></button></td>
          <td class="mono" data-label="Time"></td>
          <td data-label="Message"></td>
        `;
        tr.querySelector('.state-chip').textContent = isC2 ? 'C2DM' : 'Public 0-Link';
        const aBtn = tr.children[1].querySelector('button');
        aBtn.textContent = a.author;
        aBtn.dataset.actor = a.author;
        aBtn.dataset.pageKey = a.page_key || getEngPageKey('b4');
        tr.children[2].textContent = a.time;
        tr.children[3].textContent = a.text;
        sBodyEl.appendChild(tr);
      }
    }
  }

  async function refreshBlock4(silent = true) {
    return runWithInFlight('b4', async () => {
      const pk = getEngPageKey('b4');
      const url = pk !== 'all' ? `api/v1/block4/status?page_key=${encodeURIComponent(pk)}` : 'api/v1/block4/status';
      const [b4Res] = await Promise.allSettled([
        api('GET', url),
        refreshEngagementOverview('b4', silent),
      ]);
      if (b4Res.status === 'fulfilled') {
        renderBlock4(b4Res.value);
        if (!silent) notify('Comments & C2DM status refreshed');
      } else if (b4Res.reason?.message !== 'AUTH_REQUIRED' && !silent) {
        notify(`Block 4 error: ${b4Res.reason?.message || 'Error'}`);
      }
    });
  }

  async function runBlock4Scan(postRef, btnEl) {
    if (btnEl) btnEl.disabled = true;
    const pk = getEngPageKey('b4');
    try {
      notify(postRef ? 'Opening Reel post in Brave...' : `Scanning ${pk === 'all' ? 'Facebook' : engAccountShort(pk)} Comments in Brave...`);
      const payload = { post_ref: postRef || '' };
      if (pk !== 'all') payload.page_key = pk;
      const res = await api('POST', 'api/v1/block4/scan-posts', payload);
      renderBlock4(res.block4);
      refreshEngagementOverview('b4', true);
      if (res.result.ok) {
        notify(`Scanned ${res.result.posts_count} Reels · ${res.result.hot_count} hot / ${res.result.comments_count} comments`);
      } else {
        notify(`Scan blocked: ${res.result.error}`);
      }
    } catch (err) {
      if (err.message !== 'AUTH_REQUIRED') notify(`Scan failed: ${err.message}`);
    } finally {
      if (btnEl) btnEl.disabled = false;
    }
  }

  async function runBlock4Draft(author, text, btnEl, itemPageKey = '') {
    if (btnEl) btnEl.disabled = true;
    const pk = itemPageKey && itemPageKey !== 'all' ? itemPageKey : getEngPageKey('b4');
    try {
      notify(`Drafting 0-link public reply + C2DM for ${author} ($0)...`);
      const payload = { author, comment_text: text };
      if (pk !== 'all') payload.page_key = pk;
      const res = await api('POST', 'api/v1/block4/draft-comment', payload);
      renderBlock4(res.block4);
      refreshEngagementOverview('b4', true);
      if (res.result.ok) {
        activeB4DraftPageKey = res.result.page_key || res.block4?.active_draft?.page_key || (pk !== 'all' ? pk : '');
        document.getElementById('b4-peek-pub-text').value = res.result.public_reply;
        document.getElementById('b4-peek-c2dm-text').value = res.result.c2dm_reply;
        document.getElementById('b4-ctrl-pub-text').value = res.result.public_reply;
        document.getElementById('b4-ctrl-c2dm-text').value = res.result.c2dm_reply;
        document.getElementById('b4-ctrl-pub-chars').textContent = String((res.result.public_reply || '').length);
        notify(`Dual draft ready for ${author} — review before sending`);
      } else {
        const msg = res.result.error || 'Brave / Phone Station offline';
        notify(`Reply offline (${msg}) — click ${author} to open Manual Reply in Buyer CRM`, {
          label: 'Manual Reply',
          onClick: () => openBuyerCrm(author, pk !== 'all' ? pk : 'sofia'),
        });
      }
    } catch (err) {
      if (err.message !== 'AUTH_REQUIRED') {
        notify(`Offline (${err.message}) — click ${author} to open Manual Reply in Buyer CRM`, {
          label: 'Manual Reply',
          onClick: () => openBuyerCrm(author, pk !== 'all' ? pk : 'sofia'),
        });
      }
    } finally {
      if (btnEl) btnEl.disabled = false;
    }
  }

  function confirmAndSendPublic(author, text) {
    const clean = (text || '').trim();
    if (!author || !clean) { notify('Missing commenter or reply text'); return; }
    if (/(https?:\/\/|www\.|linktw\.in|amzn\.to|amazon\.com)/i.test(clean)) {
      notify('Blocked: Public comments must contain ZERO URLs or links');
      return;
    }
    const pk = latestBlock4?.active_draft?.page_key || activeB4DraftPageKey || getEngPageKey('b4');
    openConfirm(
      `Post public comment reply to ${author}?`,
      `0-Link Guard verified. Will post publicly on Facebook Reel: "${clean.slice(0, 160)}"`,
      'Post Public Reply',
      async () => {
        try {
          const payload = { author, reply_text: clean };
          if (pk && pk !== 'all') payload.page_key = pk;
          const res = await api('POST', 'api/v1/block4/send-public-reply', payload);
          renderBlock4(res.block4);
          refreshEngagementOverview('b4', true);
          if (res.result.sent) {
            notify(`Public reply posted to ${author} (${res.result.latency_ms}ms)`);
          } else {
            notify(`Blocked: ${res.result.error}`);
          }
        } catch (err) {
          if (err.message !== 'AUTH_REQUIRED') notify(`Public post failed: ${err.message}`);
        }
      }
    );
  }

  function confirmAndSendC2DM(author, text) {
    const clean = (text || '').trim();
    if (!author || !clean) { notify('Missing commenter or C2DM text'); return; }
    const pk = latestBlock4?.active_draft?.page_key || activeB4DraftPageKey || getEngPageKey('b4');
    openConfirm(
      `Send private C2DM to ${author}?`,
      `Will open "Reply in Messenger", verify Header-Lock (${author}), and send: "${clean.slice(0, 180)}${clean.length > 180 ? '...' : ''}"`,
      'Send C2DM now',
      async () => {
        try {
          const payload = { author, dm_text: clean };
          if (pk && pk !== 'all') payload.page_key = pk;
          const res = await api('POST', 'api/v1/block4/send-c2dm', payload);
          renderBlock4(res.block4);
          refreshEngagementOverview('b4', true);
          if (res.result.sent) {
            notify(`Header-Locked C2DM sent to ${author} (${res.result.latency_ms}ms)`);
          } else {
            notify(`Blocked: ${res.result.error}`);
          }
        } catch (err) {
          if (err.message !== 'AUTH_REQUIRED') notify(`C2DM failed: ${err.message}`);
        }
      }
    );
  }

  let b4AutoToggleBusy = false;
  async function toggleBlock4Auto(btnEl = null) {
    if (b4AutoToggleBusy) return;
    b4AutoToggleBusy = true;
    const toggleBtns = ['b4-peek-auto-btn', 'b4-peek-toggle-pause', 'b4-ctrl-toggle-pause']
      .map((id) => document.getElementById(id))
      .filter(Boolean);
    if (btnEl && !toggleBtns.includes(btnEl)) toggleBtns.push(btnEl);
    toggleBtns.forEach((b) => { b.disabled = true; });
    const currentlyPaused = Boolean(latestBlock4?.paused);
    try {
      const res = await api('POST', 'api/v1/block4/toggle-pause', { paused: !currentlyPaused });
      renderBlock4(res.block4);
      notify(res.paused ? 'Auto-Comments PAUSED (safe manual mode)' : '24/7 Anti-Ban Auto-Comments STARTED');
    } catch (err) {
      if (err.message !== 'AUTH_REQUIRED') notify(`Toggle failed: ${err.message}`);
    } finally {
      b4AutoToggleBusy = false;
      toggleBtns.forEach((b) => { b.disabled = false; });
    }
  }

  let b4AutoConfigBusy = false;
  async function saveBlock4AutoConfig(ctrlEl = null) {
    if (b4AutoConfigBusy) return;
    b4AutoConfigBusy = true;
    const cfgEls = ['b4-cfg-interval', 'b4-cfg-max', 'b4-cfg-mode']
      .map((id) => document.getElementById(id))
      .filter(Boolean);
    if (ctrlEl && !cfgEls.includes(ctrlEl)) cfgEls.push(ctrlEl);
    cfgEls.forEach((el) => { el.disabled = true; });
    try {
      const payload = {
        sweep_interval_sec: Number(document.getElementById('b4-cfg-interval')?.value || 720),
        max_per_sweep: Number(document.getElementById('b4-cfg-max')?.value || 1),
        send_c2dm: (document.getElementById('b4-cfg-mode')?.value || 'both') === 'both',
      };
      const res = await api('POST', 'api/v1/block4/auto-config', payload);
      renderBlock4(res.block4);
      notify(`Saved Auto-Comments: every ${res.config.sweep_interval_sec / 60}m, max ${res.config.max_per_sweep}/sweep`);
    } catch (err) {
      if (err.message !== 'AUTH_REQUIRED') notify(`Config error: ${err.message}`);
    } finally {
      b4AutoConfigBusy = false;
      cfgEls.forEach((el) => { el.disabled = false; });
    }
  }

  document.getElementById('b4-peek-auto-btn')?.addEventListener('click', (e) => toggleBlock4Auto(e.currentTarget));
  document.getElementById('b4-peek-toggle-pause')?.addEventListener('click', (e) => toggleBlock4Auto(e.currentTarget));
  document.getElementById('b4-ctrl-toggle-pause')?.addEventListener('click', (e) => toggleBlock4Auto(e.currentTarget));
  document.getElementById('b4-cfg-interval')?.addEventListener('change', (e) => saveBlock4AutoConfig(e.currentTarget));
  document.getElementById('b4-cfg-max')?.addEventListener('change', (e) => saveBlock4AutoConfig(e.currentTarget));
  document.getElementById('b4-cfg-mode')?.addEventListener('change', (e) => saveBlock4AutoConfig(e.currentTarget));
  document.getElementById('b4-btn-auto-sweep')?.addEventListener('click', (e) => {
    const btn = e.currentTarget;
    withBtnLock(btn, async () => {
      const pk = getEngPageKey('b4');
      try {
        const res = await api('POST', 'api/v1/block4/auto-sweep-now', pk !== 'all' ? { page_key: pk } : {});
        renderBlock4(res.block4);
        refreshEngagementOverview('b4', true);
        notify('Running 1 safe anti-ban Auto-Comments sweep on S20 FE...');
      } catch (err) {
        if (err.message !== 'AUTH_REQUIRED') notify(`Sweep failed: ${err.message}`);
      }
    });
  });

  // Wire Workstream D Engagement Monitor interactions across Block 3 & Block 4
  for (const blk of ['b3', 'b4']) {
    document.getElementById(`${blk}-eng-refresh`)?.addEventListener('click', () => refreshEngagementOverview(blk, false));
    document.getElementById(`${blk}-peek-goto-locked`)?.addEventListener('click', () => {
      setEngagementSubtab(blk, 'locked');
      setMode('control');
      document.getElementById(`${blk}-eng-monitor`)?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    });
  }

  document.addEventListener('click', (e) => {
    const scopePill = e.target.closest('.eng-scope-pill[data-eng-block][data-page-key]');
    if (scopePill) {
      setEngagementPageKey(scopePill.dataset.engBlock, scopePill.dataset.pageKey);
      return;
    }
    const subtab = e.target.closest('.eng-subtab[data-eng-block][data-eng-tab]');
    if (subtab) {
      setEngagementSubtab(subtab.dataset.engBlock, subtab.dataset.engTab);
      return;
    }
    const selCardBtn = e.target.closest('[data-eng-select-page][data-eng-block]');
    if (selCardBtn) {
      const blk = selCardBtn.dataset.engBlock;
      const pk = selCardBtn.dataset.engSelectPage;
      setEngagementPageKey(blk, getEngPageKey(blk) === pk ? 'all' : pk);
      return;
    }
    const pauseBtn = e.target.closest('[data-eng-pause-page][data-eng-block]');
    if (pauseBtn) {
      toggleEngagementPagePause(
        pauseBtn.dataset.engBlock,
        pauseBtn.dataset.engPausePage,
        pauseBtn.dataset.engPauseNext === '1',
        pauseBtn
      );
      return;
    }
    const replyBtn = e.target.closest('[data-eng-reply][data-eng-block]');
    if (replyBtn) {
      const blk = replyBtn.dataset.engBlock;
      const pk = replyBtn.dataset.pageKey || 'sofia';
      if (blk === 'b3') {
        runBlock3Draft(replyBtn.dataset.actor || '', replyBtn.dataset.text || '', replyBtn, pk);
        const h = document.getElementById('b3-draft-heading');
        expandPanelFor(h);
        h?.scrollIntoView({ behavior: 'smooth', block: 'center' });
      } else {
        runBlock4Draft(replyBtn.dataset.actor || '', replyBtn.dataset.text || '', replyBtn, pk);
        const h = document.getElementById('b4-workbench-heading');
        expandPanelFor(h);
        h?.scrollIntoView({ behavior: 'smooth', block: 'center' });
      }
      return;
    }
    const itemActBtn = e.target.closest('[data-eng-item-action][data-eng-block]');
    if (itemActBtn) {
      const blk = itemActBtn.dataset.engBlock;
      const action = itemActBtn.dataset.engItemAction;
      const itemId = itemActBtn.dataset.itemId;
      const reason = action === 'lock_never'
        ? 'Skipped from Waiting queue'
        : action === 'mark_confirmed'
        ? 'Confirmed by operator'
        : 'Unlocked for retry by operator';
      runEngagementItemAction(blk, itemId, action, reason, itemActBtn);
      return;
    }
    const traceBtn = e.target.closest('[data-eng-trace][data-item-id]');
    if (traceBtn) {
      const blk = traceBtn.dataset.engBlock || 'b3';
      const itemId = String(traceBtn.dataset.itemId || '');
      if (!itemId) return;
      const cur = engExpandedTraces.get(itemId);
      if (cur?.open) {
        engExpandedTraces.set(itemId, { ...cur, open: false });
        renderEngagementMonitor(blk);
        return;
      }
      engExpandedTraces.set(itemId, { open: true, loading: true, traces: cur?.traces || [], error: '' });
      renderEngagementMonitor(blk);
      api('GET', `api/v1/engagement/item-traces?item_id=${encodeURIComponent(itemId)}`)
        .then((res) => {
          engExpandedTraces.set(itemId, {
            open: true,
            loading: false,
            traces: Array.isArray(res?.traces) ? res.traces : [],
            error: res?.ok === false ? (res?.error || 'Unavailable') : '',
          });
        })
        .catch((err) => {
          engExpandedTraces.set(itemId, {
            open: true,
            loading: false,
            traces: [],
            error: err.message === 'AUTH_REQUIRED' ? 'Session locked' : (err.message || 'Trace fetch failed'),
          });
        })
        .finally(() => {
          renderEngagementMonitor(blk);
        });
    }
  });

  document.getElementById('b4-peek-scan')?.addEventListener('click', (e) => runBlock4Scan('', e.currentTarget));
  document.getElementById('b4-ctrl-scan')?.addEventListener('click', (e) => runBlock4Scan('', e.currentTarget));
  document.getElementById('b4-peek-refresh')?.addEventListener('click', () => refreshBlock4(false));
  document.getElementById('b4-peek-dismiss-draft')?.addEventListener('click', () => {
    document.getElementById('b4-peek-draft-card').hidden = true;
  });
  document.getElementById('b4-ctrl-pub-text')?.addEventListener('input', (e) => {
    document.getElementById('b4-ctrl-pub-chars').textContent = String((e.currentTarget.value || '').length);
  });
  document.getElementById('b4-peek-send-pub')?.addEventListener('click', () => {
    confirmAndSendPublic(latestBlock4?.active_draft?.author, document.getElementById('b4-peek-pub-text').value);
  });
  document.getElementById('b4-peek-send-c2dm')?.addEventListener('click', () => {
    confirmAndSendC2DM(latestBlock4?.active_draft?.author, document.getElementById('b4-peek-c2dm-text').value);
  });
  document.getElementById('b4-ctrl-send-pub')?.addEventListener('click', () => {
    confirmAndSendPublic(latestBlock4?.active_draft?.author, document.getElementById('b4-ctrl-pub-text').value);
  });
  document.getElementById('b4-ctrl-send-c2dm')?.addEventListener('click', () => {
    confirmAndSendC2DM(latestBlock4?.active_draft?.author, document.getElementById('b4-ctrl-c2dm-text').value);
  });

  document.getElementById('block-4-view')?.addEventListener('click', (e) => {
    const draftBtn = e.target.closest('[data-b4-draft]');
    if (draftBtn) {
      runBlock4Draft(draftBtn.dataset.author, draftBtn.dataset.text, draftBtn);
      return;
    }
    const postBtn = e.target.closest('[data-b4-open-post]');
    if (postBtn) {
      runBlock4Scan(postBtn.dataset.postRef, postBtn);
    }
  });

  // ---- BLOCK 5: AMAZON LENS & LINKTWIN (150% COMMISSION ROUTING & ATTRIBUTION) ----
  async function copyText(str, label) {
    if (!str) return;
    try {
      await navigator.clipboard.writeText(str);
      notify(`Copied ${label || 'link'}: ${str}`);
    } catch (_) {
      notify(str);
    }
  }

  function renderBlock5(b5) {
    latestBlock5 = b5;
    const h = b5.humanized;
    const tot = b5.totals || {};
    const geo = b5.geo || {};
    const acc = b5.account || {};
    const audit = b5.routing_audit || {};
    const hlth = b5.health || {};

    // Easy Peek Hero
    document.getElementById('b5-peek-hero').className = `peek-hero ${h.level}`;
    document.getElementById('b5-peek-badge').className = `status-badge ${h.level}`;
    document.getElementById('b5-peek-led').className = `led ${h.level}`;
    document.getElementById('b5-peek-badge-text').textContent = h.badge;
    document.getElementById('b5-peek-verdict').textContent = h.verdict;
    document.getElementById('b5-peek-explain').textContent = h.explain;
    document.getElementById('b5-peek-footer').textContent = h.footer;

    for (const k of ['revenue', 'tier150', 'geo', 'health']) {
      const c = h.cards[k];
      const chip = document.getElementById(`b5-pk-${k}-chip`);
      chip.textContent = c.chip;
      chip.className = `state-chip ${c.level}`;
      document.getElementById(`b5-pk-${k}-human`).textContent = c.headline;
      document.getElementById(`b5-pk-${k}-why`).textContent = c.detail;
    }

    // Full Control 4 Vitals
    const setV = (id, chipText, lvl, val, pct, sub) => {
      const chip = document.getElementById(`${id}-chip`);
      chip.textContent = chipText;
      chip.className = `state-chip ${lvl}`;
      document.getElementById(`${id}-val`).textContent = val;
      const bar = document.getElementById(`${id}-bar`);
      bar.style.width = `${Math.max(4, Math.min(100, pct))}%`;
      bar.className = `meter-fill ${lvl === 'ok' ? '' : lvl}`.trim();
      document.getElementById(`${id}-sub`).textContent = sub;
    };

    setV(
      'b5-v-sales',
      `${tot.purchases || 0} orders`,
      (tot.sales_usd || 0) > 0 ? 'ok' : 'warn',
      `$${(tot.sales_usd || 0).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`,
      Math.min(100, Math.round(((tot.sales_usd || 0) / 1000) * 100)),
      `${tot.added_to_cart || 0} Add-to-Cart · ${tot.lens_clicks || 0} Lens clicks (${b5.lens_window || '7d'})`
    );

    const share150 = tot.bio150_share_pct ?? 100;
    setV(
      'b5-v-150',
      audit.uses_150_bio_tier ? '150% Locked' : 'Check',
      audit.uses_150_bio_tier ? 'ok' : 'warn',
      `${share150}%`,
      share150,
      `Bio: ${audit.bio_link || 'https://linktw.in/lpsneg'} · 0-link comments`
    );

    const usPct = geo.us_pct_external;
    setV(
      'b5-v-geo',
      `${(tot.linktwin_period_clicks || 0).toLocaleString()} clicks`,
      usPct != null && usPct >= 75 ? 'ok' : 'warn',
      usPct != null ? `${usPct}% US` : 'Not synced',
      usPct != null ? usPct : 20,
      `${acc.plan || 'Paid'} (${acc.unlimited ? 'Unlimited' : 'Capped'}) · Synced: ${b5.linktwin_synced_at}`
    );

    const hTot = hlth.total || 0;
    const hOk = hlth.healthy || 0;
    setV(
      'b5-v-hlth',
      hTot ? (hOk === hTot ? 'All 200 OK' : 'Issue') : 'Not probed',
      hTot ? (hOk === hTot ? 'ok' : 'fault') : 'warn',
      hTot ? `${hOk} / ${hTot} OK` : 'Tap Verify',
      hTot ? Math.round((hOk / hTot) * 100) : 15,
      `Checked: ${hlth.checked_at_human || 'Never'} · ASIN ${audit.asin || 'B0GSP9ZCBF'}`
    );

    // Minter panel
    const apiChip = document.getElementById('b5-api-chip');
    apiChip.textContent = b5.api_key_ready ? 'Paid API Ready' : 'API Key Needed';
    apiChip.className = `state-chip ${b5.api_key_ready ? 'ok' : 'warn'}`;
    document.getElementById('b5-active-bio-url').textContent = audit.active_dm_c2dm_url || 'https://linktw.in/lpsneg';

    const subList = document.getElementById('b5-subslugs-list');
    const subs = b5.subslugs || [];
    if (subList && !hasActiveFormFocus(subList)) {
      subList.replaceChildren();
      if (!subs.length) {
        subList.appendChild(safeEl('p', {
          style: { margin: '0', fontSize: '13px', color: 'var(--ink-muted)' },
          textContent: 'No custom 150% Bio sub-slugs minted yet. Mint one above before launching a new Reel to track its isolated clicks.',
        }));
      } else {
        for (const s of subs.slice(0, 6)) {
          const copyBtn = safeEl('button', { type: 'button', className: 'btn btn-sm', dataset: { b5Copy: '1', url: s.shorturl || '' }, textContent: 'Copy' });
          const div = safeEl(
            'div',
            { className: 'dna-obj-item' },
            safeEl(
              'div',
              { className: 'dna-obj-top' },
              safeEl('strong', { className: 'svc-name', textContent: `${s.label} (${s.created_at_human || ''})` }),
              safeEl(
                'div',
                { style: { display: 'flex', gap: '6px', alignItems: 'center' } },
                safeEl('span', { className: 'state-chip ok', textContent: `${s.linktwin_clicks || 0} clicks · 150%` }),
                copyBtn
              )
            ),
            safeEl('span', { className: 'mono', style: { fontSize: '12.5px', color: 'var(--ink-secondary)' }, textContent: `${s.shorturl} -> ${s.creative_id || s.asin}` })
          );
          subList.appendChild(div);
        }
      }
    }

    // US Geo Countries & Cities/Devices
    const cWrap = document.getElementById('b5-geo-countries');
    cWrap.innerHTML = '';
    const countries = geo.countries || {};
    const cEntries = Object.entries(countries).sort((a, b) => b[1] - a[1]).slice(0, 5);
    const maxC = cEntries.length ? Math.max(1, cEntries[0][1]) : 1;
    if (!cEntries.length) {
      cWrap.innerHTML = '<span style="font-size:13px;color:var(--ink-muted)">Tap Sync LinkTw.in to pull live 30-day country breakdown.</span>';
    } else {
      for (const [cname, cnt] of cEntries) {
        const row = document.createElement('div');
        row.className = 'dna-bar-row';
        const isDev = cname === 'Morocco';
        row.innerHTML = `
          <div class="dna-bar-head"><span></span><span class="mono"></span></div>
          <div class="meter-track"><div class="meter-fill ${isDev ? 'warn' : ''}" style="width:${Math.max(4, Math.round((cnt / maxC) * 100))}%"></div></div>
        `;
        row.querySelector('.dna-bar-head').children[0].textContent = isDev ? `${cname} (dev excluded)` : cname;
        row.querySelector('.dna-bar-head').children[1].textContent = `${cnt} clicks`;
        cWrap.appendChild(row);
      }
    }

    const chipWrap = document.getElementById('b5-geo-chips');
    chipWrap.innerHTML = '';
    for (const city of (geo.top_cities || []).slice(0, 6)) {
      const sp = document.createElement('span');
      sp.className = 'state-chip ok';
      const nm = typeof city === 'object' ? `${city.city || city.name || ''}: ${city.count || 0}` : String(city);
      sp.textContent = nm;
      chipWrap.appendChild(sp);
    }
    for (const dev of (geo.top_devices || []).slice(0, 4)) {
      const sp = document.createElement('span');
      sp.className = 'state-chip';
      const nm = typeof dev === 'object' ? `${dev.device || dev.name || ''}: ${dev.count || 0}` : String(dev);
      sp.textContent = nm;
      chipWrap.appendChild(sp);
    }

    // Links Registry Table (respects Global Character Filter Bar + local filter)
    const fSof = document.getElementById('b5-filter-sofia');
    const fAll = document.getElementById('b5-filter-all');
    if (fSof && fAll) {
      fSof.className = b5FilterMode === 'sofia' ? 'btn btn-sm btn-primary' : 'btn btn-sm';
      fAll.className = b5FilterMode === 'all' ? 'btn btn-sm btn-primary' : 'btn btn-sm';
    }
    const allLinks = b5.links || [];
    const shown = activeCharacter !== 'all'
      ? allLinks.filter((l) => inferCharKey(l, 'other') === activeCharacter)
      : (b5FilterMode === 'sofia' ? allLinks.filter((l) => l.is_sofia) : allLinks);
    const charSuffix = activeCharacter !== 'all' ? ` · Filter: ${(PERSONA_META[activeCharacter]?.label || activeCharacter)}` : '';
    document.getElementById('b5-links-sub').textContent = `ASIN ${audit.asin || 'B0GSP9ZCBF'} · Showing ${shown.length} of ${allLinks.length} links${charSuffix}`;
    const tbody = document.getElementById('b5-links-tbody');
    if (tbody && !hasActiveFormFocus(tbody)) {
      tbody.replaceChildren();
      if (!shown.length) {
        const emptyRow = safeEl('tr', {}, safeEl('td', { colSpan: 6, style: { color: 'var(--ink-muted)' }, textContent: 'No links match the active character filter.' }));
        tbody.appendChild(emptyRow);
      } else {
        for (const l of shown) {
          const tierCls = l.multiplier >= 1.5 ? 'ok' : 'warn';
          const hTag = l.health_ok === true ? ` · ${l.health_ms}ms OK` : l.health_ok === false ? ' · FAIL' : '';
          const linkChar = inferCharKey(l, 'other');
          const copyBtn = safeEl('button', {
            type: 'button',
            className: 'btn btn-sm',
            dataset: { b5Copy: '1', url: l.shorturl || '' },
            disabled: !l.shorturl,
            textContent: 'Copy',
          });
          const nameRow = safeEl(
            'div',
            { style: { display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: '6px' } },
            safeEl('span', { className: 'svc-name', textContent: l.is_primary_bio ? `${l.name} ★` : l.name }),
            PERSONA_META[linkChar] ? createPersonaBadge(linkChar) : null
          );
          const tr = safeEl(
            'tr',
            {},
            safeEl('th', { scope: 'row' }, nameRow, safeEl('span', { className: 'svc-role mono', textContent: `${l.creative_id || '—'}${hTag}` })),
            safeEl('td', { dataset: { label: 'Tier' } }, safeEl('span', { className: `state-chip ${tierCls}`, textContent: l.tier_label })),
            safeEl('td', { className: 'mono', dataset: { label: 'Shortlink' }, textContent: l.shorturl || '—' }),
            safeEl('td', { className: 'mono', dataset: { label: 'Sales / Orders / ATC' }, textContent: `$${l.sales_usd.toFixed(2)} · ${l.purchases} ord · ${l.added_to_cart} ATC` }),
            safeEl('td', { className: 'mono', dataset: { label: 'Clicks (LT / Lens)' }, textContent: `${l.linktwin_clicks} / ${l.lens_clicks}` }),
            safeEl('td', { className: 'actions-cell' }, copyBtn)
          );
          tbody.appendChild(tr);
        }
      }
    }
  }

  async function refreshBlock5(silent = true) {
    return runWithInFlight('b5', async () => {
      try {
        const b5 = await api('GET', 'api/v1/block5/status');
        renderBlock5(b5);
        if (!silent) notify('Amazon Lens & LinkTw.in refreshed');
      } catch (err) {
        if (err.message !== 'AUTH_REQUIRED' && !silent) notify(`Block 5 error: ${err.message}`);
      }
    });
  }

  async function runBlock5Sync(btnEl, alsoVerify = false) {
    if (btnEl) btnEl.disabled = true;
    try {
      notify('Syncing live clicks & US geo from LinkTw.in API...');
      const res = await api('POST', 'api/v1/block5/sync-linktwin', {});
      renderBlock5(res.block5);
      if (alsoVerify) {
        const vRes = await api('POST', 'api/v1/block5/verify-links', {});
        renderBlock5(vRes.block5);
        notify(`Synced LinkTw.in + Verified ${vRes.result.healthy}/${vRes.result.total} deep-links`);
      } else if (res.result.ok) {
        notify(`LinkTw.in synced: ${res.result.account?.period_total || 0} clicks (${res.result.geo?.us_pct_external ?? '—'}% US)`);
      } else {
        notify(`Sync issue: ${res.result.error}`);
      }
    } catch (err) {
      if (err.message !== 'AUTH_REQUIRED') notify(`Sync failed: ${err.message}`);
    } finally {
      if (btnEl) btnEl.disabled = false;
    }
  }

  document.getElementById('b5-peek-sync-all')?.addEventListener('click', (e) => runBlock5Sync(e.currentTarget, true));
  document.getElementById('b5-btn-sync-lt')?.addEventListener('click', (e) => runBlock5Sync(e.currentTarget, false));
  document.getElementById('b5-btn-verify-links')?.addEventListener('click', async (e) => {
    const btn = e.currentTarget;
    btn.disabled = true;
    try {
      notify('Probing active Amazon deep-links over HTTPS...');
      const res = await api('POST', 'api/v1/block5/verify-links', {});
      renderBlock5(res.block5);
      notify(`Deep-links verified: ${res.result.healthy}/${res.result.total} responded 200 OK`);
    } catch (err) {
      if (err.message !== 'AUTH_REQUIRED') notify(`Verify failed: ${err.message}`);
    } finally {
      btn.disabled = false;
    }
  });
  document.getElementById('b5-peek-copy-bio')?.addEventListener('click', () => {
    copyText(latestBlock5?.routing_audit?.active_dm_c2dm_url || 'https://linktw.in/lpsneg', '150% Bio Link');
  });
  document.getElementById('b5-peek-refresh')?.addEventListener('click', () => refreshBlock5(false));
  document.getElementById('b5-filter-sofia')?.addEventListener('click', () => { b5FilterMode = 'sofia'; if (latestBlock5) renderBlock5(latestBlock5); });
  document.getElementById('b5-filter-all')?.addEventListener('click', () => { b5FilterMode = 'all'; if (latestBlock5) renderBlock5(latestBlock5); });
  document.getElementById('b5-btn-mint')?.addEventListener('click', () => {
    const label = (document.getElementById('b5-mint-label')?.value || '').trim();
    if (!label) { notify('Enter a short Reel or campaign label first'); return; }
    openConfirm(
      `Mint new 150% Bio sub-slug for "${label}"?`,
      'Creates a fresh LinkTw.in shortlink wrapping Sofía\'s exact 150% Bio Amazon Lens URL (lens_l_ncbdnyxcpr) for isolated click tracking.',
      'Mint 150% Sub-Slug',
      async () => {
        try {
          const res = await api('POST', 'api/v1/block5/mint-subslug', { label });
          renderBlock5(res.block5);
          if (res.result.ok) {
            document.getElementById('b5-mint-label').value = '';
            copyText(res.result.minted.shorturl, 'new 150% sub-slug');
          } else {
            notify(`Mint failed: ${res.result.error}`);
          }
        } catch (err) {
          if (err.message !== 'AUTH_REQUIRED') notify(`Mint error: ${err.message}`);
        }
      }
    );
  });
  document.getElementById('block-5-view')?.addEventListener('click', (e) => {
    const cBtn = e.target.closest('[data-b5-copy]');
    if (cBtn && cBtn.dataset.url) copyText(cBtn.dataset.url, 'shortlink');
  });

  // ---- BLOCK 6: ON-PHONE 9:16 REELS VIDEO FACTORY & CAPTIONS ----
  const reelDialog = document.getElementById('reel-player-dialog');
  const reelVideo = document.getElementById('reel-player-video');
  function openReelPlayer(filename, folder = 'auto') {
    if (!reelDialog || !reelVideo || !filename) return;
    document.getElementById('reel-player-title').textContent = filename;
    reelVideo.src = `api/v1/block6/video?file=${encodeURIComponent(filename)}&folder=${encodeURIComponent(folder || 'auto')}`;
    reelDialog.showModal();
  }
  document.getElementById('reel-player-close')?.addEventListener('click', () => {
    reelVideo?.pause();
    if (reelVideo) reelVideo.removeAttribute('src');
    reelDialog?.close();
  });
  reelDialog?.addEventListener('close', () => {
    reelVideo?.pause();
  });

  function renderBlock6(b6) {
    latestBlock6 = b6;
    const h = b6.humanized;
    const tc = b6.toolchain || {};
    const src = b6.sources || { hooks: [], broll: [] };
    const reels = b6.reels || [];
    const visibleReels = activeCharacter === 'all' ? reels : reels.filter((r) => inferCharKey(r) === activeCharacter);
    const job = b6.build_job || {};

    // Easy Peek Hero
    document.getElementById('b6-peek-hero').className = `peek-hero ${h.level}`;
    document.getElementById('b6-peek-badge').className = `status-badge ${h.level}`;
    document.getElementById('b6-peek-led').className = `led ${h.level}`;
    document.getElementById('b6-peek-badge-text').textContent = h.badge;
    document.getElementById('b6-peek-verdict').textContent = h.verdict;
    document.getElementById('b6-peek-explain').textContent = h.explain;
    document.getElementById('b6-peek-footer').textContent = h.footer;

    for (const k of ['toolchain', 'queue', 'sources', 'job']) {
      const c = h.cards[k];
      const chip = document.getElementById(`b6-pk-${k}-chip`);
      chip.textContent = c.chip;
      chip.className = `state-chip ${c.level}`;
      document.getElementById(`b6-pk-${k}-human`).textContent = c.headline;
      document.getElementById(`b6-pk-${k}-why`).textContent = c.detail;
    }

    // Build Job Banners (Easy Peek + Full Control)
    const syncJobBox = (boxId, titleId, stageId) => {
      const box = document.getElementById(boxId);
      if (!box) return;
      if (job.state && job.state !== 'idle') {
        box.hidden = false;
        box.className = `flow-job-banner ${job.state === 'done' ? 'ok' : job.state === 'error' ? 'fault' : ''}`.trim();
        document.getElementById(titleId).textContent =
          job.state === 'running' ? `Rendering ${job.output_name}...` :
          job.state === 'done' ? `Built ${job.output_file}!` : 'Reel build failed';
        const studioMeta = [];
        if (job.face_safe_y != null) studioMeta.push(`Face-Safe y=${job.face_safe_y}`);
        if (job.karaoke_frames) studioMeta.push(`${job.karaoke_frames} karaoke frames`);
        if (job.antidup_seed) studioMeta.push(`seed ${job.antidup_seed}`);
        const baseStage = job.error || job.stage || '';
        document.getElementById(stageId).textContent = studioMeta.length ? `${baseStage} (${studioMeta.join(' · ')})` : baseStage;
      } else {
        box.hidden = true;
      }
    };
    syncJobBox('b6-peek-job-box', 'b6-peek-job-title', 'b6-peek-job-stage');
    syncJobBox('b6-ctrl-job-box', 'b6-ctrl-job-title', 'b6-ctrl-job-stage');
    const buildBtn = document.getElementById('b6-btn-build');
    if (buildBtn) buildBtn.disabled = Boolean(job.running);
    const studioChip = document.getElementById('b6-studio-chip');
    if (studioChip) {
      studioChip.textContent = b6.broadcast_ready ? 'Studio Ready' : 'Legacy FFmpeg';
      studioChip.className = `state-chip ${b6.broadcast_ready ? 'ok' : 'warn'}`;
    }

    // Easy Peek Latest Reels Thumbnail Strip (top 6, filtered & persona-badged)
    const rPanel = document.getElementById('b6-peek-reels-panel');
    const rList = document.getElementById('b6-peek-reels-list');
    if (reels.length) {
      rPanel.hidden = false;
      const charNote = activeCharacter !== 'all' ? ` · ${PERSONA_META[activeCharacter]?.label || activeCharacter}` : '';
      document.getElementById('b6-peek-reels-count').textContent = `${visibleReels.length} ready${charNote}`;
      // Only rebuild thumb strip if list or character filter changed so thumbnails stay smooth
      const sig = `${activeCharacter}::${visibleReels.slice(0, 6).map((r) => `${r.name}:${r.size_mb}:${r.status_badge || ''}`).join('|')}`;
      if (rList && rList.dataset.sig !== sig && !hasActiveFormFocus(rList)) {
        rList.dataset.sig = sig;
        rList.replaceChildren();
        if (!visibleReels.length) {
          rList.appendChild(safeEl('p', {
            style: { margin: '0', fontSize: '13px', color: 'var(--ink-muted)' },
            textContent: `No Ready Reels for ${PERSONA_META[activeCharacter]?.label || activeCharacter} yet. Switch to All or generate one in Block 2.`,
          }));
        } else {
          for (const r of visibleReels.slice(0, 6)) {
            const pass = Boolean(r.qa?.passed);
            const charKey = inferCharKey(r);
            const sb = String(r.status_badge || 'READY').toUpperCase();
            const sbTxt = sb === 'LIVE' ? 'LIVE ✅' : sb === 'SCHEDULED' ? 'SCHEDULED ⏰' : 'READY 📦';
            const sbCls = sb === 'LIVE' ? 'ok' : sb === 'SCHEDULED' ? 'info' : '';
            const img = safeEl('img', {
              className: 'reel-thumb-img',
              width: 170,
              height: 264,
              loading: 'lazy',
              alt: `${r.name} preview`,
              src: thumbUrlForFile(r.name),
            });
            img.addEventListener('error', () => { img.style.opacity = '0.35'; });
            const card = safeEl(
              'div',
              { className: 'reel-thumb-card' },
              img,
              safeEl(
                'div',
                { className: 'reel-thumb-meta' },
                createPersonaBadge(charKey),
                safeEl('span', { className: `state-chip ${sbCls}`.trim(), textContent: sbTxt }),
                safeEl('span', { className: 'reel-thumb-name', textContent: r.name.replace(/\.mp4$/i, '') }),
                safeEl('span', { className: 'mono', style: { fontSize: '12px', color: 'var(--ink-muted)' }, textContent: `${r.duration_sec}s · ${r.size_mb} MB` }),
                safeEl(
                  'div',
                  { style: { display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '6px', flexWrap: 'wrap' } },
                  safeEl('span', { className: `state-chip ${pass ? 'ok' : 'warn'}`, textContent: pass ? 'PASS' : 'Check' }),
                  safeEl('button', { type: 'button', className: 'btn btn-sm btn-primary', dataset: { b6Watch: '1', file: r.name }, textContent: 'Watch' }),
                  safeEl('button', { type: 'button', className: 'btn btn-sm', dataset: { b6Archive: '1', file: r.name }, textContent: 'Archive' })
                )
              )
            );
            rList.appendChild(card);
          }
        }
      }
    } else {
      rPanel.hidden = true;
    }

    // Full Control Vitals
    const setV = (id, chipText, lvl, val, pct, sub) => {
      const chip = document.getElementById(`${id}-chip`);
      chip.textContent = chipText;
      chip.className = `state-chip ${lvl}`;
      document.getElementById(`${id}-val`).textContent = val;
      const bar = document.getElementById(`${id}-bar`);
      bar.style.width = `${Math.max(4, Math.min(100, pct))}%`;
      bar.className = `meter-fill ${lvl === 'ok' ? '' : lvl}`.trim();
      document.getElementById(`${id}-sub`).textContent = sub;
    };

    const passCnt = visibleReels.filter((r) => r.qa?.passed).length;
    setV('b6-v-queue', `${passCnt} PASS`, visibleReels.length ? 'ok' : 'warn', `${visibleReels.length} Reels`, Math.min(100, visibleReels.length * 10), 'Stored in ~/rootation/ready_to_post/');
    setV('b6-v-src', `${(src.broll || []).length} 4K Jar`, (src.hooks || []).length ? 'ok' : 'warn', `${(src.hooks || []).length} Hooks`, Math.min(100, ((src.hooks || []).length + (src.broll || []).length) * 12), 'Flow downloads + 4K iPhone jar B-roll');
    setV('b6-v-tool', tc.ready ? 'Ready' : 'Missing', tc.ready ? 'ok' : 'fault', tc.ready ? 'FFmpeg 9.1' : 'Offline', tc.ready ? 100 : 10, `Pillow ${tc.pillow_version || '?'} · Cyan Captions y=700`);
    setV('b6-v-job', job.running ? 'Rendering' : job.state === 'done' ? 'Done' : 'Idle', job.running ? 'warn' : job.state === 'error' ? 'fault' : 'ok', job.running ? 'Working' : job.output_file ? `${job.duration_sec}s` : 'Ready', job.running ? 60 : 100, job.stage || '$0 standalone on-phone encoder');

    // Populate Hook & B-roll dropdowns (only when options change and not focused)
    const hSel = document.getElementById('b6-hook-select');
    const hSig = (src.hooks || []).map((x) => x.path).join('|');
    if (hSel && hSel.dataset.sig !== hSig && !hasActiveFormFocus(hSel.parentElement)) {
      const prev = hSel.value;
      hSel.dataset.sig = hSig;
      hSel.replaceChildren();
      for (const hk of src.hooks || []) {
        const tag = hk.source === 'flow_download' ? '[Flow]' : '[Gen]';
        hSel.add(new Option(`${tag} ${hk.name} (${hk.duration_sec}s · ${hk.width}×${hk.height})`, hk.path));
      }
      if (prev) hSel.value = prev;
    }

    const bSel = document.getElementById('b6-broll-select');
    const bSig = (src.broll || []).map((x) => x.path).join('|');
    if (bSel && bSel.dataset.sig !== bSig && !hasActiveFormFocus(bSel.parentElement)) {
      const prev = bSel.value;
      bSel.dataset.sig = bSig;
      bSel.replaceChildren();
      bSel.add(new Option('None (Hook clip + captions only)', ''));
      for (const br of src.broll || []) {
        bSel.add(new Option(`[4K Jar] ${br.name} (${br.duration_sec}s · ${br.size_mb} MB)`, br.path));
      }
      if (prev) bSel.value = prev;
    }

    // Populate Winner Cloner source dropdown (ready_to_post/ + archive_reels/) & live status
    const arcReels = b6.archived_reels || [];
    const cSel = document.getElementById('b6-clone-source');
    const cSig = `${reels.map((r) => r.name).join('|')}::${arcReels.join('|')}`;
    if (cSel && cSel.dataset.sig !== cSig && !hasActiveFormFocus(cSel.parentElement)) {
      const prev = cSel.value;
      cSel.dataset.sig = cSig;
      cSel.replaceChildren();
      if (!reels.length && !arcReels.length) {
        cSel.add(new Option('No ready or archived Reels found yet', ''));
      } else {
        for (const r of reels) {
          cSel.add(new Option(`[Ready] ${r.name} (${r.duration_sec || '?'}s)`, r.name));
        }
        for (const arc of arcReels) {
          cSel.add(new Option(`[Archive] ${arc}`, arc));
        }
      }
      if (prev) cSel.value = prev;
    }

    renderClonerStatus(b6.cloner_job);

    // Ready-to-Post Queue Table
    document.getElementById('b6-queue-count').textContent = `${visibleReels.length} reels`;
    const qBody = document.getElementById('b6-queue-tbody');
    if (qBody && !hasActiveFormFocus(qBody)) {
      qBody.replaceChildren();
      if (!visibleReels.length) {
        qBody.appendChild(safeEl('tr', {}, safeEl('td', { colSpan: 5, style: { color: 'var(--ink-muted)' }, textContent: 'No Reels match the selected character filter.' })));
      } else {
        for (const r of visibleReels) {
          const pass = Boolean(r.qa?.passed);
          const charKey = inferCharKey(r);
          const sb = String(r.status_badge || 'READY').toUpperCase();
          const sbTxt = sb === 'LIVE' ? 'LIVE ✅' : sb === 'SCHEDULED' ? `SCHEDULED ⏰${r.scheduled_for ? ` (${r.scheduled_for})` : ''}` : 'READY 📦';
          const sbCls = sb === 'LIVE' ? 'ok' : sb === 'SCHEDULED' ? 'info' : '';
          const thumb = safeEl('img', {
            className: 'reel-mini-thumb',
            width: 36,
            height: 64,
            loading: 'lazy',
            alt: `${r.name} thumbnail`,
            src: thumbUrlForFile(r.name),
          });
          thumb.addEventListener('error', () => { thumb.style.opacity = '0.35'; });
          const thCell = safeEl(
            'th',
            { scope: 'row' },
            safeEl(
              'div',
              { className: 'reel-row-wrap' },
              thumb,
              safeEl(
                'div',
                {},
                safeEl('span', { className: 'svc-name mono', textContent: r.name }),
                safeEl(
                  'div',
                  { style: { display: 'flex', flexWrap: 'wrap', gap: '6px', alignItems: 'center', marginTop: '4px' } },
                  createPersonaBadge(charKey),
                  safeEl('span', { className: `state-chip ${sbCls}`.trim(), textContent: sbTxt }),
                  safeEl('span', { className: 'svc-role', textContent: r.mtime_human || '' })
                )
              )
            )
          );
          const tr = safeEl(
            'tr',
            {},
            thCell,
            safeEl('td', { className: 'mono', dataset: { label: 'Format' }, textContent: `${r.width}×${r.height} · ${r.duration_sec}s` }),
            safeEl('td', { className: 'mono', dataset: { label: 'Size' }, textContent: `${r.size_mb} MB` }),
            safeEl('td', { dataset: { label: 'Sentinel QA' } }, safeEl('span', { className: `state-chip ${pass ? 'ok' : 'warn'}`, textContent: r.qa?.label || 'Check' })),
            safeEl(
              'td',
              { className: 'actions-cell' },
              safeEl(
                'div',
                { className: 'row-actions' },
                safeEl('button', { type: 'button', className: 'btn btn-sm btn-primary', dataset: { b6Watch: '1', file: r.name }, textContent: 'Watch' }),
                safeEl('button', { type: 'button', className: 'btn btn-sm', dataset: { b6Inspect: '1', file: r.name }, textContent: 'Inspect LUFS' }),
                safeEl('button', { type: 'button', className: 'btn btn-sm', dataset: { b6Archive: '1', file: r.name }, textContent: 'Archive' })
              )
            )
          );
          qBody.appendChild(tr);
        }
      }
    }
    updateCharBarUI();

    const pCountsEl = document.getElementById('b6-persona-counts');
    if (pCountsEl) {
      const readyMap = { sofia: 0, carlos: 0, lupita: 0 };
      if (b6.ready_by_page && typeof b6.ready_by_page === 'object') {
        for (const pk of ['sofia', 'carlos', 'lupita']) {
          readyMap[pk] = Number(b6.ready_by_page[pk] || 0);
        }
      } else {
        for (const r of reels) {
          if (String(r.status_badge || 'READY').toUpperCase() === 'READY') {
            const pk = inferCharKey(r);
            if (Object.hasOwn(readyMap, pk)) readyMap[pk] += 1;
          }
        }
      }
      const pcSig = `${activeCharacter}:${readyMap.sofia}:${readyMap.carlos}:${readyMap.lupita}`;
      updateContainerWithSig(pCountsEl, pcSig, () => {
        pCountsEl.replaceChildren();
        for (const pk of ['sofia', 'carlos', 'lupita']) {
          const meta = PERSONA_META[pk];
          const isAct = activeCharacter === pk;
          const chipBtn = safeEl(
            'button',
            {
              type: 'button',
              className: `char-pill${isAct ? ' active' : ''}`,
              'aria-pressed': String(isAct),
              title: `Filter Ready Reels to ${meta.label}`,
            },
            safeEl('span', { className: `char-dot char-dot--${meta.accent}`, 'aria-hidden': 'true' }),
            `${meta.label}: ${readyMap[pk]} ready`
          );
          chipBtn.addEventListener('click', () => setActiveCharacter(activeCharacter === pk ? 'all' : pk));
          pCountsEl.appendChild(chipBtn);
        }
      });
    }
  }

  async function refreshBlock6(silent = true) {
    return runWithInFlight('b6', async () => {
      try {
        const b6 = await api('GET', 'api/v1/block6/status');
        renderBlock6(b6);
        if (!silent) notify('Video Factory queue refreshed');
      } catch (err) {
        if (err.message !== 'AUTH_REQUIRED' && !silent) notify(`Block 6 error: ${err.message}`);
      }
    });
  }

  document.getElementById('b6-peek-refresh')?.addEventListener('click', () => refreshBlock6(false));

  document.getElementById('b6-btn-chunk')?.addEventListener('click', (e) => {
    const btn = e.currentTarget;
    const script = (document.getElementById('b6-script-text')?.value || '').trim();
    if (!script) { notify('Enter a Spanish script first'); return; }
    const hPath = document.getElementById('b6-hook-select')?.value || '';
    const hk = (latestBlock6?.sources?.hooks || []).find((x) => x.path === hPath);
    const dur = hk?.duration_sec || 8.0;
    withBtnLock(btn, async () => {
      try {
        const res = await api('POST', 'api/v1/block6/chunk-captions', { script_text: script, duration_sec: dur });
        b6PreviewBeats = res.beats || [];
        const wrap = document.getElementById('b6-beats-preview');
        wrap.hidden = false;
        wrap.innerHTML = '';
        for (const b of b6PreviewBeats) {
          const div = document.createElement('div');
          div.className = 'dna-obj-item';
          div.innerHTML = `<div class="dna-obj-top"><strong style="font-size:13px"></strong><span class="mono" style="font-size:11.5px;color:var(--ink-muted)"></span></div>`;
          div.querySelector('strong').textContent = b.highlight ? `${b.text}  [CYAN: ${b.highlight}]` : b.text;
          div.querySelector('.mono').textContent = `${b.start}s – ${b.end}s`;
          wrap.appendChild(div);
        }
        renderIssuesList(document.getElementById('b6-caption-issues'), [...(res.errors || []), ...(res.warnings || [])]);
        notify(res.lint_ok ? `Chunked ${b6PreviewBeats.length} safe-zone caption beats (Sentinel PASS)` : `Blocked: ${(res.errors || [])[0]}`);
      } catch (err) {
        if (err.message !== 'AUTH_REQUIRED') notify(`Caption error: ${err.message}`);
      }
    });
  });

  function renderClonerStatus(cj) {
    const box = document.getElementById('b6-clone-status');
    const badge = document.getElementById('b6-clone-badge');
    const startBtn = document.getElementById('b6-btn-start-clone');
    if (startBtn) startBtn.disabled = Boolean(cj?.running);
    if (!cj || !cj.state || cj.state === 'idle' || cj.state === 'unavailable') {
      if (box) box.hidden = true;
      if (badge) {
        badge.textContent = cj?.state === 'unavailable' ? 'Offline' : 'Ready';
        badge.className = `state-chip ${cj?.state === 'unavailable' ? 'warn' : ''}`.trim();
      }
      return;
    }
    if (box) {
      box.hidden = false;
      box.className = `flow-job-banner ${cj.state === 'done' ? 'ok' : cj.state === 'error' ? 'fault' : ''}`.trim();
    }
    const done = Number(cj.completed || cj.done_count || 0);
    const total = Math.max(1, Number(cj.total || cj.count || 1));
    const pct = cj.progress_pct != null ? Math.max(0, Math.min(100, Number(cj.progress_pct))) : (cj.state === 'done' ? 100 : Math.round((done / total) * 100));
    const titleEl = document.getElementById('b6-clone-status-title');
    if (titleEl) {
      titleEl.textContent = cj.running
        ? `Cloning ${done}/${total} variants...`
        : cj.state === 'done'
        ? `Cloned ${done}/${total} Winner Variants!`
        : 'Winner Cloner failed';
    }
    const pctEl = document.getElementById('b6-clone-status-pct');
    if (pctEl) pctEl.textContent = `${pct}%`;
    const barEl = document.getElementById('b6-clone-status-bar');
    if (barEl) {
      barEl.style.width = `${Math.max(4, pct)}%`;
      barEl.className = `meter-fill ${cj.state === 'error' ? 'fault' : ''}`.trim();
    }
    const stageEl = document.getElementById('b6-clone-status-stage');
    if (stageEl) stageEl.textContent = cj.error || cj.stage || '';
    if (badge) {
      badge.textContent = cj.running ? `${pct}% Running` : cj.state === 'done' ? 'Done' : 'Error';
      badge.className = `state-chip ${cj.running ? 'warn' : cj.state === 'done' ? 'ok' : 'fault'}`;
    }
  }

  document.getElementById('b6-btn-fill-objection')?.addEventListener('click', async (e) => {
    const btn = e.currentTarget;
    btn.disabled = true;
    const pk = activeCharacter !== 'all' ? activeCharacter : 'sofia';
    const fallbackByPage = {
      sofia: { author: 'María G.', q: '¿En Costco cuestan $100?' },
      carlos: { author: 'Jorge R.', q: '¿Sirven sin azúcar?' },
      lupita: { author: 'Elena M.', q: '¿Dónde las consigo en EE. UU.?' },
    };
    const fb = fallbackByPage[pk] || fallbackByPage.sofia;
    try {
      const res = await api('POST', 'api/v1/block9/mine-objections', { limit: 5 });
      const topObjs = res?.result?.top_objections || [];
      let pickedQ = fb.q;
      if (topObjs.length) {
        const ex = (topObjs[0].examples || []).find((x) => (x.includes('?') || x.includes('¿')) && x.length >= 8 && x.length <= 95);
        const byCode = {
          precio_costco: '¿En Costco cuestan $100?',
          azucar_ingredientes: '¿Sirven sin azúcar?',
          amazon_envio: '¿Dónde las consigo en EE. UU.?',
          como_tomar: '¿Cómo se toman las gomitas?',
          resultados_edad: '¿Sí funcionan con la cena?',
        };
        pickedQ = ex || byCode[topObjs[0].code] || fb.q;
      }
      const authorEl = document.getElementById('b6-opt-bubble-author');
      const qEl = document.getElementById('b6-opt-bubble-q');
      const calloutEl = document.getElementById('b6-opt-callout');
      if (authorEl) authorEl.value = fb.author;
      if (qEl) qEl.value = pickedQ;
      if (calloutEl && !calloutEl.value.trim()) calloutEl.value = '2 Gomitas · 0g Azúcar · Amazon EE. UU.';
      notify('Auto-filled top live buyer objection into comment bubble');
    } catch (err) {
      if (err.message !== 'AUTH_REQUIRED') {
        const authorEl = document.getElementById('b6-opt-bubble-author');
        const qEl = document.getElementById('b6-opt-bubble-q');
        if (authorEl) authorEl.value = fb.author;
        if (qEl) qEl.value = fb.q;
        notify(`Loaded default objection (${err.message})`);
      }
    } finally {
      btn.disabled = false;
    }
  });

  document.getElementById('b6-btn-build')?.addEventListener('click', async (e) => {
    const btn = e.currentTarget;
    const hook_path = document.getElementById('b6-hook-select')?.value || '';
    if (!hook_path) { notify('Select a Hook clip first'); return; }
    const payload = {
      hook_path,
      broll_path: document.getElementById('b6-broll-select')?.value || '',
      broll_sec: Number(document.getElementById('b6-broll-sec')?.value || 3.5),
      script_text: (document.getElementById('b6-script-text')?.value || '').trim(),
      captions: b6PreviewBeats.length ? b6PreviewBeats : null,
      output_name: (document.getElementById('b6-out-name')?.value || '').trim(),
      page_key: activeCharacter !== 'all' ? activeCharacter : 'sofia',
      normalize_audio: Boolean(document.getElementById('b6-norm-audio')?.checked),
      broadcast_mode: true,
      comment_author: (document.getElementById('b6-opt-bubble-author')?.value || '').trim(),
      comment_question: (document.getElementById('b6-opt-bubble-q')?.value || '').trim(),
      callout_badge: (document.getElementById('b6-opt-callout')?.value || '').trim(),
      enable_karaoke: Boolean(document.getElementById('b6-opt-karaoke')?.checked ?? true),
      enable_face_safe: Boolean(document.getElementById('b6-opt-facesafe')?.checked ?? true),
      enable_dynamic_zoom: Boolean(document.getElementById('b6-opt-zoom')?.checked ?? true),
      enable_antidup: Boolean(document.getElementById('b6-opt-antidup')?.checked ?? true),
    };
    btn.disabled = true;
    try {
      const res = await api('POST', 'api/v1/block6/build-reel', payload);
      renderBlock6(res.block6);
      if (res.result.started) {
        notify(`Building ${res.result.output_name} on S20 FE ($0)...`);
      } else {
        notify(`Build blocked: ${res.result.error}`);
        btn.disabled = false;
      }
    } catch (err) {
      if (err.message !== 'AUTH_REQUIRED') notify(`Build error: ${err.message}`);
      btn.disabled = false;
    }
  });

  document.getElementById('b6-btn-preview-clones')?.addEventListener('click', async (e) => {
    const btn = e.currentTarget;
    btn.disabled = true;
    const payload = {
      page_key: document.getElementById('b6-clone-page')?.value || 'sofia',
      count: Number(document.getElementById('b6-clone-count')?.value || 3),
      target_lang: document.getElementById('b6-clone-lang')?.value || 'es-US',
      source_angle: (document.getElementById('b6-script-text')?.value || '').trim(),
    };
    try {
      const res = await api('POST', 'api/v1/block6/preview-clones', payload);
      const wrap = document.getElementById('b6-clone-preview-list');
      const clones = res.clones || [];
      if (wrap) {
        wrap.hidden = false;
        wrap.replaceChildren();
        if (!clones.length) {
          wrap.appendChild(safeEl('p', {
            style: { margin: '0', fontSize: '13px', color: 'var(--warn, var(--ink-muted))' },
            textContent: res.error || 'No clone hooks generated — check your source Reel/script or ensure Pocket AI is online.',
          }));
        } else {
          for (const [idx, cl] of clones.entries()) {
            const isObj = typeof cl === 'object' && cl !== null;
            const vNum = isObj && cl.variant_idx != null ? cl.variant_idx : (idx + 1);
            const angleTxt = isObj ? (cl.angle || cl.label || 'Variant') : 'Variant';
            const spokenTxt = typeof cl === 'string'
              ? cl
              : (cl.spoken_script || cl.hook || cl.script || cl.text || '');
            const qTxt = isObj && cl.comment_question
              ? (cl.comment_author ? `${cl.comment_author}: ${cl.comment_question}` : cl.comment_question)
              : '';
            const badgeTxt = isObj ? (cl.callout_badge || '') : '';
            const captionTxt = isObj ? (cl.caption || '') : '';
            const item = safeEl(
              'div',
              { className: 'dna-obj-item' },
              safeEl(
                'div',
                { className: 'dna-obj-top' },
                safeEl('strong', { style: { fontSize: '13px' }, textContent: `#${vNum} · ${angleTxt}` }),
                safeEl(
                  'div',
                  { style: { display: 'flex', gap: '6px', flexWrap: 'wrap', alignItems: 'center' } },
                  badgeTxt ? safeEl('span', { className: 'state-chip info', textContent: badgeTxt }) : null,
                  safeEl('span', { className: 'state-chip ok', textContent: payload.target_lang })
                )
              ),
              spokenTxt ? safeEl('p', { style: { margin: '6px 0 0', fontSize: '13px', color: 'var(--ink-primary)' }, textContent: `“${spokenTxt}”` }) : null,
              qTxt ? safeEl('div', { className: 'mono', style: { marginTop: '5px', fontSize: '11.5px', color: 'var(--ink-muted)' }, textContent: `Bubble: ${qTxt}` }) : null,
              captionTxt ? safeEl('div', { style: { marginTop: '4px', fontSize: '12px', color: 'var(--ink-muted)' }, textContent: `Caption: ${captionTxt}` }) : null
            );
            wrap.appendChild(item);
          }
        }
      }
      if (!clones.length) {
        notify(res.error || 'No clone hooks generated (check source or Pocket AI)');
      } else {
        notify(res.ok ? `Previewed ${clones.length} clone hooks ($0)` : (res.error || 'Preview unavailable'));
      }
    } catch (err) {
      if (err.message !== 'AUTH_REQUIRED') notify(`Preview clones error: ${err.message}`);
    } finally {
      btn.disabled = false;
    }
  });

  document.getElementById('b6-btn-start-clone')?.addEventListener('click', async (e) => {
    const source_file = document.getElementById('b6-clone-source')?.value || '';
    if (!source_file) { notify('Select a source Winner Reel first'); return; }
    const btn = e.currentTarget;
    btn.disabled = true;
    const payload = {
      source_file,
      page_key: document.getElementById('b6-clone-page')?.value || 'sofia',
      count: Number(document.getElementById('b6-clone-count')?.value || 3),
      target_lang: document.getElementById('b6-clone-lang')?.value || 'es-US',
      mode: 'auto',
      auto_schedule: Boolean(document.getElementById('b6-clone-autosched')?.checked),
    };
    try {
      const res = await api('POST', 'api/v1/block6/clone-winner', payload);
      if (res.block6) renderBlock6(res.block6);
      if (res.result?.started || res.result?.ok) {
        notify(`Launched 1-to-${payload.count} Winner Cloner for ${payload.page_key}`);
        try {
          const st = await api('GET', 'api/v1/block6/cloner-status');
          renderClonerStatus(st);
        } catch (_) {}
      } else {
        notify(`Cloner blocked: ${res.result?.error || 'Unavailable'}`);
        btn.disabled = false;
      }
    } catch (err) {
      if (err.message !== 'AUTH_REQUIRED') notify(`Cloner error: ${err.message}`);
      btn.disabled = false;
    }
  });

  document.getElementById('block-6-view')?.addEventListener('click', async (e) => {
    const wBtn = e.target.closest('[data-b6-watch]');
    if (wBtn && wBtn.dataset.file) {
      openReelPlayer(wBtn.dataset.file);
      return;
    }
    const aBtn = e.target.closest('[data-b6-archive]');
    if (aBtn && aBtn.dataset.file) {
      const fname = aBtn.dataset.file;
      aBtn.disabled = true;
      try {
        const res = await api('POST', 'api/v1/block6/archive-reel', { file: fname, reason: 'Archived from dashboard' });
        if (res.result?.ok) {
          renderBlock6(res.block6);
          notify(`Archived ${fname} -> archive_reels/`);
        } else {
          notify(res.result?.error || 'Archive failed');
        }
      } catch (err) {
        if (err.message !== 'AUTH_REQUIRED') notify(`Archive error: ${err.message}`);
      } finally {
        aBtn.disabled = false;
      }
      return;
    }
    const iBtn = e.target.closest('[data-b6-inspect]');
    if (iBtn && iBtn.dataset.file) {
      const fname = iBtn.dataset.file;
      iBtn.disabled = true;
      try {
        notify(`Running FFmpeg EBU R128 loudness audit on ${fname}...`);
        const res = await api('POST', 'api/v1/block6/inspect-reel', { file: fname });
        const r = res.result;
        if (r.ok) {
          document.getElementById('b6-qa-empty').hidden = true;
          document.getElementById('b6-qa-body').hidden = false;
          const bdg = document.getElementById('b6-qa-badge');
          bdg.hidden = false;
          bdg.textContent = r.qa.label;
          bdg.className = `state-chip ${r.qa.passed ? 'ok' : 'warn'}`;
          document.getElementById('b6-qa-filename').textContent = r.file;
          document.getElementById('b6-qa-watch').dataset.file = r.file;
          const list = document.getElementById('b6-qa-checks');
          list.innerHTML = '';
          for (const ck of r.qa.checks || []) {
            const div = document.createElement('div');
            div.className = 'dna-obj-item';
            div.innerHTML = `<div class="dna-obj-top"><strong style="font-size:13px"></strong><span class="state-chip ${ck.ok ? 'ok' : 'warn'}"></span></div>`;
            div.querySelector('strong').textContent = ck.name;
            div.querySelector('.state-chip').textContent = ck.detail;
            list.appendChild(div);
          }
          notify(`${r.file}: ${r.qa.label} (${r.lufs != null ? `${r.lufs} LUFS` : 'no audio'})`);
        } else {
          notify(`Inspect failed: ${r.error}`);
        }
      } catch (err) {
        if (err.message !== 'AUTH_REQUIRED') notify(`Inspect error: ${err.message}`);
      } finally {
        iBtn.disabled = false;
      }
    }
  });
  document.getElementById('b6-qa-watch')?.addEventListener('click', (e) => {
    if (e.currentTarget.dataset.file) openReelPlayer(e.currentTarget.dataset.file);
  });

  // Block 6 Video Upload (#b6-btn-upload-video -> #b6-upload-input -> /api/v1/block6/upload)
  document.getElementById('b6-btn-upload-video')?.addEventListener('click', () => {
    document.getElementById('b6-upload-input')?.click();
  });
  document.getElementById('b6-upload-input')?.addEventListener('change', (e) => {
    const input = e.currentTarget;
    const file = input?.files?.[0];
    if (!file) return;
    const statusEl = document.getElementById('b6-upload-status');
    const uploadBtn = document.getElementById('b6-btn-upload-video');
    if (uploadBtn) uploadBtn.disabled = true;
    if (statusEl) statusEl.textContent = `Reading ${file.name}...`;
    const reader = new FileReader();
    reader.onerror = () => {
      if (uploadBtn) uploadBtn.disabled = false;
      if (statusEl) statusEl.textContent = 'File read failed.';
      notify('Could not read video file');
    };
    reader.onload = async () => {
      try {
        if (statusEl) statusEl.textContent = `Uploading ${file.name}...`;
        const pageKey = (document.getElementById('b6-upload-page')?.value || document.getElementById('b6-clone-page')?.value || (activeCharacter !== 'all' ? activeCharacter : 'sofia'));
        const res = await api('POST', 'api/v1/block6/upload', {
          filename: file.name,
          content_b64: String(reader.result || ''),
          target: 'ready',
          page_key: pageKey,
        });
        if (res.block6) renderBlock6(res.block6);
        else await refreshBlock6(true);
        const ok = res.ok !== false && res.result?.ok !== false;
        if (statusEl) statusEl.textContent = ok ? `Uploaded ${res.filename || file.name} ✓` : (res.error || res.result?.error || 'Upload failed');
        notify(ok ? `Uploaded ${res.filename || file.name} to Block 6` : (res.error || res.result?.error || 'Upload failed'));
      } catch (err) {
        if (statusEl) statusEl.textContent = `Error: ${err.message}`;
        if (err.message !== 'AUTH_REQUIRED') notify(`Upload error: ${err.message}`);
      } finally {
        if (uploadBtn) uploadBtn.disabled = false;
        input.value = '';
      }
    };
    reader.readAsDataURL(file);
  });

  // ---- BLOCK 7: REELS AUTO-PUBLISHER & US PRIME-TIME SCHEDULER ----
  function renderBlock7(b7) {
    latestBlock7 = b7;
    const h = b7.humanized;
    const r = b7.rates || { day_count: 0, max_day: 3, total_published: 0, allowed: true, recent_publishes: [] };
    const cfg = b7.config || { scheduler_paused: false };
    const sched = b7.schedule || [];
    const reels = b7.ready_reels || [];
    const job = b7.publish_job || {};

    // Easy Peek Hero
    document.getElementById('b7-peek-hero').className = `peek-hero ${h.level}`;
    document.getElementById('b7-peek-badge').className = `status-badge ${h.level}`;
    document.getElementById('b7-peek-led').className = `led ${h.level}`;
    document.getElementById('b7-peek-badge-text').textContent = h.badge;
    document.getElementById('b7-peek-verdict').textContent = h.verdict;
    document.getElementById('b7-peek-explain').textContent = h.explain;
    document.getElementById('b7-peek-footer').textContent = h.footer;

    const pBtn = document.getElementById('b7-peek-toggle-sched');
    const cBtn = document.getElementById('b7-btn-toggle-sched');
    if (pBtn) pBtn.textContent = cfg.scheduler_paused ? 'Resume US Scheduler' : 'Pause Scheduler';
    if (cBtn) cBtn.textContent = cfg.scheduler_paused ? 'Resume Scheduler' : 'Pause Scheduler';

    for (const k of ['queue', 'cap', 'guard', 'scheduler']) {
      const c = h.cards[k];
      const chip = document.getElementById(`b7-pk-${k}-chip`);
      chip.textContent = c.chip;
      chip.className = `state-chip ${c.level}`;
      document.getElementById(`b7-pk-${k}-human`).textContent = c.headline;
      document.getElementById(`b7-pk-${k}-why`).textContent = c.detail;
    }

    // Publish Job Banners
    const syncJob = (boxId, titleId, stageId) => {
      const box = document.getElementById(boxId);
      if (!box) return;
      if (job.state && job.state !== 'idle') {
        box.hidden = false;
        box.className = `flow-job-banner ${job.state === 'done' ? 'ok' : job.state === 'error' ? 'fault' : ''}`.trim();
        document.getElementById(titleId).textContent =
          job.state === 'running' ? `Running ${job.mode} (${job.file})...` :
          job.state === 'done' ? `Completed ${job.mode}` : 'Publisher stopped';
        document.getElementById(stageId).textContent = job.error || job.stage || '';
      } else {
        box.hidden = true;
      }
    };
    syncJob('b7-peek-job-box', 'b7-peek-job-title', 'b7-peek-job-stage');
    syncJob('b7-ctrl-job-box', 'b7-ctrl-job-title', 'b7-ctrl-job-stage');
    document.getElementById('b7-btn-stage').disabled = Boolean(job.running);
    document.getElementById('b7-btn-publish-now').disabled = Boolean(job.running);

    // Full Control Vitals
    const setV = (id, chipText, lvl, val, pct, sub) => {
      const chip = document.getElementById(`${id}-chip`);
      chip.textContent = chipText;
      chip.className = `state-chip ${lvl}`;
      document.getElementById(`${id}-val`).textContent = val;
      const bar = document.getElementById(`${id}-bar`);
      bar.style.width = `${Math.max(4, Math.min(100, pct))}%`;
      bar.className = `meter-fill ${lvl === 'ok' ? '' : lvl}`.trim();
      document.getElementById(`${id}-sub`).textContent = sub;
    };

    const queued = sched.filter((x) => x.status === 'scheduled');
    const visibleReels = activeCharacter === 'all' ? reels : reels.filter((x) => inferCharKey(x) === activeCharacter);
    const visibleSched = activeCharacter === 'all' ? sched : sched.filter((x) => inferCharKey(x) === activeCharacter);
    setV('b7-v-ready', `${visibleReels.filter((x) => x.passed).length} PASS`, visibleReels.length ? 'ok' : 'warn', `${visibleReels.length} MP4s`, Math.min(100, visibleReels.length * 10), 'From Block 6 ready_to_post/');
    setV('b7-v-cap', r.allowed ? 'Safe' : 'Cap hit', r.allowed ? 'ok' : 'warn', `${r.day_count} / ${r.max_day}`, Math.round((r.day_count / Math.max(1, r.max_day)) * 100), `${r.total_published} total published via phone`);
    setV('b7-v-sched', cfg.scheduler_paused ? 'Paused' : 'Active', cfg.scheduler_paused ? 'warn' : 'ok', `${queued.length} queued`, Math.min(100, queued.length * 25), queued[0] ? `Next: ${queued[0].scheduled_human}` : '12:00 PM & 7:30 PM EST slots');

    const capsStrip = document.getElementById('b7-page-caps-strip');
    if (capsStrip) {
      const byPage = r.by_page || {};
      const keys = Object.keys(byPage);
      const orderedKeys = ['sofia', 'carlos', 'lupita'].filter((k) => byPage[k]).concat(keys.filter((k) => !['sofia', 'carlos', 'lupita'].includes(k)));
      const stripSig = orderedKeys.map((k) => `${k}:${byPage[k]?.day_count}:${byPage[k]?.max_day}:${byPage[k]?.allowed}`).join('|');
      updateContainerWithSig(capsStrip, stripSig, () => {
        capsStrip.replaceChildren();
        if (!orderedKeys.length) {
          capsStrip.appendChild(safeEl('span', { className: 'state-chip', textContent: 'Per-persona daily caps loading...' }));
          return;
        }
        for (const pk of orderedKeys) {
          const info = byPage[pk] || {};
          const meta = PERSONA_META[pk] || { label: info.page_name || pk, accent: pk };
          const dUsed = Number(info.day_count ?? 0);
          const dMax = Number(info.max_day ?? 2);
          capsStrip.appendChild(
            safeEl(
              'span',
              { className: `state-chip ${info.allowed === false ? 'warn' : 'ok'}` },
              safeEl('span', { className: `char-dot char-dot--${meta.accent || 'sofia'}`, 'aria-hidden': 'true' }),
              `${meta.label}: ${dUsed}/${dMax} today`
            )
          );
        }
      });
    }

    // Ready Reels Dropdown + Visual Thumb Picker (filtered & persona-badged)
    const rSel = document.getElementById('b7-reel-select');
    const rSig = `${activeCharacter}::${visibleReels.map((x) => x.name).join('|')}`;
    if (rSel && rSel.dataset.sig !== rSig && !hasActiveFormFocus(rSel.parentElement)) {
      const prev = rSel.value;
      rSel.dataset.sig = rSig;
      rSel.replaceChildren();
      for (const rl of visibleReels) {
        rSel.add(new Option(`${rl.passed ? '✓ ' : ''}${rl.name} (${rl.duration_sec}s · ${rl.size_mb} MB)`, rl.name));
      }
      if (prev && visibleReels.some((x) => x.name === prev)) rSel.value = prev;
    }

    const rThumbs = document.getElementById('b7-ready-thumbs');
    if (rThumbs && !hasActiveFormFocus(rThumbs)) {
      rThumbs.replaceChildren();
      if (!visibleReels.length) {
        rThumbs.appendChild(safeEl('span', { style: { fontSize: '12.5px', color: 'var(--ink-muted)' }, textContent: 'No Ready Reels for this character filter.' }));
      } else {
        const selectedName = rSel?.value || visibleReels[0]?.name || '';
        for (const rl of visibleReels.slice(0, 12)) {
          const charKey = inferCharKey(rl);
          const img = safeEl('img', {
            width: 96,
            height: 150,
            loading: 'lazy',
            alt: `${rl.name} preview`,
            src: thumbUrlForFile(rl.name),
          });
          img.addEventListener('error', () => { img.style.opacity = '0.35'; });
          const btn = safeEl(
            'button',
            {
              type: 'button',
              className: `b7-ready-thumb-btn${rl.name === selectedName ? ' active' : ''}`,
              title: rl.name,
            },
            img,
            safeEl(
              'div',
              { className: 'b7-ready-thumb-meta' },
              createPersonaBadge(charKey),
              safeEl('span', { className: 'mono', style: { fontSize: '12px' }, textContent: `${rl.duration_sec}s` })
            )
          );
          btn.addEventListener('click', () => {
            if (rSel) rSel.value = rl.name;
            rThumbs.querySelectorAll('.b7-ready-thumb-btn').forEach((b) => b.classList.remove('active'));
            btn.classList.add('active');
          });
          rThumbs.appendChild(btn);
        }
      }
    }

    // US Prime-Time Slots Dropdown
    const sSel = document.getElementById('b7-slot-select');
    const slots = b7.prime_slots || [];
    const sSig = slots.map((x) => x.iso).join('|');
    if (sSel && sSel.dataset.sig !== sSig && !hasActiveFormFocus(sSel.parentElement)) {
      sSel.dataset.sig = sSig;
      sSel.replaceChildren();
      for (const sl of slots) {
        sSel.add(new Option(sl.label, String(sl.ts)));
      }
    }

    // Scheduled Queue List (with live 9:16 thumbnail + persona badge)
    const sList = document.getElementById('b7-sched-list');
    if (sList && !hasActiveFormFocus(sList)) {
      sList.replaceChildren();
      if (!visibleSched.length) {
        sList.appendChild(safeEl('p', {
          style: { margin: '0', fontSize: '13.5px', color: 'var(--ink-muted)' },
          textContent: activeCharacter === 'all'
            ? 'No Reels scheduled yet. Pick a Reel on the left, draft a #ad caption, and schedule it for US Prime Time.'
            : `No scheduled Reels for ${PERSONA_META[activeCharacter]?.label || activeCharacter} yet.`,
        }));
      } else {
        for (const it of visibleSched) {
          const stCls = it.status === 'published' ? 'ok' : it.status === 'failed' ? 'fault' : 'warn';
          const charKey = inferCharKey(it);
          const thumb = safeEl('img', {
            className: 'reel-mini-thumb',
            width: 36,
            height: 64,
            loading: 'lazy',
            alt: `${it.filename} preview`,
            src: thumbUrlForFile(it.filename),
          });
          thumb.addEventListener('error', () => { thumb.style.opacity = '0.35'; });
          const div = safeEl(
            'div',
            { className: 'dna-obj-item' },
            safeEl(
              'div',
              { className: 'reel-row-wrap', style: { justifyContent: 'space-between', alignItems: 'flex-start' } },
              safeEl(
                'div',
                { className: 'reel-row-wrap', style: { minWidth: '0', flex: '1' } },
                thumb,
                safeEl(
                  'div',
                  { style: { minWidth: '0', flex: '1', display: 'flex', flexDirection: 'column', gap: '4px' } },
                  safeEl('div', { style: { display: 'flex', flexWrap: 'wrap', gap: '6px', alignItems: 'center' } }, createPersonaBadge(charKey), safeEl('strong', { className: 'mono', style: { fontSize: '12.5px', wordBreak: 'break-word' }, textContent: it.filename })),
                  safeEl('span', { style: { fontSize: '12.5px', color: 'var(--ink-secondary)' }, textContent: it.error ? `Error: ${it.error}` : String(it.caption || '').slice(0, 120) })
                )
              ),
              safeEl(
                'div',
                { style: { display: 'flex', gap: '6px', alignItems: 'center', flexWrap: 'wrap' } },
                safeEl('span', { className: `state-chip ${stCls}`, textContent: `${String(it.status || '').toUpperCase()} · ${it.scheduled_human}` }),
                it.status === 'failed'
                  ? safeEl('button', { type: 'button', className: 'btn btn-sm btn-primary', dataset: { b7Retry: '1', id: it.id }, textContent: '↻ Retry' })
                  : null,
                safeEl('button', { type: 'button', className: 'btn btn-sm', dataset: { b7Edit: '1', id: it.id }, textContent: '✏️ Edit' }),
                safeEl('button', { type: 'button', className: 'btn btn-sm', dataset: { b7Unsched: '1', id: it.id }, textContent: 'Remove' })
              )
            )
          );
          sList.appendChild(div);
        }
      }
    }

    // Published History Table (with live 9:16 thumbnail + persona badge)
    const histAll = r.recent_publishes || [];
    const hist = activeCharacter === 'all' ? histAll : histAll.filter((row) => inferCharKey(row) === activeCharacter);
    document.getElementById('b7-hist-count').textContent = `${hist.length} recent`;
    const hBody = document.getElementById('b7-hist-tbody');
    if (hBody && !hasActiveFormFocus(hBody)) {
      hBody.replaceChildren();
      if (!hist.length) {
        hBody.appendChild(safeEl('tr', {}, safeEl('td', { colSpan: 4, style: { color: 'var(--ink-muted)' }, textContent: 'No Reels published via Block 7 match this filter yet — 0 unsolicited publishes.' })));
      } else {
        for (const row of hist) {
          const charKey = inferCharKey(row);
          const thumb = safeEl('img', {
            className: 'reel-mini-thumb',
            width: 36,
            height: 64,
            loading: 'lazy',
            alt: `${row.filename} preview`,
            src: thumbUrlForFile(row.filename),
          });
          thumb.addEventListener('error', () => { thumb.style.opacity = '0.35'; });
          const tr = safeEl(
            'tr',
            {},
            safeEl(
              'th',
              { scope: 'row' },
              safeEl(
                'div',
                { className: 'reel-row-wrap' },
                thumb,
                safeEl(
                  'div',
                  { style: { display: 'flex', flexDirection: 'column', gap: '4px' } },
                  createPersonaBadge(charKey),
                  safeEl('span', { className: 'svc-name mono', textContent: row.filename })
                )
              )
            ),
            safeEl('td', { className: 'mono', dataset: { label: 'Time' }, textContent: row.time }),
            safeEl('td', { dataset: { label: 'AI Label' } }, safeEl('span', { className: 'state-chip ok', textContent: row.ai_label_set ? 'AI ON' : 'Standard' })),
            safeEl('td', { dataset: { label: 'Caption' }, textContent: row.caption })
          );
          hBody.appendChild(tr);
        }
      }
    }
  }

  function renderBlock7Calendar(calData) {
    const grid = document.getElementById('b7-calendar-grid');
    if (!grid) return;
    const days = Array.isArray(calData?.days) ? calData.days : (Array.isArray(calData) ? calData : []);
    grid.replaceChildren();
    if (!days.length) {
      grid.appendChild(safeEl('div', {
        style: { fontSize: '13px', color: 'var(--ink-muted)', padding: '12px' },
        textContent: 'No scheduled Reels in the 7-day calendar window yet.',
      }));
      return;
    }
    for (const day of days.slice(0, 7)) {
      const col = safeEl('div', { className: 'b7-cal-day' });
      col.appendChild(safeEl('div', { className: 'b7-cal-day-head' },
        safeEl('strong', { textContent: day.label || day.day_name || day.date || '' }),
        safeEl('span', { className: 'mono', style: { fontSize: '11px', color: 'var(--ink-muted)' }, textContent: day.date || '' })
      ));
      const items = Array.isArray(day.items) ? day.items : [];
      if (!items.length) {
        col.appendChild(safeEl('div', { className: 'b7-cal-empty', textContent: 'Open slot' }));
      } else {
        for (const it of items) {
          const pk = String(it.page_key || inferCharKey(it)).toLowerCase();
          if (activeCharacter !== 'all' && pk !== activeCharacter) continue;
          const isFailed = it.status === 'failed';
          const pill = safeEl(
            'div',
            { className: `b7-cal-pill b7-cal-pill--${pk}${isFailed ? ' is-failed' : ''}` },
            safeEl('div', { className: 'b7-cal-pill-top' },
              createPersonaBadge(pk),
              safeEl('span', { className: 'mono', style: { fontSize: '11px' }, textContent: it.time_label || it.scheduled_human || '' })
            ),
            safeEl('div', { className: 'b7-cal-pill-name', textContent: String(it.filename || it.title || '').replace(/\.mp4$/i, '') }),
            safeEl('div', { className: 'b7-cal-pill-actions' },
              safeEl('button', { type: 'button', className: 'btn btn-xs', dataset: { b7Edit: '1', id: String(it.id || '') }, textContent: '✏️ Edit' }),
              isFailed
                ? safeEl('button', { type: 'button', className: 'btn btn-xs btn-primary', dataset: { b7Retry: '1', id: String(it.id || '') }, textContent: '↻ Retry' })
                : null
            )
          );
          pill.dataset.calItemJson = JSON.stringify(it);
          col.appendChild(pill);
        }
      }
      grid.appendChild(col);
    }
  }

  async function refreshBlock7Calendar() {
    try {
      const cal = await api('GET', 'api/v1/block7/calendar');
      renderBlock7Calendar(cal);
    } catch (_) {}
  }

  function openBlock7EditModal(item) {
    const dlg = document.getElementById('b7-edit-modal');
    if (!dlg || !item) return;
    const idInp = document.getElementById('b7-edit-id');
    const capInp = document.getElementById('b7-edit-caption');
    const timeInp = document.getElementById('b7-edit-time');
    const pageSel = document.getElementById('b7-edit-page');
    if (idInp) idInp.value = String(item.id || '');
    if (capInp) capInp.value = String(item.caption || '');
    if (timeInp && item.scheduled_ts) {
      const d = new Date(Number(item.scheduled_ts) * 1000);
      if (!Number.isNaN(d.getTime())) {
        const pad = (n) => String(n).padStart(2, '0');
        timeInp.value = `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
      }
    }
    if (pageSel) pageSel.value = String(item.page_key || inferCharKey(item));
    if (!dlg.open) dlg.showModal();
  }

  document.getElementById('b7-edit-cancel')?.addEventListener('click', () => {
    document.getElementById('b7-edit-modal')?.close();
  });

  async function saveBlock7EditModal(btn) {
    const id = document.getElementById('b7-edit-id')?.value || '';
    const caption = (document.getElementById('b7-edit-caption')?.value || '').trim();
    const timeStr = document.getElementById('b7-edit-time')?.value || '';
    const pageKey = document.getElementById('b7-edit-page')?.value || '';
    const payload = { id, caption };
    if (pageKey) payload.page_key = pageKey;
    if (timeStr) {
      const ts = Math.floor(new Date(timeStr).getTime() / 1000);
      if (!Number.isNaN(ts) && ts > 0) payload.scheduled_ts = ts;
    }
    await withBtnLock(btn, async () => {
      try {
        const res = await api('POST', 'api/v1/block7/update-item', payload);
        if (res.block7) renderBlock7(res.block7);
        await refreshBlock7Calendar();
        document.getElementById('b7-edit-modal')?.close();
        notify('Updated scheduled Reel');
      } catch (err) {
        if (err.message !== 'AUTH_REQUIRED') notify(`Update failed: ${err.message}`);
      }
    });
  }

  document.getElementById('b7-edit-save')?.addEventListener('click', (e) => {
    saveBlock7EditModal(e.currentTarget);
  });

  document.getElementById('b7-edit-form')?.addEventListener('submit', async (e) => {
    e.preventDefault();
    await saveBlock7EditModal(document.getElementById('b7-edit-save') || e.submitter);
  });

  async function retryBlock7Item(id, btn) {
    await withBtnLock(btn, async () => {
      try {
        const res = await api('POST', 'api/v1/block7/retry', { id });
        if (res.block7) renderBlock7(res.block7);
        await refreshBlock7Calendar();
        notify('Retrying scheduled Reel publish...');
      } catch (err) {
        if (err.message !== 'AUTH_REQUIRED') notify(`Retry failed: ${err.message}`);
      }
    });
  }

  document.getElementById('block-7-view')?.addEventListener('click', (e) => {
    const retryBtn = e.target.closest('[data-b7-retry]');
    if (retryBtn) {
      retryBlock7Item(retryBtn.dataset.id, retryBtn);
      return;
    }
    const editBtn = e.target.closest('[data-b7-edit]');
    if (editBtn) {
      const id = editBtn.dataset.id;
      let item = (latestBlock7?.scheduled || []).find((x) => String(x.id) === String(id));
      if (!item) {
        const pill = editBtn.closest('[data-cal-item-json]');
        if (pill) {
          try { item = JSON.parse(pill.dataset.calItemJson); } catch (_) {}
        }
      }
      if (item) openBlock7EditModal(item);
      else notify('Scheduled item not found');
    }
  });

  async function refreshBlock7(silent = true) {
    return runWithInFlight('b7', async () => {
      try {
        const [b7] = await Promise.all([
          api('GET', 'api/v1/block7/status'),
          refreshBlock7Calendar(),
        ]);
        renderBlock7(b7);
        if (!silent) notify('Reels Auto-Publisher refreshed');
      } catch (err) {
        if (err.message !== 'AUTH_REQUIRED' && !silent) notify(`Block 7 error: ${err.message}`);
      }
    });
  }

  async function toggleBlock7Scheduler() {
    const paused = Boolean(latestBlock7?.config?.scheduler_paused);
    try {
      const res = await api('POST', 'api/v1/block7/toggle-scheduler', { paused: !paused });
      renderBlock7(res.block7);
      notify(res.config.scheduler_paused ? 'US Prime-Time Scheduler PAUSED' : 'US Prime-Time Scheduler ACTIVE');
    } catch (err) {
      if (err.message !== 'AUTH_REQUIRED') notify(`Toggle failed: ${err.message}`);
    }
  }

  document.getElementById('b7-peek-toggle-sched')?.addEventListener('click', toggleBlock7Scheduler);
  document.getElementById('b7-btn-toggle-sched')?.addEventListener('click', toggleBlock7Scheduler);
  document.getElementById('b7-peek-refresh')?.addEventListener('click', () => refreshBlock7(false));

  document.getElementById('b7-btn-draft-cap')?.addEventListener('click', (e) => {
    const btn = e.currentTarget;
    const filename = document.getElementById('b7-reel-select')?.value || '';
    withBtnLock(btn, async () => {
      try {
        notify('Drafting compliant #ad Spanish caption ($0)...');
        const res = await api('POST', 'api/v1/block7/draft-caption', { filename });
        renderBlock7(res.block7);
        if (res.result.ok) {
          document.getElementById('b7-caption-text').value = res.result.caption;
          renderIssuesList(document.getElementById('b7-preflight-issues'), [...(res.result.errors || []), ...(res.result.warnings || [])]);
          notify(res.result.lint_ok ? 'Compliant #ad caption ready (0 links)' : 'Caption drafted — check warnings');
        } else {
          notify(`Draft failed: ${res.result.error}`);
        }
      } catch (err) {
        if (err.message !== 'AUTH_REQUIRED') notify(`Draft error: ${err.message}`);
      }
    });
  });

  document.getElementById('b7-btn-preflight')?.addEventListener('click', (e) => {
    const btn = e.currentTarget;
    const filename = document.getElementById('b7-reel-select')?.value || '';
    const caption = (document.getElementById('b7-caption-text')?.value || '').trim();
    withBtnLock(btn, async () => {
      try {
        const res = await api('POST', 'api/v1/block7/preflight', { filename, caption });
        const r = res.result;
        const bdg = document.getElementById('b7-preflight-badge');
        bdg.hidden = false;
        bdg.textContent = r.ok ? 'Pre-Flight PASS' : 'Blocked';
        bdg.className = `state-chip ${r.ok ? 'ok' : 'fault'}`;
        renderIssuesList(document.getElementById('b7-preflight-issues'), [...(r.errors || []), ...(r.warnings || [])]);
        notify(r.ok ? 'Pre-Flight PASS — safe to stage, schedule, or publish!' : `Blocked: ${(r.errors || [])[0]}`);
      } catch (err) {
        if (err.message !== 'AUTH_REQUIRED') notify(`Pre-Flight error: ${err.message}`);
      }
    });
  });

  document.getElementById('b7-btn-stage')?.addEventListener('click', async () => {
    const filename = document.getElementById('b7-reel-select')?.value || '';
    const caption = (document.getElementById('b7-caption-text')?.value || '').trim();
    if (!filename || !caption) { notify('Pick a Reel and caption first'); return; }
    try {
      const res = await api('POST', 'api/v1/block7/publish', { filename, caption, mode: 'draft_only' });
      renderBlock7(res.block7);
      notify(res.result.started ? `Staging ${filename} in Brave Reels Composer (will NOT publish)` : `Blocked: ${res.result.error}`);
    } catch (err) {
      if (err.message !== 'AUTH_REQUIRED') notify(`Stage error: ${err.message}`);
    }
  });

  document.getElementById('b7-btn-publish-now')?.addEventListener('click', () => {
    const filename = document.getElementById('b7-reel-select')?.value || '';
    const caption = (document.getElementById('b7-caption-text')?.value || '').trim();
    if (!filename || !caption) { notify('Pick a Reel and caption first'); return; }
    openConfirm(
      `Publish "${filename}" LIVE to Sofía Bienestar?`,
      `Will verify Page-Lock (Sofía Bienestar), upload MP4 via Brave Reels Composer, paste your #ad caption, toggle AI label, and tap Share.`,
      'Publish Reel Live',
      async () => {
        try {
          const res = await api('POST', 'api/v1/block7/publish', { filename, caption, mode: 'publish_now' });
          renderBlock7(res.block7);
          notify(res.result.started ? `Publishing ${filename} in Brave...` : `Blocked: ${res.result.error}`);
        } catch (err) {
          if (err.message !== 'AUTH_REQUIRED') notify(`Publish error: ${err.message}`);
        }
      }
    );
  });

  document.getElementById('b7-btn-schedule')?.addEventListener('click', (e) => {
    const btn = e.currentTarget;
    const filename = document.getElementById('b7-reel-select')?.value || '';
    const caption = (document.getElementById('b7-caption-text')?.value || '').trim();
    const scheduled_ts = Number(document.getElementById('b7-slot-select')?.value || 0);
    if (!filename || !caption || !scheduled_ts) { notify('Pick a Reel, caption, and US Prime-Time slot'); return; }
    withBtnLock(btn, async () => {
      try {
        const res = await api('POST', 'api/v1/block7/schedule', { filename, caption, scheduled_ts });
        renderBlock7(res.block7);
        notify(res.result.ok ? `Scheduled ${filename} for ${res.result.item.scheduled_human}` : `Blocked: ${res.result.error}`);
      } catch (err) {
        if (err.message !== 'AUTH_REQUIRED') notify(`Schedule error: ${err.message}`);
      }
    });
  });

  document.getElementById('b7-sched-list')?.addEventListener('click', async (e) => {
    const btn = e.target.closest('[data-b7-unsched]');
    if (!btn) return;
    try {
      const res = await api('POST', 'api/v1/block7/unschedule', { id: btn.dataset.id });
      renderBlock7(res.block7);
      notify('Removed scheduled Reel');
    } catch (err) {
      if (err.message !== 'AUTH_REQUIRED') notify(`Remove error: ${err.message}`);
    }
  });

  // ---- BLOCK 8: UNIFIED INSIGHTS & TELEMETRY SYNC ----
  function buildShareBarRow(label, totalLabel, segments) {
    const track = safeEl('div', { className: 'attr-share-track', role: 'img', 'aria-label': `${label}: ${totalLabel}` });
    for (const seg of (segments || [])) {
      const pct = Number(seg.pct || 0);
      if (pct <= 0) continue;
      const pk = inferCharKey({ page_key: seg.page_key, name: seg.page_name }, 'sofia');
      const segEl = safeEl('div', {
        className: `attr-share-seg attr-share-seg--${pk}`,
        style: { width: `${Math.max(2, pct)}%` },
        title: `${seg.page_name || pk}: ${seg.raw || seg.value} (${pct}%)`,
      });
      track.appendChild(segEl);
    }
    const partsText = (segments || [])
      .map((s) => `${(PERSONA_META[s.page_key]?.label || s.page_name || s.page_key)}: ${s.pct}%`)
      .join(' · ');
    return safeEl(
      'div',
      { className: 'attr-share-row' },
      safeEl(
        'div',
        { className: 'attr-share-head' },
        safeEl('span', { textContent: label }),
        safeEl('span', { className: 'mono', textContent: `${totalLabel}${partsText ? ` (${partsText})` : ''}` })
      ),
      track
    );
  }

  function renderBlock8(b8) {
    latestBlock8 = b8;
    const h = b8.humanized;
    const m = b8.meta || {};
    const f = b8.funnel || {};
    const cfg = b8.config || { auto_sync_enabled: true };
    const perAcc = Array.isArray(b8.per_account) ? b8.per_account : [];
    const shares = b8.attribution_shares || {};
    const scopeKey = ['sofia', 'carlos', 'lupita'].includes(activeCharacter) ? activeCharacter : 'all';
    b8Scope = scopeKey;
    const selAcc = scopeKey !== 'all' ? perAcc.find((a) => a.page_key === scopeKey) : null;

    // Easy Peek Hero
    document.getElementById('b8-peek-hero').className = `peek-hero ${h.level}`;
    document.getElementById('b8-peek-badge').className = `status-badge ${h.level}`;
    document.getElementById('b8-peek-led').className = `led ${h.level}`;
    document.getElementById('b8-peek-badge-text').textContent = h.badge;
    document.getElementById('b8-peek-verdict').textContent = h.verdict;
    document.getElementById('b8-peek-explain').textContent = h.explain;
    document.getElementById('b8-peek-footer').textContent = h.footer;

    for (const k of ['reach', 'funnel', 'ops', 'sync']) {
      const c = h.cards[k];
      const chip = document.getElementById(`b8-pk-${k}-chip`);
      chip.textContent = c.chip;
      chip.className = `state-chip ${c.level}`;
      document.getElementById(`b8-pk-${k}-human`).textContent = c.headline;
      document.getElementById(`b8-pk-${k}-why`).textContent = c.detail;
    }

    // Easy Peek Share Bars & Quick Account Drill-Down Pills
    const peekBars = document.getElementById('b8-peek-share-bars');
    if (peekBars) {
      peekBars.replaceChildren();
      const sTot = shares.totals || {};
      peekBars.appendChild(buildShareBarRow('Views Share (28d)', sTot.views_raw || m.views_raw || '0', shares.views || []));
      peekBars.appendChild(buildShareBarRow('Clicks Share (LinkTw.in)', `${sTot.linktwin_clicks ?? f.linktwin_clicks ?? 0} clicks`, shares.clicks || []));
      peekBars.appendChild(buildShareBarRow('Sales Share (Amazon Lens)', `$${Number(sTot.sales_usd ?? f.sales_usd ?? 0).toFixed(2)}`, shares.sales || []));
    }
    const peekPills = document.getElementById('b8-peek-account-pills');
    if (peekPills) {
      peekPills.replaceChildren();
      for (const acc of perAcc) {
        const pk = inferCharKey({ page_key: acc.page_key, name: acc.page_name }, 'sofia');
        const btn = safeEl(
          'button',
          { type: 'button', className: 'attr-scope-tab' },
          safeEl('span', { className: `char-dot char-dot--${pk}`, 'aria-hidden': 'true' }),
          `${PERSONA_META[pk]?.label || acc.page_name}: ${acc.views_raw || '0'} (${acc.views_share_pct ?? 0}%) · $${Number(acc.sales_usd || 0).toFixed(0)}`
        );
        btn.addEventListener('click', () => {
          setActiveCharacter(pk);
          setMode('control');
        });
        peekPills.appendChild(btn);
      }
    }

    // Sync Scope Tab UI (Full Control + Easy Peek scope bar)
    document.querySelectorAll('#b8-scope-tabs .attr-scope-tab[data-b8-scope]').forEach((btn) => {
      const isAct = btn.dataset.b8Scope === scopeKey;
      btn.classList.toggle('active', isAct);
      btn.setAttribute('aria-selected', isAct ? 'true' : 'false');
    });
    for (const barId of ['b8-scope-bar', 'b8-peek-scope-bar']) {
      const bar = document.getElementById(barId);
      if (!bar) continue;
      bar.querySelectorAll('[data-b8-scope],[data-page-key],[data-char]').forEach((btn) => {
        const val = btn.dataset.b8Scope || btn.dataset.pageKey || btn.dataset.char || '';
        const isAct = val === scopeKey;
        btn.classList.toggle('active', isAct);
        if (btn.hasAttribute('aria-selected')) btn.setAttribute('aria-selected', String(isAct));
        if (btn.hasAttribute('aria-pressed') || !btn.hasAttribute('aria-selected')) btn.setAttribute('aria-pressed', String(isAct));
      });
    }

    // Full Control Vitals (dynamically scoped to Global OR selected Account!)
    const setV = (id, chipText, lvl, val, pct, sub) => {
      const chip = document.getElementById(`${id}-chip`);
      chip.textContent = chipText;
      chip.className = `state-chip ${lvl}`;
      document.getElementById(`${id}-val`).textContent = val;
      const bar = document.getElementById(`${id}-bar`);
      bar.style.width = `${Math.max(4, Math.min(100, pct))}%`;
      bar.className = `meter-fill ${lvl === 'ok' ? '' : lvl}`.trim();
      document.getElementById(`${id}-sub`).textContent = sub;
    };

    const viewNum = selAcc ? selAcc.views : (f.views || 0);
    const viewRaw = selAcc ? selAcc.views_raw : (m.views_raw || (f.views ? f.views.toLocaleString() : '—'));
    const viewersNum = selAcc ? selAcc.viewers : (f.viewers || 0);
    const hold3s = selAcc ? selAcc.hold_3s_pct : f.hold_3s_pct;
    const watchTime = selAcc ? selAcc.watch_time : (m.watch_time || '—');
    const netFol = selAcc ? selAcc.net_follows : (m.net_follows || 0);
    const visitsRaw = selAcc ? selAcc.visits_raw : (m.visits_raw || '0');
    const visitsNum = selAcc ? selAcc.visits : (f.visits || 0);
    const interRaw = selAcc ? selAcc.interactions_raw : (m.interactions_raw || '0');
    const convsNum = selAcc ? selAcc.conversations : (m.conversations || 0);
    const respPct = selAcc ? selAcc.response_rate_pct : m.response_rate_pct;
    const ltClicks = selAcc ? selAcc.linktwin_clicks : (f.linktwin_clicks || 0);
    const lensClicks = selAcc ? selAcc.lens_clicks : (f.lens_clicks || 0);
    const atcNum = selAcc ? selAcc.atc : (f.atc || 0);
    const ordersNum = selAcc ? selAcc.orders : (f.orders || 0);
    const salesNum = selAcc ? selAcc.sales_usd : (f.sales_usd || 0);
    const aovNum = selAcc ? selAcc.aov_usd : (f.aov_usd || 0);
    const rpmNum = selAcc ? selAcc.rpm_usd : (f.rpm_usd || 0);
    const epcNum = selAcc ? selAcc.epc_usd : (lensClicks > 0 ? (salesNum / lensClicks) : 0);
    const c2aPct = selAcc ? selAcc.click_to_atc_pct : f.click_to_atc_pct;
    const a2oPct = selAcc ? selAcc.atc_to_order_pct : f.atc_to_order_pct;
    const v2cPct = selAcc ? selAcc.visit_to_click_pct : (visitsNum > 0 && ltClicks > 0 ? Number(((100 * ltClicks) / visitsNum).toFixed(1)) : null);
    const bio150Pct = selAcc ? selAcc.bio150_share_pct : (f.bio150_share_pct ?? 100);
    const nonFolPct = selAcc ? selAcc.non_follower_pct : m.non_follower_pct;
    const views3sNum = selAcc ? selAcc.views_3s : (f.views_3s || 0);
    const visitRatePct = selAcc ? selAcc.visit_rate_pct : f.visit_rate_pct;

    setV(
      'b8-v-views',
      selAcc ? `${selAcc.views_share_pct}% share` : (hold3s != null ? `${hold3s}% 3s` : 'Sync Brave'),
      viewNum > 0 ? 'ok' : 'warn',
      viewRaw,
      hold3s != null ? Math.min(100, hold3s * 2) : 15,
      `${viewersNum.toLocaleString()} viewers · ${hold3s != null ? `${hold3s}% 3s hold` : '—'} · Watch: ${watchTime}`
    );

    setV(
      'b8-v-fol',
      `${visitsRaw} visits`,
      netFol > 0 ? 'ok' : 'warn',
      `+${netFol.toLocaleString()}`,
      Math.min(100, Math.round((netFol / (selAcc ? 500 : 2000)) * 100)),
      `${interRaw} interactions · ${convsNum} DMs (${respPct ?? '—'}% resp)`
    );

    setV(
      'b8-v-rev',
      `${ordersNum} orders`,
      ordersNum > 0 ? 'ok' : 'warn',
      `$${Number(salesNum || 0).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`,
      Math.min(100, Math.round((salesNum / 1000) * 100)),
      `${atcNum} ATC (${a2oPct ?? '—'}% buy) · ${bio150Pct}% via 150% Bio`
    );

    setV(
      'b8-v-eco',
      `EPC $${Number(epcNum || 0).toFixed(2)}`,
      salesNum > 0 ? 'ok' : 'warn',
      `$${Number(rpmNum || 0).toFixed(2)} / 1K`,
      salesNum > 0 ? 85 : 20,
      `AOV $${Number(aovNum || 0).toFixed(2)} · V→C: ${v2cPct ?? '—'}% · C→ATC: ${c2aPct ?? '—'}%`
    );

    const autoBtn = document.getElementById('b8-btn-toggle-auto');
    if (autoBtn) autoBtn.textContent = cfg.auto_sync_enabled ? 'Auto-Sync 3h: ON' : 'Auto-Sync 3h: OFF';

    // Full Control: Stacked Attribution Share Bars & Legend
    const shareWrap = document.getElementById('b8-share-bars');
    if (shareWrap) {
      shareWrap.replaceChildren();
      const sTot = shares.totals || {};
      shareWrap.appendChild(buildShareBarRow('1. Meta Organic Views (Where Reach Comes From)', sTot.views_raw || '0', shares.views || []));
      shareWrap.appendChild(buildShareBarRow('2. LinkTw.in Amazon Clicks (Where Traffic Comes From)', `${sTot.linktwin_clicks ?? 0} clicks`, shares.clicks || []));
      shareWrap.appendChild(buildShareBarRow('3. Amazon Verified Sales (Where Revenue Comes From)', `$${Number(sTot.sales_usd ?? 0).toFixed(2)}`, shares.sales || []));
    }
    const legWrap = document.getElementById('b8-share-legend');
    if (legWrap) {
      legWrap.replaceChildren();
      for (const acc of perAcc) {
        const pk = inferCharKey({ page_key: acc.page_key, name: acc.page_name }, 'sofia');
        legWrap.appendChild(safeEl(
          'span',
          { className: 'attr-legend-item' },
          safeEl('span', { className: `char-dot char-dot--${pk}`, 'aria-hidden': 'true' }),
          `${acc.page_name}: ${acc.views_raw} views (${acc.views_share_pct}%) · ${acc.linktwin_clicks} clicks (${acc.clicks_share_pct}%) · $${Number(acc.sales_usd || 0).toFixed(2)} (${acc.sales_share_pct}%)`
        ));
      }
    }
    const attrBadge = document.getElementById('b8-attr-badge');
    if (attrBadge) attrBadge.textContent = `${perAcc.filter((a) => a.enabled).length} active accounts · ${shares.totals?.views_raw || m.views_raw || '0'} total views`;

    // Full Control: Side-by-Side Per-Account Comparison Matrix
    const accBody = document.getElementById('b8-acc-tbody');
    if (accBody) {
      accBody.replaceChildren();
      for (const acc of perAcc) {
        const pk = inferCharKey({ page_key: acc.page_key, name: acc.page_name }, 'sofia');
        const isSel = scopeKey === pk;
        const isDim = scopeKey !== 'all' && !isSel;
        const tr = safeEl('tr', {
          className: isSel ? 'attr-row-selected' : '',
          style: isDim ? { opacity: '0.52' } : {},
          title: `Click to inspect ${acc.page_name} funnel`,
        });
        tr.addEventListener('click', () => setActiveCharacter(isSel ? 'all' : pk));

        const colAcc = safeEl(
          'th',
          { scope: 'row' },
          safeEl(
            'div',
            { style: { display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: '6px' } },
            PERSONA_META[pk] ? createPersonaBadge(pk) : safeEl('strong', { textContent: acc.page_name }),
            safeEl('span', { className: `state-chip ${acc.mode === 'crazy_lab' ? 'warn' : 'ok'}`, textContent: acc.mode === 'crazy_lab' ? 'Crazy Lab' : 'Exploit' })
          ),
          safeEl('div', { className: 'attr-cell-sub', textContent: (acc.audience || '').slice(0, 58) })
        );

        const colViews = safeEl(
          'td',
          { className: 'mono', dataset: { label: 'Views & Share' } },
          safeEl('div', { className: 'attr-cell-main', textContent: `${acc.views_raw || '0'} (${acc.views_share_pct ?? 0}%)` }),
          safeEl('div', { className: 'attr-cell-sub', textContent: `${(acc.viewers || 0).toLocaleString()} viewers · ${acc.non_follower_pct != null ? `${acc.non_follower_pct}% new` : '—'}` })
        );

        const colEng = safeEl(
          'td',
          { className: 'mono', dataset: { label: 'Engagement' } },
          safeEl('div', { className: 'attr-cell-main', textContent: `${acc.hold_3s_pct != null ? `${acc.hold_3s_pct}% 3s` : '—'} · ${acc.engagement_rate_pct != null ? `${acc.engagement_rate_pct}% eng` : '—'}` }),
          safeEl('div', { className: 'attr-cell-sub', textContent: `+${acc.net_follows || 0} fol · Watch: ${acc.watch_time || '—'}` })
        );

        const colClicks = safeEl(
          'td',
          { className: 'mono', dataset: { label: 'Traffic -> Clicks' } },
          safeEl('div', { className: 'attr-cell-main', textContent: `${acc.linktwin_clicks || 0} LT / ${acc.lens_clicks || 0} Lens` }),
          safeEl('div', { className: 'attr-cell-sub', textContent: `${acc.visits_raw || '0'} visits · V→C: ${acc.visit_to_click_pct != null ? `${acc.visit_to_click_pct}%` : '—'}` })
        );

        const colAmz = safeEl(
          'td',
          { className: 'mono', dataset: { label: 'Amazon Conversion' } },
          safeEl('div', { className: 'attr-cell-main', textContent: `$${Number(acc.sales_usd || 0).toFixed(2)} · ${acc.orders || 0} ord · ${acc.atc || 0} ATC` }),
          safeEl('div', { className: 'attr-cell-sub', textContent: `C→ATC ${acc.click_to_atc_pct ?? '—'}% · RPM $${Number(acc.rpm_usd || 0).toFixed(2)} · EPC $${Number(acc.epc_usd || 0).toFixed(2)}` })
        );

        const colOps = safeEl(
          'td',
          { dataset: { label: 'Bot Ops & Diagnosis' } },
          safeEl(
            'div',
            { style: { display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: '5px' } },
            safeEl('span', { className: `state-chip ${acc.level || 'ok'}`, textContent: acc.status_chip || 'Active' }),
            safeEl('span', { className: 'mono', style: { fontSize: '11.5px' }, textContent: `${acc.dms_24h || 0} DM · ${acc.c2dms_24h || 0} C2DM · Resp ${acc.response_rate_pct ?? '—'}%` })
          ),
          safeEl('div', { className: 'attr-cell-sub', textContent: acc.diagnosis || '' })
        );

        tr.append(colAcc, colViews, colEng, colClicks, colAmz, colOps);
        accBody.appendChild(tr);
      }
    }

    // Scoped 6-Step Conversion Funnel (Global OR Selected Account)
    const fHeading = document.getElementById('b8-funnel-heading');
    const fChip = document.getElementById('b8-funnel-scope-chip');
    const fDiag = document.getElementById('b8-funnel-diagnosis');
    setHeadingText('b8-funnel-heading', selAcc ? `${selAcc.page_name} — End-to-End Conversion Funnel` : 'Global All-Accounts Conversion Funnel');
    if (fChip) {
      fChip.textContent = selAcc ? `${selAcc.status_chip || selAcc.page_name} (${selAcc.views_share_pct}% views)` : `Global Fleet (${perAcc.length} accounts)`;
      fChip.className = `state-chip ${selAcc ? (selAcc.level || 'ok') : 'ok'}`;
    }
    if (fDiag) {
      if (selAcc) {
        fDiag.hidden = false;
        fDiag.replaceChildren(
          safeEl('strong', { textContent: `${selAcc.page_name} Diagnosis: ` }),
          document.createTextNode(`${selAcc.diagnosis || ''} `),
          safeEl('strong', { textContent: 'Next Action: ' }),
          document.createTextNode(selAcc.next_action || '')
        );
      } else {
        fDiag.hidden = true;
      }
    }

    const fWrap = document.getElementById('b8-funnel-bars');
    fWrap.replaceChildren();
    const stages = [
      { label: '1. Meta Organic Views (28d)', val: `${viewNum.toLocaleString()} (${nonFolPct ?? '—'}% non-followers)`, pct: viewNum > 0 ? 100 : 4 },
      { label: '2. 3-Second Hook Hold', val: `${views3sNum.toLocaleString()} (${hold3s ?? '—'}% hold rate)`, pct: Math.max(4, Math.min(100, hold3s || 6)) },
      { label: '3. Facebook Page Visits', val: `${visitsNum.toLocaleString()} (${visitRatePct ?? '—'}% of viewers)`, pct: visitsNum > 0 ? 48 : 4 },
      { label: '4. LinkTw.in Amazon Clicks', val: `${ltClicks.toLocaleString()} (Visit→Click: ${v2cPct ?? '—'}%${selAcc ? '' : ` · ${f.us_pct ?? '—'}% US`})`, pct: ltClicks > 0 ? 34 : 4 },
      { label: '5. Amazon Add-to-Cart (Lens)', val: `${atcNum.toLocaleString()} (${c2aPct ?? '—'}% of ${lensClicks} Lens clicks)`, pct: atcNum > 0 ? 24 : 4 },
      { label: '6. Amazon Verified Purchases', val: `${ordersNum.toLocaleString()} orders · $${Number(salesNum || 0).toFixed(2)} (${a2oPct ?? '—'}% of ATC · EPC $${Number(epcNum || 0).toFixed(2)})`, pct: ordersNum > 0 ? 18 : 4 },
    ];
    for (const st of stages) {
      const row = safeEl(
        'div',
        { className: 'dna-bar-row' },
        safeEl('div', { className: 'dna-bar-head' }, safeEl('span', { textContent: st.label }), safeEl('span', { className: 'mono', textContent: st.val })),
        safeEl('div', { className: 'meter-track' }, safeEl('div', { className: 'meter-fill', style: { width: `${st.pct}%` } }))
      );
      fWrap.appendChild(row);
    }

    // Hook Revenue & Auto-Winner Loop Card (100% safeEl / textContent — zero raw HTML)
    const hookAttr = b8.hook_attribution || {};
    const hookSum = hookAttr.summary || {};
    const allHookGenes = Array.isArray(hookAttr.genes) ? hookAttr.genes : [];
    const shownHookGenes = scopeKey !== 'all'
      ? allHookGenes.filter((g) => Array.isArray(g.page_keys) && g.page_keys.includes(scopeKey))
      : allHookGenes;
    const hookBadge = document.getElementById('b8-hook-attr-badge');
    if (hookBadge) {
      hookBadge.textContent = `${hookSum.winners_count || 0} winners · ${hookSum.prune_count || 0} pruned · $${Number(hookSum.attributed_revenue_usd || 0).toFixed(2)}`;
    }
    const flywheelEl = document.getElementById('b8-hook-flywheel');
    if (flywheelEl) {
      flywheelEl.replaceChildren();
      const fwItems = [
        { k: 'Attributed Views', v: Number(hookSum.total_views || 0).toLocaleString(), sub: `${allHookGenes.length} active genes` },
        { k: 'LinkTw.in Clicks', v: Number(hookSum.total_clicks || 0).toLocaleString(), sub: 'Sub-slug + Bio share' },
        { k: 'Est. Amazon $', v: `$${Number(hookSum.attributed_revenue_usd || 0).toFixed(2)}`, sub: `${Number(hookSum.total_orders || 0).toFixed(1)} ord · Δ$${Math.abs(Number(hookSum.revenue_delta_usd || 0)).toFixed(2)}` },
        { k: 'Auto-Winner Loop', v: `${hookSum.winners_count || 0}W / ${hookSum.scale_count || 0}S / ${hookSum.prune_count || 0}P`, sub: `${hookSum.test_count || 0} testing` },
      ];
      for (const fw of fwItems) {
        flywheelEl.appendChild(
          safeEl(
            'div',
            { className: 'b8-hook-fw-card' },
            safeEl('div', { className: 'b8-hook-fw-label', textContent: fw.k }),
            safeEl('div', { className: 'b8-hook-fw-val mono', textContent: fw.v }),
            safeEl('div', { className: 'b8-hook-fw-sub', textContent: fw.sub })
          )
        );
      }
    }
    const hookBody = document.getElementById('b8-hook-tbody');
    if (hookBody) {
      hookBody.replaceChildren();
      if (!shownHookGenes.length) {
        hookBody.appendChild(
          safeEl(
            'tr',
            {},
            safeEl('td', {
              colSpan: 5,
              style: { color: 'var(--ink-muted)' },
              textContent: 'No hook attribution rows recorded yet — autopilot cycles and syncs populate this flywheel automatically.',
            })
          )
        );
      } else {
        const gradeChipClass = (grade) => {
          if (grade === 'WINNER') return 'ok';
          if (grade === 'SCALE') return 'info';
          if (grade === 'PRUNE') return 'fault';
          return 'warn';
        };
        for (const g of shownHookGenes) {
          const grade = String(g.grade || 'TEST').toUpperCase();
          const weightNum = Number(g.selection_weight || 1.0);
          const pagesTxt = Array.isArray(g.page_keys) ? g.page_keys.join(', ') : '';
          const tr = safeEl(
            'tr',
            {},
            safeEl(
              'th',
              { scope: 'row' },
              safeEl('div', { className: 'attr-cell-main', textContent: String(g.hook_label || g.gene_id || 'Hook') }),
              safeEl('div', { className: 'attr-cell-sub mono', textContent: `${g.gene_id || ''} · ${pagesTxt || 'all'} · ${g.attribution_mode || 'page_bio_fallback'}` })
            ),
            safeEl(
              'td',
              { dataset: { label: 'Grade & Auto-Weight' } },
              safeEl(
                'div',
                { style: { display: 'flex', alignItems: 'center', gap: '6px', flexWrap: 'wrap' } },
                safeEl('span', { className: `state-chip ${gradeChipClass(grade)}`, textContent: grade }),
                safeEl('span', { className: 'b8-hook-weight mono', textContent: `${weightNum.toFixed(2).replace(/\.00$/, '.0')}×` })
              )
            ),
            safeEl(
              'td',
              { className: 'mono', dataset: { label: 'Views & 3s Hold' } },
              safeEl('div', { className: 'attr-cell-main', textContent: `${Number(g.views || 0).toLocaleString()} · ${Number(g.hold_3s_pct || 0).toFixed(1)}% 3s` }),
              safeEl('div', { className: 'attr-cell-sub', textContent: `${Number(g.reels_count || 0)} reels` })
            ),
            safeEl(
              'td',
              { className: 'mono', dataset: { label: 'Clicks & CTR' } },
              safeEl('div', { className: 'attr-cell-main', textContent: `${Number(g.clicks || 0).toLocaleString()} clicks` }),
              safeEl('div', { className: 'attr-cell-sub', textContent: `${Number(g.ctr_pct || 0).toFixed(2)}% CTR · EPC $${Number(g.epc_usd || 0).toFixed(2)}` })
            ),
            safeEl(
              'td',
              { className: 'mono', dataset: { label: 'Est. Revenue & RPM' } },
              safeEl('div', { className: 'attr-cell-main', textContent: `$${Number(g.est_revenue_usd || 0).toFixed(2)} · $${Number(g.rpm_per_1k_views || 0).toFixed(2)}/1K` }),
              safeEl('div', { className: 'attr-cell-sub', textContent: `${Number(g.est_orders || 0).toFixed(1)} est. orders` })
            )
          );
          hookBody.appendChild(tr);
        }
      }
    }

    // Top Performing Reels Table (Persona Badge + Engagement % + Filtered by Active Account)
    const trendEl = document.getElementById('b8-trend-chart');
    if (trendEl) {
      const trendPts = Array.isArray(b8.trend_points) && b8.trend_points.length
        ? b8.trend_points
        : (b8.history || []).slice().reverse().map((s) => ({
            label: s.time || s.day || '',
            value: Number(s.lens_sales_usd ?? s.meta_views ?? 0),
          }));
      renderSvgTrendChart(trendEl, trendPts, {
        valueKey: 'value',
        prefix: b8.trend_points?.[0]?.sales_usd != null || b8.history?.length ? '$' : '',
        ariaLabel: 'Block 8 Revenue & Views Trend',
      });
    }
    const allReels = b8.top_reels || [];
    const shownReels = scopeKey !== 'all'
      ? allReels.filter((rl) => (rl.page_key || inferCharKey({ name: rl.page }, 'sofia')) === scopeKey)
      : allReels;
    document.getElementById('b8-reels-count').textContent = scopeKey !== 'all'
      ? `${shownReels.length} of ${allReels.length} reels (${PERSONA_META[scopeKey]?.label || scopeKey})`
      : `${allReels.length} reels`;
    const rBody = document.getElementById('b8-reels-tbody');
    rBody.replaceChildren();
    if (!shownReels.length) {
      rBody.appendChild(safeEl('tr', {}, safeEl('td', { colSpan: 4, style: { color: 'var(--ink-muted)' }, textContent: `No Meta Reel performance rows synced for ${PERSONA_META[scopeKey]?.label || scopeKey} yet (new pages populate ~24h after debut).` })));
    } else {
      for (const rl of shownReels) {
        const rpk = rl.page_key || inferCharKey({ name: rl.page }, 'sofia');
        const tr = safeEl(
          'tr',
          { style: { cursor: 'pointer' }, title: `Inspect ${rl.caption || 'Reel'} in Profile Deep-Dive` },
          safeEl(
            'th',
            { scope: 'row' },
            safeEl('span', { className: 'svc-name', textContent: rl.caption || 'Reel' }),
            safeEl(
              'div',
              { style: { display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: '6px', marginTop: '3px' } },
              PERSONA_META[rpk] ? createPersonaBadge(rpk) : safeEl('span', { className: 'svc-role', textContent: rl.page }),
              safeEl('span', { className: 'svc-role', textContent: rl.published || '' })
            )
          ),
          safeEl('td', { className: 'mono', dataset: { label: 'Views' }, textContent: `${rl.views.toLocaleString()}${rl.views_share_pct ? ` (${rl.views_share_pct}%)` : ''}` }),
          safeEl('td', { className: 'mono', dataset: { label: 'Retention' }, textContent: `${rl.hold_3s_pct != null ? `${rl.hold_3s_pct}%` : '—'} · ${rl.avg_watch_sec != null ? `${rl.avg_watch_sec}s` : '—'}` }),
          safeEl('td', { className: 'mono', dataset: { label: 'Engagement' }, textContent: `${rl.engagement_rate_pct != null ? `${rl.engagement_rate_pct}% · ` : ''}♥${rl.likes} · 💬${rl.comments} · ↗${rl.shares} · 🔖${rl.saves}` })
        );
        tr.addEventListener('click', () => openProfileDeepDive(rpk, { preselectVideo: rl }));
        rBody.appendChild(tr);
      }
    }

    // SQLite History Table
    const hist = b8.history || [];
    document.getElementById('b8-hist-count').textContent = `${hist.length} snapshots`;
    const hBody = document.getElementById('b8-hist-tbody');
    hBody.innerHTML = '';
    if (!hist.length) {
      const tr = document.createElement('tr');
      tr.innerHTML = '<td colspan="4" style="color:var(--ink-muted)">Tap Sync Meta + LinkTw.in Now to capture your first unified snapshot.</td>';
      hBody.appendChild(tr);
    } else {
      for (const s of hist) {
        const tr = document.createElement('tr');
        tr.innerHTML = `
          <th scope="row" class="mono"></th>
          <td class="mono" data-label="Meta"></td>
          <td class="mono" data-label="LinkTw.in"></td>
          <td class="mono" data-label="Amazon Lens"></td>
        `;
        tr.children[0].textContent = s.time;
        tr.children[1].textContent = `${s.meta_views.toLocaleString()} views · +${s.meta_net_follows}`;
        tr.children[2].textContent = `${s.lt_clicks} clicks (${s.lt_us_pct ?? '—'}% US)`;
        tr.children[3].textContent = `$${s.lens_sales_usd.toFixed(2)} · ${s.lens_orders} ord · ${s.lens_atc} ATC`;
        hBody.appendChild(tr);
      }
    }
  }

  async function refreshBlock8(silent = true) {
    return runWithInFlight('b8', async () => {
      try {
        const b8 = await api('GET', 'api/v1/block8/status');
        renderBlock8(b8);
        if (!silent) notify('Unified Insights refreshed');
      } catch (err) {
        if (err.message !== 'AUTH_REQUIRED' && !silent) notify(`Block 8 error: ${err.message}`);
      }
    });
  }

  async function runBlock8Sync(btnEl) {
    if (btnEl) btnEl.disabled = true;
    try {
      notify('Syncing live Meta Insights (Brave) + LinkTw.in API on S20 FE...');
      const res = await api('POST', 'api/v1/block8/sync-all', { include_meta: true, include_linktwin: true });
      renderBlock8(res.block8);
      if (res.result.ok) {
        notify(`Telemetry synced (${(res.result.latency_ms / 1000).toFixed(1)}s): ${res.block8.meta?.views_raw || '0'} views`);
      } else {
        notify(`Sync issue: ${res.result.error}`);
      }
    } catch (err) {
      if (err.message !== 'AUTH_REQUIRED') notify(`Sync error: ${err.message}`);
    } finally {
      if (btnEl) btnEl.disabled = false;
    }
  }

  document.getElementById('b8-peek-sync')?.addEventListener('click', (e) => runBlock8Sync(e.currentTarget));
  document.getElementById('b8-btn-sync-now')?.addEventListener('click', (e) => runBlock8Sync(e.currentTarget));
  document.getElementById('b8-peek-refresh')?.addEventListener('click', () => refreshBlock8(false));
  document.getElementById('b8-peek-open-matrix')?.addEventListener('click', () => setMode('control'));
  document.getElementById('b8-scope-tabs')?.addEventListener('click', (e) => {
    const tab = e.target.closest('.attr-scope-tab[data-b8-scope]');
    if (tab) setActiveCharacter(tab.dataset.b8Scope);
  });
  document.getElementById('b8-peek-scope-bar')?.addEventListener('click', (e) => {
    const btn = e.target.closest('[data-b8-scope],[data-page-key],[data-char]');
    if (btn) setActiveCharacter(btn.dataset.b8Scope || btn.dataset.pageKey || btn.dataset.char);
  });
  document.getElementById('b8-btn-toggle-auto')?.addEventListener('click', async () => {
    const cur = Boolean(latestBlock8?.config?.auto_sync_enabled);
    try {
      const res = await api('POST', 'api/v1/block8/toggle-auto', { enabled: !cur });
      renderBlock8(res.block8);
      notify(res.config.auto_sync_enabled ? '3h Telemetry Auto-Sync ENABLED' : '3h Telemetry Auto-Sync PAUSED');
    } catch (err) {
      if (err.message !== 'AUTH_REQUIRED') notify(`Toggle error: ${err.message}`);
    }
  });

  // ---- BLOCK 9: GROWTH STRATEGIST, GENE MEMORY & A/B EXPERIMENTS ----
  function sendHookToBlock2Flow(spokenLine, visualPrompt) {
    if (!spokenLine) return;
    const spEl = document.getElementById('b2-flow-spoken');
    const visEl = document.getElementById('b2-flow-visual');
    const roleEl = document.getElementById('b2-flow-role');
    if (spEl) { spEl.value = spokenLine; spEl.dispatchEvent(new Event('input')); }
    if (visEl && visualPrompt) visEl.value = visualPrompt;
    if (roleEl) roleEl.value = 'hook';
    setBlock(2);
    setMode('control');
    notify('Loaded A/B Hook straight into Block 2 Google Flow Studio!');
  }

  function renderBlock9(b9) {
    latestBlock9 = b9;
    const h = b9.humanized;
    const cnt = b9.counts || {};
    const genes = b9.genes || { winning: [], blacklisted: [] };
    const exps = b9.experiments || [];
    const br = b9.last_brief;
    const ap = b9.autopilot || { enabled: true, running: false, stage: 'idle', stage_detail: '', usage: { reels_24h: 0, credits_24h: 0 }, config: { max_reels_per_day: 1, max_credits_per_day: 24, auto_publish_mode: 'schedule_prime' }, feed: [] };

    // Easy Peek Hero
    document.getElementById('b9-peek-hero').className = `peek-hero ${h.level}`;
    document.getElementById('b9-peek-badge').className = `status-badge ${h.level}`;
    document.getElementById('b9-peek-led').className = `led ${h.level}`;
    document.getElementById('b9-peek-badge-text').textContent = h.badge;
    document.getElementById('b9-peek-verdict').textContent = h.verdict;
    document.getElementById('b9-peek-explain').textContent = h.explain;
    document.getElementById('b9-peek-footer').textContent = h.footer;

    // Autopilot controls & live activity feed
    const apOn = Boolean(ap.enabled);
    const pToggle = document.getElementById('b9-peek-ap-toggle');
    const cToggle = document.getElementById('b9-ctrl-ap-toggle');
    if (pToggle) {
      pToggle.textContent = apOn ? 'Pause Full Autopilot' : 'Start Full Autopilot';
      pToggle.className = apOn ? 'btn btn-danger btn-lg' : 'btn btn-primary btn-lg';
    }
    if (cToggle) {
      cToggle.textContent = apOn ? 'Pause Autopilot' : 'Start Autopilot';
      cToggle.className = apOn ? 'btn btn-sm btn-danger' : 'btn btn-sm btn-primary';
    }
    const maxReelsCfg = Number(ap.config?.max_reels_per_day ?? 0);
    const maxCrCfg = Number(ap.config?.max_credits_per_day ?? 0);
    const effFleetCap = Number(b9.effective_fleet_reel_cap || maxReelsCfg || 9);
    const reelsCapLbl = maxReelsCfg === 0 ? `Auto (${effFleetCap})` : String(maxReelsCfg);
    const crCapLbl = maxCrCfg === 0 ? 'Credits: Uncapped (500 cr floor)' : `${maxCrCfg} cr`;
    const capTxt = `${ap.usage?.reels_24h || 0}/${reelsCapLbl} Reels · ${ap.usage?.credits_24h || 0} cr (${crCapLbl})`;
    const capChip = document.getElementById('b9-peek-cap-chip');
    if (capChip) capChip.textContent = capTxt;
    const pFeedSub = document.getElementById('b9-peek-feed-sub');
    if (pFeedSub) pFeedSub.textContent = ap.stage_detail || 'Standing by';

    const stLine = document.getElementById('b9-ap-status-line');
    if (stLine) {
      stLine.textContent = ap.running
        ? `RUNNING (${ap.stage}): ${ap.stage_detail}`
        : apOn
        ? `ACTIVE 24/7 · Used today: ${capTxt} · ${ap.stage_detail || 'Standing by'}`
        : `PAUSED · Used today: ${capTxt}`;
    }
    const rSel = document.getElementById('b9-ap-max-reels');
    const cSel = document.getElementById('b9-ap-max-cr');
    const tkSel = document.getElementById('b9-ap-takes');
    const mSel = document.getElementById('b9-ap-mode');
    const nfChk = document.getElementById('b9-ap-night-factory');
    const srChk = document.getElementById('b9-ap-smart-ready');
    if (rSel && document.activeElement !== rSel) rSel.value = String(maxReelsCfg);
    if (cSel && document.activeElement !== cSel) cSel.value = String(maxCrCfg);
    const takesN = Number(ap.config?.takes_per_reel ?? 3);
    if (tkSel && document.activeElement !== tkSel) tkSel.value = String(takesN);
    if (mSel && document.activeElement !== mSel) mSel.value = ap.config?.auto_publish_mode || 'schedule_prime';
    const nightEn = ap.config?.night_factory_enabled !== false;
    const smartEn = ap.config?.smart_ready_first !== false;
    if (nfChk && document.activeElement !== nfChk) nfChk.checked = nightEn;
    if (srChk && document.activeElement !== srChk) srChk.checked = smartEn;
    const tChip = document.getElementById('b9-chip-tournament');
    if (tChip) tChip.textContent = `Best-of-${takesN} Tournament`;
    const nChip = document.getElementById('b9-chip-night');
    if (nChip) {
      const nOn = Boolean(b9.night_factory_active);
      nChip.textContent = nOn ? 'Night Factory ACTIVE (15m)' : (nightEn ? 'Night Factory (01–07 EST)' : 'Night Factory OFF');
      nChip.className = `state-chip ${nOn ? 'ok' : ''}`.trim();
    }
    const crChip = document.getElementById('b9-chip-credits');
    if (crChip) crChip.textContent = maxCrCfg === 0 ? 'Credits: Uncapped (500 cr floor)' : `Daily Cap: ${maxCrCfg} cr`;

    // Top mined buyer objections strip
    const objStrip = document.getElementById('b9-objections-strip');
    if (objStrip) {
      const objList = (b9.objections || b9.live_objections?.top_objections || b9.live_objections?.clusters || [])
        .filter((o) => o && (Number(o.count || 0) > 0 || (o.examples || []).length > 0))
        .slice(0, 4);
      objStrip.replaceChildren();
      if (!objList.length) {
        objStrip.hidden = true;
      } else {
        objStrip.hidden = false;
        for (const ob of objList) {
          const ex = Array.isArray(ob.examples) && ob.examples[0] ? ` · "${ob.examples[0].slice(0, 72)}"` : '';
          objStrip.appendChild(safeEl(
            'div',
            { className: 'dna-obj-item' },
            safeEl(
              'div',
              { className: 'dna-obj-top' },
              safeEl('strong', { style: { fontSize: '12.5px' }, textContent: ob.label || ob.code || 'Objection' }),
              safeEl('span', { className: 'state-chip ok', textContent: `${ob.count || 0}x` })
            ),
            safeEl('div', { className: 'mono', style: { fontSize: '11.5px', color: 'var(--ink-muted)', marginTop: '3px' }, textContent: `${ob.hook_angle || ''}${ex}` })
          ));
        }
      }
    }

    // Winner Cloner results strip
    const clStrip = document.getElementById('b9-clone-results');
    if (clStrip) {
      const clones = b9.winner_clones?.clones || [];
      clStrip.replaceChildren();
      if (!clones.length) {
        clStrip.hidden = true;
      } else {
        clStrip.hidden = false;
        for (const cl of clones) {
          const sendBtn = safeEl('button', { type: 'button', className: 'btn btn-sm btn-primary', textContent: 'Send -> Flow' });
          sendBtn.addEventListener('click', () => sendHookToBlock2Flow(cl.arm_a_hook, cl.visual_prompt));
          clStrip.appendChild(safeEl(
            'div',
            { className: 'dna-obj-item' },
            safeEl(
              'div',
              { className: 'dna-obj-top' },
              safeEl('strong', { style: { fontSize: '12.5px' }, textContent: cl.title || cl.clone_id || 'Winner Clone' }),
              safeEl('div', { style: { display: 'flex', gap: '6px', alignItems: 'center' } }, safeEl('span', { className: `state-chip ${cl.lint?.ok ? 'ok' : 'warn'}`, textContent: cl.lint?.ok ? `PASS (${cl.lint.word_count}w)` : 'Check' }), sendBtn)
            ),
            safeEl('div', { style: { fontSize: '12.5px', marginTop: '4px' }, textContent: `“${cl.arm_a_hook || ''}”` })
          ));
        }
      }
    }
    const runBtn = document.getElementById('b9-btn-ap-run');
    const dryBtn = document.getElementById('b9-btn-ap-dry');
    if (runBtn) runBtn.disabled = Boolean(ap.running);
    if (dryBtn) dryBtn.disabled = Boolean(ap.running);

    const renderFeed = (ulId, maxItems) => {
      const ul = document.getElementById(ulId);
      if (!ul) return;
      ul.innerHTML = '';
      const feed = ap.feed || [];
      if (!feed.length) {
        const li = document.createElement('li');
        li.className = 'log-entry';
        li.innerHTML = '<span class="log-time">--:--</span><span class="log-lvl-ok">[READY]</span><span>Autopilot armed — waiting for first cycle (or tap Dry-Run / Run 1 Cycle).</span>';
        ul.appendChild(li);
        return;
      }
      for (const ev of feed.slice(0, maxItems)) {
        const li = document.createElement('li');
        li.className = 'log-entry';
        const cls = ev.level === 'fault' ? 'log-lvl-fault' : ev.level === 'warn' ? 'log-lvl-warn' : 'log-lvl-ok';
        li.innerHTML = `<span class="log-time"></span><span class="${cls}"></span><span></span>`;
        li.children[0].textContent = ev.time || '--:--';
        li.children[1].textContent = `[${(ev.stage || 'auto').toUpperCase()}]`;
        li.children[2].textContent = ev.message || '';
        ul.appendChild(li);
      }
    };
    renderFeed('b9-peek-feed-list', 5);
    renderFeed('b9-ctrl-feed-list', 10);

    for (const k of ['bottleneck', 'genes', 'experiments', 'brief']) {
      const c = h.cards[k];
      const chip = document.getElementById(`b9-pk-${k}-chip`);
      chip.textContent = c.chip;
      chip.className = `state-chip ${c.level}`;
      document.getElementById(`b9-pk-${k}-human`).textContent = c.headline;
      document.getElementById(`b9-pk-${k}-why`).textContent = c.detail;
    }

    // Active AI A/B Brief (synced to Easy Peek + Full Control)
    const pCard = document.getElementById('b9-peek-brief-card');
    const cEmpty = document.getElementById('b9-ctrl-brief-empty');
    const cBody = document.getElementById('b9-ctrl-brief-body');
    if (br && br.ok) {
      pCard.hidden = false;
      cEmpty.hidden = true;
      cBody.hidden = false;
      const aL = br.lint_a || {};
      const bL = br.lint_b || {};
      const aTag = aL.ok ? `PASS (${aL.word_count}w)` : 'Check';
      const bTag = bL.ok ? `PASS (${bL.word_count}w)` : 'Check';
      setHeadingText('b9-peek-brief-title', br.title || 'Next A/B Brief');
      document.getElementById('b9-peek-brief-meta').textContent = `Generated ${br.generated_at_human || ''} ($0) · Variable: ${br.isolated_variable || 'Hook angle'}`;
      document.getElementById('b9-peek-brief-hyp').textContent = `Hypothesis: ${br.hypothesis || ''}`;
      document.getElementById('b9-peek-a-lint').textContent = aTag;
      document.getElementById('b9-peek-a-lint').className = `state-chip ${aL.ok ? 'ok' : 'warn'}`;
      document.getElementById('b9-peek-a-text').textContent = br.arm_a_hook || '';
      document.getElementById('b9-peek-b-lint').textContent = bTag;
      document.getElementById('b9-peek-b-lint').className = `state-chip ${bL.ok ? 'ok' : 'warn'}`;
      document.getElementById('b9-peek-b-text').textContent = br.arm_b_hook || '';

      document.getElementById('b9-ctrl-brief-title').textContent = br.title || 'Next A/B Brief';
      document.getElementById('b9-ctrl-brief-hyp').textContent = `${br.hypothesis || ''} (${br.isolated_variable || ''})`;
      document.getElementById('b9-ctrl-a-lint').textContent = aTag;
      document.getElementById('b9-ctrl-a-lint').className = `state-chip ${aL.ok ? 'ok' : 'warn'}`;
      document.getElementById('b9-ctrl-a-text').textContent = br.arm_a_hook || '';
      document.getElementById('b9-ctrl-b-lint').textContent = bTag;
      document.getElementById('b9-ctrl-b-lint').className = `state-chip ${bL.ok ? 'ok' : 'warn'}`;
      document.getElementById('b9-ctrl-b-text').textContent = br.arm_b_hook || '';
      document.getElementById('b9-ctrl-visual').textContent = `Visual Prompt: ${br.visual_prompt || ''}`;
      syncTargetTranslateBoxes(pCard);
      syncTargetTranslateBoxes(cBody);
    } else {
      pCard.hidden = true;
      cEmpty.hidden = false;
      cBody.hidden = true;
    }

    // Full Control Vitals
    document.getElementById('b9-v-win-val').textContent = `${cnt.winning_genes || 0} genes`;
    document.getElementById('b9-v-kill-val').textContent = `${cnt.blacklisted_genes || 0} banned`;
    document.getElementById('b9-v-exp-chip').textContent = `${cnt.running || 0} running`;
    document.getElementById('b9-v-exp-val').textContent = `${cnt.experiments || 0} exps`;
    document.getElementById('b9-v-exp-sub').textContent = `${cnt.variants || 0} tracked video variants`;
    document.getElementById('b9-v-ev-val').textContent = `${cnt.snapshots || 0} snaps`;
    document.getElementById('b9-v-ev-sub').textContent = `${cnt.decisions || 0} logged verdicts`;

    // Gene Memory Lists
    const renderGeneList = (elId, list, isKill) => {
      const el = document.getElementById(elId);
      el.innerHTML = '';
      for (const g of (list || []).slice(0, 6)) {
        const div = document.createElement('div');
        div.className = 'dna-obj-item';
        div.innerHTML = `
          <div class="dna-obj-top">
            <strong style="font-size:12.5px"></strong>
            <div style="display:flex;gap:6px;align-items:center">
              <span class="state-chip ${isKill ? 'fault' : 'ok'}"></span>
              <button type="button" class="btn btn-sm" data-b9-gene="1"></button>
            </div>
          </div>
          <span class="mono" style="font-size:11.5px;color:var(--ink-muted)"></span>
        `;
        div.querySelector('strong').textContent = `${g.gene_key}: ${g.gene_value}`;
        div.querySelector('.state-chip').textContent = `${g.wins || 0}W / ${g.kills || 0}K`;
        div.querySelector('.mono').textContent = g.avg_hold_3s_pct ? `Avg 3s Hold: ${g.avg_hold_3s_pct}%` : (g.notes || g.status);
        const btn = div.querySelector('button');
        btn.textContent = isKill ? 'Restore' : 'Blacklist';
        btn.dataset.geneId = g.gene_id;
        btn.dataset.nextStatus = isKill ? 'ACTIVE' : 'BLACKLISTED';
        el.appendChild(div);
      }
    };
    renderGeneList('b9-win-genes-list', genes.winning, false);
    renderGeneList('b9-kill-genes-list', genes.blacklisted, true);

    // Experiments Scorecard Table
    document.getElementById('b9-exps-count').textContent = `${exps.length} experiments`;
    const eBody = document.getElementById('b9-exps-tbody');
    eBody.innerHTML = '';
    for (const ex of exps) {
      const tr = document.createElement('tr');
      const stCls = ex.status === 'RUNNING' ? 'ok' : 'warn';
      tr.innerHTML = `
        <th scope="row"><span class="svc-name mono"></span><span class="svc-role"></span></th>
        <td data-label="Status"><span class="state-chip ${stCls}"></span></td>
        <td data-label="Bottleneck / Variable"></td>
        <td class="mono" data-label="Variants / Top Views"></td>
      `;
      tr.querySelector('.svc-name').textContent = ex.exp_id;
      tr.querySelector('.svc-role').textContent = `${ex.created_at || ''}${ex.source === 'phone' ? ' · Phone' : ''}`;
      tr.querySelector('.state-chip').textContent = ex.status;
      tr.children[2].textContent = ex.title || ex.target_bottleneck || ex.isolated_variable;
      tr.children[3].textContent = `${ex.variants_count || 0} arms · ${(ex.top_views || 0).toLocaleString()} top views`;
      eBody.appendChild(tr);
    }

    // Multi-Page Barbell Roster (Sofía + Carlos + Doña Lupita Lab)
    const pList = document.getElementById('b9-pages-list');
    if (pList && !hasActiveFormFocus(pList)) {
      const pages = b9.pages || [];
      const activeCnt = pages.filter((p) => p.enabled && p.asset_id).length;
      const chip = document.getElementById('b9-pages-active-chip');
      if (chip) chip.textContent = `${activeCnt} Active`;
      pList.replaceChildren();
      for (const pg of pages) {
        const isCharMatch = activeCharacter !== 'all' && pg.page_key === activeCharacter;
        const isCharDim = activeCharacter !== 'all' && pg.page_key !== activeCharacter;
        const meta = PERSONA_META[pg.page_key] || PERSONA_META.sofia;
        const modeChip = pg.mode === 'crazy_lab' ? 'CRAZY LAB' : 'EXPLOIT';

        const sw = safeEl('input', { type: 'checkbox', switch: '', className: 'b9-page-toggle' });
        sw.checked = Boolean(pg.enabled);
        sw.addEventListener('change', async () => {
          sw.disabled = true;
          try {
            const res = await api('POST', 'api/v1/pages/update', { page_key: pg.page_key, enabled: sw.checked });
            if (!res.result?.ok) {
              sw.checked = !sw.checked;
              notify(res.result?.error || 'Could not update page');
            } else {
              renderBlock9(res.block9);
              refreshProfilesOverview(true);
              notify(`${pg.page_name}: ${sw.checked ? 'ACTIVE' : 'PAUSED'}`);
            }
          } catch (err) {
            sw.checked = !sw.checked;
            if (err.message !== 'AUTH_REQUIRED') notify(`Page toggle error: ${err.message}`);
          } finally {
            sw.disabled = false;
          }
        });

        const aidRow = safeEl('div', { className: 'b9-aid-row', style: { display: 'flex', gap: '6px', marginTop: '6px', alignItems: 'center' } });
        if (!pg.asset_id) {
          const inp = safeEl('input', {
            type: 'text',
            className: 'auth-input',
            style: { margin: '0', flex: '1', fontFamily: 'var(--font-mono)', fontSize: '12px', padding: '6px 8px' },
            placeholder: 'Paste Facebook Business Suite asset_id...',
          });
          const btn = safeEl('button', { type: 'button', className: 'btn btn-sm btn-primary', textContent: 'Activate' });
          btn.addEventListener('click', () => {
            const aid = inp.value.trim();
            if (!aid) return notify('Paste numeric asset_id from business.facebook.com/?asset_id=...');
            withBtnLock(btn, async () => {
              try {
                const res = await api('POST', 'api/v1/pages/update', { page_key: pg.page_key, asset_id: aid, enabled: true });
                if (res.result?.ok) {
                  renderBlock9(res.block9);
                  refreshProfilesOverview(true);
                  notify(`${pg.page_name} ACTIVATED live!`);
                } else {
                  notify(res.result?.error || 'Invalid asset_id');
                }
              } catch (err) {
                if (err.message !== 'AUTH_REQUIRED') notify(`Activate error: ${err.message}`);
              }
            });
          });
          aidRow.append(inp, btn);
        }

        const capLbl = pg.ramp_label ? `${pg.daily_reel_cap || '?'}/day · ${pg.ramp_label}` : `${pg.daily_reel_cap || '?'}/day`;
        const div = safeEl(
          'div',
          {
            className: `dna-obj-item${isCharMatch ? ' char-card-highlight' : ''}${isCharDim ? ' char-card-dim' : ''}`,
            dataset: { charCard: pg.page_key },
            style: { borderTop: `3px solid var(--char-${meta.accent})` },
          },
          safeEl(
            'div',
            { className: 'dna-obj-top' },
            safeEl('div', { style: { display: 'flex', flexWrap: 'wrap', gap: '6px', alignItems: 'center' } }, createPersonaBadge(pg.page_key), safeEl('strong', { style: { fontSize: '13px' }, textContent: `${pg.page_name} (${modeChip})` })),
            safeEl(
              'div',
              { style: { display: 'flex', gap: '6px', alignItems: 'center' } },
              safeEl('span', { className: 'state-chip', style: { fontSize: '11.5px' }, textContent: capLbl }),
              safeEl('span', { className: `state-chip ${pg.enabled ? 'ok' : 'warn'}`, style: { fontSize: '12px' }, textContent: pg.enabled ? 'ACTIVE' : (pg.asset_id ? 'PAUSED' : 'NEED ASSET ID') }),
              sw
            )
          ),
          safeEl('div', { className: 'mono', style: { fontSize: '12px', color: 'var(--ink-muted)', marginTop: '3px' }, textContent: `asset_id: ${pg.asset_id || 'not set'} · ref: ${pg.reference_photo || pg.avatar || pg.persona_asset || 'Configured'} · ${pg.bio_link}` }),
          aidRow
        );
        pList.appendChild(div);
      }
    }

    // Doña Lupita Crazy Lab Studio Card
    const lab = b9.crazy_lab || {};
    const gChip = document.getElementById('b9-lab-grad-chip');
    if (gChip) gChip.textContent = `${lab.graduated_genes || 0} graduated`;
    const lb = lab.last_brief;
    const lBox = document.getElementById('b9-lab-result');
    if (lBox && lb && lb.hook) {
      lBox.hidden = false;
      document.getElementById('b9-lab-title').textContent = `${lb.title} · ${lb.archetype_label}`;
      const lc = document.getElementById('b9-lab-lint');
      lc.textContent = lb.lint?.ok ? `Flow PASS (${lb.lint.word_count}w)` : 'Check words';
      lc.className = `state-chip ${lb.lint?.ok ? 'ok' : 'warn'}`;
      document.getElementById('b9-lab-hook').textContent = `“${lb.hook}”`;
      document.getElementById('b9-lab-visual').textContent = lb.visual_prompt || '';
      document.getElementById('b9-lab-why').textContent = `Viral trigger: ${lb.why_viral || ''}`;
      syncTargetTranslateBoxes(lBox);
    }

    // Best-of-3 Tournament QA Log
    const tListEl = document.getElementById('b9-tournament-list');
    if (tListEl) {
      const tItems = Array.isArray(b9.tournament_recent)
        ? b9.tournament_recent
        : (Array.isArray(b9.tournament_log) ? b9.tournament_log : []);
      const filteredT = activeCharacter === 'all'
        ? tItems
        : tItems.filter((t) => String(t?.page_key || '').toLowerCase() === activeCharacter);
      const tSig = `${activeCharacter}:${filteredT.map((t) => `${t.ts || t.time}:${t.winner_file}:${t.winner_score}:${t.takes_count}`).join('|')}`;
      updateContainerWithSig(tListEl, tSig, () => {
        tListEl.replaceChildren();
        if (!filteredT.length) {
          tListEl.appendChild(safeEl('div', {
            style: { fontSize: '12.5px', color: 'var(--ink-muted)' },
            textContent: 'No Best-of-3 Tournament QA runs logged yet.',
          }));
          return;
        }
        for (const t of filteredT) {
          const pk = String(t.page_key || 'sofia').toLowerCase();
          const cands = Array.isArray(t.candidates) ? t.candidates : [];
          const disc = Array.isArray(t.discarded) ? t.discarded : [];
          const takeScores = cands.length
            ? cands.map((c) => `#${c.take_idx ?? '?'}: ${c.score ?? '?'}/100${c.file_name === t.winner_file ? ' ★' : ''}`).join(' · ')
            : `${t.takes_count ?? 1} take(s)`;
          const discTxt = disc.length ? `Discarded ${disc.length}: ${disc.join(', ')}` : '0 discarded';
          tListEl.appendChild(safeEl(
            'div',
            { className: 'dna-obj-item' },
            safeEl(
              'div',
              { className: 'dna-obj-top' },
              safeEl(
                'div',
                { style: { display: 'flex', gap: '6px', alignItems: 'center', flexWrap: 'wrap' } },
                createPersonaBadge(pk),
                safeEl('strong', { style: { fontSize: '12.5px' }, textContent: t.title || t.winner_file || 'Tournament Run' })
              ),
              safeEl('span', { className: 'state-chip ok', textContent: `Winner ${t.winner_score ?? '?'}/100` })
            ),
            safeEl('div', { className: 'mono', style: { fontSize: '11.5px', color: 'var(--ink-secondary)', marginTop: '4px' }, textContent: `${t.time || ''} · ${takeScores}` }),
            safeEl('div', { className: 'mono', style: { fontSize: '11px', color: 'var(--ink-muted)', marginTop: '2px' }, textContent: `Kept: ${t.winner_file || '—'} · ${discTxt}` })
          ));
        }
      });
    }
  }

  async function refreshBlock9(silent = true) {
    return runWithInFlight('b9', async () => {
      try {
        const b9 = await api('GET', 'api/v1/block9/status');
        renderBlock9(b9);
        if (!silent) notify('Growth Strategist refreshed');
      } catch (err) {
        if (err.message !== 'AUTH_REQUIRED' && !silent) notify(`Block 9 error: ${err.message}`);
      }
    });
  }

  async function runBlock9Brief(btnEl) {
    if (btnEl) btnEl.disabled = true;
    try {
      notify('Designing next A/B Reel Experiment from winning genes ($0)...');
      const res = await api('POST', 'api/v1/block9/generate-brief', {});
      renderBlock9(res.block9);
      if (res.result.ok) {
        notify(`New A/B Brief ready: ${res.result.title} (${(res.result.latency_ms / 1000).toFixed(1)}s)`);
      } else {
        notify(`Brief error: ${res.result.error}`);
      }
    } catch (err) {
      if (err.message !== 'AUTH_REQUIRED') notify(`Brief error: ${err.message}`);
    } finally {
      if (btnEl) btnEl.disabled = false;
    }
  }

  async function saveBlock9BriefAsExp() {
    const br = latestBlock9?.last_brief;
    if (!br || !br.ok) return;
    try {
      const res = await api('POST', 'api/v1/block9/create-experiment', {
        title: br.title,
        target_bottleneck: br.bottleneck,
        isolated_variable: br.isolated_variable,
        arm_a_hook: br.arm_a_hook,
        arm_b_hook: br.arm_b_hook,
        visual_prompt: br.visual_prompt,
        prediction: br.hypothesis,
      });
      renderBlock9(res.block9);
      notify(res.result.ok ? `Logged ${res.result.experiment.exp_id} to A/B Experiments!` : res.result.error);
    } catch (err) {
      if (err.message !== 'AUTH_REQUIRED') notify(`Save error: ${err.message}`);
    }
  }

  async function saveBlock9Autopilot(updates) {
    try {
      const res = await api('POST', 'api/v1/block9/autopilot-config', updates);
      renderBlock9(res.block9);
      const c = res.config;
      const rLbl = c.max_reels_per_day === 0 ? 'Auto' : `${c.max_reels_per_day}`;
      const crLbl = c.max_credits_per_day === 0 ? 'Uncapped (500 cr floor)' : `${c.max_credits_per_day} cr/day`;
      notify(`Autopilot ${c.enabled ? 'ON' : 'PAUSED'} · ${rLbl} Reels · ${crLbl} · Best-of-${c.takes_per_reel ?? 3}`);
    } catch (err) {
      if (err.message !== 'AUTH_REQUIRED') notify(`Autopilot error: ${err.message}`);
    }
  }

  const toggleAp = () => saveBlock9Autopilot({ enabled: !Boolean(latestBlock9?.autopilot?.enabled) });
  document.getElementById('b9-peek-ap-toggle')?.addEventListener('click', toggleAp);
  document.getElementById('b9-ctrl-ap-toggle')?.addEventListener('click', toggleAp);
  const saveCaps = () => {
    const rEl = document.getElementById('b9-ap-max-reels');
    const cEl = document.getElementById('b9-ap-max-cr');
    const tkEl = document.getElementById('b9-ap-takes');
    const nfEl = document.getElementById('b9-ap-night-factory');
    const srEl = document.getElementById('b9-ap-smart-ready');
    return saveBlock9Autopilot({
      max_reels_per_day: rEl ? Number(rEl.value) : 0,
      max_credits_per_day: cEl ? Number(cEl.value) : 0,
      takes_per_reel: tkEl ? Number(tkEl.value) : 3,
      night_factory_enabled: nfEl ? Boolean(nfEl.checked) : true,
      smart_ready_first: srEl ? Boolean(srEl.checked) : true,
      auto_publish_mode: document.getElementById('b9-ap-mode')?.value || 'schedule_prime',
    });
  };
  document.getElementById('b9-ap-max-reels')?.addEventListener('change', saveCaps);
  document.getElementById('b9-ap-max-cr')?.addEventListener('change', saveCaps);
  document.getElementById('b9-ap-takes')?.addEventListener('change', saveCaps);
  document.getElementById('b9-ap-mode')?.addEventListener('change', saveCaps);
  document.getElementById('b9-ap-night-factory')?.addEventListener('change', saveCaps);
  document.getElementById('b9-ap-smart-ready')?.addEventListener('change', saveCaps);

  const runMineObj = async (e) => {
    const btn = e.currentTarget;
    btn.disabled = true;
    try {
      const res = await api('POST', 'api/v1/block9/mine-objections', { limit: 8 });
      if (res.block9) renderBlock9(res.block9);
      const top = (res.result?.top_objections || [])[0];
      notify(top ? `Mined ${res.result.total_scanned} msgs · Top: ${top.label} (${top.count}x)` : 'Objection mining complete');
    } catch (err) {
      if (err.message !== 'AUTH_REQUIRED') notify(`Mine objections error: ${err.message}`);
    } finally {
      btn.disabled = false;
    }
  };
  document.getElementById('b9-btn-mine-obj')?.addEventListener('click', runMineObj);
  document.getElementById('b9-ctrl-mine-obj')?.addEventListener('click', runMineObj);

  const runCloneWin = async (e) => {
    const btn = e.currentTarget;
    btn.disabled = true;
    try {
      const pk = activeCharacter !== 'all' ? activeCharacter : 'sofia';
      const res = await api('POST', 'api/v1/block9/clone-winners', { page_key: pk, count: 3 });
      if (res.block9) renderBlock9(res.block9);
      notify(res.result?.ok ? `Cloned ${res.result.count} winning hook briefs for ${res.result.page_name}!` : (res.result?.error || 'Clone failed'));
    } catch (err) {
      if (err.message !== 'AUTH_REQUIRED') notify(`Clone winners error: ${err.message}`);
    } finally {
      btn.disabled = false;
    }
  };
  document.getElementById('b9-btn-clone-win')?.addEventListener('click', runCloneWin);
  document.getElementById('b9-ctrl-clone-win')?.addEventListener('click', runCloneWin);

  document.getElementById('b9-btn-ap-dry')?.addEventListener('click', (e) => {
    const btn = e.currentTarget;
    withBtnLock(btn, async () => {
      try {
        const res = await api('POST', 'api/v1/block9/autopilot-run', { dry_run: true });
        renderBlock9(res.block9);
        notify('Running 0-credit Autopilot Dry-Run Plan...');
      } catch (err) {
        if (err.message !== 'AUTH_REQUIRED') notify(`Dry-run error: ${err.message}`);
      }
    });
  });

  document.getElementById('b9-btn-ap-run')?.addEventListener('click', () => {
    openConfirm(
      'Run 1 Full Autopilot Reel Cycle (24 cr)?',
      'Will design a Flow-linted hook ($0), generate 8s 9:16 video in Google Flow (24 cr), assemble 1080×1920 Reel + 4K Jar B-roll + Cyan Captions (-14 LUFS), and enqueue according to your After Build setting.',
      'Run Autopilot Cycle',
      async () => {
        try {
          const res = await api('POST', 'api/v1/block9/autopilot-run', { dry_run: false });
          renderBlock9(res.block9);
          notify('Full Autopilot cycle started — watch Live Feed!');
        } catch (err) {
          if (err.message !== 'AUTH_REQUIRED') notify(`Autopilot error: ${err.message}`);
        }
      }
    );
  });

  document.getElementById('b9-peek-gen-brief')?.addEventListener('click', (e) => runBlock9Brief(e.currentTarget));
  document.getElementById('b9-ctrl-gen-brief')?.addEventListener('click', (e) => runBlock9Brief(e.currentTarget));
  document.getElementById('b9-peek-refresh')?.addEventListener('click', () => refreshBlock9(false));
  document.getElementById('b9-peek-save-exp')?.addEventListener('click', saveBlock9BriefAsExp);
  document.getElementById('b9-ctrl-save-exp')?.addEventListener('click', saveBlock9BriefAsExp);
  document.getElementById('b9-peek-send-a')?.addEventListener('click', () => sendHookToBlock2Flow(latestBlock9?.last_brief?.arm_a_hook, latestBlock9?.last_brief?.visual_prompt));
  document.getElementById('b9-peek-send-b')?.addEventListener('click', () => sendHookToBlock2Flow(latestBlock9?.last_brief?.arm_b_hook, latestBlock9?.last_brief?.visual_prompt));
  document.getElementById('b9-ctrl-send-a')?.addEventListener('click', () => sendHookToBlock2Flow(latestBlock9?.last_brief?.arm_a_hook, latestBlock9?.last_brief?.visual_prompt));
  document.getElementById('b9-ctrl-send-b')?.addEventListener('click', () => sendHookToBlock2Flow(latestBlock9?.last_brief?.arm_b_hook, latestBlock9?.last_brief?.visual_prompt));

  document.getElementById('b9-btn-gen-lab')?.addEventListener('click', async (e) => {
    const btn = e.currentTarget;
    btn.disabled = true;
    try {
      notify('Cooking wild Doña Lupita scenario ($0)...');
      const res = await api('POST', 'api/v1/block9/crazy-lab-brief', {
        wild_format: document.getElementById('b9-lab-format')?.value || 'auto',
        custom_idea: document.getElementById('b9-lab-custom')?.value?.trim() || '',
        page_key: 'lupita',
      });
      renderBlock9(res.block9);
      if (res.result?.ok) notify(`Crazy Lab ready: ${res.result.title}`);
      else notify(res.result?.error || 'Crazy Lab error');
    } catch (err) {
      if (err.message !== 'AUTH_REQUIRED') notify(`Crazy Lab error: ${err.message}`);
    } finally {
      btn.disabled = false;
    }
  });

  document.getElementById('b9-lab-send-flow')?.addEventListener('click', () => {
    const lb = latestBlock9?.crazy_lab?.last_brief;
    if (!lb?.hook) return;
    const perSel = document.getElementById('b2-flow-persona');
    if (perSel) perSel.value = 'lupita';
    sendHookToBlock2Flow(lb.hook, lb.visual_prompt);
  });

  document.getElementById('b9-lab-graduate')?.addEventListener('click', async (e) => {
    const lb = latestBlock9?.crazy_lab?.last_brief;
    if (!lb?.hook) return;
    const btn = e.currentTarget;
    btn.disabled = true;
    try {
      notify('Graduating winning Lab mechanic to Sofía & Carlos...');
      const res = await api('POST', 'api/v1/block9/graduate-lab', {
        title: lb.title,
        hook: lb.hook,
        angle: lb.angle,
        visual_prompt: lb.visual_prompt,
      });
      renderBlock9(res.block9);
      if (res.result?.ok) notify(`GRADUATED -> Sofía & Carlos (${res.result.gene_id})!`);
      else notify(res.result?.error || 'Graduation failed');
    } catch (err) {
      if (err.message !== 'AUTH_REQUIRED') notify(`Graduate error: ${err.message}`);
    } finally {
      btn.disabled = false;
    }
  });
  document.getElementById('block-9-view')?.addEventListener('click', async (e) => {
    const gBtn = e.target.closest('[data-b9-gene]');
    if (!gBtn) return;
    gBtn.disabled = true;
    try {
      const res = await api('POST', 'api/v1/block9/update-gene', { gene_id: gBtn.dataset.geneId, status: gBtn.dataset.nextStatus });
      renderBlock9(res.block9);
      notify(`Updated gene -> ${res.result.status}`);
    } catch (err) {
      if (err.message !== 'AUTH_REQUIRED') notify(`Gene error: ${err.message}`);
    } finally {
      gBtn.disabled = false;
    }
  });

  // ---- BLOCK 10: MASTER SAFETY COCKPIT, WATCHDOG & EMERGENCY KILL-SWITCH ----
  function renderBlock10(b10) {
    latestBlock10 = b10;
    const h = b10.humanized;
    const st = b10.safety_state || {};
    const sc = b10.score || { score: 100, threat: 'SAFE', level: 'ok' };
    const halted = Boolean(st.emergency_halted);

    // Easy Peek Hero
    document.getElementById('b10-peek-hero').className = `peek-hero ${h.level}`;
    document.getElementById('b10-peek-badge').className = `status-badge ${h.level}`;
    document.getElementById('b10-peek-led').className = `led ${h.level}`;
    document.getElementById('b10-peek-badge-text').textContent = h.badge;
    document.getElementById('b10-peek-verdict').textContent = stripNoneTemp(h.verdict);
    document.getElementById('b10-peek-explain').textContent = stripNoneTemp(h.explain);
    document.getElementById('b10-peek-footer').textContent = stripNoneTemp(h.footer);

    const pKill = document.getElementById('b10-peek-kill-btn');
    if (pKill) {
      pKill.textContent = halted ? 'Resume All 5 Loops' : 'Emergency Stop All';
      pKill.className = halted ? 'btn btn-primary btn-lg' : 'btn btn-danger btn-lg';
    }

    for (const k of ['score', 'loops', 'caps', 'hardware']) {
      const c = h.cards[k];
      const chip = document.getElementById(`b10-pk-${k}-chip`);
      chip.textContent = c.chip;
      chip.className = `state-chip ${c.level}`;
      document.getElementById(`b10-pk-${k}-human`).textContent = stripNoneTemp(c.headline);
      document.getElementById(`b10-pk-${k}-why`).textContent = stripNoneTemp(c.detail);
    }

    // Full Control: Score & Brave Lock Pill
    const sp = document.getElementById('b10-score-pill');
    sp.textContent = `${sc.score}/100 · ${sc.threat}`;
    sp.className = `state-chip ${sc.level}`;
    document.getElementById('b10-brave-lock-pill').textContent = b10.brave_lock_held ? 'Brave Lock: ACTIVE' : 'Brave Lock: Idle';

    const storageLine = document.getElementById('b10-storage-line');
    if (storageLine) {
      const freeGb = b10.storage_free_gb;
      const thrGb = b10.auto_prune_threshold_gb ?? 15.0;
      storageLine.textContent = freeGb != null
        ? `Storage Free: ${Number(freeGb).toFixed(2)} GB (auto-prune threshold ${thrGb} GB)`
        : `Storage Free: unavailable (auto-prune threshold ${thrGb} GB)`;
    }
    renderBlock1FleetStrip();

    // 5-Loop Daemon Matrix Switches (diffed)
    const lWrap = document.getElementById('b10-loops-list');
    const loops = b10.loops || [];
    const lSig = loops.map((lp) => `${lp.id}:${lp.enabled}:${lp.running}:${lp.summary}`).join('|');
    updateContainerWithSig(lWrap, lSig, () => {
      lWrap.replaceChildren();
      for (const lp of loops) {
        const label = document.createElement('label');
        label.className = 'guard-row';
        label.innerHTML = `
          <span>
            <span class="guard-title"></span>
            <span class="guard-hint"></span>
          </span>
          <input type="checkbox" switch data-b10-loop="">
        `;
        label.querySelector('.guard-title').textContent = lp.running ? `${lp.name} (WORKING)` : lp.name;
        label.querySelector('.guard-hint').textContent = `${lp.cadence} · ${lp.summary}`;
        const sw = label.querySelector('input');
        sw.checked = Boolean(lp.enabled);
        sw.dataset.b10Loop = lp.id;
        lWrap.appendChild(label);
      }
    });

    // Anti-Ban Rate Gauges (diffed)
    const rWrap = document.getElementById('b10-rate-bars');
    const gauges = b10.rate_gauges || [];
    const gSig = gauges.map((g) => `${g.name}:${g.used}:${g.max}:${g.allowed}:${g.value}`).join('|');
    updateContainerWithSig(rWrap, gSig, () => {
      rWrap.replaceChildren();
      for (const g of gauges) {
        const pct = g.max ? Math.min(100, Math.round((g.used / g.max) * 100)) : 0;
        const row = document.createElement('div');
        row.className = 'dna-bar-row';
        row.innerHTML = `<div class="dna-bar-head"><span></span><span class="mono"></span></div><div class="meter-track"><div class="meter-fill ${g.allowed ? '' : 'warn'}" style="width:${Math.max(4, pct)}%"></div></div>`;
        row.querySelector('.dna-bar-head').children[0].textContent = g.name;
        row.querySelector('.dna-bar-head').children[1].textContent = g.value;
        rWrap.appendChild(row);
      }
    });

    const pqWrap = document.getElementById('b10-page-quotas');
    const pqList = Array.isArray(b10.per_page_quotas)
      ? b10.per_page_quotas
      : (b10.per_page_quotas && typeof b10.per_page_quotas === 'object' ? Object.values(b10.per_page_quotas) : []);
    if (pqWrap) {
      const pqSig = pqList.map((q) => {
        if (!q || typeof q !== 'object') return '';
        const dm = q.dm_cap || {};
        const cm = q.c2dm_cap || {};
        const pb = q.public_cap || {};
        return `${q.page_key}:${q.enabled}:${q.reels_24h}:${q.scheduled_count}:${dm.day_used}/${dm.hr_used}:${cm.day_used}/${cm.hr_used}:${pb.day_used}/${pb.hr_used}`;
      }).join('|');
      updateContainerWithSig(pqWrap, pqSig, () => {
        pqWrap.replaceChildren();
        if (!pqList.length) {
          pqWrap.hidden = true;
          return;
        }
        pqWrap.hidden = false;
        for (const q of pqList) {
          if (!q || typeof q !== 'object') continue;
          const qPk = String(q.page_key || 'sofia').toLowerCase();
          const qName = q.page_name || qPk;
          const qRamp = q.ramp_label || q.ramp_stage || 'Steady';
          const rUsed = Number(q.reels_24h ?? q.reels_today ?? q.pub_day ?? 0);
          const rMax = Number(q.daily_reel_cap ?? q.limits?.daily_reel_cap ?? 2);
          const dm = q.dm_cap || {};
          const cm = q.c2dm_cap || {};
          const pb = q.public_cap || {};
          const takes = Number(q.takes_per_reel ?? q.limits?.takes_per_reel ?? 3);
          pqWrap.appendChild(safeEl(
            'div',
            { className: 'dna-obj-item' },
            safeEl(
              'div',
              { className: 'dna-obj-top' },
              safeEl('div', { style: { display: 'flex', gap: '6px', alignItems: 'center', flexWrap: 'wrap' } }, createPersonaBadge(qPk), safeEl('strong', { style: { fontSize: '12.5px' }, textContent: qName })),
              safeEl('span', { className: `state-chip ${q.enabled ? 'ok' : 'warn'}`, textContent: `${qRamp} · Best-of-${takes}` })
            ),
            safeEl(
              'div',
              { className: 'mono', style: { fontSize: '11.5px', color: 'var(--ink-muted)', marginTop: '4px', display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(150px, 1fr))', gap: '4px 10px' } },
              safeEl('span', { textContent: `Reels today: ${rUsed}/${rMax} (${q.scheduled_count ?? 0} sched)` }),
              safeEl('span', { textContent: `DMs: ${dm.day_used ?? 0}/${dm.day ?? '—'} today (${dm.hr_used ?? 0}/${dm.hr ?? '—'}/hr)` }),
              safeEl('span', { textContent: `C2DM: ${cm.day_used ?? 0}/${cm.day ?? '—'} today (${cm.hr_used ?? 0}/${cm.hr ?? '—'}/hr)` }),
              safeEl('span', { textContent: `Public: ${pb.day_used ?? 0}/${pb.day ?? '—'} today (${pb.hr_used ?? 0}/${pb.hr ?? '—'}/hr)` })
            )
          ));
        }
      });
    }

    // 6-Point System Audit Results
    const aud = st.last_audit;
    const aChip = document.getElementById('b10-audit-chip');
    const aList = document.getElementById('b10-audit-checks');
    const audSig = aud && aud.checks ? `${aud.time_human}:${aud.passed}:${aud.total}:${aud.checks.map((c) => `${c.name}:${c.ok}:${c.detail}`).join('|')}` : 'none';
    if (aud && aud.checks) {
      document.getElementById('b10-audit-sub').textContent = `Last audited at ${aud.time_human} (${aud.latency_ms} ms)`;
      aChip.textContent = `${aud.passed}/${aud.total} PASS`;
      aChip.className = `state-chip ${aud.ok ? 'ok' : 'warn'}`;
      updateContainerWithSig(aList, audSig, () => {
        aList.replaceChildren();
        for (const ck of aud.checks) {
          const div = document.createElement('div');
          div.className = 'dna-obj-item';
          div.innerHTML = `<div class="dna-obj-top"><strong style="font-size:13px"></strong><span class="state-chip ${ck.ok ? 'ok' : 'fault'}"></span></div>`;
          div.querySelector('strong').textContent = ck.name;
          div.querySelector('.state-chip').textContent = ck.detail;
          aList.appendChild(div);
        }
      });
    } else {
      aChip.textContent = 'Not run';
      aChip.className = 'state-chip';
      updateContainerWithSig(aList, 'none', () => {
        aList.innerHTML = '<span style="font-size:13px;color:var(--ink-muted)">Tap Run 6-Point System Audit to verify Phone Station, Pocket AI, SQLite integrity, storage &amp; 150% Bio link.</span>';
      });
    }

    // Automated Context Visual QA & Safe Locked-Review Control
    const lockedRevCount = Number(b10.locked_review_count || 0);
    const ackLockedBtn = document.getElementById('b10-btn-ack-locked');
    if (ackLockedBtn) {
      ackLockedBtn.hidden = lockedRevCount === 0;
      ackLockedBtn.textContent = lockedRevCount > 0 ? `Clear Reviewed Locks (${lockedRevCount})` : 'Clear Reviewed Locks';
    }

    const vqa = b10.visual_qa || {};
    const vqaLast = vqa.last_audit || null;
    const vqaItems = Array.isArray(vqa.recent_items) ? vqa.recent_items.slice(0, 6) : [];
    const vqaChip = document.getElementById('b10-vqa-chip');
    const vqaSub = document.getElementById('b10-vqa-sub');
    const vqaFindingsEl = document.getElementById('b10-vqa-findings');
    const vqaGridEl = document.getElementById('b10-vqa-grid');

    if (vqaChip) {
      if (vqaLast && vqaLast.verdict) {
        const verdictStr = String(vqaLast.verdict).toUpperCase();
        const vScore = Number(vqaLast.score ?? 100);
        vqaChip.textContent = `${verdictStr} ${vScore}/100`;
        vqaChip.className = `state-chip ${verdictStr === 'PASS' ? 'ok' : (verdictStr === 'CRITICAL' ? 'fault' : 'warn')}`;
      } else {
        vqaChip.textContent = vqaItems.length > 0 ? `${vqa.recent_count ?? vqaItems.length} shots` : 'Ready';
        vqaChip.className = 'state-chip';
      }
    }
    if (vqaSub) {
      if (vqaLast && vqaLast.summary) {
        vqaSub.textContent = `${vqaLast.summary}${vqaLast.ts_human ? ` · ${vqaLast.ts_human}` : ''}`;
      } else {
        vqaSub.textContent = `${vqa.recent_count ?? vqaItems.length} context-bound QA capture(s) stored`;
      }
    }

    if (vqaFindingsEl) {
      const fList = Array.isArray(vqaLast?.findings) ? vqaLast.findings : [];
      const fSig = fList.map((f) => `${f.severity}:${f.code}:${f.detail}`).join('|') || 'none';
      updateContainerWithSig(vqaFindingsEl, fSig, () => {
        vqaFindingsEl.replaceChildren();
        if (!fList.length) {
          vqaFindingsEl.appendChild(
            safeEl('span', {
              className: 'b10-vqa-pill ok',
              textContent: vqaLast ? '0 compliance or Meta-wall findings' : 'Tap Run Visual QA Audit to inspect recent sends',
            })
          );
        } else {
          for (const f of fList) {
            const sev = String(f.severity || 'warn').toLowerCase();
            const cls = sev === 'critical' ? 'fault' : 'warn';
            vqaFindingsEl.appendChild(
              safeEl(
                'span',
                { className: `b10-vqa-pill ${cls}` },
                safeEl('strong', { textContent: String(f.code || sev).toUpperCase() }),
                safeEl('span', { textContent: ` — ${String(f.detail || '').slice(0, 120)}` })
              )
            );
          }
        }
      });
    }

    if (vqaGridEl) {
      const gSig = vqaItems.map((it) => `${it.capture_id || ''}:${it.image_url || ''}:${it.outcome || ''}:${it.actor_name || ''}`).join('|') || 'empty';
      updateContainerWithSig(vqaGridEl, gSig, () => {
        vqaGridEl.replaceChildren();
        if (!vqaItems.length) {
          vqaGridEl.appendChild(
            safeEl('div', {
              className: 'b10-vqa-empty',
              textContent: 'No context QA screenshots yet — tap Snap Live Context QA or let Block 3/4 capture sends automatically.',
            })
          );
          return;
        }
        for (const it of vqaItems) {
          const imgUrl = safeAssetUrl(it.image_url || '');
          const outRaw = String(it.outcome || 'unknown').toLowerCase();
          const outCls = (outRaw === 'sent' || outRaw === 'ok' || outRaw === 'replied' || outRaw === 'live_snap')
            ? 'ok'
            : (outRaw.includes('fail') || outRaw.includes('block') || outRaw.includes('critical') ? 'fault' : 'warn');
          const inboundShort = String(it.inbound_text || '').trim().slice(0, 84);
          const outboundShort = String(it.outbound_text || '').trim().slice(0, 96);

          const mediaEl = imgUrl
            ? safeEl(
                'a',
                { className: 'b10-vqa-thumb-link', href: imgUrl, target: '_blank', rel: 'noopener noreferrer' },
                safeEl('img', {
                  className: 'b10-vqa-thumb',
                  src: imgUrl,
                  loading: 'lazy',
                  alt: `QA ${it.page_key || 'page'} ${it.actor_name || ''}`.trim(),
                })
              )
            : safeEl('div', { className: 'b10-vqa-thumb-placeholder', textContent: 'No image' });

          const card = safeEl(
            'article',
            { className: 'b10-vqa-card' },
            mediaEl,
            safeEl(
              'div',
              { className: 'b10-vqa-meta' },
              safeEl(
                'div',
                { className: 'b10-vqa-badges' },
                safeEl('span', { className: 'state-chip', textContent: String(it.page_name || it.page_key || 'page') }),
                safeEl('span', { className: 'state-chip', textContent: String(it.channel || 'context') }),
                safeEl('span', { className: `state-chip ${outCls}`, textContent: String(it.outcome || 'snap') })
              ),
              safeEl('div', { className: 'b10-vqa-actor', textContent: String(it.actor_name || it.stage || 'Live Screen Context') }),
              inboundShort ? safeEl('div', { className: 'b10-vqa-snippet', textContent: `In: ${inboundShort}` }) : null,
              outboundShort ? safeEl('div', { className: 'b10-vqa-snippet', textContent: `Out: ${outboundShort}` }) : null,
              it.ts_human ? safeEl('div', { className: 'b10-vqa-ts mono', textContent: String(it.ts_human) }) : null
            )
          );
          vqaGridEl.appendChild(card);
        }
      });
    }
  }

  function renderAlertsConfig(cfg) {
    latestAlertsConfig = cfg || {};
    const c = cfg?.config || cfg || {};
    const setVal = (id, val) => {
      const el = document.getElementById(id);
      if (!el || document.activeElement === el) return;
      if (el.type === 'checkbox') el.checked = Boolean(val);
      else el.value = val ?? '';
    };
    setVal('b10-alerts-enabled', c.enabled ?? true);
    setVal('b10-alert-webhook', c.webhook_url || c.discord_webhook || '');
    setVal('b10-alerts-webhook', c.webhook_url || c.discord_webhook || '');
    setVal('b10-alert-tg-token', c.telegram_bot_token || '');
    setVal('b10-alerts-telegram-token', c.telegram_bot_token || '');
    setVal('b10-alert-tg-chat', c.telegram_chat_id || '');
    setVal('b10-alerts-telegram-chat', c.telegram_chat_id || '');
    setVal('b10-alert-failed-upload', c.alert_on_failed_upload ?? true);
    setVal('b10-alert-hot-buyer', c.alert_on_hot_buyer ?? true);
    setVal('b10-alerts-temp-max', c.max_temp_c ?? c.temp_threshold_c ?? 44);
    const stEl = document.getElementById('b10-alerts-status');
    if (stEl) stEl.textContent = c.enabled ? 'Alerts Armed' : 'Alerts Paused';
  }

  async function refreshAlertsConfig() {
    try {
      const res = await api('GET', 'api/v1/alerts/config');
      renderAlertsConfig(res);
    } catch (_) {}
  }

  async function saveAlertsConfig(btn) {
    await withBtnLock(btn, async () => {
      const valOf = (...ids) => {
        for (const id of ids) {
          const el = document.getElementById(id);
          if (el) return (el.value || '').trim();
        }
        return '';
      };
      const chkOf = (id, def = true) => {
        const el = document.getElementById(id);
        return el ? Boolean(el.checked) : def;
      };
      const tgTok = valOf('b10-alert-tg-token', 'b10-alerts-telegram-token');
      const tgChat = valOf('b10-alert-tg-chat', 'b10-alerts-telegram-chat');
      const webhook = valOf('b10-alert-webhook', 'b10-alerts-webhook');
      const payload = {
        enabled: chkOf('b10-alerts-enabled', Boolean(tgTok || tgChat || webhook)),
        webhook_url: webhook,
        telegram_bot_token: tgTok,
        telegram_chat_id: tgChat,
        alert_on_failed_upload: chkOf('b10-alert-failed-upload', true),
        alert_on_hot_buyer: chkOf('b10-alert-hot-buyer', true),
        max_temp_c: Number(document.getElementById('b10-alerts-temp-max')?.value || 44),
      };
      try {
        const res = await api('POST', 'api/v1/alerts/config', payload);
        renderAlertsConfig(res);
        notify('Safety alerts configuration saved');
      } catch (err) {
        if (err.message !== 'AUTH_REQUIRED') notify(`Alerts save failed: ${err.message}`);
      }
    });
  }

  document.getElementById('b10-alerts-form')?.addEventListener('submit', (e) => {
    e.preventDefault();
    saveAlertsConfig(document.getElementById('b10-btn-save-alerts') || document.getElementById('b10-alerts-save') || e.submitter);
  });
  for (const saveId of ['b10-btn-save-alerts', 'b10-alerts-save']) {
    document.getElementById(saveId)?.addEventListener('click', (e) => {
      if (!e.currentTarget.closest('form')) saveAlertsConfig(e.currentTarget);
    });
  }
  for (const testId of ['b10-btn-test-alerts', 'b10-alerts-test']) {
    document.getElementById(testId)?.addEventListener('click', (e) => {
      const btn = e.currentTarget;
      withBtnLock(btn, async () => {
        try {
          const res = await api('POST', 'api/v1/alerts/test', {});
          notify(res.ok !== false ? 'Test alert dispatched!' : (res.error || 'Alert test failed'));
        } catch (err) {
          if (err.message !== 'AUTH_REQUIRED') notify(`Test alert error: ${err.message}`);
        }
      });
    });
  }

  async function refreshBlock10(silent = true) {
    return runWithInFlight('b10', async () => {
      try {
        const [b10] = await Promise.all([
          api('GET', 'api/v1/block10/status'),
          refreshAlertsConfig(),
        ]);
        renderBlock10(b10);
        if (!silent) notify('Safety Cockpit refreshed');
      } catch (err) {
        if (err.message !== 'AUTH_REQUIRED' && !silent) notify(`Block 10 error: ${err.message}`);
      }
    });
  }

  function confirmEmergencyKill() {
    openConfirm(
      'EMERGENCY STOP ALL 5 AUTONOMOUS LOOPS?',
      'Immediately pauses Block 3 (DM Closer), Block 4 (Auto-Comments/C2DM), Block 7 (Reels Scheduler), Block 8 (Telemetry Sync), and Block 9 (Full Autopilot).',
      'HALT ALL AUTOMATION',
      async () => {
        try {
          const res = await api('POST', 'api/v1/block10/emergency-stop', { reason: 'Owner pressed Emergency Kill-Switch' });
          renderBlock10(res.block10);
          notify('EMERGENCY STOP: All 5 autonomous loops PAUSED');
        } catch (err) {
          if (err.message !== 'AUTH_REQUIRED') notify(`Stop failed: ${err.message}`);
        }
      }
    );
  }

  let b10ResumeBusy = false;
  async function runResumeAll(btnEl = null) {
    if (b10ResumeBusy) return;
    b10ResumeBusy = true;
    const btns = ['b10-ctrl-resume', 'b10-peek-kill-btn'].map((id) => document.getElementById(id)).filter(Boolean);
    if (btnEl && !btns.includes(btnEl)) btns.push(btnEl);
    btns.forEach((b) => { b.disabled = true; });
    try {
      const res = await api('POST', 'api/v1/block10/resume-all', { include_autopilot: true });
      renderBlock10(res.block10);
      notify('All 5 autonomous 24/7 loops RESUMED cleanly');
    } catch (err) {
      if (err.message !== 'AUTH_REQUIRED') notify(`Resume failed: ${err.message}`);
    } finally {
      b10ResumeBusy = false;
      btns.forEach((b) => { b.disabled = false; });
    }
  }

  async function runBlock10Audit(btnEl) {
    if (btnEl) btnEl.disabled = true;
    try {
      notify('Running 6-point zero-trust safety audit on Galaxy S20 FE...');
      const res = await api('POST', 'api/v1/block10/run-audit', {});
      renderBlock10(res.block10);
      notify(`Safety Audit: ${res.result.passed}/${res.result.total} checks passed (${res.result.latency_ms}ms)`);
    } catch (err) {
      if (err.message !== 'AUTH_REQUIRED') notify(`Audit failed: ${err.message}`);
    } finally {
      if (btnEl) btnEl.disabled = false;
    }
  }

  document.getElementById('b10-peek-kill-btn')?.addEventListener('click', (e) => {
    if (latestBlock10?.safety_state?.emergency_halted) runResumeAll(e.currentTarget);
    else confirmEmergencyKill();
  });
  document.getElementById('b10-ctrl-kill')?.addEventListener('click', confirmEmergencyKill);
  document.getElementById('b10-ctrl-resume')?.addEventListener('click', (e) => runResumeAll(e.currentTarget));
  document.getElementById('b10-btn-prune-storage')?.addEventListener('click', (e) => {
    const btn = e.currentTarget;
    withBtnLock(btn, async () => {
      try {
        const res = await api('POST', 'api/v1/block10/prune-storage', { force: true });
        if (res.block10) renderBlock10(res.block10);
        const r = res.result || {};
        notify(Number(r.deleted_count || 0) > 0
          ? `Pruned ${r.deleted_count} stale files (freed ${r.freed_mb ?? 0} MB)`
          : (r.reason || 'Storage clean — 0 stale files removed'));
      } catch (err) {
        if (err.message !== 'AUTH_REQUIRED') notify(`Prune error: ${err.message}`);
      }
    });
  });
  document.getElementById('b10-btn-vqa-capture')?.addEventListener('click', (e) => {
    const btn = e.currentTarget;
    withBtnLock(btn, async () => {
      try {
        const res = await api('POST', 'api/v1/qa/capture', { note: 'Manual Block 10 Visual QA snap' });
        await refreshBlock10(false);
        const cap = res.capture || {};
        notify(cap.screenshot_ok ? `Captured live QA (${cap.page_key || 'screen'})` : (cap.screenshot_error || cap.error || 'Visual QA snap finished'));
      } catch (err) {
        if (err.message !== 'AUTH_REQUIRED') notify(`Visual QA snap error: ${err.message}`);
      }
    });
  });
  document.getElementById('b10-btn-vqa-audit')?.addEventListener('click', (e) => {
    const btn = e.currentTarget;
    withBtnLock(btn, async () => {
      try {
        const res = await api('POST', 'api/v1/qa/audit', { capture_live: true });
        await refreshBlock10(false);
        const aud = res.audit || {};
        notify(aud.summary || `Visual QA ${aud.verdict || 'DONE'}`);
      } catch (err) {
        if (err.message !== 'AUTH_REQUIRED') notify(`Visual QA audit error: ${err.message}`);
      }
    });
  });
  document.getElementById('b10-btn-ack-locked')?.addEventListener('click', (e) => {
    const btn = e.currentTarget;
    withBtnLock(btn, async () => {
      try {
        const res = await api('POST', 'api/v1/block10/acknowledge-locked', {
          note: 'Human reviewed via Block 10 — permanently closed against auto-retry',
        });
        if (res.block10) renderBlock10(res.block10);
        else await refreshBlock10(false);
        const acked = Number(res.result?.acknowledged || 0);
        notify(`Cleared ${acked} reviewed lock(s) — permanent dedupe protection stays 100% active`);
      } catch (err) {
        if (err.message !== 'AUTH_REQUIRED') notify(`Acknowledge lock error: ${err.message}`);
      }
    });
  });
  document.getElementById('b10-peek-audit-btn')?.addEventListener('click', (e) => runBlock10Audit(e.currentTarget));
  document.getElementById('b10-ctrl-audit')?.addEventListener('click', (e) => runBlock10Audit(e.currentTarget));
  document.getElementById('b10-peek-refresh')?.addEventListener('click', () => refreshBlock10(false));

  document.getElementById('b10-loops-list')?.addEventListener('change', async (e) => {
    const sw = e.target.closest('input[data-b10-loop]');
    if (!sw) return;
    try {
      const res = await api('POST', 'api/v1/block10/toggle-loop', { loop_id: sw.dataset.b10Loop, enabled: sw.checked });
      renderBlock10(res.block10);
      notify(`${sw.dataset.b10Loop}: ${sw.checked ? 'ACTIVE' : 'PAUSED'}`);
    } catch (err) {
      sw.checked = !sw.checked;
      if (err.message !== 'AUTH_REQUIRED') notify(`Toggle error: ${err.message}`);
    }
  });

  // ---- BLOCK 11: MULTI-PHONE FLEET MANAGER & 1-COMMAND PROVISIONING ----
  function renderProvisionOutput(res) {
    if (!res) return;
    const cmdEl = document.getElementById('b11-prov-cmd');
    if (cmdEl) cmdEl.value = res.command || '';
    const lblEl = document.getElementById('b11-prov-cmd-label');
    if (lblEl) {
      const dt = res.device_type || 'pc_windows';
      lblEl.textContent = dt === 'pc_windows'
        ? 'Run in PowerShell on your Windows PC (inside Station v2 folder)'
        : (dt === 'android' ? 'Run on your Mac terminal (connected to new Android phone over ADB)' : 'Run in Terminal on your Mac / Linux PC (inside Station v2 folder)');
    }
    const stepsWrap = document.getElementById('b11-prov-steps');
    if (stepsWrap) {
      stepsWrap.innerHTML = '';
      for (const s of res.steps || []) {
        const div = document.createElement('div');
        div.className = 'dna-obj-item';
        div.style.fontSize = '12.5px';
        div.textContent = s;
        stepsWrap.appendChild(div);
      }
    }
  }

  function deviceBadgeText(dt) {
    if (dt === 'pc_windows') return 'Windows PC';
    if (dt === 'pc_mac') return 'Mac PC';
    if (dt === 'pc_linux') return 'Linux PC';
    return 'Android';
  }

  function applyBlueprintPreset(bp) {
    if (!bp) return;
    if (bp.device_type && document.getElementById('b11-prov-device')) {
      document.getElementById('b11-prov-device').value = bp.device_type;
      if (document.getElementById('b11-reg-device')) document.getElementById('b11-reg-device').value = bp.device_type;
    }
    document.getElementById('b11-prov-key').value = bp.page_key || '';
    document.getElementById('b11-prov-name').value = bp.page_name || '';
    document.getElementById('b11-prov-bio').value = bp.bio_link || '';
    document.getElementById('b11-prov-ssh').value = `rootation-${bp.page_key || 'phone2'}`;
    if (bp.asset_id) document.getElementById('b11-prov-asset').value = bp.asset_id;
    document.getElementById('b11-reg-name').value = bp.default_node_name || bp.name || '';
    document.getElementById('b11-reg-page').value = bp.page_name || '';
    document.getElementById('b11-reg-key').value = bp.page_key || '';
    document.getElementById('b11-reg-bio').value = bp.bio_link || '';
  }

  async function generateBlock11Command(silent = false) {
    try {
      const res = await api('POST', 'api/v1/block11/provision-cmd', {
        device_type: document.getElementById('b11-prov-device')?.value || 'pc_windows',
        page_key: document.getElementById('b11-prov-key').value.trim(),
        page_name: document.getElementById('b11-prov-name').value.trim(),
        asset_id: document.getElementById('b11-prov-asset').value.trim(),
        bio_link: document.getElementById('b11-prov-bio').value.trim(),
        adb_serial: document.getElementById('b11-prov-serial').value.trim(),
        ssh_host: document.getElementById('b11-prov-ssh').value.trim(),
      });
      renderProvisionOutput(res.result);
      if (!silent) notify(`1-line ${deviceBadgeText(res.result.device_type)} command ready for ${res.result.page_name}`);
    } catch (err) {
      if (err.message !== 'AUTH_REQUIRED' && !silent) notify(`Blueprint error: ${err.message}`);
    }
  }

  function syncFleetRailLists(nodes) {
    const extras = (nodes || []).filter((n) => !n.is_local);
    document.querySelectorAll('.node-list').forEach((ul) => {
      ul.querySelectorAll('li[data-fleet-extra]').forEach((li) => li.remove());
      for (const n of extras) {
        const li = document.createElement('li');
        li.setAttribute('data-fleet-extra', '1');
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'node-btn';
        btn.dataset.block = '11';
        const ledClass = n.status === 'online' ? 'ok' : (n.status === 'offline' ? 'fault' : '');
        const subText = n.status === 'online'
          ? `${n.tailscale_ip || 'Tailscale'} · ${n.blocks_count || 11} blk`
          : (n.status === 'offline' ? 'Offline — check Tailscale' : 'Ready to provision');
        btn.innerHTML = `<span class="led ${ledClass}" aria-hidden="true"></span><span class="node-meta"><span class="node-name"></span><span class="node-detail"></span></span>`;
        btn.querySelector('.node-name').textContent = n.name;
        btn.querySelector('.node-detail').textContent = subText;
        li.appendChild(btn);
        ul.appendChild(li);
      }
    });
  }

  function renderBlock11(b11) {
    latestBlock11 = b11;
    const h = b11.humanized;
    const nodes = b11.nodes || [];

    // Easy Peek Hero
    document.getElementById('b11-peek-hero').className = `peek-hero ${h.level}`;
    document.getElementById('b11-peek-badge').className = `status-badge ${h.level}`;
    document.getElementById('b11-peek-led').className = `led ${h.level}`;
    document.getElementById('b11-peek-badge-text').textContent = h.badge;
    document.getElementById('b11-peek-verdict').textContent = h.verdict;
    document.getElementById('b11-peek-explain').textContent = h.explain;
    document.getElementById('b11-peek-footer').textContent = h.footer;

    for (const k of ['fleet', 'isolation', 'provisioner', 'scale']) {
      const c = h.cards[k];
      if (!c) continue;
      const chip = document.getElementById(`b11-pk-${k}-chip`);
      chip.textContent = c.chip;
      chip.className = `state-chip ${c.level}`;
      document.getElementById(`b11-pk-${k}-human`).textContent = c.headline;
      document.getElementById(`b11-pk-${k}-why`).textContent = c.detail;
    }

    // Sync left rail + mobile drawer node lists
    syncFleetRailLists(nodes);

    // Persona Quick-Fill Pills
    const pillsWrap = document.getElementById('b11-blueprint-pills');
    if (pillsWrap && pillsWrap.children.length === 0 && (b11.blueprints || []).length) {
      for (const bp of b11.blueprints) {
        const b = document.createElement('button');
        b.type = 'button';
        b.className = 'btn btn-sm';
        b.textContent = `${bp.page_name} (${bp.page_key})`;
        b.addEventListener('click', () => {
          applyBlueprintPreset(bp);
          generateBlock11Command(false);
        });
        pillsWrap.appendChild(b);
      }
    }

    if (!b11ProvisionInitialized && b11.default_provision) {
      b11ProvisionInitialized = true;
      renderProvisionOutput(b11.default_provision);
    }

    // Fleet Nodes Table (skip wipe if user is editing inside container)
    const tbody = document.getElementById('b11-nodes-tbody');
    if (!tbody || hasActiveFormFocus(tbody)) return;
    tbody.innerHTML = '';
    for (const n of nodes) {
      const tr = document.createElement('tr');
      const chipCls = n.status === 'online' ? 'ok' : (n.status === 'offline' ? 'fault' : 'warn');
      const statusTxt = n.status === 'online'
        ? `ONLINE · ${n.blocks_count || 13}/13 blk${n.latency_ms ? ` · ${n.latency_ms}ms` : ''}`
        : (n.status === 'offline' ? 'OFFLINE' : 'SLOT READY');
      tr.innerHTML = `
        <td data-label="Phone &amp; Page"><strong class="b11-nm"></strong><div class="mono b11-pg" style="font-size:11.5px;color:var(--ink-muted)"></div><div class="b11-hosted" style="display:flex;flex-wrap:wrap;gap:4px;margin-top:4px"></div></td>
        <td data-label="Tailscale / Endpoint" class="mono b11-ep" style="font-size:12px"></td>
        <td data-label="Status &amp; OS"><span class="state-chip ${chipCls} b11-st"></span><div class="mono b11-ver" style="font-size:11px;color:var(--ink-muted);margin-top:3px"></div></td>
        <td data-label="150% Bio Link" class="mono b11-bio" style="font-size:12px"></td>
        <td data-label="Actions" class="col-actions b11-act"></td>
      `;
      tr.querySelector('.b11-nm').textContent = `${n.name}${n.is_local ? ' (This Node)' : ''} [${deviceBadgeText(n.device_type)}]`;
      tr.querySelector('.b11-pg').textContent = `${n.page_name}${n.asset_id ? ` · ${n.asset_id}` : ''}`;
      const hostedWrap = tr.querySelector('.b11-hosted');
      if (hostedWrap && Array.isArray(n.hosted_pages) && n.hosted_pages.length) {
        for (const hp of n.hosted_pages) {
          const hk = inferCharKey({ page_key: hp.page_key, name: hp.page_name }, 'sofia');
          if (PERSONA_META[hk]) hostedWrap.appendChild(createPersonaBadge(hk));
        }
      } else if (hostedWrap && n.page_key && PERSONA_META[n.page_key]) {
        hostedWrap.appendChild(createPersonaBadge(n.page_key));
      }
      if (activeCharacter !== 'all') {
        const matchesNode = n.page_key === activeCharacter || (Array.isArray(n.hosted_pages) && n.hosted_pages.some((hp) => hp.page_key === activeCharacter));
        if (!matchesNode) tr.style.opacity = '0.45';
      }
      tr.querySelector('.b11-ep').textContent = n.tailscale_ip || n.endpoint || 'Not assigned yet';
      tr.querySelector('.b11-st').textContent = statusTxt;
      tr.querySelector('.b11-ver').textContent = n.version || '';
      tr.querySelector('.b11-bio').textContent = n.bio_link || '—';

      const act = tr.querySelector('.b11-act');
      if (n.public_url && !n.is_local) {
        const a = document.createElement('a');
        a.href = n.public_url;
        a.target = '_blank';
        a.rel = 'noopener noreferrer';
        a.className = 'btn btn-sm btn-primary';
        a.textContent = 'Open';
        act.appendChild(a);
      }
      if (!n.is_local) {
        const pBtn = document.createElement('button');
        pBtn.type = 'button';
        pBtn.className = 'btn btn-sm';
        pBtn.textContent = 'Provision';
        pBtn.addEventListener('click', () => {
          applyBlueprintPreset({
            page_key: n.page_key,
            page_name: n.page_name,
            bio_link: n.bio_link,
            asset_id: n.asset_id,
            default_node_name: n.name.replace(' (Slot)', ''),
          });
          generateBlock11Command(false);
          const h = document.getElementById('b11-prov-heading');
          expandPanelFor(h);
          h?.scrollIntoView({ behavior: 'smooth', block: 'start' });
        });
        act.appendChild(pBtn);

        const rmBtn = document.createElement('button');
        rmBtn.type = 'button';
        rmBtn.className = 'btn btn-sm';
        rmBtn.style.marginLeft = '6px';
        rmBtn.textContent = 'Remove';
        rmBtn.addEventListener('click', () => {
          openConfirm(
            `Remove ${n.name}?`,
            'Removes this phone node or slot from the Block 11 fleet registry. Does not touch any phone software.',
            'Remove',
            async () => {
              try {
                const res = await api('POST', 'api/v1/block11/remove-node', { node_id: n.node_id });
                renderBlock11(res.block11);
                notify(`Removed ${n.name}`);
              } catch (err) {
                if (err.message !== 'AUTH_REQUIRED') notify(`Remove error: ${err.message}`);
              }
            }
          );
        });
        act.appendChild(rmBtn);
      } else {
        const tag = document.createElement('span');
        tag.className = 'state-chip ok';
        tag.textContent = 'Primary';
        act.appendChild(tag);
      }
      tbody.appendChild(tr);
    }
  }

  async function refreshBlock11(silent = true) {
    return runWithInFlight('b11', async () => {
      try {
        const b11 = await api('GET', 'api/v1/block11/status');
        renderBlock11(b11);
        if (!silent) notify('Fleet status refreshed');
      } catch (err) {
        if (err.message !== 'AUTH_REQUIRED' && !silent) notify(`Block 11 error: ${err.message}`);
      }
    });
  }

  async function runFleetProbe(btn) {
    if (btn) btn.disabled = true;
    try {
      const res = await api('POST', 'api/v1/block11/probe-fleet', {});
      renderBlock11(res.block11);
      notify(`Fleet Probe: ${res.result.online} online · ${res.result.offline} offline · ${res.result.slots} slots ready`);
    } catch (err) {
      if (err.message !== 'AUTH_REQUIRED') notify(`Probe error: ${err.message}`);
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  document.getElementById('b11-peek-probe')?.addEventListener('click', (e) => runFleetProbe(e.currentTarget));
  document.getElementById('b11-ctrl-probe')?.addEventListener('click', (e) => runFleetProbe(e.currentTarget));
  document.getElementById('b11-peek-refresh')?.addEventListener('click', () => refreshBlock11(false));
  document.getElementById('b11-prov-device')?.addEventListener('change', () => generateBlock11Command(true));
  document.getElementById('b11-btn-gen-cmd')?.addEventListener('click', () => generateBlock11Command(false));
  document.getElementById('b11-btn-copy-cmd')?.addEventListener('click', async () => {
    const val = document.getElementById('b11-prov-cmd')?.value || '';
    if (!val) return;
    try {
      await navigator.clipboard.writeText(val);
      notify('Provision command copied to clipboard!');
    } catch (_) {
      document.getElementById('b11-prov-cmd')?.select();
      notify('Selected command — press Cmd+C to copy');
    }
  });

  document.getElementById('b11-register-form')?.addEventListener('submit', async (e) => {
    e.preventDefault();
    const btn = document.getElementById('b11-btn-register');
    if (btn) btn.disabled = true;
    try {
      const res = await api('POST', 'api/v1/block11/register-node', {
        name: document.getElementById('b11-reg-name').value.trim(),
        device_type: document.getElementById('b11-reg-device')?.value || 'pc_windows',
        page_name: document.getElementById('b11-reg-page').value.trim(),
        page_key: document.getElementById('b11-reg-key').value.trim(),
        tailscale_ip: document.getElementById('b11-reg-ts').value.trim(),
        asset_id: document.getElementById('b11-reg-asset').value.trim(),
        bio_link: document.getElementById('b11-reg-bio').value.trim(),
        public_url: document.getElementById('b11-reg-url').value.trim(),
      });
      if (res.result?.ok) {
        renderBlock11(res.block11);
        e.target.reset();
        notify(`Registered ${res.result.node.name} in your fleet!`);
      } else {
        notify(res.result?.error || 'Could not register phone');
      }
    } catch (err) {
      if (err.message !== 'AUTH_REQUIRED') notify(`Register error: ${err.message}`);
    } finally {
      if (btn) btn.disabled = false;
    }
  });

  // ---- BLOCK 12: SIGNAL-ONLY FLIGHT RECORDER & AI SELF-HEALING JOURNAL ----
  function b12ChipLevel(ev) {
    if (ev.severity === 'critical' || ev.severity === 'error' || ev.category === 'error') return 'fault';
    if (ev.severity === 'warn') return 'warn';
    return 'ok';
  }

  function renderB12PackText() {
    if (!latestBlock12) return;
    const ta = document.getElementById('b12-ai-pack-text');
    if (!ta) return;
    if (b12PackFmt === 'json') {
      const compact = {
        window: latestBlock12.window,
        kpis_24h: latestBlock12.kpis_24h,
        kpis_7d: latestBlock12.kpis_7d,
        candidates: latestBlock12.candidates,
        daily_rollup: latestBlock12.daily_rollup,
        events: (latestBlock12.events || []).slice(0, 45).map((e) => ({
          t: e.time_human, b: e.block, cat: e.category, sev: e.severity,
          code: e.event_code, act: e.actor, x: e.occurrences, ok: e.resolved,
          title: e.title, ctx: e.context,
        })),
      };
      ta.value = JSON.stringify(compact, null, 2);
    } else {
      ta.value = latestBlock12.ai_pack?.markdown || '';
    }
    document.getElementById('b12-pack-fmt-md')?.classList.toggle('btn-primary', b12PackFmt === 'md');
    document.getElementById('b12-pack-fmt-json')?.classList.toggle('btn-primary', b12PackFmt === 'json');
  }

  function b12EventMatchesChar(ev, charKey) {
    if (!charKey || charKey === 'all') return true;
    const explicit = String(ev?.page_key || ev?.context?.page_key || '').trim().toLowerCase();
    if (explicit) return explicit === charKey;
    const hay = `${ev?.actor || ''} ${ev?.title || ''} ${ev?.summary || ''} ${JSON.stringify(ev?.context || {})}`.toLowerCase();
    if (charKey === 'sofia') return hay.includes('sofia') || hay.includes('sofía') || hay.includes('lpsneg');
    if (charKey === 'carlos') return hay.includes('carlos') || hay.includes('slgfhg') || hay.includes('pjciir');
    if (charKey === 'lupita') return hay.includes('lupita') || hay.includes('abuela') || hay.includes('zrpgtq') || hay.includes('dfmzia') || hay.includes('ajgvfa');
    if (charKey === 'maya') return hay.includes('maya');
    return true;
  }

  function renderBlock12(b12) {
    latestBlock12 = b12;
    const h = b12.humanized;
    const rawEvs = b12.events || [];
    const timeFilter = document.getElementById('b12-time-filter')?.value || 'all';
    const searchQuery = (document.getElementById('b12-search-input')?.value || '').trim().toLowerCase();
    const nowSec = Date.now() / 1000;
    const cutoffSec = timeFilter === '12h' ? nowSec - 12 * 3600
      : timeFilter === '24h' ? nowSec - 24 * 3600
      : timeFilter === '7d' ? nowSec - 7 * 86400
      : 0;
    const evs = rawEvs.filter((ev) => {
      if (activeCharacter !== 'all' && !b12EventMatchesChar(ev, activeCharacter)) return false;
      if (cutoffSec > 0) {
        const ts = Number(ev.created_at || ev.ts || 0);
        if (ts > 0 && ts < cutoffSec) return false;
      }
      if (searchQuery) {
        const hay = `${ev.title || ''} ${ev.summary || ''} ${ev.actor || ''} ${ev.category || ''} ${ev.event_code || ''} ${JSON.stringify(ev.context || {})}`.toLowerCase();
        if (!hay.includes(searchQuery)) return false;
      }
      return true;
    });
    const actionBtn = document.getElementById('b12-peek-action-only');
    if (actionBtn) {
      actionBtn.classList.toggle('btn-primary', b12ActionOnly);
      actionBtn.classList.toggle('active', b12ActionOnly);
      actionBtn.setAttribute('aria-pressed', String(b12ActionOnly));
    }
    const storyEvs = b12ActionOnly
      ? evs.filter((ev) => {
          const lvl = b12ChipLevel(ev);
          const sev = String(ev.severity || '').toLowerCase();
          return Boolean(ev.action_needed) || lvl === 'warn' || lvl === 'fault' || (!ev.resolved && (sev === 'warn' || sev === 'error' || sev === 'critical'));
        })
      : evs;

    // Easy Peek Hero
    document.getElementById('b12-peek-hero').className = `peek-hero ${h.level}`;
    document.getElementById('b12-peek-badge').className = `status-badge ${h.level}`;
    document.getElementById('b12-peek-led').className = `led ${h.level}`;
    document.getElementById('b12-peek-badge-text').textContent = h.badge;
    document.getElementById('b12-peek-verdict').textContent = h.verdict;
    document.getElementById('b12-peek-explain').textContent = h.explain;
    document.getElementById('b12-peek-footer').textContent = h.footer;

    for (const k of ['today', 'week', 'issues', 'ai_pack']) {
      const c = h.cards[k];
      if (!c) continue;
      const chip = document.getElementById(`b12-pk-${k}-chip`);
      chip.textContent = c.chip;
      chip.className = `state-chip ${c.level}`;
      document.getElementById(`b12-pk-${k}-human`).textContent = c.headline;
      document.getElementById(`b12-pk-${k}-why`).textContent = c.detail;
    }

    // Easy Peek Human-Ready Story Feed (diffed + scroll-preserving)
    document.getElementById('b12-story-win-24h')?.classList.toggle('btn-primary', b12Window === '24h');
    document.getElementById('b12-story-win-7d')?.classList.toggle('btn-primary', b12Window !== '24h');
    const storyWrap = document.getElementById('b12-peek-story');
    const storySig = `${b12Window}:${b12ActionOnly}:${activeCharacter}:${storyEvs.slice(0, 20).map((e) => `${e.id}:${e.occurrences}:${e.resolved}:${e.severity}`).join('|')}`;
    updateContainerWithSig(storyWrap, storySig, () => {
      storyWrap.replaceChildren();
      if (!storyEvs.length) {
        storyWrap.innerHTML = `<div style="font-size:13px;color:var(--ink-muted)">${b12ActionOnly ? 'All clear — no action-needed items in this scope.' : 'No high-signal events recorded in this timeframe yet. Routine polling noise is hidden automatically.'}</div>`;
      } else {
        for (const ev of storyEvs.slice(0, 20)) {
          const div = document.createElement('div');
          div.className = 'dna-obj-item';
          const lvl = b12ChipLevel(ev);
          const occ = ev.occurrences > 1 ? ` ×${ev.occurrences}` : '';
          div.innerHTML = `
            <div class="dna-obj-top">
              <strong class="b12-st-title" style="font-size:13.5px"></strong>
              <span class="state-chip ${lvl} b12-st-chip"></span>
            </div>
            <div class="b12-st-sub" style="font-size:12.5px;color:var(--ink-muted);margin-top:4px"></div>
          `;
          div.querySelector('.b12-st-title').textContent = ev.title;
          div.querySelector('.b12-st-chip').textContent = `B${ev.block} · ${ev.category.toUpperCase()}${occ}`;
          div.querySelector('.b12-st-sub').textContent = `${ev.time_human} (${ev.actor}) — ${ev.summary}`;
          storyWrap.appendChild(div);
        }
      }
    });

    // Daily Rollup Table (diffed)
    const dTbody = document.getElementById('b12-daily-tbody');
    const rollups = b12.daily_rollup || [];
    const dSig = rollups.map((d) => `${d.day}:${d.actions}:${d.revenue}:${d.errors}:${d.heals}:${d.configs}`).join('|');
    updateContainerWithSig(dTbody, dSig, () => {
      dTbody.replaceChildren();
      for (const d of rollups) {
        const tr = document.createElement('tr');
        tr.innerHTML = `
          <td data-label="Day (UTC)" class="mono"></td>
          <td data-label="Actions" class="mono"></td>
          <td data-label="Revenue" class="mono"></td>
          <td data-label="Errors" class="mono"></td>
          <td data-label="Self-Heals" class="mono"></td>
          <td data-label="Configs" class="mono"></td>
          <td data-label="Highlights" style="font-size:12px;color:var(--ink-muted)"></td>
        `;
        tr.children[0].textContent = d.day;
        tr.children[1].textContent = String(d.actions);
        tr.children[2].textContent = String(d.revenue);
        tr.children[3].textContent = String(d.errors);
        tr.children[4].textContent = String(d.heals);
        tr.children[5].textContent = String(d.configs);
        tr.children[6].textContent = (d.highlights || []).join(' · ') || 'Clean run';
        dTbody.appendChild(tr);
      }
    });

    // High-Signal Black-Box Stream Table (diffed)
    document.getElementById('b12-events-count').textContent = `${evs.length} entries (${b12.window}${activeCharacter !== 'all' ? ` · ${PERSONA_META[activeCharacter]?.label || activeCharacter}` : ''})`;
    const eTbody = document.getElementById('b12-events-tbody');
    const eSig = `${b12.window}:${activeCharacter}:${evs.map((e) => `${e.id}:${e.occurrences}:${e.resolved}:${e.severity}`).join('|')}`;
    updateContainerWithSig(eTbody, eSig, () => {
      eTbody.replaceChildren();
      for (const ev of evs) {
        const tr = document.createElement('tr');
        const lvl = b12ChipLevel(ev);
        const occ = ev.occurrences > 1 ? ` ×${ev.occurrences}` : '';
        const isOpen = !ev.resolved && (ev.severity === 'warn' || ev.severity === 'error' || ev.severity === 'critical');
        tr.innerHTML = `
          <td data-label="Time" class="mono" style="font-size:11.5px;white-space:nowrap"></td>
          <td data-label="Source"><span class="state-chip ${lvl}" style="font-size:11px"></span><div class="mono" style="font-size:11px;color:var(--ink-muted);margin-top:2px"></div></td>
          <td data-label="Signal"><strong style="font-size:12.5px"></strong><div style="font-size:12px;color:var(--ink-muted);margin-top:2px"></div></td>
          <td data-label="State" class="col-actions"></td>
        `;
        tr.children[0].textContent = ev.time_human;
        tr.children[1].querySelector('.state-chip').textContent = `B${ev.block} ${ev.event_code}${occ}`;
        tr.children[1].querySelector('.mono').textContent = `${ev.category} · ${ev.actor}`;
        tr.children[2].querySelector('strong').textContent = ev.title;
        const ctxKeys = Object.keys(ev.context || {});
        const ctxShort = ctxKeys.length ? ` · ${JSON.stringify(ev.context)}` : '';
        tr.children[2].querySelector('div').textContent = `${ev.summary}${ctxShort}`.slice(0, 220);

        const actCell = tr.children[3];
        if (isOpen) {
          const rBtn = document.createElement('button');
          rBtn.type = 'button';
          rBtn.className = 'btn btn-sm';
          rBtn.textContent = 'Resolve';
          rBtn.addEventListener('click', async () => {
            rBtn.disabled = true;
            try {
              const res = await api('POST', 'api/v1/block12/resolve', { id: ev.id, window: b12Window });
              renderBlock12(res.block12);
              notify(`Marked #${ev.id} resolved`);
            } catch (err) {
              if (err.message !== 'AUTH_REQUIRED') notify(`Resolve error: ${err.message}`);
              rBtn.disabled = false;
            }
          });
          actCell.appendChild(rBtn);
        } else {
          const chip = document.createElement('span');
          chip.className = `state-chip ${lvl === 'fault' ? 'ok' : lvl}`;
          chip.textContent = ev.resolution_note ? 'Healed' : 'Logged';
          actCell.appendChild(chip);
        }
        eTbody.appendChild(tr);
      }
    });

    // Self-Improvement Candidates (diffed)
    const cWrap = document.getElementById('b12-candidates-list');
    const cands = b12.candidates || [];
    const cSig = cands.map((c) => `${c.area}:${c.signal}:${c.priority}:${c.action}`).join('|');
    updateContainerWithSig(cWrap, cSig, () => {
      cWrap.replaceChildren();
      for (const c of cands) {
        const div = document.createElement('div');
        div.className = 'dna-obj-item';
        const pCls = c.priority === 'P1' ? 'fault' : (c.priority === 'P2' ? 'warn' : 'ok');
        div.innerHTML = `
          <div class="dna-obj-top"><strong style="font-size:12.5px"></strong><span class="state-chip ${pCls}"></span></div>
          <div style="font-size:12px;color:var(--ink-muted);margin-top:3px"></div>
        `;
        div.querySelector('strong').textContent = `${c.area}: ${c.signal}`;
        div.querySelector('.state-chip').textContent = c.priority;
        div.querySelectorAll('div')[1].textContent = c.action;
        cWrap.appendChild(div);
      }
    });

    // AI Pack Box
    document.getElementById('b12-ai-tok-chip').textContent = `~${b12.ai_pack?.approx_tokens || 0} tok`;
    renderB12PackText();
  }

  async function refreshBlock12(silent = true) {
    return runWithInFlight('b12', async () => {
      try {
        const win = document.getElementById('b12-f-window')?.value || b12Window;
        b12Window = win;
        const cat = document.getElementById('b12-f-category')?.value || 'all';
        const blk = document.getElementById('b12-f-block')?.value || '0';
        const sev = document.getElementById('b12-f-severity')?.value || 'all';
        const q = document.getElementById('b12-f-search')?.value?.trim() || '';
        const qs = new URLSearchParams({ window: win, category: cat, block: blk, severity: sev, q }).toString();
        const b12 = await api('GET', `api/v1/block12/status?${qs}`);
        renderBlock12(b12);
        if (!silent) notify('Flight Recorder refreshed');
      } catch (err) {
        if (err.message !== 'AUTH_REQUIRED' && !silent) notify(`Block 12 error: ${err.message}`);
      }
    });
  }

  async function syncBlock12Now(btn) {
    if (btn) btn.disabled = true;
    try {
      const res = await api('POST', 'api/v1/block12/sync', { window: b12Window });
      renderBlock12(res.block12);
      const r = res.result || {};
      notify(`Flight Log synced (+${r.state_deltas || 0} state, +${r.deliveries || 0} deliveries, +${r.revenue || 0} revenue)`);
    } catch (err) {
      if (err.message !== 'AUTH_REQUIRED') notify(`Sync error: ${err.message}`);
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  async function copyAiPack() {
    const txt = (b12PackFmt === 'json' ? document.getElementById('b12-ai-pack-text')?.value : latestBlock12?.ai_pack?.markdown) || '';
    if (!txt) {
      notify('AI Pack still loading...');
      return;
    }
    try {
      await navigator.clipboard.writeText(txt);
      notify(`AI Diagnostic Pack copied (~${Math.max(1, Math.round(txt.length / 4))} tokens) — paste to Antigravity!`);
    } catch (_) {
      const ta = document.getElementById('b12-ai-pack-text');
      if (ta) ta.select();
      notify('Selected AI Pack — press Cmd+C to copy');
    }
  }

  document.getElementById('b12-peek-copy-ai')?.addEventListener('click', copyAiPack);
  document.getElementById('b12-ctrl-copy-ai')?.addEventListener('click', copyAiPack);
  document.getElementById('b12-btn-copy-pack')?.addEventListener('click', copyAiPack);
  document.getElementById('b12-peek-sync')?.addEventListener('click', (e) => syncBlock12Now(e.currentTarget));
  document.getElementById('b12-ctrl-sync')?.addEventListener('click', (e) => syncBlock12Now(e.currentTarget));
  document.getElementById('b12-peek-refresh')?.addEventListener('click', () => refreshBlock12(false));
  document.getElementById('b12-f-apply')?.addEventListener('click', () => refreshBlock12(false));
  for (const id of ['b12-f-window', 'b12-f-category', 'b12-f-block', 'b12-f-severity']) {
    document.getElementById(id)?.addEventListener('change', () => refreshBlock12(true));
  }
  document.getElementById('b12-time-filter')?.addEventListener('change', () => {
    if (latestBlock12) renderBlock12(latestBlock12);
  });
  document.getElementById('b12-search-input')?.addEventListener('input', () => {
    if (latestBlock12) renderBlock12(latestBlock12);
  });
  document.getElementById('b12-story-win-24h')?.addEventListener('click', () => {
    b12Window = '24h';
    const sel = document.getElementById('b12-f-window');
    if (sel) sel.value = '24h';
    refreshBlock12(true);
  });
  document.getElementById('b12-story-win-7d')?.addEventListener('click', () => {
    b12Window = '7d';
    const sel = document.getElementById('b12-f-window');
    if (sel) sel.value = '7d';
    refreshBlock12(true);
  });
  document.getElementById('b12-peek-action-only')?.addEventListener('click', () => {
    b12ActionOnly = !b12ActionOnly;
    if (latestBlock12) renderBlock12(latestBlock12);
  });
  document.getElementById('b12-pack-fmt-md')?.addEventListener('click', () => { b12PackFmt = 'md'; renderB12PackText(); });
  document.getElementById('b12-pack-fmt-json')?.addEventListener('click', () => { b12PackFmt = 'json'; renderB12PackText(); });
  document.getElementById('b12-btn-dl-pack')?.addEventListener('click', () => {
    const txt = latestBlock12?.ai_pack?.markdown || '';
    if (!txt) return;
    const blob = new Blob([txt], { type: 'text/markdown;charset=utf-8' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = `station-flight-recorder-${b12Window}.md`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  });

  document.getElementById('b12-note-form')?.addEventListener('submit', async (e) => {
    e.preventDefault();
    const btn = document.getElementById('b12-btn-pin-note');
    if (btn) btn.disabled = true;
    try {
      const res = await api('POST', 'api/v1/block12/note', {
        title: document.getElementById('b12-note-title').value.trim(),
        summary: document.getElementById('b12-note-summary').value.trim(),
        block: Number(document.getElementById('b12-note-block').value || 0),
        window: b12Window,
      });
      renderBlock12(res.block12);
      e.target.reset();
      notify('Important note pinned to Flight Recorder');
    } catch (err) {
      if (err.message !== 'AUTH_REQUIRED') notify(`Note error: ${err.message}`);
    } finally {
      if (btn) btn.disabled = false;
    }
  });

  // ---- BLOCK 0: QUICK SETUP WIZARD (4 EASY STEPS) ----
  function syncB0TunnelFields(setup, forceSync = false) {
    const tun = setup?.tunnel || {};
    const elEnabled = document.getElementById('b0-tun-enabled');
    const elFailClosed = document.getElementById('b0-tun-fail-closed');
    const elMode = document.getElementById('b0-tun-mode');
    const elTransport = document.getElementById('b0-tun-transport');
    const elHost = document.getElementById('b0-tun-host');
    const elPort = document.getElementById('b0-tun-port');
    if (!elEnabled || !elMode || !elTransport || !elHost || !elPort) return;

    const editing = [elEnabled, elFailClosed, elMode, elTransport, elHost, elPort].includes(document.activeElement);
    if (forceSync || (!b0TunnelDirty && !editing)) {
      elEnabled.checked = Boolean(tun.enabled);
      if (elFailClosed) elFailClosed.checked = tun.fail_closed !== false;
      elMode.value = tun.mode || 'socks5_proxy';
      elTransport.value = tun.phone_transport || 'tailscale';
      elHost.value = tun.proxy_host || '';
      elPort.value = String(tun.proxy_port || 10808);
      b0TunnelDirty = false;
    }
    elHost.placeholder = elTransport.value === 'usb_adb' ? '127.0.0.1 (USB ADB)' : '100.x.x.x (Phone Tailscale IP)';
  }

  function renderB0IpReadout(setup) {
    const box = document.getElementById('b0-ip-readout');
    if (!box) return;
    box.replaceChildren();

    const tun = setup?.tunnel || {};
    const lc = tun.last_check;
    if (!lc) {
      const hint = document.createElement('div');
      hint.style.fontSize = '13px';
      hint.style.color = 'var(--ink-secondary)';
      hint.textContent = 'Not tested yet — save your 4G tunnel settings, then click "Test 4G IP (Leak Check)" to verify your Home Wi-Fi IP is hidden.';
      box.appendChild(hint);
      if (setup?.proxy_url) {
        const sub = document.createElement('div');
        sub.style.marginTop = '4px';
        sub.style.fontSize = '12px';
        sub.style.fontFamily = 'var(--font-mono)';
        sub.style.color = 'var(--ink-muted)';
        sub.textContent = `Configured proxy: ${setup.proxy_url}`;
        box.appendChild(sub);
      }
      return;
    }

    const level = lc.level || (lc.isolated ? 'ok' : 'fault');
    const topRow = document.createElement('div');
    topRow.style.display = 'flex';
    topRow.style.flexWrap = 'wrap';
    topRow.style.alignItems = 'center';
    topRow.style.justifyContent = 'space-between';
    topRow.style.gap = '8px';
    topRow.style.marginBottom = '10px';

    const badge = document.createElement('span');
    badge.className = `state-chip ${level}`;
    badge.textContent = lc.badge || (lc.isolated ? '4G IP Isolated — Home IP Hidden' : 'Home IP Exposed / Check Failed');
    topRow.appendChild(badge);

    if (setup?.proxy_url) {
      const proxyTag = document.createElement('span');
      proxyTag.style.fontSize = '12px';
      proxyTag.style.fontFamily = 'var(--font-mono)';
      proxyTag.style.color = 'var(--ink-muted)';
      proxyTag.textContent = setup.proxy_url;
      topRow.appendChild(proxyTag);
    }
    box.appendChild(topRow);

    const grid = document.createElement('div');
    grid.style.display = 'grid';
    grid.style.gridTemplateColumns = 'repeat(auto-fit, minmax(180px, 1fr))';
    grid.style.gap = '10px';

    const homeBox = document.createElement('div');
    homeBox.style.padding = '10px 12px';
    homeBox.style.borderRadius = '8px';
    homeBox.style.background = 'var(--surface-inset)';
    homeBox.style.border = '1px solid var(--border-hairline)';
    const homeLbl = document.createElement('div');
    homeLbl.className = 'spec-label';
    homeLbl.textContent = 'Home Wi-Fi IP';
    const homeVal = document.createElement('div');
    homeVal.style.fontFamily = 'var(--font-mono)';
    homeVal.style.fontWeight = '700';
    homeVal.style.fontSize = '15px';
    homeVal.style.marginTop = '2px';
    homeVal.textContent = lc.home_ip || 'Unknown';
    homeBox.append(homeLbl, homeVal);

    const tunBox = document.createElement('div');
    tunBox.style.padding = '10px 12px';
    tunBox.style.borderRadius = '8px';
    tunBox.style.background = lc.isolated ? 'var(--signal-ok-bg)' : 'var(--signal-warn-bg)';
    tunBox.style.border = '1px solid var(--border-hairline)';
    const tunLbl = document.createElement('div');
    tunLbl.className = 'spec-label';
    tunLbl.textContent = '4G Brave Tunnel IP';
    const tunVal = document.createElement('div');
    tunVal.style.fontFamily = 'var(--font-mono)';
    tunVal.style.fontWeight = '700';
    tunVal.style.fontSize = '15px';
    tunVal.style.marginTop = '2px';
    tunVal.textContent = lc.tunnel_ip || 'Not reachable';
    const tunSub = document.createElement('div');
    tunSub.style.fontSize = '12px';
    tunSub.style.color = 'var(--ink-secondary)';
    tunSub.style.marginTop = '2px';
    tunSub.textContent = [lc.carrier, lc.city].filter(Boolean).join(' · ') || 'Carrier / city pending';
    tunBox.append(tunLbl, tunVal, tunSub);

    grid.append(homeBox, tunBox);
    box.appendChild(grid);

    if (lc.message) {
      const msg = document.createElement('div');
      msg.style.marginTop = '8px';
      msg.style.fontSize = '13px';
      msg.style.color = 'var(--ink-secondary)';
      msg.textContent = lc.message;
      box.appendChild(msg);
    }
  }

  function renderB0PhoneGuides(setup) {
    const wrap = document.getElementById('b0-phone-guides');
    if (!wrap) return;
    wrap.replaceChildren();

    const guides = Array.isArray(setup?.phone_guides) ? setup.phone_guides : [];
    if (!guides.length) {
      const empty = document.createElement('div');
      empty.style.fontSize = '13px';
      empty.style.color = 'var(--ink-muted)';
      empty.textContent = 'No extra phone instructions required for this device.';
      wrap.appendChild(empty);
      return;
    }

    for (const g of guides) {
      const card = document.createElement('div');
      card.className = 'peek-card';
      card.style.padding = '12px 14px';

      const title = document.createElement('div');
      title.className = 'peek-card-title';
      title.style.color = 'var(--ink-primary)';
      title.textContent = g.title || 'Step';
      card.appendChild(title);

      if (g.detail) {
        const detail = document.createElement('div');
        detail.className = 'peek-card-why';
        detail.style.fontSize = '13px';
        detail.textContent = g.detail;
        card.appendChild(detail);
      }

      if (g.command) {
        const cmdRow = document.createElement('div');
        cmdRow.style.display = 'flex';
        cmdRow.style.alignItems = 'center';
        cmdRow.style.gap = '8px';
        cmdRow.style.marginTop = '4px';

        const code = document.createElement('code');
        code.style.flex = '1 1 auto';
        code.style.padding = '6px 8px';
        code.style.borderRadius = '6px';
        code.style.background = 'var(--surface-inset)';
        code.style.border = '1px solid var(--border-hairline)';
        code.style.fontFamily = 'var(--font-mono)';
        code.style.fontSize = '12px';
        code.style.wordBreak = 'break-all';
        code.textContent = g.command;

        const copyBtn = document.createElement('button');
        copyBtn.type = 'button';
        copyBtn.className = 'btn btn-sm';
        copyBtn.textContent = 'Copy';
        copyBtn.addEventListener('click', async () => {
          try {
            await navigator.clipboard.writeText(g.command);
            notify('Command copied');
          } catch (_) {
            notify('Select and copy the command manually');
          }
        });

        cmdRow.append(code, copyBtn);
        card.appendChild(cmdRow);
      }
      wrap.appendChild(card);
    }
  }

  function renderB0Pages(setup) {
    const sel = document.getElementById('b0-fb-page');
    if (!sel || document.activeElement === sel) return;
    const pages = Array.isArray(setup?.pages) ? setup.pages : [];
    if (!pages.length) return;

    const currentVal = sel.value || 'sofia';
    sel.replaceChildren();
    for (const p of pages) {
      const opt = document.createElement('option');
      opt.value = p.page_key;
      const suffix = p.asset_id ? ` · ID ${p.asset_id}` : '';
      opt.textContent = `${p.page_name || p.page_key} (${p.page_key})${suffix}`;
      sel.appendChild(opt);
    }
    if ([...sel.options].some((o) => o.value === currentVal)) {
      sel.value = currentVal;
    }
  }

  function renderB0FinalSummary(setup) {
    const wrap = document.getElementById('b0-final-summary');
    if (!wrap) return;
    wrap.replaceChildren();

    const steps = setup?.steps || {};
    const defs = [
      { key: 'tunnel', title: '1. 4G Phone Tunnel' },
      { key: 'facebook', title: '2. Facebook Account' },
      { key: 'flow', title: '3. Google Flow & Real Jar' },
      { key: 'ready', title: '4. 24/7 Activation' },
    ];

    for (const d of defs) {
      const st = steps[d.key] || {};
      const ok = Boolean(st.ok);
      const item = document.createElement('article');
      item.className = 'peek-card';
      item.style.padding = '12px 14px';

      const top = document.createElement('div');
      top.className = 'peek-card-top';

      const title = document.createElement('span');
      title.className = 'peek-card-title';
      title.textContent = d.title;

      const chip = document.createElement('span');
      chip.className = `state-chip ${ok ? 'ok' : 'warn'}`;
      chip.textContent = st.label || (ok ? 'Ready' : 'Pending');

      top.append(title, chip);
      item.appendChild(top);

      const detail = document.createElement('p');
      detail.className = 'peek-card-why';
      detail.textContent = st.detail || (ok ? 'Verified and ready.' : 'Waiting for completion.');
      item.appendChild(detail);

      wrap.appendChild(item);
    }
  }

  function renderSetupWizard(setup, forceSync = false) {
    if (!setup) return;
    latestSetup = setup;

    const passed = Number(setup.steps_passed ?? 0);
    const total = Number(setup.steps_total ?? 4);
    const steps = setup.steps || {};
    const readyOk = Boolean(steps.ready?.ok) && passed >= total;
    const lcLevel = setup.tunnel?.last_check?.level;
    const heroLevel = readyOk ? 'ok' : (lcLevel === 'fault' ? 'fault' : 'warn');

    const hero = document.getElementById('b0-hero');
    if (hero) hero.className = `peek-hero ${heroLevel}`;

    const badge = document.getElementById('b0-progress-badge');
    if (badge) {
      badge.className = `status-badge ${heroLevel}`;
      badge.textContent = `${passed} / ${total} Ready`;
    }

    const plat = document.getElementById('b0-platform-label');
    if (plat) {
      plat.className = 'state-chip';
      plat.textContent = setup.platform?.os_label || (setup.platform?.is_pc ? 'Windows PC' : 'Android Phone');
    }

    document.querySelectorAll('[data-block="0"] .block-pill').forEach((pill) => {
      pill.textContent = readyOk ? 'Ready' : `${passed}/${total}`;
    });

    const s1Chip = document.getElementById('b0-s1-chip');
    if (s1Chip) {
      const s1Ok = Boolean(steps.tunnel?.ok);
      const s1Level = s1Ok ? 'ok' : (lcLevel === 'fault' ? 'fault' : 'warn');
      s1Chip.className = `state-chip ${s1Level}`;
      s1Chip.textContent = steps.tunnel?.label || (s1Ok ? 'Isolated' : 'Needs Setup');
    }

    const s2Chip = document.getElementById('b0-s2-chip');
    if (s2Chip) {
      const s2Ok = Boolean(steps.facebook?.ok);
      s2Chip.className = `state-chip ${s2Ok ? 'ok' : 'warn'}`;
      s2Chip.textContent = steps.facebook?.label || (s2Ok ? 'Connected' : 'Pending');
    }

    const s3Chip = document.getElementById('b0-s3-chip');
    if (s3Chip) {
      const s3Ok = Boolean(steps.flow?.ok);
      s3Chip.className = `state-chip ${s3Ok ? 'ok' : 'warn'}`;
      s3Chip.textContent = steps.flow?.label || (s3Ok ? 'Locked' : 'Pending');
    }

    const s4Chip = document.getElementById('b0-s4-chip');
    if (s4Chip) {
      const s4Ok = Boolean(steps.ready?.ok);
      s4Chip.className = `state-chip ${s4Ok ? 'ok' : 'warn'}`;
      s4Chip.textContent = steps.ready?.label || (s4Ok ? '24/7 Active' : 'Waiting');
    }

    syncB0TunnelFields(setup, forceSync);
    renderB0IpReadout(setup);
    renderB0PhoneGuides(setup);
    renderB0Pages(setup);
    renderB0FinalSummary(setup);

    const fbMsg = document.getElementById('b0-fb-msg');
    if (fbMsg) fbMsg.textContent = b0FbActionMsg || steps.facebook?.detail || 'Waiting for Facebook Page verification...';

    const flowMsg = document.getElementById('b0-flow-msg');
    if (flowMsg) flowMsg.textContent = b0FlowActionMsg || steps.flow?.detail || 'Waiting for Google Flow & jar verification...';

    const actMsg = document.getElementById('b0-activate-msg');
    if (actMsg) actMsg.textContent = b0ActivateActionMsg || steps.ready?.detail || 'Complete Steps 1–3 above, then press Activate Node 24/7.';
  }

  async function refreshSetupWizard(silent = true, forceSync = false) {
    return runWithInFlight('b0', async () => {
      try {
        const setup = await api('GET', 'api/v1/setup/status');
        renderSetupWizard(setup, forceSync);
        if (!silent) notify('Quick Setup status refreshed');
      } catch (err) {
        if (err.message !== 'AUTH_REQUIRED' && !silent) notify(`Setup status error: ${err.message}`);
      }
    });
  }

  function readB0TunnelPayload() {
    const portNum = Number(document.getElementById('b0-tun-port')?.value || 10808);
    return {
      enabled: Boolean(document.getElementById('b0-tun-enabled')?.checked),
      mode: document.getElementById('b0-tun-mode')?.value || 'socks5_proxy',
      phone_transport: document.getElementById('b0-tun-transport')?.value || 'tailscale',
      proxy_host: (document.getElementById('b0-tun-host')?.value || '').trim(),
      proxy_port: Number.isFinite(portNum) && portNum > 0 ? portNum : 10808,
      fail_closed: document.getElementById('b0-tun-fail-closed')?.checked !== false,
    };
  }

  for (const id of ['b0-tun-enabled', 'b0-tun-fail-closed', 'b0-tun-mode', 'b0-tun-transport', 'b0-tun-host', 'b0-tun-port']) {
    const el = document.getElementById(id);
    el?.addEventListener('change', () => {
      b0TunnelDirty = true;
      if (id === 'b0-tun-transport') {
        const hostEl = document.getElementById('b0-tun-host');
        if (hostEl) {
          hostEl.placeholder = el.value === 'usb_adb' ? '127.0.0.1 (USB ADB)' : '100.x.x.x (Phone Tailscale IP)';
          if (el.value === 'usb_adb' && (!hostEl.value.trim() || hostEl.value.trim().startsWith('100.'))) {
            hostEl.value = '127.0.0.1';
          }
        }
      }
    });
    if (el?.tagName === 'INPUT' && el.type !== 'checkbox') {
      el.addEventListener('input', () => { b0TunnelDirty = true; });
    }
  }

  document.getElementById('b0-refresh-btn')?.addEventListener('click', () => refreshSetupWizard(false, true));

  document.getElementById('b0-btn-save-tun')?.addEventListener('click', async (e) => {
    const btn = e.currentTarget;
    btn.disabled = true;
    try {
      const res = await api('POST', 'api/v1/setup/tunnel-config', readB0TunnelPayload());
      b0TunnelDirty = false;
      renderSetupWizard(res.setup, true);
      notify(res.result?.message || (res.result?.ok === false ? res.result?.error : '4G tunnel settings saved'));
    } catch (err) {
      if (err.message !== 'AUTH_REQUIRED') notify(`Save tunnel error: ${err.message}`);
    } finally {
      btn.disabled = false;
    }
  });

  document.getElementById('b0-btn-test-tun')?.addEventListener('click', async (e) => {
    const btn = e.currentTarget;
    btn.disabled = true;
    try {
      if (b0TunnelDirty) {
        const saved = await api('POST', 'api/v1/setup/tunnel-config', readB0TunnelPayload());
        b0TunnelDirty = false;
        if (saved?.setup) renderSetupWizard(saved.setup, true);
      }
      const res = await api('POST', 'api/v1/setup/test-tunnel', {});
      renderSetupWizard(res.setup, true);
      notify(res.result?.message || res.result?.badge || res.result?.error || '4G IP leak check completed');
    } catch (err) {
      if (err.message !== 'AUTH_REQUIRED') notify(`IP leak check error: ${err.message}`);
    } finally {
      btn.disabled = false;
    }
  });

  document.getElementById('b0-btn-open-fb')?.addEventListener('click', async (e) => {
    const btn = e.currentTarget;
    btn.disabled = true;
    try {
      const res = await api('POST', 'api/v1/setup/open-browser', { target: 'facebook' });
      b0FbActionMsg = res.result?.message || res.result?.error || 'Opened Facebook in 4G Brave — sign in and open your Page in Business Suite.';
      renderSetupWizard(res.setup);
      notify(b0FbActionMsg);
    } catch (err) {
      if (err.message !== 'AUTH_REQUIRED') notify(`Open Facebook error: ${err.message}`);
    } finally {
      btn.disabled = false;
    }
  });

  document.getElementById('b0-btn-verify-fb')?.addEventListener('click', async (e) => {
    const btn = e.currentTarget;
    btn.disabled = true;
    try {
      const page_key = document.getElementById('b0-fb-page')?.value || 'sofia';
      const res = await api('POST', 'api/v1/setup/verify-facebook', { page_key });
      b0FbActionMsg = res.result?.message || res.result?.error || (res.result?.ok ? 'Facebook Page verified!' : 'Could not verify Facebook Page yet.');
      renderSetupWizard(res.setup);
      notify(b0FbActionMsg);
    } catch (err) {
      if (err.message !== 'AUTH_REQUIRED') notify(`Verify Facebook error: ${err.message}`);
    } finally {
      btn.disabled = false;
    }
  });

  document.getElementById('b0-btn-open-flow')?.addEventListener('click', async (e) => {
    const btn = e.currentTarget;
    btn.disabled = true;
    try {
      const res = await api('POST', 'api/v1/setup/open-browser', { target: 'flow' });
      b0FlowActionMsg = res.result?.message || res.result?.error || 'Opened Google Flow in Chrome — sign into Google.';
      renderSetupWizard(res.setup);
      notify(b0FlowActionMsg);
    } catch (err) {
      if (err.message !== 'AUTH_REQUIRED') notify(`Open Google Flow error: ${err.message}`);
    } finally {
      btn.disabled = false;
    }
  });

  document.getElementById('b0-btn-verify-flow')?.addEventListener('click', async (e) => {
    const btn = e.currentTarget;
    btn.disabled = true;
    try {
      const res = await api('POST', 'api/v1/setup/verify-flow', {});
      b0FlowActionMsg = res.result?.message || res.result?.error || (res.result?.ok ? 'Google Flow & real Rootation jar locked!' : 'Google Flow verification needs attention.');
      renderSetupWizard(res.setup);
      notify(b0FlowActionMsg);
    } catch (err) {
      if (err.message !== 'AUTH_REQUIRED') notify(`Verify Flow error: ${err.message}`);
    } finally {
      btn.disabled = false;
    }
  });

  document.getElementById('b0-btn-activate')?.addEventListener('click', async (e) => {
    const btn = e.currentTarget;
    btn.disabled = true;
    try {
      const res = await api('POST', 'api/v1/setup/activate', {});
      b0ActivateActionMsg = res.result?.message || res.result?.error || (res.result?.ok ? 'Node 24/7 activated!' : 'Check pending steps above before activating.');
      renderSetupWizard(res.setup);
      notify(b0ActivateActionMsg);
    } catch (err) {
      if (err.message !== 'AUTH_REQUIRED') notify(`Activate error: ${err.message}`);
    } finally {
      btn.disabled = false;
    }
  });

  // ---- BLOCK 13: PROFILES & ASSETS HUB ----
  function normalizeHealthChecks(checks) {
    if (Array.isArray(checks)) {
      return checks.map((c) => ({
        label: String(c.label || c.name || c.key || 'Check'),
        ok: Boolean(c.ok ?? c.passed ?? c.ready),
      }));
    }
    if (checks && typeof checks === 'object') {
      const labelMap = {
        fb_page_id: 'FB Page ID',
        page_id: 'FB Page ID',
        asset_id: 'FB Page ID',
        bio_link_150: '150% Bio Link',
        bio_link: '150% Bio Link',
        bio_150: '150% Bio Link',
        persona_ref: 'Persona Ref',
        persona: 'Persona Ref',
        cta_master: 'CTA Master',
      };
      return Object.entries(checks).map(([k, v]) => ({
        label: labelMap[k] || k.replace(/_/g, ' '),
        ok: Boolean(typeof v === 'object' && v !== null ? (v.ok ?? v.ready ?? v.passed) : v),
      }));
    }
    return [];
  }

  function buildCapBar(title, cur, max, dayCur, dayMax) {
    const safeHr = Number(cur || 0);
    const safeHrMax = Math.max(1, Number(max || 1));
    const safeDay = Number(dayCur || 0);
    const safeDayMax = Math.max(1, Number(dayMax || 1));
    const pct = Math.min(100, Math.round((safeDay / safeDayMax) * 100));
    const lvl = pct >= 90 ? 'fault' : pct >= 70 ? 'warn' : '';
    return safeEl(
      'div',
      { className: 'cap-box' },
      safeEl(
        'div',
        { className: 'cap-top' },
        safeEl('span', { textContent: title }),
        safeEl('span', { className: 'mono', textContent: `Today: ${safeDay}/${safeDayMax}` })
      ),
      safeEl(
        'div',
        { className: 'meter-track' },
        safeEl('div', { className: `meter-fill ${lvl}`.trim(), style: { width: `${Math.max(4, pct)}%` } })
      ),
      safeEl('span', { className: 'cap-sub', textContent: `Pace: ${safeHr}/${safeHrMax}/hr` })
    );
  }

  function buildAssetThumb(label, url) {
    const safeUrl = safeAssetUrl(url);
    if (!safeUrl) return null;
    const img = safeEl('img', {
      className: 'asset-thumb-img',
      width: 44,
      height: 44,
      loading: 'lazy',
      alt: label,
      src: safeUrl,
    });
    const box = safeEl(
      'div',
      { className: 'asset-thumb-box' },
      img,
      safeEl('span', { className: 'asset-thumb-label', textContent: label })
    );
    img.addEventListener('error', () => { img.hidden = true; });
    return box;
  }

  function renderProfilesOverview(data) {
    latestProfilesOverview = data;
    updateCharBarUI();
    renderBlock1FleetStrip();

    const profiles = data?.profiles || [];
    const summary = data?.summary || {};
    const activeCount = summary.active_profiles ?? profiles.filter((p) => p.enabled).length;
    const totalReels = summary.total_ready_reels ?? profiles.reduce((acc, p) => acc + Number(p.metrics?.ready_reels_count ?? p.reels?.length ?? 0), 0);
    const totalSched = summary.total_scheduled ?? profiles.reduce((acc, p) => acc + Number(p.metrics?.scheduled_count ?? p.scheduled_items?.length ?? 0), 0);
    const totalDms = summary.dms_today ?? profiles.reduce((acc, p) => acc + Number(p.metrics?.dms_day ?? 0), 0);
    const totalC2dms = summary.c2dms_today ?? profiles.reduce((acc, p) => acc + Number(p.metrics?.c2dm_day ?? 0), 0);

    const setTxt = (id, val) => { const n = document.getElementById(id); if (n) n.textContent = String(val); };
    const nodes = Array.isArray(data?.nodes) ? data.nodes : [];
    const nodesOnline = summary.nodes_online ?? nodes.filter((n) => n.ok).length;
    const nodesTotal = summary.nodes_total ?? (nodes.length || 1);
    setTxt('b13-sum-nodes', `${nodesOnline} / ${nodesTotal}`);
    setTxt('b13-sum-active', `${activeCount} / ${profiles.length || 0}`);
    setTxt('b13-sum-reels', totalReels);
    setTxt('b13-sum-scheduled', totalSched);
    setTxt('b13-sum-dms', totalDms);
    setTxt('b13-sum-c2dms', totalC2dms);
    setTxt('b13-nav-pill', `${activeCount} On`);

    const nodesStrip = document.getElementById('b13-nodes-strip');
    if (nodesStrip) {
      nodesStrip.replaceChildren(
        ...nodes.map((n) => {
          const lbl = `${n.ok ? '●' : '○'} ${n.node_label || n.node_id || 'Phone'} (${Number(n.profiles_count ?? 0)} profiles)`;
          if (n.public_url && !n.is_local) {
            return safeEl('a', {
              className: `state-chip ${n.ok ? 'ok' : 'fault'}`.trim(),
              href: n.public_url,
              target: '_blank',
              rel: 'noopener noreferrer',
              style: { textDecoration: 'none' },
              textContent: `${lbl} ↗`,
            });
          }
          return safeEl('span', {
            className: `state-chip ${n.ok ? 'ok' : 'fault'}`.trim(),
            textContent: lbl,
          });
        })
      );
    }

    const grid = document.getElementById('b13-profiles-grid');
    if (!grid || hasActiveFormFocus(grid)) return;
    grid.replaceChildren();

    if (!profiles.length) {
      grid.appendChild(safeEl('p', {
        style: { margin: '0', fontSize: '14px', color: 'var(--ink-muted)' },
        textContent: 'No character profiles returned by /api/v1/profiles/overview yet.',
      }));
      return;
    }

    const ordered = activeCharacter === 'all'
      ? profiles
      : [...profiles].sort((a, b) => (a.page_key === activeCharacter ? -1 : b.page_key === activeCharacter ? 1 : 0));

    for (const p of ordered) {
      const pk = String(p.page_key || 'sofia').toLowerCase();
      const accent = String(p.accent || PERSONA_META[pk]?.accent || 'sofia').toLowerCase();
      const isMatch = activeCharacter !== 'all' && pk === activeCharacter;
      const isDim = activeCharacter !== 'all' && pk !== activeCharacter;
      const initials = String(p.page_name || pk).split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0].toUpperCase()).join('') || 'SN';

      // Portrait (64x64 circular + initials fallback)
      const avatarWrap = safeEl(
        'div',
        { className: 'profile-avatar-wrap' },
        safeEl('span', { className: 'profile-avatar-fallback', textContent: initials })
      );
      const portraitSrc = safeAssetUrl(p.avatar_url || p.persona_url);
      if (portraitSrc) {
        const avatarImg = safeEl('img', {
          className: 'profile-avatar-img',
          width: 64,
          height: 64,
          loading: 'lazy',
          alt: `${p.page_name || pk} portrait`,
          src: portraitSrc,
        });
        avatarImg.addEventListener('error', () => { avatarImg.hidden = true; });
        avatarWrap.appendChild(avatarImg);
      }

      // Active/Paused toggle button
      const toggleBtn = safeEl('button', {
        type: 'button',
        className: `btn btn-sm ${p.enabled ? 'btn-primary' : ''}`.trim(),
        textContent: p.enabled ? 'Active' : 'Paused',
      });
      toggleBtn.addEventListener('click', async () => {
        toggleBtn.disabled = true;
        try {
          const updPayload = { page_key: pk, enabled: !p.enabled };
          if (p.is_remote && p.peer_endpoint) updPayload.peer_endpoint = p.peer_endpoint;
          const res = await api('POST', 'api/v1/pages/update', updPayload);
          if (res.result?.ok) {
            if (res.block9 && latestBlock9) renderBlock9(res.block9);
            await refreshProfilesOverview(true);
            notify(`${p.page_name}: ${!p.enabled ? 'ACTIVE' : 'PAUSED'}`);
          } else {
            notify(res.result?.error || 'Could not update profile state');
          }
        } catch (err) {
          if (err.message !== 'AUTH_REQUIRED') notify(`Profile toggle error: ${err.message}`);
        } finally {
          toggleBtn.disabled = false;
        }
      });

      const modeLabel = p.mode === 'crazy_lab' ? 'Crazy Lab' : 'Exploit';
      const lim = p.limits || {};
      const effReelCap = Number(lim.daily_reel_cap ?? p.daily_reel_cap ?? 2);
      const rampLbl = String(lim.ramp_label || p.ramp_label || (pk === 'lupita' ? 'Warmup D1-4 -> 4/day' : '')).trim();
      const capChipTxt = rampLbl ? `${effReelCap}/day · ${rampLbl}` : `${effReelCap}/day`;
      const nodeLabelTxt = String(p.node_label || '').trim();
      const headChips = [
        safeEl('span', { className: `state-chip ${p.mode === 'crazy_lab' ? 'warn' : 'ok'}`, textContent: modeLabel }),
        safeEl('span', { className: 'state-chip ok', textContent: capChipTxt }),
        safeEl('span', { className: 'state-chip', textContent: `${p.metrics?.bio_clicks ?? 0} Bio clicks` }),
      ];
      if (nodeLabelTxt) {
        headChips.unshift(safeEl('span', {
          className: `state-chip ${p.is_remote ? 'warn' : 'ok'}`.trim(),
          textContent: nodeLabelTxt,
        }));
      }
      const head = safeEl(
        'div',
        { className: 'profile-head' },
        avatarWrap,
        safeEl(
          'div',
          { className: 'profile-title-col' },
          safeEl('h2', { className: 'profile-name', textContent: p.page_name || pk }),
          safeEl('div', { className: 'profile-chips-row' }, ...headChips)
        ),
        toggleBtn
      );

      // Health Progress Gauge + inline checks
      const hlth = p.health || {};
      const hScore = Math.max(0, Math.min(100, Number(hlth.score ?? 0)));
      const hLvl = hlth.level === 'fault' ? 'fault' : hlth.level === 'warn' ? 'warn' : 'ok';
      const checks = normalizeHealthChecks(hlth.checks);
      const checksRow = safeEl('div', { className: 'profile-checks' });
      for (const chk of checks) {
        checksRow.appendChild(safeEl('span', {
          className: `state-chip ${chk.ok ? 'ok' : 'warn'}`,
          textContent: `${chk.ok ? '✓' : '!'} ${chk.label}`,
        }));
      }

      const healthBox = safeEl(
        'div',
        { className: 'profile-health-box' },
        safeEl(
          'div',
          { className: 'profile-health-head' },
          safeEl('span', { textContent: `Health: ${hlth.label || (hLvl === 'ok' ? 'Ready' : 'Needs Check')}` }),
          safeEl('span', { className: 'mono', textContent: `${hScore}%` })
        ),
        safeEl(
          'div',
          { className: 'meter-track' },
          safeEl('div', { className: `meter-fill ${hLvl === 'ok' ? '' : hLvl}`.trim(), style: { width: `${Math.max(4, hScore)}%` } })
        ),
        checksRow
      );

      // Per-Account Live Performance Strip (Meta 28d + Amazon Lens + Strategy)
      const m = p.metrics || {};
      const perfStrip = safeEl(
        'div',
        {
          style: {
            display: 'flex',
            flexWrap: 'wrap',
            gap: '6px',
            padding: '8px 10px',
            borderRadius: '8px',
            border: '1px solid var(--border)',
            background: 'var(--bg-subtle, rgba(255,255,255,0.02))',
            fontSize: '12px',
          },
        },
        safeEl('span', { className: 'state-chip ok', textContent: `Views: ${m.meta_views_raw || '0'}` }),
        safeEl('span', { className: 'state-chip', textContent: `3s Hold: ${m.meta_hold_3s_pct != null ? `${m.meta_hold_3s_pct}%` : '—'}` }),
        safeEl('span', { className: 'state-chip', textContent: `+${m.meta_net_follows ?? 0} fol` }),
        safeEl('span', { className: `state-chip ${(m.meta_response_rate_pct ?? 100) < 50 ? 'warn' : 'ok'}`, textContent: `Resp: ${m.meta_response_rate_pct != null ? `${m.meta_response_rate_pct}%` : '—'}` }),
        safeEl('span', { className: `state-chip ${(m.lens_sales_usd || 0) > 0 ? 'ok' : ''}`.trim(), textContent: `Lens: $${Number(m.lens_sales_usd || 0).toFixed(2)} (${m.lens_orders ?? 0} ord · ${m.lens_atc ?? 0} ATC)` })
      );

      // 4 Accurate Anti-Ban Capacity Bars (DMs, C2DMs, Public Comments, Reels Published)
      const dmMaxHr = m.dms_max_hr || lim.dm_hr_cap || 12;
      const dmMaxDay = m.dms_max_day || lim.dm_day_cap || 100;
      const c2MaxHr = m.c2dm_max_hr || lim.c2dm_hr_cap || 6;
      const c2MaxDay = m.c2dm_max_day || lim.c2dm_day_cap || 60;
      const pubMaxHr = m.public_max_hr || lim.public_hr_cap || 15;
      const pubMaxDay = m.public_max_day || lim.public_day_cap || 120;
      const reelMaxDay = m.pub_max_day || lim.daily_reel_cap || p.daily_reel_cap || 2;
      const capsGrid = safeEl(
        'div',
        { className: 'profile-caps' },
        buildCapBar('DMs/hr', m.dms_hr, dmMaxHr, m.dms_day, dmMaxDay),
        buildCapBar('C2DMs/hr', m.c2dm_hr, c2MaxHr, m.c2dm_day, c2MaxDay),
        buildCapBar('Public/hr', m.public_hr ?? 0, pubMaxHr, m.public_day ?? 0, pubMaxDay),
        buildCapBar('Reels/day', m.pub_day ?? 0, reelMaxDay, m.pub_day ?? 0, reelMaxDay)
      );
      if (lim && (lim.ramp_label || lim.ramp_stage)) {
        perfStrip.appendChild(safeEl('span', { className: 'state-chip ok', textContent: `Ramp: ${lim.ramp_label || lim.ramp_stage}` }));
        perfStrip.appendChild(safeEl('span', { className: 'state-chip', textContent: `Reels/day: ${reelMaxDay} · Takes: ${lim.takes_per_reel ?? 3}` }));
        perfStrip.appendChild(safeEl('span', { className: 'state-chip', textContent: `DMs ${dmMaxHr}/h (${dmMaxDay}/d) · C2DM ${c2MaxHr}/h (${c2MaxDay}/d)` }));
      }

      // Assets Visual Strip
      const assetsStrip = safeEl('div', { className: 'assets-strip' });
      const personaThumb = buildAssetThumb('Persona Ref', p.persona_url || p.assets?.persona_url);
      const jarThumb = buildAssetThumb('Official Jar', p.jar_url || p.assets?.jar_url);
      const coverThumb = buildAssetThumb('Cover', p.cover_url || p.assets?.cover_url);
      if (personaThumb) assetsStrip.appendChild(personaThumb);
      if (jarThumb) assetsStrip.appendChild(jarThumb);
      if (coverThumb) assetsStrip.appendChild(coverThumb);
      const ctaReady = Boolean(p.assets?.cta_master_ready ?? p.assets?.cta_master_ok ?? p.assets?.cta_master);
      assetsStrip.appendChild(safeEl('span', {
        className: `state-chip ${ctaReady ? 'ok' : 'warn'}`,
        textContent: ctaReady ? '✓ CTA Master Locked' : 'CTA Master Check',
      }));

      // Exclusive Character Reels Strip
      const reelsStrip = safeEl('div', { className: 'profile-reels-strip' });
      const pReels = p.reels || [];
      if (!pReels.length) {
        reelsStrip.appendChild(safeEl('p', {
          style: { margin: '0', fontSize: '12.5px', color: 'var(--ink-muted)', gridColumn: '1 / -1' },
          textContent: `No Ready Reels for ${p.page_name || pk} yet.`,
        }));
      } else {
        for (const r of pReels.slice(0, 6)) {
          const rName = r.name || r.filename || '';
          const thumbSrc = safeAssetUrl(r.thumb_url) || thumbUrlForFile(rName);
          const thumbImg = safeEl('img', {
            className: 'profile-reel-thumb',
            width: 112,
            height: 199,
            loading: 'lazy',
            alt: `${rName} preview`,
            src: thumbSrc,
          });
          thumbImg.addEventListener('error', () => { thumbImg.style.opacity = '0.3'; });
          const isSched = Boolean(r.scheduled || (p.scheduled_items || []).some((s) => s.filename === rName));
          const reelBtn = safeEl(
            'button',
            { type: 'button', className: 'profile-reel-mini', title: `Watch ${rName}` },
            thumbImg,
            safeEl(
              'div',
              { className: 'profile-reel-meta' },
              safeEl('span', { className: 'profile-reel-name', textContent: rName.replace(/\.mp4$/i, '') }),
              safeEl('span', { className: 'mono', style: { fontSize: '12px', color: 'var(--ink-muted)' }, textContent: `${r.duration_sec ?? '?'}s · ${r.size_mb ?? '?'} MB` }),
              isSched ? safeEl('span', { className: 'state-chip ok', textContent: 'Scheduled' }) : null
            )
          );
          reelBtn.addEventListener('click', () => { if (rName) openReelPlayer(rName); });
          reelsStrip.appendChild(reelBtn);
        }
      }

      // Quick Action Buttons
      const shortName = PERSONA_META[pk]?.label || (p.page_name || pk).split(' ')[0];
      const filterBtn = safeEl('button', {
        type: 'button',
        className: `btn btn-sm ${isMatch ? 'btn-primary' : ''}`.trim(),
        textContent: isMatch ? `Filtered: ${shortName}` : `Filter Dashboard to ${shortName}`,
      });
      filterBtn.addEventListener('click', () => setActiveCharacter(isMatch ? 'all' : pk));

      const inspectBtn = safeEl('button', {
        type: 'button',
        className: 'btn btn-sm btn-primary',
        dataset: { openProfile: pk },
        textContent: 'Inspect Videos & Comments →',
      });
      inspectBtn.addEventListener('click', () => openProfileDeepDive(pk, { peerEndpoint: p.peer_endpoint || '' }));

      let actionsRow;
      if (p.is_remote && p.public_url) {
        const openRemoteBtn = safeEl('a', {
          className: 'btn btn-sm',
          href: p.public_url,
          target: '_blank',
          rel: 'noopener noreferrer',
          style: { textDecoration: 'none' },
          textContent: `Open ${p.node_label || 'Phone #2'} ↗`,
        });
        actionsRow = safeEl('div', { className: 'profile-actions' }, inspectBtn, openRemoteBtn);
      } else {
        const b6Btn = safeEl('button', { type: 'button', className: 'btn btn-sm', textContent: 'Go to Block 6' });
        b6Btn.addEventListener('click', () => { setActiveCharacter(pk); setBlock(6); });

        const b7Btn = safeEl('button', { type: 'button', className: 'btn btn-sm', textContent: 'Go to Block 7' });
        b7Btn.addEventListener('click', () => { setActiveCharacter(pk); setBlock(7); });

        actionsRow = safeEl('div', { className: 'profile-actions' }, inspectBtn, filterBtn, b6Btn, b7Btn);
      }

      // Native <details> disclosure for secondary raw paths & voice notes
      const rawAssetsText = p.assets ? JSON.stringify(p.assets) : '—';
      const detailsBody = safeEl(
        'div',
        { className: 'profile-details-body' },
        safeEl('div', {}, safeEl('strong', { textContent: 'Audience: ' }), p.audience || '—'),
        safeEl('div', {}, safeEl('strong', { textContent: 'Voice Style: ' }), p.voice_style || '—'),
        safeEl('div', { className: 'mono' }, safeEl('strong', { textContent: 'FB Page ID / Asset ID: ' }), `${p.page_id || '—'} / ${p.asset_id || 'not set'}`),
        safeEl('div', { className: 'mono' }, safeEl('strong', { textContent: '150% Bio Link: ' }), `${p.bio_link || '—'}${p.bio_slug ? ` (${p.bio_slug})` : ''}`),
        safeEl('div', { className: 'mono' }, safeEl('strong', { textContent: 'Assets: ' }), rawAssetsText)
      );
      if (!p.asset_id) {
        const aidInp = safeEl('input', {
          type: 'text',
          className: 'auth-input',
          style: { margin: '0', flex: '1', fontFamily: 'var(--font-mono)', fontSize: '12px', padding: '6px 8px' },
          placeholder: 'Paste Facebook Business Suite asset_id...',
        });
        const aidSave = safeEl('button', { type: 'button', className: 'btn btn-sm btn-primary', textContent: 'Save & Activate' });
        aidSave.addEventListener('click', () => {
          const aid = aidInp.value.trim();
          if (!aid) return notify('Enter numeric asset_id first');
          withBtnLock(aidSave, async () => {
            try {
              const aidPayload = { page_key: pk, asset_id: aid, enabled: true };
              if (p.is_remote && p.peer_endpoint) aidPayload.peer_endpoint = p.peer_endpoint;
              const res = await api('POST', 'api/v1/pages/update', aidPayload);
              if (res.result?.ok) {
                await refreshProfilesOverview(true);
                notify(`${p.page_name} activated!`);
              } else {
                notify(res.result?.error || 'Invalid asset_id');
              }
            } catch (err) {
              if (err.message !== 'AUTH_REQUIRED') notify(`Update error: ${err.message}`);
            }
          });
        });
        detailsBody.appendChild(safeEl('div', { style: { display: 'flex', gap: '6px', marginTop: '4px' } }, aidInp, aidSave));
      }

      const detailsEl = safeEl(
        'details',
        { className: 'profile-details' },
        safeEl('summary', { textContent: 'Voice Style, Audience & Raw Asset Paths' }),
        detailsBody
      );

      const card = safeEl(
        'article',
        {
          className: `profile-card profile-card--${accent}${isMatch ? ' char-card-highlight' : ''}${isDim ? ' char-card-dim' : ''}`,
          dataset: { charCard: pk },
        },
        head,
        healthBox,
        perfStrip,
        capsGrid,
        safeEl('div', {}, safeEl('p', { className: 'profile-section-label', textContent: 'Locked Ingredients & Assets' }), assetsStrip),
        safeEl('div', {}, safeEl('p', { className: 'profile-section-label', textContent: `Exclusive Ready Reels (${pReels.length})` }), reelsStrip),
        actionsRow,
        detailsEl
      );
      grid.appendChild(card);
    }
  }

  async function refreshProfilesOverview(silent = true) {
    if (profilesOverviewInFlight) return;
    profilesOverviewInFlight = true;
    try {
      const data = await api('GET', 'api/v1/profiles/overview');
      renderProfilesOverview(data);
      if (!silent) notify('Profiles & Assets refreshed');
    } catch (err) {
      if (err.message !== 'AUTH_REQUIRED' && !silent) notify(`Profiles Hub error: ${err.message}`);
    } finally {
      profilesOverviewInFlight = false;
    }
  }

  document.getElementById('b13-btn-refresh')?.addEventListener('click', () => refreshProfilesOverview(false));

  // ---- WORKSTREAM 4: PROFILE VIDEO DEEP-DIVE & INLINE PAGE MANAGER (BLOCK 13) ----
  function renderProfileDeepDive() {
    const wrap = document.getElementById('b13-profile-deepdive');
    if (!wrap) return;
    const data = profileDeepDiveState.data;
    const pk = profileDeepDiveState.pageKey;
    if (!data) return;

    const prof = data.profile || {};
    const kpis = data.kpis || {};
    const videosRaw = Array.isArray(data.videos) ? data.videos : [];
    const avgViews = Number(kpis.avg_views || (videosRaw.length ? videosRaw.reduce((a, v) => a + Number(v.views || 0), 0) / videosRaw.length : 0)) || 0;

    const hdr = document.getElementById('b13-dd-header');
    if (hdr) {
      hdr.replaceChildren(
        safeEl('div', { style: { display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' } },
          createPersonaBadge(pk),
          safeEl('strong', { style: { fontSize: '15px' }, textContent: prof.page_name || PERSONA_META[pk]?.fullName || pk }),
          prof.bio_link ? safeEl('span', { className: 'mono state-chip', textContent: prof.bio_link }) : null
        )
      );
    }

    const kpiEl = document.getElementById('b13-dd-kpis');
    if (kpiEl) {
      const kCards = [
        { label: 'Videos', val: String(kpis.total_videos ?? videosRaw.length) },
        { label: 'Total Views', val: Number(kpis.total_views || 0).toLocaleString() },
        { label: 'Avg / Video', val: Math.round(avgViews).toLocaleString() },
        { label: 'Comments', val: Number(kpis.total_comments || 0).toLocaleString() },
        { label: 'Est. Clicks', val: Number(kpis.est_clicks || 0).toLocaleString() },
        { label: 'Est. Revenue', val: `$${Number(kpis.est_revenue_usd || 0).toFixed(2)}` },
      ];
      kpiEl.replaceChildren(...kCards.map((kc) => safeEl('div', { className: 'kpi-mini' },
        safeEl('span', { className: 'kpi-mini-lbl', textContent: kc.label }),
        safeEl('strong', { className: 'mono', textContent: kc.val })
      )));
    }

    const sortBy = profileDeepDiveState.sortBy || 'views';
    const q = (profileDeepDiveState.search || '').trim().toLowerCase();
    const filtered = videosRaw.filter((v) => {
      if (!q) return true;
      const hay = `${v.title || ''} ${v.caption || ''} ${v.filename || ''} ${v.post_id || ''}`.toLowerCase();
      return hay.includes(q);
    }).slice().sort((a, b) => {
      if (sortBy === 'comments') return Number(b.comments_total ?? b.comments ?? 0) - Number(a.comments_total ?? a.comments ?? 0);
      if (sortBy === 'recent') return Number(b.published_ts || 0) - Number(a.published_ts || 0);
      if (sortBy === 'engagement') return Number(b.engagement_rate_pct || 0) - Number(a.engagement_rate_pct || 0);
      if (sortBy === 'revenue') return Number(b.est_revenue_usd || 0) - Number(a.est_revenue_usd || 0);
      return Number(b.views || 0) - Number(a.views || 0);
    });

    const listEl = document.getElementById('b13-dd-video-list');
    if (!listEl) return;
    listEl.replaceChildren();
    if (!filtered.length) {
      listEl.appendChild(safeEl('div', { className: 'eng-empty', textContent: q ? `No videos match "${q}".` : 'No videos recorded for this page yet.' }));
      return;
    }

    for (const v of filtered) {
      const views = Number(v.views || 0);
      const mult = avgViews > 0 ? (views / avgViews) : 1;
      const multLabel = `${mult.toFixed(1)}× avg`;
      const multCls = mult >= 1.5 ? 'ok' : mult < 0.6 ? 'warn' : '';
      const cMeta = Number(v.comments_total ?? v.comments ?? 0);
      const cRep = Number(v.comments_replied ?? 0);
      const cWait = Number(v.comments_waiting ?? 0);
      const cLock = Number(v.comments_locked ?? 0);

      const inspectBtn = safeEl('button', { type: 'button', className: 'btn btn-sm btn-primary', textContent: '▶ Inspect & Comments' });
      inspectBtn.addEventListener('click', () => openVideoDetailDialog(v, videosRaw, pk));

      const cloneBtn = safeEl('button', { type: 'button', className: 'btn btn-sm', textContent: '🧬 Clone 1→5' });
      cloneBtn.addEventListener('click', () => {
        selectBlock(6);
        const pageSel = document.getElementById('b6-clone-page');
        if (pageSel && Array.from(pageSel.options).some((o) => o.value === pk)) pageSel.value = pk;
        const srcSel = document.getElementById('b6-clone-source');
        const fname = v.filename || v.file || '';
        if (srcSel && fname && Array.from(srcSel.options).some((o) => o.value === fname)) srcSel.value = fname;
        const scriptEl = document.getElementById('b6-script-text');
        if (scriptEl && (v.caption || v.title)) scriptEl.value = v.caption || v.title;
        const h = document.getElementById('b6-cloner-heading');
        expandPanelFor(h);
        h?.scrollIntoView({ behavior: 'smooth', block: 'center' });
        notify(`Cloner pre-filled from ${prof.page_name || pk} video`);
      });

      const row = safeEl(
        'article',
        { className: 'dna-obj-item b13-video-row' },
        safeEl(
          'div',
          { className: 'dna-obj-top' },
          safeEl('div', { style: { minWidth: '0', flex: '1' } },
            safeEl('strong', { style: { fontSize: '13.5px', display: 'block' }, textContent: v.title || v.caption || v.filename || 'Untitled Video' }),
            safeEl('span', { className: 'mono', style: { fontSize: '11.5px', color: 'var(--ink-muted)' }, textContent: v.published || v.published_human || '—' })
          ),
          safeEl('div', { style: { display: 'flex', gap: '6px', flexWrap: 'wrap', alignItems: 'center' } },
            safeEl('span', { className: 'state-chip ok mono', textContent: `${views.toLocaleString()} views` }),
            safeEl('span', { className: `state-chip ${multCls}`.trim(), textContent: multLabel })
          )
        ),
        safeEl(
          'div',
          { className: 'mono', style: { fontSize: '12px', color: 'var(--ink-muted)', marginTop: '6px', display: 'flex', flexWrap: 'wrap', gap: '8px 12px' } },
          safeEl('span', { textContent: `Comments: ${cMeta} total (✅ ${cRep} / ⏳ ${cWait} / 🔒 ${cLock})` }),
          safeEl('span', { textContent: `♥ ${Number(v.likes || 0).toLocaleString()} · ↗ ${Number(v.shares || 0).toLocaleString()}` }),
          safeEl('span', { textContent: `Est. ${Number(v.est_clicks || 0).toLocaleString()} clicks · $${Number(v.est_revenue_usd || 0).toFixed(2)}` })
        ),
        safeEl('div', { style: { display: 'flex', gap: '8px', flexWrap: 'wrap', marginTop: '8px' } }, inspectBtn, cloneBtn)
      );
      listEl.appendChild(row);
    }
  }

  function renderVideoComparison(baseVideo, otherVideo) {
    const cmpEl = document.getElementById('b13-vd-compare-body') || document.getElementById('b13-vd-compare');
    if (!cmpEl) return;
    cmpEl.replaceChildren();
    if (!baseVideo || !otherVideo) {
      cmpEl.appendChild(safeEl('span', { style: { fontSize: '12.5px', color: 'var(--ink-muted)' }, textContent: 'Select a second video above to compare metrics side-by-side.' }));
      return;
    }
    const rows = [
      { label: 'Views', a: Number(baseVideo.views || 0), b: Number(otherVideo.views || 0), fmt: (n) => n.toLocaleString() },
      { label: 'Watch Time (s)', a: Number(baseVideo.avg_watch_sec || 0), b: Number(otherVideo.avg_watch_sec || 0), fmt: (n) => `${n}s` },
      { label: '3s Hold %', a: Number(baseVideo.hold_3s_pct || 0), b: Number(otherVideo.hold_3s_pct || 0), fmt: (n) => `${n}%` },
      { label: 'Comments', a: Number(baseVideo.comments_total ?? baseVideo.comments ?? 0), b: Number(otherVideo.comments_total ?? otherVideo.comments ?? 0), fmt: (n) => n.toLocaleString() },
      { label: 'Likes', a: Number(baseVideo.likes || 0), b: Number(otherVideo.likes || 0), fmt: (n) => n.toLocaleString() },
      { label: 'Engagement %', a: Number(baseVideo.engagement_rate_pct || 0), b: Number(otherVideo.engagement_rate_pct || 0), fmt: (n) => `${n}%` },
      { label: 'Est. Clicks', a: Number(baseVideo.est_clicks || 0), b: Number(otherVideo.est_clicks || 0), fmt: (n) => n.toLocaleString() },
    ];
    for (const r of rows) {
      const delta = r.a - r.b;
      const sign = delta > 0 ? '+' : '';
      const cls = delta > 0 ? 'ok' : delta < 0 ? 'warn' : '';
      cmpEl.appendChild(safeEl('div', { className: 'dna-bar-row', style: { display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '8px', padding: '4px 0', borderBottom: '1px solid var(--border)' } },
        safeEl('span', { style: { fontSize: '12.5px' }, textContent: r.label }),
        safeEl('div', { className: 'mono', style: { display: 'flex', gap: '8px', alignItems: 'center', fontSize: '12px' } },
          safeEl('strong', { textContent: r.fmt(r.a) }),
          safeEl('span', { style: { color: 'var(--ink-muted)' }, textContent: `vs ${r.fmt(r.b)}` }),
          safeEl('span', { className: `state-chip ${cls}`.trim(), textContent: `${sign}${r.fmt(delta)}` })
        )
      ));
    }
  }

  function openVideoDetailDialog(video, allVideos, pageKey) {
    const dlg = document.getElementById('b13-video-detail-dialog');
    if (!dlg || !video) return;
    profileDeepDiveState.selectedVideo = video;

    const titleEl = document.getElementById('b13-vd-title');
    if (titleEl) titleEl.textContent = video.title || video.caption || video.filename || 'Video Detail';

    const metricsEl = document.getElementById('b13-vd-metrics');
    if (metricsEl) {
      metricsEl.replaceChildren(
        safeEl('span', { className: 'state-chip ok mono', textContent: `${Number(video.views || 0).toLocaleString()} views` }),
        safeEl('span', { className: 'state-chip mono', textContent: `3s Hold: ${video.hold_3s_pct ?? '—'}%` }),
        safeEl('span', { className: 'state-chip mono', textContent: `Watch: ${video.avg_watch_sec ?? '—'}s` }),
        safeEl('span', { className: 'state-chip mono', textContent: `Eng: ${video.engagement_rate_pct ?? '—'}%` }),
        safeEl('span', { className: 'state-chip mono', textContent: `$${Number(video.est_revenue_usd || 0).toFixed(2)}` })
      );
    }

    const cloneBtn = document.getElementById('b13-vd-clone-btn');
    if (cloneBtn) {
      cloneBtn.onclick = () => {
        dlg.close();
        selectBlock(6);
        const pageSel = document.getElementById('b6-clone-page');
        if (pageSel && Array.from(pageSel.options).some((o) => o.value === pageKey)) pageSel.value = pageKey;
        const srcSel = document.getElementById('b6-clone-source');
        const fname = video.filename || video.file || '';
        if (srcSel && fname && Array.from(srcSel.options).some((o) => o.value === fname)) srcSel.value = fname;
        const scriptEl = document.getElementById('b6-script-text');
        if (scriptEl && (video.caption || video.title)) scriptEl.value = video.caption || video.title;
        const h = document.getElementById('b6-cloner-heading');
        expandPanelFor(h);
        h?.scrollIntoView({ behavior: 'smooth', block: 'center' });
        notify(`Cloner pre-filled for ${pageKey}`);
      };
    }

    const player = document.getElementById('b13-vd-player');
    const noFile = document.getElementById('b13-vd-no-file');
    const vSrc = safeAssetUrl(video.video_url) || (video.filename ? `api/v1/block6/video?file=${encodeURIComponent(video.filename)}&folder=auto` : '');
    if (player && vSrc) {
      player.hidden = false;
      player.src = vSrc;
      if (noFile) noFile.hidden = true;
    } else {
      if (player) { player.pause?.(); player.removeAttribute('src'); player.hidden = true; }
      if (noFile) noFile.hidden = false;
    }

    const cmWrap = document.getElementById('b13-vd-comments');
    const comments = Array.isArray(video.comments_list) ? video.comments_list : [];
    if (cmWrap) {
      cmWrap.replaceChildren();
      if (!comments.length) {
        cmWrap.appendChild(safeEl('div', { className: 'eng-empty', textContent: 'No synced comments captured for this video yet.' }));
      } else {
        for (const c of comments) {
          const actor = c.actor_name || c.author || 'Viewer';
          cmWrap.appendChild(safeEl('div', { className: 'dna-obj-item' },
            safeEl('div', { className: 'dna-obj-top' },
              safeEl('button', {
                type: 'button',
                className: 'eng-actor-name btn-link',
                dataset: { openBuyerCrm: '1', actor, pageKey },
                textContent: actor,
              }),
              safeEl('span', { className: `state-chip ${c.status === 'replied' ? 'ok' : c.status === 'waiting' ? 'warn' : ''}`.trim(), textContent: c.status || c.channel || 'comment' })
            ),
            safeEl('p', { style: { margin: '4px 0 0', fontSize: '13px' }, textContent: c.inbound_text || c.text || '' }),
            c.outbound_text ? safeEl('p', { style: { margin: '4px 0 0', fontSize: '12px', color: 'var(--ink-muted)' }, textContent: `Reply: ${c.outbound_text}` }) : null
          ));
        }
      }
    }

    const objWrap = document.getElementById('b13-vd-objections');
    const objs = Array.isArray(video.objections) ? video.objections : [];
    if (objWrap) {
      objWrap.replaceChildren();
      if (!objs.length) {
        objWrap.appendChild(safeEl('span', { style: { fontSize: '12.5px', color: 'var(--ink-muted)' }, textContent: 'No repeated objections flagged on this video.' }));
      } else {
        for (const o of objs) {
          const txt = typeof o === 'string' ? o : `${o.label || o.code || 'Objection'} (${o.count ?? 1})`;
          objWrap.appendChild(safeEl('span', { className: 'state-chip warn', textContent: txt }));
        }
      }
    }

    const cmpSel = document.getElementById('b13-vd-compare-select');
    if (cmpSel) {
      cmpSel.replaceChildren();
      const others = (allVideos || []).filter((x) => x !== video && (x.id !== video.id || x.title !== video.title));
      cmpSel.add(new Option('Compare with another video...', ''));
      others.forEach((o, idx) => {
        cmpSel.add(new Option(`${(o.title || o.caption || o.filename || 'Video').slice(0, 42)} (${Number(o.views || 0).toLocaleString()} views)`, String(idx)));
      });
      cmpSel.onchange = () => {
        const picked = cmpSel.value !== '' ? others[Number(cmpSel.value)] : null;
        renderVideoComparison(video, picked);
      };
      renderVideoComparison(video, others[0] || null);
      if (others[0]) cmpSel.value = '0';
    }

    if (!dlg.open) dlg.showModal();
  }

  document.getElementById('b13-vd-close')?.addEventListener('click', () => {
    const player = document.getElementById('b13-vd-player');
    player?.pause?.();
    if (player) player.removeAttribute('src');
    document.getElementById('b13-video-detail-dialog')?.close();
  });

  async function openProfileDeepDive(pageKey, opts = {}) {
    const pk = String(pageKey || '').trim().toLowerCase();
    if (!pk) return;
    if (activeWorkspace === 'today' || activeBlock !== 13) {
      selectBlock(13, { suppressHash: true });
    }
    if (!opts.suppressHash) {
      try { history.replaceState(null, '', `#profiles/${encodeURIComponent(pk)}`); } catch (_) {}
    }
    const wrap = document.getElementById('b13-profile-deepdive');
    if (wrap) {
      wrap.hidden = false;
      wrap.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
    profileDeepDiveState.pageKey = pk;
    profileDeepDiveState.peerEndpoint = String(opts.peerEndpoint || '').trim();
    try {
      const epParam = profileDeepDiveState.peerEndpoint
        ? `&endpoint=${encodeURIComponent(profileDeepDiveState.peerEndpoint)}`
        : '';
      const data = await api('GET', `api/v1/profiles/videos?page_key=${encodeURIComponent(pk)}${epParam}`);
      profileDeepDiveState.data = data;
      renderProfileDeepDive();
      if (opts.preselectVideo) {
        const videos = Array.isArray(data?.videos) ? data.videos : [];
        const match = videos.find((v) =>
          (opts.preselectVideo.title && v.title === opts.preselectVideo.title) ||
          (opts.preselectVideo.caption && v.caption === opts.preselectVideo.caption)
        );
        if (match) openVideoDetailDialog(match, videos, pk);
      }
    } catch (err) {
      if (err.message !== 'AUTH_REQUIRED') notify(`Profile videos error: ${err.message}`);
    }
  }

  document.getElementById('b13-dd-sort')?.addEventListener('change', (e) => {
    profileDeepDiveState.sortBy = e.currentTarget.value || 'views';
    renderProfileDeepDive();
  });
  document.getElementById('b13-dd-search')?.addEventListener('input', (e) => {
    profileDeepDiveState.search = e.currentTarget.value || '';
    renderProfileDeepDive();
  });
  for (const backId of ['b13-dd-back', 'b13-dd-close-btn']) {
    document.getElementById(backId)?.addEventListener('click', () => {
      const wrap = document.getElementById('b13-profile-deepdive');
      if (wrap) wrap.hidden = true;
      try { history.replaceState(null, '', '#profiles'); } catch (_) {}
    });
  }

  function openPageManagerModal(mode = 'create', profile = null) {
    const dlg = document.getElementById('b13-page-modal');
    const form = document.getElementById('b13-pm-form') || document.getElementById('b13-page-form');
    if (!dlg || !form) return;
    form.dataset.mode = mode;
    form.dataset.peerEndpoint = String(profile?.peer_endpoint || '').trim();
    const setV = (id, val) => { const el = document.getElementById(id); if (el) el.value = val ?? ''; };
    const title = document.getElementById('b13-pm-title') || document.getElementById('b13-page-modal-title');
    if (title) title.textContent = mode === 'edit' ? `Edit Page: ${profile?.page_name || profileDeepDiveState.pageKey}` : 'Add New Persona Page';
    const keyInp = document.getElementById('b13-pm-key');
    if (keyInp) {
      keyInp.value = profile?.page_key || '';
      keyInp.readOnly = mode === 'edit';
    }
    setV('b13-pm-name', profile?.page_name || '');
    setV('b13-pm-asset', profile?.asset_id || '');
    setV('b13-pm-bio', profile?.bio_link || '');
    setV('b13-pm-voice', profile?.voice_style || '');
    setV('b13-pm-audience', profile?.audience || '');
    setV('b13-pm-cap', profile?.daily_reel_cap ?? 2);
    setV('b13-pm-dm', profile?.dm_day_cap ?? profile?.limits?.dm_day_cap ?? 100);
    setV('b13-pm-mode', profile?.mode || 'exploit');
    if (!dlg.open) dlg.showModal();
  }

  document.getElementById('b13-btn-add-page')?.addEventListener('click', () => openPageManagerModal('create', null));
  document.getElementById('b13-dd-edit-btn')?.addEventListener('click', () => {
    const pk = profileDeepDiveState.pageKey;
    const prof = profileDeepDiveState.data?.page || profileDeepDiveState.data?.profile || (latestProfilesOverview?.profiles || []).find((p) => p.page_key === pk) || { page_key: pk };
    openPageManagerModal('edit', prof);
  });
  document.getElementById('b13-pm-cancel')?.addEventListener('click', () => {
    document.getElementById('b13-page-modal')?.close();
  });
  (document.getElementById('b13-pm-form') || document.getElementById('b13-page-form'))?.addEventListener('submit', async (e) => {
    e.preventDefault();
    const form = e.currentTarget;
    const btn = document.getElementById('b13-pm-save') || e.submitter;
    const mode = form.dataset.mode === 'edit' ? 'edit' : 'create';
    const payload = {
      page_key: (document.getElementById('b13-pm-key')?.value || '').trim().toLowerCase(),
      page_name: (document.getElementById('b13-pm-name')?.value || '').trim(),
      asset_id: (document.getElementById('b13-pm-asset')?.value || '').trim(),
      bio_link: (document.getElementById('b13-pm-bio')?.value || '').trim(),
      voice_style: (document.getElementById('b13-pm-voice')?.value || '').trim(),
      audience: (document.getElementById('b13-pm-audience')?.value || '').trim(),
      daily_reel_cap: Number(document.getElementById('b13-pm-cap')?.value || 2),
      dm_day_cap: Number(document.getElementById('b13-pm-dm')?.value || 100),
      mode: document.getElementById('b13-pm-mode')?.value || 'exploit',
    };
    if (mode === 'edit' && form.dataset.peerEndpoint) {
      payload.peer_endpoint = form.dataset.peerEndpoint;
    }
    if (!payload.page_key || !payload.page_name) {
      notify('Page key and Page name are required');
      return;
    }
    await withBtnLock(btn, async () => {
      try {
        const endpoint = mode === 'edit' ? 'api/v1/profiles/update' : 'api/v1/profiles/create';
        const res = await api('POST', endpoint, payload);
        if (res.ok === false || res.result?.ok === false) {
          notify(res.error || res.result?.error || 'Could not save page');
          return;
        }
        document.getElementById('b13-page-modal')?.close();
        await refreshProfilesOverview(true);
        if (profileDeepDiveState.pageKey === payload.page_key) {
          openProfileDeepDive(payload.page_key, { suppressHash: true });
        }
        notify(mode === 'edit' ? `Updated ${payload.page_name}` : `Created ${payload.page_name}`);
      } catch (err) {
        if (err.message !== 'AUTH_REQUIRED') notify(`Page save error: ${err.message}`);
      }
    });
  });

  // ---- WORKSTREAM 4: TODAY MORNING BRIEF ----
  function formatCountdown(targetTs) {
    const diff = Math.max(0, Math.floor(Number(targetTs) - Date.now() / 1000));
    const h = Math.floor(diff / 3600);
    const m = Math.floor((diff % 3600) / 60);
    const s = diff % 60;
    return `in ${h}h ${String(m).padStart(2, '0')}m ${String(s).padStart(2, '0')}s`;
  }

  function tickTodayCountdowns() {
    document.querySelectorAll('[data-countdown-ts]').forEach((el) => {
      const ts = Number(el.dataset.countdownTs || 0);
      if (ts > 0) el.textContent = formatCountdown(ts);
    });
  }

  function renderTodayBrief(brief) {
    latestTodayBrief = brief || {};
    const m = brief.money || {};
    const k = brief.kpis || {};
    const ov = brief.overnight_summary || {};
    const rt = ov.runtime || {};
    const stFree = k.storage_free_gb ?? rt.storage?.free_gb ?? null;
    const hScore = k.health_score ?? (Array.isArray(brief.attention_queue) && brief.attention_queue.length ? 80 : 100);
    const kpiRow = document.getElementById('today-kpi-row');
    if (kpiRow) {
      const items = [
        { label: 'Sales', val: `$${Number(m.sales_usd ?? k.sales_usd ?? brief.sales_usd ?? 0).toFixed(2)}`, cls: 'ok' },
        { label: 'Orders', val: String(m.orders ?? k.orders ?? brief.orders ?? 0), cls: '' },
        { label: 'Views', val: Number(m.views ?? k.views ?? brief.views ?? 0).toLocaleString(), cls: '' },
        { label: 'Clicks / ATC', val: `${Number(m.clicks ?? k.clicks ?? 0).toLocaleString()} / ${Number(m.atc ?? k.atc ?? 0).toLocaleString()}`, cls: '' },
        { label: 'Health / Storage', val: `${hScore}/100 · ${stFree != null ? `${Number(stFree).toFixed(1)} GB` : `${rt.services_ok ?? 6}/${rt.services_total ?? 6} OK`}`, cls: hScore < 85 ? 'warn' : 'ok' },
      ];
      kpiRow.replaceChildren(...items.map((it) => safeEl('div', { className: `today-kpi-card ${it.cls}`.trim() },
        safeEl('span', { className: 'today-kpi-label', textContent: it.label }),
        safeEl('strong', { className: 'today-kpi-val mono', textContent: it.val })
      )));
    }

    const trendEl = document.getElementById('today-trend-svg');
    if (trendEl) {
      const pts = Array.isArray(m.trend_points) ? m.trend_points : (Array.isArray(brief.trend) ? brief.trend : (Array.isArray(brief.trend_points) ? brief.trend_points : []));
      renderSvgTrendChart(trendEl, pts, { prefix: '$', ariaLabel: 'Today Revenue & Views Sparkline' });
    }

    const ue = m.unit_economics || brief.unit_economics || {};
    const ueEl = document.getElementById('today-unit-econ');
    if (ueEl) {
      const ueCards = [
        { label: '$/Click', val: `$${Number(ue.epc_usd ?? ue.usd_per_click ?? 0).toFixed(2)}` },
        { label: 'RPM', val: `$${Number(m.rpm_usd ?? ue.rpm_usd ?? ue.usd_per_1k_views ?? 0).toFixed(2)}` },
        { label: 'AOV', val: `$${Number(m.aov_usd ?? ue.aov_usd ?? 0).toFixed(2)}` },
        { label: 'Click→Order %', val: `${Number(ue.click_to_order_pct ?? 0).toFixed(1)}%` },
      ];
      ueEl.replaceChildren(...ueCards.map((u) => safeEl('div', { className: 'kpi-mini' },
        safeEl('span', { className: 'kpi-mini-lbl', textContent: u.label }),
        safeEl('strong', { className: 'mono', textContent: u.val })
      )));
    }

    const attEl = document.getElementById('today-attention-list');
    const attItems = Array.isArray(brief.attention_queue)
      ? brief.attention_queue
      : (Array.isArray(brief.attention) ? brief.attention : (Array.isArray(brief.blockers) ? brief.blockers : []));
    if (attEl) {
      attEl.replaceChildren();
      if (!attItems.length) {
        attEl.appendChild(safeEl('div', { className: 'eng-empty', textContent: 'All Clear — 0 blockers right now 🎉' }));
      } else {
        for (const item of attItems) {
          const sev = item.severity || item.level || 'warn';
          const btn = safeEl('button', {
            type: 'button',
            className: `dna-obj-item today-att-card ${sev === 'fault' || sev === 'critical' ? 'is-fault' : 'is-warn'}`,
          },
            safeEl('div', { className: 'dna-obj-top' },
              safeEl('strong', { textContent: item.title || item.label || 'Attention needed' }),
              safeEl('span', { className: `state-chip ${sev === 'critical' ? 'fault' : sev}`, textContent: item.badge || 'Fix →' })
            ),
            item.detail ? safeEl('p', { style: { margin: '4px 0 0', fontSize: '12.5px', color: 'var(--ink-muted)', textAlign: 'left' }, textContent: item.detail }) : null
          );
          btn.addEventListener('click', () => {
            const tb = item.target_block ?? item.block;
            const parsedNum = typeof tb === 'number' ? tb : Number(String(tb || '').replace(/^block/i, ''));
            const tPage = item.target_page || item.page_key || '';
            const tTab = item.target_tab || item.subtab || '';
            if (tPage && item.open_profile) {
              openProfileDeepDive(tPage);
            } else if (Number.isFinite(parsedNum) && String(tb ?? '') !== '') {
              selectBlock(parsedNum);
              if (tTab && (parsedNum === 3 || parsedNum === 4)) {
                setEngagementSubtab(parsedNum === 3 ? 'b3' : 'b4', tTab === 'needs_review' ? 'locked' : tTab);
              }
            } else if (item.workspace) {
              selectWorkspace(item.workspace);
            } else if (tPage) {
              openProfileDeepDive(tPage);
            }
          });
          attEl.appendChild(btn);
        }
      }
    }

    const upEl = document.getElementById('today-up-next');
    let upItems = [];
    if (Array.isArray(brief.up_next)) {
      upItems = brief.up_next;
    } else if (brief.up_next && typeof brief.up_next === 'object') {
      const un = brief.up_next;
      if (un.item && typeof un.item === 'object') {
        upItems.push({
          page_key: un.item.page_key,
          title: `Next Reel: ${un.item.filename || 'Scheduled'}`,
          detail: un.item.scheduled_human || '',
          target_ts: un.item.scheduled_for || (un.item.in_sec ? Date.now() / 1000 + Number(un.item.in_sec) : 0),
        });
      }
      if (un.is_sleeping && Number(un.wake_in_sec || 0) > 0) {
        upItems.push({
          title: un.sleep_window_label || 'US Night Sleep Window',
          detail: 'DMs & Comments auto-resume at 07:00 EST',
          target_ts: Date.now() / 1000 + Number(un.wake_in_sec),
        });
      }
    }
    if (upEl) {
      upEl.replaceChildren();
      if (!upItems.length) {
        upEl.appendChild(safeEl('div', { className: 'eng-empty', textContent: 'No upcoming scheduled slots or sleep windows queued.' }));
      } else {
        for (const u of upItems) {
          const ts = Number(u.target_ts || u.scheduled_ts || 0);
          upEl.appendChild(safeEl('div', { className: 'dna-obj-item' },
            safeEl('div', { className: 'dna-obj-top' },
              safeEl('div', { style: { display: 'flex', gap: '6px', alignItems: 'center' } },
                u.page_key ? createPersonaBadge(u.page_key) : null,
                safeEl('strong', { style: { fontSize: '13px' }, textContent: u.title || u.label || 'Scheduled Event' })
              ),
              ts > 0
                ? safeEl('span', { className: 'state-chip info mono', dataset: { countdownTs: String(ts) }, textContent: formatCountdown(ts) })
                : safeEl('span', { className: 'state-chip', textContent: u.when || 'Soon' })
            ),
            u.detail ? safeEl('div', { style: { fontSize: '12px', color: 'var(--ink-muted)', marginTop: '3px' }, textContent: u.detail }) : null
          ));
        }
      }
      tickTodayCountdowns();
      if (!todayCountdownTimer) {
        todayCountdownTimer = setInterval(tickTodayCountdowns, 1000);
      }
    }

    const pagesEl = document.getElementById('today-pages-grid');
    const pages = (Array.isArray(brief.pages_pulse) && brief.pages_pulse.length)
      ? brief.pages_pulse
      : (Array.isArray(brief.pages) && brief.pages.length ? brief.pages : (latestProfilesOverview?.profiles || []));
    if (pagesEl) {
      pagesEl.replaceChildren();
      for (const p of pages) {
        const pk = String(p.page_key || 'sofia').toLowerCase();
        const card = safeEl('button', {
          type: 'button',
          className: `dna-obj-item today-page-card profile-card--${pk}`,
          dataset: { openProfile: pk },
          style: { textAlign: 'left', cursor: 'pointer' },
        },
          safeEl('div', { className: 'dna-obj-top' },
            createPersonaBadge(pk),
            safeEl('span', { className: `state-chip ${p.enabled !== false && !p.dm_paused ? 'ok' : 'warn'}`, textContent: p.enabled === false ? 'PAUSED' : `${p.published_24h ?? 0}/${p.daily_cap ?? 2} Reels` })
          ),
          safeEl('strong', { style: { display: 'block', marginTop: '6px', fontSize: '14px' }, textContent: p.page_name || PERSONA_META[pk]?.fullName || pk }),
          safeEl('div', { className: 'mono', style: { fontSize: '12px', color: 'var(--ink-muted)', marginTop: '4px' }, textContent: `${Number(p.views ?? p.views_24h ?? p.metrics?.meta_views_raw ?? 0).toLocaleString()} views · ${Number(p.clicks ?? 0).toLocaleString()} clicks · ${p.waiting_inbox ?? p.metrics?.waiting_inbox ?? 0} waiting` }),
          safeEl('div', { style: { fontSize: '12px', color: 'var(--accent)', marginTop: '6px', fontWeight: '600' }, textContent: 'Inspect Videos & Comments →' })
        );
        card.addEventListener('click', () => openProfileDeepDive(pk));
        pagesEl.appendChild(card);
      }
    }
  }

  async function refreshTodayBrief(silent = true) {
    return runWithInFlight('today', async () => {
      try {
        const data = await api('GET', 'api/v1/today/brief');
        renderTodayBrief(data);
        if (!silent) notify('Today brief refreshed');
      } catch (err) {
        if (err.message !== 'AUTH_REQUIRED') {
          console.error('[TodayBrief]', err);
          if (!silent) notify(`Today brief error: ${err.message}`);
        }
      }
    });
  }

  document.getElementById('today-btn-export-wa')?.addEventListener('click', (e) => {
    const btn = e.currentTarget;
    withBtnLock(btn, async () => {
      try {
        const resp = await fetch('api/v1/export/daily-summary?format=whatsapp', { credentials: 'same-origin' });
        if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
        const raw = await resp.text();
        let text = raw;
        try {
          const parsed = JSON.parse(raw);
          text = parsed.text || parsed.summary || parsed.markdown || raw;
        } catch (_) {}
        await navigator.clipboard.writeText(text);
        notify('Copied WhatsApp Daily Summary to clipboard!');
      } catch (err) {
        if (err.message !== 'AUTH_REQUIRED') notify(`WhatsApp export failed: ${err.message}`);
      }
    });
  });

  document.getElementById('today-btn-refresh')?.addEventListener('click', () => refreshTodayBrief(false));

  document.getElementById('today-btn-export-csv')?.addEventListener('click', () => {
    const a = document.createElement('a');
    a.href = 'api/v1/export/daily-summary?format=csv';
    a.download = `station-daily-summary-${new Date().toISOString().slice(0, 10)}.csv`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    notify('Downloading Daily CSV Report...');
  });

  // ---- WORKSTREAM 4: UNIFIED INBOX SEARCH, BULK ACTIONS & BUYER CRM ----
  async function refreshInboxUnifiedSearch() {
    const q = (document.getElementById('inbox-search-input')?.value || '').trim();
    const ch = inboxSearchState.channel || 'all';
    const pk = activeCharacter !== 'all' ? activeCharacter : 'all';
    const listEl = document.getElementById('inbox-search-results') || document.getElementById('inbox-unified-list');
    if (!listEl) return;
    try {
      const qs = new URLSearchParams({ q, channel: ch, page_key: pk, limit: '40' }).toString();
      const res = await api('GET', `api/v1/engagement/search?${qs}`);
      const rows = Array.isArray(res?.items) ? res.items : (Array.isArray(res?.results) ? res.results : []);
      inboxSearchState.items = rows;
      listEl.replaceChildren();
      if (!rows.length) {
        listEl.appendChild(safeEl('div', { className: 'eng-empty', textContent: q ? `No buyers or messages match "${q}".` : 'No matching items in Unified Inbox.' }));
        return;
      }
      for (const row of rows) {
        const actor = row.actor_name || row.actor || 'Unknown';
        const rpk = String(row.page_key || 'sofia').toLowerCase();
        const chk = safeEl('input', { type: 'checkbox', className: 'inbox-bulk-chk', dataset: { bulkId: String(row.id) } });
        const metaUrl = safeAssetUrl(row.meta_inbox_url || row.meta_url || row.post_url || '');
        const item = safeEl(
          'div',
          { className: 'dna-obj-item inbox-search-row' },
          safeEl(
            'div',
            { className: 'dna-obj-top' },
            safeEl('div', { style: { display: 'flex', gap: '8px', alignItems: 'center', flexWrap: 'wrap' } },
              chk,
              createPersonaBadge(rpk),
              safeEl('button', {
                type: 'button',
                className: 'eng-actor-name btn-link',
                dataset: { openBuyerCrm: '1', actor, pageKey: rpk },
                textContent: actor,
              }),
              safeEl('span', { className: 'state-chip', textContent: engChannelLabel(row.channel, row.status === 'replied') }),
              safeEl('span', { className: `state-chip ${row.status === 'replied' ? 'ok' : row.status === 'waiting' ? 'warn' : 'fault'}`, textContent: String(row.status || 'waiting').toUpperCase() })
            ),
            metaUrl
              ? safeEl('a', { href: metaUrl, target: '_blank', rel: 'noopener noreferrer', className: 'btn btn-xs', textContent: 'Meta ↗' })
              : null
          ),
          safeEl('p', { style: { margin: '5px 0 0 24px', fontSize: '12.5px', color: 'var(--ink-secondary)' }, textContent: row.inbound_text || row.snippet || row.outbound_text || '' }),
          (row.status === 'skipped' || row.status === 'unconfirmed_locked' || row.status === 'locked_never' || row.status === 'failed_before_send')
            ? renderSkipReasonBox(row, { compact: true })
            : null
        );
        listEl.appendChild(item);
      }
    } catch (err) {
      if (err.message !== 'AUTH_REQUIRED') listEl.replaceChildren(safeEl('div', { className: 'eng-empty', textContent: `Search error: ${err.message}` }));
    }
  }

  let inboxSearchTimer = null;
  document.getElementById('inbox-search-input')?.addEventListener('input', () => {
    clearTimeout(inboxSearchTimer);
    inboxSearchTimer = setTimeout(refreshInboxUnifiedSearch, 250);
  });
  document.getElementById('inbox-channel-pills')?.addEventListener('click', (e) => {
    const pill = e.target.closest('[data-inb-ch], [data-channel], [data-inbox-channel]');
    if (!pill) return;
    inboxSearchState.channel = pill.dataset.inbCh || pill.dataset.channel || pill.dataset.inboxChannel || 'all';
    document.querySelectorAll('#inbox-channel-pills [data-inb-ch], #inbox-channel-pills [data-channel], #inbox-channel-pills [data-inbox-channel]').forEach((b) => {
      const act = (b.dataset.inbCh || b.dataset.channel || b.dataset.inboxChannel) === inboxSearchState.channel;
      b.classList.toggle('active', act);
      b.setAttribute('aria-pressed', String(act));
    });
    refreshInboxUnifiedSearch();
  });

  async function runInboxBulkAction(action, btn) {
    const ids = Array.from(document.querySelectorAll('input[data-bulk-id]:checked')).map((el) => Number(el.dataset.bulkId)).filter((n) => !Number.isNaN(n));
    if (!ids.length) {
      notify('Select at least one buyer row first');
      return;
    }
    await withBtnLock(btn, async () => {
      try {
        await api('POST', 'api/v1/engagement/bulk-action', { item_ids: ids, action });
        notify(action === 'mark_confirmed' ? `Marked ${ids.length} item(s) Sent ✅` : `Ignored ${ids.length} item(s) forever`);
        await Promise.all([
          refreshInboxUnifiedSearch(),
          refreshEngagementOverview('b3', true),
          refreshEngagementOverview('b4', true),
        ]);
      } catch (err) {
        if (err.message !== 'AUTH_REQUIRED') notify(`Bulk action failed: ${err.message}`);
      }
    });
  }
  document.getElementById('inbox-btn-bulk-sent')?.addEventListener('click', (e) => runInboxBulkAction('mark_confirmed', e.currentTarget));
  document.getElementById('inbox-btn-bulk-ignore')?.addEventListener('click', (e) => runInboxBulkAction('lock_never', e.currentTarget));

  function renderBuyerCrmDialog() {
    const data = buyerCrmState.data || {};
    const actor = data.actor || buyerCrmState.actor || 'Buyer';
    const pk = data.page_key || buyerCrmState.pageKey || 'sofia';
    const flags = data.flags || {};

    const titleEl = document.getElementById('buyer-crm-title');
    if (titleEl) titleEl.textContent = actor;

    const badgesEl = document.getElementById('buyer-crm-meta') || document.getElementById('buyer-crm-badges');
    if (badgesEl) {
      badgesEl.replaceChildren(createPersonaBadge(pk));
      const contacted = Array.isArray(data.contacted_channels) ? data.contacted_channels : [];
      for (const ch of contacted) {
        badgesEl.appendChild(safeEl('span', { className: 'state-chip ok', textContent: `✓ ${engChannelLabel(ch, true)}` }));
      }
      if (flags.vip) badgesEl.appendChild(safeEl('span', { className: 'state-chip warn', textContent: '★ VIP' }));
      if (flags.blocked) badgesEl.appendChild(safeEl('span', { className: 'state-chip fault', textContent: '⛔ BLOCKED' }));
    }

    const vipBtn = document.getElementById('buyer-crm-btn-vip');
    if (vipBtn) {
      vipBtn.classList.toggle('btn-primary', Boolean(flags.vip));
      vipBtn.textContent = flags.vip ? '★ VIP (On)' : '☆ Mark VIP';
    }
    const blkBtn = document.getElementById('buyer-crm-btn-block');
    if (blkBtn) {
      blkBtn.classList.toggle('btn-danger', Boolean(flags.blocked));
      blkBtn.textContent = flags.blocked ? '⛔ Blocked' : 'Block Buyer';
    }

    const metaLink = document.getElementById('buyer-crm-meta-link');
    const url = safeAssetUrl(data.meta_url || data.thread_url || '');
    if (metaLink) {
      if (url) {
        metaLink.href = url;
        metaLink.hidden = false;
      } else {
        metaLink.hidden = true;
      }
    }

    const tlEl = document.getElementById('buyer-crm-timeline');
    const events = Array.isArray(data.timeline) ? data.timeline : [];
    if (tlEl) {
      tlEl.replaceChildren();
      if (!events.length) {
        tlEl.appendChild(safeEl('div', { className: 'eng-empty', textContent: 'No historical interactions recorded for this buyer yet.' }));
      } else {
        for (const ev of events) {
          tlEl.appendChild(safeEl('div', { className: 'dna-obj-item' },
            safeEl('div', { className: 'dna-obj-top' },
              safeEl('span', { className: 'state-chip', textContent: engChannelLabel(ev.channel, ev.direction === 'outbound') }),
              safeEl('span', { className: 'mono', style: { fontSize: '11px', color: 'var(--ink-muted)' }, textContent: formatEngTime(ev.ts || ev.created_at || ev.updated_ts) })
            ),
            ev.post_title ? safeEl('div', { className: 'eng-post-title', textContent: `Video: ${ev.post_title}` }) : null,
            ev.inbound_text ? safeEl('p', { style: { margin: '4px 0 0', fontSize: '13px' }, textContent: `Buyer: ${ev.inbound_text}` }) : null,
            ev.outbound_text ? safeEl('p', { style: { margin: '4px 0 0', fontSize: '12.5px', color: 'var(--accent, var(--ink-secondary))' }, textContent: `Reply: ${ev.outbound_text}` }) : null
          ));
        }
      }
    }
  }

  async function openBuyerCrm(actor, pageKey = 'sofia') {
    const dlg = document.getElementById('buyer-crm-dialog');
    if (!dlg || !actor) return;
    buyerCrmState = { actor, pageKey: pageKey || 'sofia', data: null };
    if (!dlg.open) dlg.showModal();
    const tlEl = document.getElementById('buyer-crm-timeline');
    if (tlEl) tlEl.replaceChildren(safeEl('div', { className: 'eng-empty', textContent: `Loading ${actor} timeline...` }));
    try {
      const qs = new URLSearchParams({ actor, page_key: pageKey || '' }).toString();
      const data = await api('GET', `api/v1/engagement/buyer?${qs}`);
      buyerCrmState.data = data;
      renderBuyerCrmDialog();
    } catch (err) {
      if (err.message !== 'AUTH_REQUIRED' && tlEl) {
        tlEl.replaceChildren(safeEl('div', { className: 'eng-empty', textContent: `Could not load buyer history (${err.message}). You can still send a Manual Reply below.` }));
      }
    }
  }

  document.getElementById('buyer-crm-close')?.addEventListener('click', () => {
    document.getElementById('buyer-crm-dialog')?.close();
  });

  async function toggleBuyerFlag(flagKey, btn) {
    const { actor, pageKey, data } = buyerCrmState;
    if (!actor) return;
    const nextVal = !Boolean(data?.flags?.[flagKey]);
    await withBtnLock(btn, async () => {
      try {
        const res = await api('POST', 'api/v1/engagement/buyer-flag', {
          actor_name: actor,
          page_key: pageKey,
          [flagKey]: nextVal,
        });
        if (!buyerCrmState.data) buyerCrmState.data = { actor, page_key: pageKey, flags: {} };
        buyerCrmState.data.flags = res.flags || { ...(buyerCrmState.data.flags || {}), [flagKey]: nextVal };
        renderBuyerCrmDialog();
        notify(`${actor}: ${flagKey.toUpperCase()} ${nextVal ? 'ON' : 'OFF'}`);
      } catch (err) {
        if (err.message !== 'AUTH_REQUIRED') notify(`Flag update failed: ${err.message}`);
      }
    });
  }
  document.getElementById('buyer-crm-btn-vip')?.addEventListener('click', (e) => toggleBuyerFlag('vip', e.currentTarget));
  document.getElementById('buyer-crm-btn-block')?.addEventListener('click', (e) => toggleBuyerFlag('blocked', e.currentTarget));

  document.getElementById('buyer-crm-btn-manual-send')?.addEventListener('click', (e) => {
    const btn = e.currentTarget;
    const input = document.getElementById('buyer-crm-manual-text') || document.getElementById('buyer-crm-reply-input');
    const channel = document.getElementById('buyer-crm-manual-channel')?.value || 'direct_dm';
    const text = (input?.value || '').trim();
    if (!text) {
      notify('Write a reply message first');
      return;
    }
    withBtnLock(btn, async () => {
      try {
        let targetItemId = buyerCrmState.data?.latest_item_id
          || (buyerCrmState.data?.timeline || []).find((ev) => ev.status === 'waiting')?.id
          || (buyerCrmState.data?.timeline || [])[0]?.id;
        if (!targetItemId) {
          const sr = await api('GET', `api/v1/engagement/search?q=${encodeURIComponent(buyerCrmState.actor)}&limit=5`);
          targetItemId = (sr?.items || [])[0]?.id;
        }
        if (!targetItemId) {
          notify('No tracked inbox thread ID found for this buyer yet');
          return;
        }
        const res = await api('POST', 'api/v1/engagement/manual-reply', {
          item_id: targetItemId,
          reply_text: text,
          mark_sent: true,
          page_key: buyerCrmState.pageKey,
          channel,
        });
        if (res.ok === false) {
          notify(res.error || 'Manual reply failed');
          return;
        }
        if (input) input.value = '';
        notify(`Saved manual reply for ${buyerCrmState.actor}`);
        await openBuyerCrm(buyerCrmState.actor, buyerCrmState.pageKey);
        refreshEngagementOverview('b3', true);
        refreshEngagementOverview('b4', true);
      } catch (err) {
        if (err.message !== 'AUTH_REQUIRED') notify(`Manual reply error: ${err.message}`);
      }
    });
  });

  // ---- WORKSTREAM 4: CMD+K COMMAND PALETTE ----
  let cmdKDebounce = null;
  let cmdKBuyerRows = [];

  function buildCmdKStaticItems() {
    const items = [
      { group: 'Workspace', label: 'Today Morning Brief', hint: '#today', run: () => selectWorkspace('today') },
      { group: 'Workspace', label: 'Profiles Hub', hint: '#profiles', run: () => selectWorkspace('profiles') },
      { group: 'Workspace', label: 'Unified Inbox', hint: '#inbox', run: () => selectWorkspace('inbox') },
      { group: 'Workspace', label: 'Studio (Reels & Strategy)', hint: '#studio', run: () => selectWorkspace('studio') },
      { group: 'Workspace', label: 'System & Safety', hint: '#system', run: () => selectWorkspace('system') },
    ];
    const blockNames = [
      'Setup Wizard', 'Runtime & 24/7 Control', 'Pocket AI & Flow Studio', 'DM Closer',
      'Comments & C2DM', 'LinkTw.in & Amazon Lens', 'Reels Video Factory', 'Reels Auto-Publisher',
      'Revenue & Insights', 'AI Strategist & Barbell', 'Safety Cockpit', 'Multi-Node Fleet',
      'Flight Recorder & AI Pack', 'Profiles & Assets Hub',
    ];
    blockNames.forEach((name, idx) => {
      items.push({ group: 'Block', label: `Block ${idx}: ${name}`, hint: `#block-${idx}`, run: () => selectBlock(idx) });
    });
    const profiles = latestProfilesOverview?.profiles?.length
      ? latestProfilesOverview.profiles
      : Object.values(PERSONA_META).filter((m) => m.key !== 'maya').map((m) => ({ page_key: m.key, page_name: m.fullName }));
    for (const p of profiles) {
      const pk = String(p.page_key || '').toLowerCase();
      items.push({ group: 'Profile', label: `Inspect ${p.page_name || pk} Videos`, hint: `#profiles/${pk}`, run: () => openProfileDeepDive(pk) });
    }
    items.push(
      { group: 'Action', label: 'Copy WhatsApp Report', hint: 'Export', run: () => document.getElementById('today-btn-export-wa')?.click() },
      { group: 'Action', label: 'Prune Storage', hint: 'Block 10', run: () => { selectBlock(10); document.getElementById('b10-btn-prune-storage')?.click(); } },
      { group: 'Action', label: 'Toggle Dark Mode', hint: 'Theme', run: () => document.getElementById('btn-theme-toggle')?.click() },
      { group: 'Action', label: 'Add New Page', hint: 'Block 13', run: () => { selectBlock(13); openPageManagerModal('create', null); } }
    );
    return items;
  }

  function renderCmdKResults(query) {
    const resEl = document.getElementById('cmd-k-results');
    if (!resEl) return;
    const q = String(query || '').trim().toLowerCase();
    const statics = buildCmdKStaticItems().filter((it) => !q || `${it.group} ${it.label} ${it.hint}`.toLowerCase().includes(q));
    resEl.replaceChildren();
    const all = [...statics.slice(0, 14), ...cmdKBuyerRows];
    if (!all.length) {
      resEl.appendChild(safeEl('div', { className: 'eng-empty', textContent: 'No matching commands, blocks, or buyers.' }));
      return;
    }
    for (const it of all) {
      const btn = safeEl('button', { type: 'button', className: 'cmd-k-item' },
        safeEl('span', { className: 'state-chip', textContent: it.group }),
        safeEl('span', { style: { flex: '1', textAlign: 'left' }, textContent: it.label }),
        safeEl('span', { className: 'mono', style: { fontSize: '11px', color: 'var(--ink-muted)' }, textContent: it.hint || '' })
      );
      btn.addEventListener('click', () => {
        document.getElementById('cmd-k-dialog')?.close();
        it.run();
      });
      resEl.appendChild(btn);
    }
  }

  function openCmdKPalette() {
    const dlg = document.getElementById('cmd-k-dialog');
    const inp = document.getElementById('cmd-k-input');
    if (!dlg) return;
    cmdKBuyerRows = [];
    if (inp) inp.value = '';
    renderCmdKResults('');
    if (!dlg.open) dlg.showModal();
    setTimeout(() => inp?.focus(), 20);
  }

  document.getElementById('btn-cmd-k')?.addEventListener('click', openCmdKPalette);
  document.getElementById('cmd-k-close')?.addEventListener('click', () => document.getElementById('cmd-k-dialog')?.close());
  document.getElementById('cmd-k-input')?.addEventListener('input', (e) => {
    const q = e.currentTarget.value || '';
    renderCmdKResults(q);
    clearTimeout(cmdKDebounce);
    if (q.trim().length < 2) {
      cmdKBuyerRows = [];
      renderCmdKResults(q);
      return;
    }
    cmdKDebounce = setTimeout(async () => {
      try {
        const res = await api('GET', `api/v1/engagement/search?q=${encodeURIComponent(q.trim())}&limit=6`);
        const rows = Array.isArray(res?.items) ? res.items : (Array.isArray(res?.results) ? res.results : []);
        cmdKBuyerRows = rows.map((r) => {
          const actor = r.actor_name || r.actor || 'Buyer';
          const pk = r.page_key || 'sofia';
          return {
            group: 'Buyer',
            label: `${actor} — ${(r.inbound_text || r.snippet || '').slice(0, 48)}`,
            hint: pk,
            run: () => openBuyerCrm(actor, pk),
          };
        });
        renderCmdKResults(document.getElementById('cmd-k-input')?.value || q);
      } catch (_) {}
    }, 220);
  });

  document.addEventListener('keydown', (e) => {
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
      e.preventDefault();
      const dlg = document.getElementById('cmd-k-dialog');
      if (dlg?.open) dlg.close();
      else openCmdKPalette();
    }
  });

  // Live polling (pauses when tab is hidden to save mobile battery; faster polling during render jobs)
  function startPolling() {
    stopPolling();
    pollTimer = setInterval(() => {
      if (document.visibilityState === 'visible' && !authDialog?.open) {
        refreshRuntime(false, true);
        if (activeWorkspace === 'today') refreshTodayBrief(true);
        else {
          if (activeBlock === 0) refreshSetupWizard(true);
          if (activeBlock === 2 || latestBlock2?.flow_job?.running) refreshBlock2(true);
          if (activeBlock === 3) refreshBlock3(true);
          if (activeBlock === 4) refreshBlock4(true);
          if (activeBlock === 5) refreshBlock5(true);
          if (activeBlock === 6 || latestBlock6?.build_job?.running || latestBlock6?.cloner_job?.running) refreshBlock6(true);
          if (activeBlock === 7 || latestBlock7?.publish_job?.running) refreshBlock7(true);
          if (activeBlock === 8) refreshBlock8(true);
          if (activeBlock === 9 || latestBlock9?.autopilot?.running) refreshBlock9(true);
          if (activeBlock === 10) refreshBlock10(true);
          if (activeBlock === 11) refreshBlock11(true);
          if (activeBlock === 12) refreshBlock12(true);
          if (activeBlock === 13) refreshProfilesOverview(true);
        }
      }
    }, 6000);
  }
  function stopPolling() {
    if (pollTimer) { clearInterval(pollTimer); pollTimer = null; }
  }
  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'visible') {
      refreshRuntime(false, true);
      if (activeBlock === 0) refreshSetupWizard(true);
      if (activeBlock === 2) refreshBlock2(true);
      if (activeBlock === 3) refreshBlock3(true);
      if (activeBlock === 4) refreshBlock4(true);
      if (activeBlock === 5) refreshBlock5(true);
      if (activeBlock === 6) refreshBlock6(true);
      if (activeBlock === 7) refreshBlock7(true);
      if (activeBlock === 8) refreshBlock8(true);
      if (activeBlock === 9) refreshBlock9(true);
      if (activeBlock === 10) refreshBlock10(true);
      if (activeBlock === 11) refreshBlock11(true);
      if (activeBlock === 12) refreshBlock12(true);
      if (activeBlock === 13) refreshProfilesOverview(true);
      startPolling();
    } else {
      stopPolling();
    }
  });

  // ---- $0 INSTANT SPANISH -> ENGLISH / MOROCCAN DARIJA TRANSLATOR ----
  const trMemoryCache = new Map();
  const trOpenState = new Map();
  const TR_CACHE_MAX = 250;
  let trModalLang = 'en';
  try {
    const savedTrLang = localStorage.getItem('snc_tr_modal_lang');
    if (savedTrLang === 'darija' || savedTrLang === 'en') trModalLang = savedTrLang;
  } catch (_) {}

  async function translateSpanishText(rawText, targetLang = 'en') {
    const clean = String(rawText || '').trim();
    const lang = targetLang === 'darija' ? 'darija' : 'en';
    if (!clean) return { ok: false, error: 'Nothing to translate' };
    const key = `${lang}:${clean}`;
    if (trMemoryCache.has(key)) {
      return {
        ok: true,
        translation: trMemoryCache.get(key).translation,
        target_lang: lang,
        cached: true,
        latency_ms: 0,
      };
    }
    const res = await api('POST', 'api/v1/translate', { text: clean, target_lang: lang });
    if (res && res.ok && res.translation) {
      if (trMemoryCache.size >= TR_CACHE_MAX) {
        const firstKey = trMemoryCache.keys().next().value;
        if (firstKey !== undefined) trMemoryCache.delete(firstKey);
      }
      trMemoryCache.set(key, {
        translation: res.translation,
        cached: Boolean(res.cached),
        latency_ms: res.latency_ms || 0,
      });
    }
    return res;
  }

  function renderTranslateBar(rawText) {
    const clean = String(rawText || '').trim();
    if (!clean || clean === '—' || clean === '(empty message)' || clean === 'Confirmed sent') return null;
    const wrap = safeEl('div', { className: 'inline-tr-wrap', dataset: { trText: clean } });
    const activeLang = trOpenState.get(clean) || '';
    const enBtn = safeEl('button', {
      type: 'button',
      className: `inline-tr-btn${activeLang === 'en' ? ' active' : ''}`,
      dataset: { translateLang: 'en' },
      textContent: '🌐 EN',
    });
    const darBtn = safeEl('button', {
      type: 'button',
      className: `inline-tr-btn${activeLang === 'darija' ? ' active' : ''}`,
      dataset: { translateLang: 'darija' },
      textContent: '🌐 دارجة',
    });
    const bar = safeEl('div', { className: 'inline-tr-bar' }, enBtn, darBtn);
    const box = safeEl('div', { className: 'inline-tr-box', hidden: true });
    if (activeLang && trMemoryCache.has(`${activeLang}:${clean}`)) {
      box.hidden = false;
      box.dir = activeLang === 'darija' ? 'rtl' : 'ltr';
      box.dataset.lastSource = clean;
      box.textContent = trMemoryCache.get(`${activeLang}:${clean}`).translation;
    }
    wrap.appendChild(bar);
    wrap.appendChild(box);
    return wrap;
  }

  function readTranslateSource(wrap) {
    if (!wrap) return '';
    const targetId = wrap.dataset.trTarget;
    if (targetId) {
      const el = document.getElementById(targetId);
      if (!el) return '';
      const val = ('value' in el && (el.tagName === 'TEXTAREA' || el.tagName === 'INPUT')) ? el.value : el.textContent;
      return String(val || '').trim();
    }
    return String(wrap.dataset.trText || '').trim();
  }

  function syncTargetTranslateBoxes(rootEl) {
    if (!rootEl) return;
    for (const wrap of rootEl.querySelectorAll('.inline-tr-wrap[data-tr-target]')) {
      const box = wrap.querySelector('.inline-tr-box');
      if (!box || box.hidden) continue;
      const curSrc = readTranslateSource(wrap);
      if (!curSrc || box.dataset.lastSource !== curSrc) {
        box.hidden = true;
        box.textContent = '';
        box.classList.remove('is-error');
        wrap.querySelectorAll('[data-translate-lang]').forEach((b) => b.classList.remove('active'));
      }
    }
  }

  const translatorDialog = document.getElementById('translator-dialog');
  const translatorInput = document.getElementById('translator-input');
  const translatorOutput = document.getElementById('translator-output');
  const translatorMeta = document.getElementById('translator-meta');
  const translatorRunBtn = document.getElementById('translator-run-btn');

  function setModalTranslateLang(lang) {
    trModalLang = lang === 'darija' ? 'darija' : 'en';
    try { localStorage.setItem('snc_tr_modal_lang', trModalLang); } catch (_) {}
    document.querySelectorAll('[data-tr-modal-lang]').forEach((btn) => {
      const active = btn.dataset.trModalLang === trModalLang;
      btn.classList.toggle('active', active);
      btn.setAttribute('aria-pressed', active ? 'true' : 'false');
    });
    if (translatorOutput) {
      translatorOutput.dir = trModalLang === 'darija' ? 'rtl' : 'ltr';
    }
  }
  setModalTranslateLang(trModalLang);

  async function runModalTranslate() {
    if (!translatorInput || !translatorOutput) return;
    const raw = translatorInput.value.trim();
    if (!raw) {
      notify('Paste Spanish text first');
      translatorInput.focus();
      return;
    }
    if (translatorRunBtn) translatorRunBtn.disabled = true;
    translatorOutput.dir = trModalLang === 'darija' ? 'rtl' : 'ltr';
    translatorOutput.textContent = 'Translating...';
    if (translatorMeta) translatorMeta.textContent = trModalLang === 'darija' ? 'الدارجة المغربية · $0' : 'English · $0';
    try {
      const res = await translateSpanishText(raw, trModalLang);
      if (res && res.ok) {
        translatorOutput.textContent = res.translation;
        if (translatorMeta) {
          const speed = res.cached ? 'Cached (0ms)' : `${Math.round(Number(res.latency_ms || 0))}ms`;
          translatorMeta.textContent = `${trModalLang === 'darija' ? 'الدارجة المغربية' : 'English'} · $0 · ${speed}`;
        }
      } else {
        translatorOutput.dir = 'ltr';
        translatorOutput.textContent = res?.error || 'Translation unavailable (Pocket AI offline)';
      }
    } catch (err) {
      if (err.message !== 'AUTH_REQUIRED') {
        translatorOutput.dir = 'ltr';
        translatorOutput.textContent = `Translation error: ${err.message}`;
      }
    } finally {
      if (translatorRunBtn) translatorRunBtn.disabled = false;
    }
  }

  document.getElementById('translator-close-btn')?.addEventListener('click', () => translatorDialog?.close());
  document.getElementById('translator-run-btn')?.addEventListener('click', runModalTranslate);
  document.getElementById('translator-clear-btn')?.addEventListener('click', () => {
    if (translatorInput) { translatorInput.value = ''; translatorInput.focus(); }
    if (translatorOutput) { translatorOutput.dir = trModalLang === 'darija' ? 'rtl' : 'ltr'; translatorOutput.textContent = 'Your translation will appear here.'; }
    if (translatorMeta) translatorMeta.textContent = 'Translation';
  });
  document.getElementById('translator-copy-btn')?.addEventListener('click', async () => {
    const out = (translatorOutput?.textContent || '').trim();
    if (!out || out === 'Your translation will appear here.' || out === 'Translating...') {
      notify('Translate text first before copying');
      return;
    }
    try {
      await navigator.clipboard.writeText(out);
      notify('Translation copied');
    } catch (_) {
      notify('Copy failed — select text manually');
    }
  });
  translatorInput?.addEventListener('keydown', (e) => {
    if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') {
      e.preventDefault();
      runModalTranslate();
    }
  });

  document.addEventListener('click', async (e) => {
    const openBtn = e.target.closest('[data-open-translator]');
    if (openBtn) {
      if (drawer?.open) closeDrawer();
      if (translatorDialog && !translatorDialog.open) {
        setModalTranslateLang(trModalLang);
        translatorDialog.showModal();
        setTimeout(() => translatorInput?.focus(), 40);
      }
      return;
    }

    const modalLangBtn = e.target.closest('[data-tr-modal-lang]');
    if (modalLangBtn) {
      setModalTranslateLang(modalLangBtn.dataset.trModalLang);
      if (translatorInput?.value.trim()) runModalTranslate();
      return;
    }

    const trBtn = e.target.closest('[data-translate-lang]');
    if (!trBtn) return;
    const wrap = trBtn.closest('.inline-tr-wrap');
    if (!wrap) return;
    const lang = trBtn.dataset.translateLang === 'darija' ? 'darija' : 'en';
    const box = wrap.querySelector('.inline-tr-box');
    const barButtons = wrap.querySelectorAll('[data-translate-lang]');
    const srcText = readTranslateSource(wrap);
    if (!srcText || !box) {
      notify('No Spanish text to translate here yet');
      return;
    }

    if (!box.hidden && trBtn.classList.contains('active') && !box.classList.contains('is-error') && box.dataset.lastSource === srcText) {
      box.hidden = true;
      barButtons.forEach((b) => b.classList.remove('active'));
      if (wrap.dataset.trText) trOpenState.delete(wrap.dataset.trText);
      return;
    }

    barButtons.forEach((b) => {
      b.disabled = true;
      b.classList.toggle('active', b === trBtn);
    });
    box.hidden = false;
    box.classList.remove('is-error');
    box.dir = lang === 'darija' ? 'rtl' : 'ltr';
    box.dataset.lastSource = srcText;
    box.textContent = 'Translating...';

    try {
      const res = await translateSpanishText(srcText, lang);
      if (res && res.ok) {
        box.dir = lang === 'darija' ? 'rtl' : 'ltr';
        box.textContent = res.translation;
        if (wrap.dataset.trText) trOpenState.set(wrap.dataset.trText, lang);
      } else {
        box.classList.add('is-error');
        box.dir = 'ltr';
        box.textContent = res?.error || 'Pocket AI unavailable';
      }
    } catch (err) {
      if (err.message !== 'AUTH_REQUIRED') {
        box.classList.add('is-error');
        box.dir = 'ltr';
        box.textContent = `Translate error: ${err.message}`;
      }
    } finally {
      barButtons.forEach((b) => { b.disabled = false; });
    }
  });

  async function boot() {
    initProgressiveDisclosure();
    try {
      const auth = await api('GET', 'api/v1/auth/status');
      if (auth && auth.authenticated === false) {
        showAuthGate('');
        return;
      }
    } catch (_) {
      // Offline or unreachable — fall through to refreshRuntime so offline banner surfaces cleanly
    }
    if (!applyHashRoute(window.location.hash, { suppressHash: true })) {
      selectWorkspace('today');
    } else if (!window.location.hash) {
      selectWorkspace('today');
    }
    refreshRuntime(true, true);
    refreshProfilesOverview(true);
    if (activeWorkspace !== 'today') refreshActiveBlockNow(true);
    startPolling();
  }
  boot();
})();
