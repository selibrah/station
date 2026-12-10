(function () {
  'use strict';

  const SVG_NS = 'http://www.w3.org/2000/svg';
  const API_BASE = (() => {
    const b = window.location.pathname.replace(/\/reels(?:\/.*)?$/, '');
    return b === '/' ? '' : b;
  })();

  const ACCOUNT_COLORS = {
    sofia: '#22d3ee',
    carlos: '#34d399',
    hector: '#fbbf24',
    lupita: '#a78bfa',
    elena: '#fb7185',
    marisol: '#f97316',
  };

  const state = {
    fleet: null,
    selectedKey: 'all',
    activeTab: 'charts',
    filter: 'all',
    sort: 'views',
    query: '',
    currentCaption: '',
  };

  const $ = (id) => document.getElementById(id);

  function apiUrl(path) {
    if (!path) return '';
    if (/^https?:\/\//i.test(path)) return path;
    const norm = path.startsWith('/') ? path : '/' + path;
    if (API_BASE && (norm === API_BASE || norm.startsWith(API_BASE + '/'))) return norm;
    return API_BASE + norm;
  }

  function el(tag, attrs, ...children) {
    const node = document.createElement(tag);
    if (attrs && typeof attrs === 'object') {
      Object.entries(attrs).forEach(([k, v]) => {
        if (v === undefined || v === null || v === false) return;
        if (k === 'className') node.className = String(v);
        else if (k === 'textContent') node.textContent = String(v);
        else if (k === 'style' && typeof v === 'object') Object.assign(node.style, v);
        else if (k.startsWith('on') && typeof v === 'function') node.addEventListener(k.slice(2).toLowerCase(), v);
        else node.setAttribute(k, v === true ? '' : String(v));
      });
    }
    children.flat().forEach((c) => {
      if (c === undefined || c === null || c === false) return;
      node.appendChild(typeof c === 'string' || typeof c === 'number' ? document.createTextNode(String(c)) : c);
    });
    return node;
  }

  function svgEl(tag, attrs, ...children) {
    const node = document.createElementNS(SVG_NS, tag);
    if (attrs && typeof attrs === 'object') {
      Object.entries(attrs).forEach(([k, v]) => {
        if (v === undefined || v === null || v === false) return;
        if (k === 'textContent') node.textContent = String(v);
        else if (k.startsWith('on') && typeof v === 'function') node.addEventListener(k.slice(2).toLowerCase(), v);
        else node.setAttribute(k, String(v));
      });
    }
    children.flat().forEach((c) => {
      if (c === undefined || c === null || c === false) return;
      node.appendChild(typeof c === 'string' || typeof c === 'number' ? document.createTextNode(String(c)) : c);
    });
    return node;
  }

  function clearNode(node) {
    while (node && node.firstChild) node.removeChild(node.firstChild);
  }

  function fmtNum(n) {
    const v = Number(n || 0);
    if (v >= 1000000) return (v / 1000000).toFixed(2) + 'M';
    if (v >= 1000) return (v / 1000).toFixed(1) + 'K';
    return String(Math.round(v));
  }

  function fmtUsd(n) {
    const v = Number(n || 0);
    return '$' + v.toFixed(v >= 100 ? 0 : 2);
  }

  function acctColor(pk) {
    const key = String(pk || '').toLowerCase();
    return ACCOUNT_COLORS[key] || '#38bdf8';
  }

  function videoCommentCount(v) {
    return Math.max(Number(v.comments || 0), Number(v.ledger_comments_count || 0));
  }

  function videoCommentRate(v) {
    if (v.comment_rate_pct !== undefined && v.comment_rate_pct !== null) {
      return Number(v.comment_rate_pct || 0);
    }
    const views = Number(v.views || 0);
    const cm = videoCommentCount(v);
    if (views <= 0 || cm <= 0) return 0;
    return Number(((cm / views) * 100).toFixed(2));
  }

  function shortNodeTag(label) {
    const low = String(label || '').toLowerCase();
    if (low.includes('phone #2') || low.includes('redmi') || low.includes('phone2')) return 'P2';
    return 'P1';
  }

  function shortGene(g) {
    if (!g) return '';
    return String(g).replace(/^hook::/i, '').replace(/_/g, ' ');
  }

  function statusTone(st) {
    const s = String(st || '').toLowerCase();
    if (s === 'published') return 'chip-emerald';
    if (s === 'scheduled' || s === 'publishing') return 'chip-amber';
    if (s === 'failed' || s === 'unconfirmed_locked') return 'chip-rose';
    return '';
  }

  function dedupeFleetPayload(data) {
    if (!data || !Array.isArray(data.accounts)) return data;
    const seen = new Set();
    const cleanAccs = [];
    data.accounts.forEach((a) => {
      const pk = String((a && a.page_key) || '').trim().toLowerCase();
      if (!pk || seen.has(pk)) return;
      seen.add(pk);
      cleanAccs.push(a);
    });
    if (cleanAccs.length !== data.accounts.length) {
      data = Object.assign({}, data, { accounts: cleanAccs });
    }
    return data;
  }

  async function apiFetch(path, opts) {
    const resp = await fetch(apiUrl(path), Object.assign({ credentials: 'same-origin' }, opts || {}));
    const data = await resp.json().catch(() => ({}));
    if (resp.status === 401) {
      showAuth();
      throw new Error('auth_required');
    }
    if (!resp.ok) throw new Error(data.error || ('HTTP ' + resp.status));
    return data;
  }

  function showAuth(msg) {
    $('authCard').classList.remove('hidden');
    $('appView').classList.add('hidden');
    $('syncMeta').textContent = 'Sign in required';
    if (msg) {
      $('authErr').textContent = msg;
      $('authErr').classList.remove('hidden');
    }
  }

  function showApp() {
    $('authCard').classList.add('hidden');
    $('appView').classList.remove('hidden');
  }

  function getAllAccounts() {
    return (state.fleet && state.fleet.accounts) || [];
  }

  function getScopedAccounts() {
    const accs = getAllAccounts();
    if (state.selectedKey === 'all') return accs;
    return accs.filter((a) => a.page_key === state.selectedKey);
  }

  function flattenScopedVideos(accs) {
    const out = [];
    accs.forEach((acc) => {
      const pTag = shortNodeTag(acc.node_label);
      (acc.videos || []).forEach((v) => {
        out.push(Object.assign({}, v, {
          _page_name: acc.page_name || acc.page_key,
          _page_key: acc.page_key,
          _node_tag: pTag,
          _bio_slug: acc.bio_slug || '',
          _bio_link: acc.bio_link || '',
        }));
      });
    });
    return out;
  }

  function collectVideos() {
    const out = flattenScopedVideos(getScopedAccounts());
    const q = state.query.trim().toLowerCase();
    const filtered = out.filter((v) => {
      if (state.filter === 'playable' && !v.video_url) return false;
      if (state.filter === 'breakout' && Number(v.views_vs_avg || 0) < 1.5) return false;
      if (state.filter === 'commented' && videoCommentCount(v) <= 0) return false;
      if (state.filter === 'published' && String(v.status || '').toLowerCase() !== 'published') return false;
      if (state.filter === 'scheduled' && String(v.status || '').toLowerCase() !== 'scheduled') return false;
      if (q) {
        const hay = [v.caption, v.filename, v.hook_gene, v._page_name, v.published].join(' ').toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    filtered.sort((a, b) => {
      if (state.sort === 'comment_rate') {
        return (videoCommentRate(b) - videoCommentRate(a)) || (videoCommentCount(b) - videoCommentCount(a)) || (Number(b.views || 0) - Number(a.views || 0));
      }
      if (state.sort === 'clicks') return (Number(b.est_clicks || 0) - Number(a.est_clicks || 0)) || (Number(b.views || 0) - Number(a.views || 0));
      if (state.sort === 'comments') {
        return (videoCommentCount(b) - videoCommentCount(a)) || (Number(b.views || 0) - Number(a.views || 0));
      }
      if (state.sort === 'revenue') return (Number(b.est_revenue_usd || 0) - Number(a.est_revenue_usd || 0)) || (Number(b.views || 0) - Number(a.views || 0));
      if (state.sort === 'playable') return ((b.video_url ? 1 : 0) - (a.video_url ? 1 : 0)) || (Number(b.views || 0) - Number(a.views || 0));
      return (Number(b.views || 0) - Number(a.views || 0)) || ((b.video_url ? 1 : 0) - (a.video_url ? 1 : 0));
    });
    return filtered;
  }

  function selectTab(tabId, opts) {
    const valid = ['charts', 'reels', 'ops'];
    const target = valid.includes(tabId) ? tabId : 'charts';
    state.activeTab = target;
    const tabs = Array.from(document.querySelectorAll('#viewTablist [role="tab"]'));
    tabs.forEach((btn) => {
      const active = btn.dataset.tab === target;
      btn.setAttribute('aria-selected', active ? 'true' : 'false');
      btn.toggleAttribute('focusgroupstart', active);
      const panel = $('panel-' + btn.dataset.tab);
      if (panel) {
        if (active) {
          panel.hidden = false;
          panel.setAttribute('tabindex', '0');
        } else {
          panel.hidden = 'until-found';
          panel.removeAttribute('tabindex');
        }
      }
      if (active) {
        try {
          btn.scrollIntoView({ block: 'nearest', inline: 'nearest' });
        } catch (_) {}
        if (opts && opts.focusTab) btn.focus();
      }
    });
  }

  function renderAccountStrip() {
    const strip = $('accountStrip');
    clearNode(strip);
    const accs = getAllAccounts();
    const totalViews = accs.reduce((s, a) => s + Number((a.summary || {}).total_views || (a.summary || {}).page_views_30d || 0), 0);

    strip.appendChild(
      el(
        'button',
        {
          className: 'acc-pill',
          type: 'button',
          'aria-pressed': state.selectedKey === 'all' ? 'true' : 'false',
          onClick: () => { state.selectedKey = 'all'; renderAll(); },
        },
        el('span', { textContent: 'All (' + accs.length + ')' }),
        el('span', { className: 'pill-meta', textContent: fmtNum(totalViews) })
      )
    );

    accs.forEach((acc) => {
      const sum = acc.summary || {};
      const views = Number(sum.total_views || sum.page_views_30d || 0);
      const firstName = (acc.page_name || acc.page_key).split(' ')[0];
      const displayName = acc.page_key === 'lupita' ? 'Lupita' : firstName;
      strip.appendChild(
        el(
          'button',
          {
            className: 'acc-pill',
            type: 'button',
            'aria-pressed': state.selectedKey === acc.page_key ? 'true' : 'false',
            onClick: () => { state.selectedKey = acc.page_key; renderAll(); },
          },
          el('span', { className: 'node-tag', textContent: shortNodeTag(acc.node_label) }),
          el('span', { textContent: displayName }),
          el('span', { className: 'pill-meta', textContent: (sum.total_videos || 0) + 'v · ' + fmtNum(views) })
        )
      );
    });
  }

  function renderNodesBar() {
    const bar = $('nodesBar');
    clearNode(bar);
    const nodes = (state.fleet && state.fleet.nodes) || [];
    nodes.forEach((n) => {
      bar.appendChild(
        el('span', {
          className: 'node-badge ' + (n.ok ? 'ok' : 'err'),
          textContent: (n.ok ? '● ' : '○ ') + (n.node_label || n.node_id) + ' (' + (n.accounts_count || 0) + ')',
        })
      );
    });
    const rt = ((state.fleet && state.fleet.telemetry) || {}).runtime || {};
    const p2Err = Number(rt.p2_401_24h || 0);
    bar.appendChild(
      el('span', {
        className: 'node-badge ' + (p2Err === 0 ? 'ok' : 'err'),
        textContent: p2Err === 0 ? '● ManyChat P2: 0 401s (24h)' : ('○ ManyChat P2: ' + p2Err + ' 401s'),
      })
    );
  }

  function renderSummary() {
    const grid = $('summaryGrid');
    clearNode(grid);
    const accs = getScopedAccounts();
    const totalVideos = accs.reduce((s, a) => s + Number((a.summary || {}).total_videos || 0), 0);
    const playable = accs.reduce((s, a) => s + (a.videos || []).filter((v) => !!v.video_url).length, 0);
    const dedupViews = accs.reduce((s, a) => s + Number((a.summary || {}).total_views || (a.summary || {}).page_views_30d || 0), 0);
    const clicks = accs.reduce((s, a) => s + Number((a.summary || {}).linktwin_clicks || (a.summary || {}).est_clicks || 0), 0);
    const metaComments = accs.reduce((s, a) => s + Number((a.summary || {}).total_comments_meta || 0), 0);
    const totalReplies = accs.reduce((s, a) => s + Number((a.summary || {}).total_replies_sent || (a.summary || {}).replied_count || 0), 0);
    const dmReplied = accs.reduce((s, a) => s + Number((a.summary || {}).dm_replied_count || (a.summary || {}).dm_count || 0), 0);
    const replied24h = accs.reduce((s, a) => s + Number((a.summary || {}).replied_24h || 0), 0);
    const sales = accs.reduce((s, a) => s + Number((a.summary || {}).sales_usd_30d || (a.summary || {}).est_revenue_usd || 0), 0);
    const single = accs.length === 1 ? accs[0] : null;
    const lt = ((state.fleet && state.fleet.telemetry) || {}).linktwin || {};
    const usPct = lt.us_pct_external !== undefined && lt.us_pct_external !== null ? Number(lt.us_pct_external) : null;

    const holdSub = single && single.summary && single.summary.hold_3s_pct != null
      ? '3s Hold ' + Number(single.summary.hold_3s_pct).toFixed(1) + '%'
      : playable + ' MP4 playable';

    const clickSub = single && single.bio_slug
      ? 'slug: ' + single.bio_slug
      : (usPct != null ? ('US+PR ' + usPct.toFixed(1) + '% · ' + (lt.morocco_dev_clicks || 0) + ' dev') : 'LinkTw.in US bio clicks');

    const replySub = replied24h > 0
      ? ('+' + replied24h + ' in 24h · ' + dmReplied + ' DMs')
      : (metaComments + ' Meta cmts · ' + dmReplied + ' DMs');

    const revSub = single && single.summary && single.summary.orders_30d
      ? single.summary.orders_30d + ' orders'
      : (lt.purchases ? (lt.purchases + ' buys · ' + (lt.added_to_cart || 0) + ' ATCs') : 'Amazon 150% CC');

    const tiles = [
      { k: 'Clean Views', v: fmtNum(dedupViews), sub: totalVideos + ' Reels · ' + holdSub, cls: 'cyan' },
      { k: 'Bio Clicks', v: fmtNum(clicks), sub: clickSub, cls: usPct != null && usPct < 70 ? 'amber' : '' },
      { k: 'Replies & DMs', v: fmtNum(totalReplies), sub: replySub, cls: 'amber' },
      { k: 'Revenue (Lens)', v: fmtUsd(sales), sub: revSub, cls: 'emerald' },
    ];

    tiles.forEach((t) => {
      grid.appendChild(
        el(
          'div',
          { className: 'stat-tile' },
          el('div', { className: 'stat-label', textContent: t.k }),
          el('div', { className: 'stat-val ' + t.cls, textContent: t.v }),
          el('div', { className: 'stat-sub', textContent: t.sub })
        )
      );
    });
  }

  /* ======================== 4 INTERACTIVE CHARTS ======================== */
  function renderChartAccountBars() {
    const box = $('chartAccountBars');
    clearNode(box);
    const accs = getAllAccounts().slice().sort((a, b) => {
      const va = Number((a.summary || {}).total_views || (a.summary || {}).page_views_30d || 0);
      const vb = Number((b.summary || {}).total_views || (b.summary || {}).page_views_30d || 0);
      return vb - va;
    });
    $('chartViewsBadge').textContent = accs.length + ' accounts';
    if (!accs.length) {
      box.appendChild(el('div', { className: 'empty-box', textContent: 'No accounts synced yet.' }));
      return;
    }
    const maxLog = Math.max(1, ...accs.map((a) => Math.log10(Math.max(10, Number((a.summary || {}).total_views || (a.summary || {}).page_views_30d || 0) + 10))));

    accs.forEach((acc) => {
      const sum = acc.summary || {};
      const views = Number(sum.total_views || sum.page_views_30d || 0);
      const clicks = Number(sum.linktwin_clicks || sum.est_clicks || 0);
      const hold = sum.hold_3s_pct != null ? Number(sum.hold_3s_pct).toFixed(1) + '% hold' : (sum.total_videos || 0) + ' Reels';
      const pct = views > 0 ? Math.max(6, Math.min(100, (Math.log10(views + 10) / maxLog) * 100)) : 2;
      const color = acctColor(acc.page_key);
      const isSelected = state.selectedKey === acc.page_key;

      const row = el(
        'button',
        {
          type: 'button',
          className: 'acc-bar-row' + (isSelected ? ' selected' : ''),
          onClick: () => {
            state.selectedKey = isSelected ? 'all' : acc.page_key;
            renderAll();
          },
        },
        el(
          'div',
          { className: 'acc-bar-top' },
          el(
            'span',
            { className: 'acc-bar-name' },
            el('span', { className: 'acc-bar-dot', style: { background: color } }),
            el('span', { textContent: (acc.page_name || acc.page_key).split(' ')[0] + ' (' + shortNodeTag(acc.node_label) + ')' })
          ),
          el(
            'span',
            { className: 'acc-bar-nums' },
            el('strong', { textContent: fmtNum(views) }),
            ' views · ',
            el('strong', { textContent: fmtNum(clicks) }),
            ' clicks · ' + hold
          )
        ),
        el(
          'div',
          { className: 'bar-track' },
          el('div', { className: 'bar-fill', style: { width: pct.toFixed(1) + '%', background: color } })
        )
      );
      box.appendChild(row);
    });
  }

  function renderChartScatter() {
    const box = $('chartScatter');
    clearNode(box);
    const vids = flattenScopedVideos(getScopedAccounts()).filter((v) => Number(v.views || 0) > 0);
    const highIntent = vids.filter((v) => videoCommentRate(v) >= 0.15).length;
    $('chartScatterBadge').textContent = highIntent + ' ≥ 0.15% cmt';

    if (!vids.length) {
      box.appendChild(el('div', { className: 'empty-box', textContent: 'No Reels with views > 0 in current scope.' }));
      return;
    }

    const W = 420;
    const H = 216;
    const padL = 38;
    const padR = 14;
    const padT = 16;
    const padB = 28;
    const plotW = W - padL - padR;
    const plotH = H - padT - padB;

    const maxViews = Math.max(1000, ...vids.map((v) => Number(v.views || 0)));
    const minLogX = 1;
    const maxLogX = Math.max(4, Math.ceil(Math.log10(maxViews * 1.2)));
    const maxRate = Math.max(0.5, ...vids.map((v) => videoCommentRate(v))) * 1.15;

    const xFor = (views) => {
      const lx = Math.log10(Math.max(10, Number(views || 10)));
      return padL + ((lx - minLogX) / (maxLogX - minLogX)) * plotW;
    };
    const yFor = (rate) => {
      const clamped = Math.max(0, Math.min(maxRate, Number(rate || 0)));
      return padT + plotH - (clamped / maxRate) * plotH;
    };

    const svg = svgEl('svg', {
      class: 'scatter-svg',
      viewBox: '0 0 ' + W + ' ' + H,
      role: 'img',
      'aria-label': 'Scatter chart comparing Reel views to comment rate percentage',
    });

    // Horizontal Y-gridlines
    [0, maxRate * 0.5, maxRate].forEach((val) => {
      const y = yFor(val);
      svg.appendChild(svgEl('line', { x1: padL, y1: y, x2: W - padR, y2: y, stroke: 'rgba(148,163,184,0.18)', 'stroke-width': 1 }));
      svg.appendChild(svgEl('text', {
        x: padL - 5, y: y + 3, 'text-anchor': 'end', fill: '#94a3b8', 'font-size': 9, 'font-family': 'JetBrains Mono, monospace',
        textContent: val.toFixed(2) + '%',
      }));
    });

    // Vertical log X-gridlines
    for (let exp = 2; exp <= maxLogX; exp += 1) {
      const vTick = Math.pow(10, exp);
      const x = xFor(vTick);
      svg.appendChild(svgEl('line', { x1: x, y1: padT, x2: x, y2: padT + plotH, stroke: 'rgba(148,163,184,0.14)', 'stroke-width': 1 }));
      svg.appendChild(svgEl('text', {
        x: x, y: H - 9, 'text-anchor': 'middle', fill: '#94a3b8', 'font-size': 9, 'font-family': 'JetBrains Mono, monospace',
        textContent: fmtNum(vTick),
      }));
    }

    // 0.15% target dashed line
    if (0.15 <= maxRate) {
      const yTarget = yFor(0.15);
      svg.appendChild(svgEl('line', {
        x1: padL, y1: yTarget, x2: W - padR, y2: yTarget,
        stroke: '#fbbf24', 'stroke-width': 1.2, 'stroke-dasharray': '4 3',
      }));
      svg.appendChild(svgEl('text', {
        x: W - padR - 2, y: yTarget - 3, 'text-anchor': 'end', fill: '#fbbf24', 'font-size': 8.5, 'font-family': 'JetBrains Mono, monospace',
        textContent: '0.15% intent floor',
      }));
    }

    // Bubbles
    vids.forEach((v) => {
      const views = Number(v.views || 0);
      const rate = videoCommentRate(v);
      const cm = videoCommentCount(v);
      const cx = xFor(views);
      const cy = yFor(rate);
      const r = Math.max(4.5, Math.min(11, 4 + Math.log10(cm + 1) * 3));
      const color = acctColor(v._page_key);
      const titleTxt = v._page_name.split(' ')[0] + ' · ' + fmtNum(views) + ' views · ' + cm + ' cmts (' + rate.toFixed(2) + '%) — ' + (v.caption || v.filename || '').slice(0, 60);

      const dot = svgEl(
        'circle',
        {
          class: 'scatter-dot',
          cx: cx.toFixed(1),
          cy: cy.toFixed(1),
          r: r.toFixed(1),
          fill: color,
          'fill-opacity': '0.82',
          tabindex: '0',
          role: 'button',
          'aria-label': titleTxt,
          onClick: () => openVideoModal(v),
          onKeydown: (ev) => {
            if (ev.key === 'Enter' || ev.key === ' ') {
              ev.preventDefault();
              openVideoModal(v);
            }
          },
        },
        svgEl('title', { textContent: titleTxt })
      );
      svg.appendChild(dot);
    });

    box.appendChild(svg);

    // Compact color legend
    const seenKeys = [];
    vids.forEach((v) => { if (!seenKeys.includes(v._page_key)) seenKeys.push(v._page_key); });
    const legend = el('div', { className: 'chart-legend' });
    seenKeys.forEach((pk) => {
      legend.appendChild(
        el(
          'span',
          { className: 'legend-item' },
          el('span', { className: 'legend-swatch', style: { background: acctColor(pk) } }),
          pk.charAt(0).toUpperCase() + pk.slice(1)
        )
      );
    });
    box.appendChild(legend);
  }

  function renderChartFunnel() {
    const box = $('chartFunnel');
    clearNode(box);
    const accs = getScopedAccounts();
    const sumField = (k) => accs.reduce((s, a) => s + Number((a.summary || {})[k] || 0), 0);

    const metaCmts = sumField('total_comments_meta');
    const pubRep = sumField('public_replied_count');
    const c2dmRep = sumField('c2dm_replied_count');
    const dmRep = sumField('dm_replied_count');
    const dmNudges = sumField('dm_nudge_replied_count') || sumField('dm_nudge_count');
    const totalSent = sumField('total_replies_sent') || (pubRep + c2dmRep + dmRep + dmNudges);
    const waiting = sumField('waiting_count');
    const skipped = sumField('skipped_count');
    const replied24h = sumField('replied_24h');
    const rt = ((state.fleet && state.fleet.telemetry) || {}).runtime || {};
    const p2Err = Number(rt.p2_401_24h || 0);

    $('chartFunnelBadge').textContent = fmtNum(totalSent) + ' replies sent';

    const rows = [
      { label: 'Meta Reel Comments', val: metaCmts, color: '#22d3ee' },
      { label: 'Direct DMs Replied', val: dmRep, color: '#34d399' },
      { label: 'Public Comment Replies', val: pubRep, color: '#38bdf8' },
      { label: 'C2DM Handshakes Sent', val: c2dmRep, color: '#a78bfa' },
      { label: 'DM Follow-Up Nudges', val: dmNudges, color: '#fbbf24' },
    ];
    const maxVal = Math.max(1, ...rows.map((r) => r.val));

    rows.forEach((r) => {
      const pct = r.val > 0 ? Math.max(4, Math.min(100, (r.val / maxVal) * 100)) : 0;
      box.appendChild(
        el(
          'div',
          { className: 'funnel-row' },
          el(
            'div',
            { className: 'funnel-head' },
            el('span', { textContent: r.label }),
            el('span', { className: 'funnel-val', textContent: fmtNum(r.val) })
          ),
          el(
            'div',
            { className: 'bar-track' },
            el('div', { className: 'bar-fill', style: { width: pct.toFixed(1) + '%', background: r.color } })
          )
        )
      );
    });

    box.appendChild(
      el(
        'div',
        { className: 'mini-kpi-strip' },
        el('div', { className: 'mini-kpi' }, el('div', { className: 'k', textContent: 'Replies 24h' }), el('div', { className: 'v', style: { color: 'var(--emerald)' }, textContent: '+' + replied24h })),
        el('div', { className: 'mini-kpi' }, el('div', { className: 'k', textContent: 'Wait / Skip' }), el('div', { className: 'v', textContent: waiting + ' / ' + skipped })),
        el('div', { className: 'mini-kpi' }, el('div', { className: 'k', textContent: 'P2 401s (24h)' }), el('div', { className: 'v', style: { color: p2Err === 0 ? 'var(--emerald)' : 'var(--rose)' }, textContent: String(p2Err) }))
      )
    );
  }

  function renderChartGeo() {
    const box = $('chartGeo');
    clearNode(box);
    const lt = ((state.fleet && state.fleet.telemetry) || {}).linktwin || {};
    const ext = Number(lt.external_total || 0);
    const us = Number(lt.us_clicks || 0);
    const ma = Number(lt.morocco_dev_clicks || 0);
    const otherExt = Math.max(0, ext - us);
    const grand = Math.max(1, us + otherExt + ma);
    const usPct = lt.us_pct_external !== undefined && lt.us_pct_external !== null
      ? Number(lt.us_pct_external)
      : (ext > 0 ? Number(((us / ext) * 100).toFixed(1)) : null);

    const badge = $('chartGeoBadge');
    if (usPct != null) {
      badge.textContent = 'US+PR ' + usPct.toFixed(1) + '%';
      badge.className = 'chip ' + (usPct >= 70 ? 'chip-emerald' : 'chip-amber');
    } else {
      badge.textContent = 'No Geo Cache';
      badge.className = 'chip';
    }

    if (ext === 0 && ma === 0) {
      box.appendChild(el('div', { className: 'empty-box', textContent: 'Run LinkTw.in sync on Phone #1 to populate country & US% breakdown.' }));
    } else {
      const usW = (us / grand) * 100;
      const othW = (otherExt / grand) * 100;
      const maW = (ma / grand) * 100;

      const barWrap = el(
        'div',
        { className: 'geo-bar-wrap' },
        el('span', { className: 'geo-floor-tag', style: { left: '70%' }, textContent: '70% floor' }),
        el(
          'div',
          { className: 'geo-stack' },
          el('div', { className: 'geo-floor-line', style: { left: '70%' } }),
          el('div', { className: 'geo-seg us', style: { width: usW.toFixed(1) + '%' }, title: 'US+PR: ' + us }),
          el('div', { className: 'geo-seg other', style: { width: othW.toFixed(1) + '%' }, title: 'LATAM/Other: ' + otherExt }),
          el('div', { className: 'geo-seg ma', style: { width: maW.toFixed(1) + '%' }, title: 'Morocco Dev: ' + ma })
        )
      );
      box.appendChild(barWrap);

      const chips = el('div', { className: 'geo-chips' });
      chips.appendChild(el('span', { className: 'chip chip-emerald', textContent: 'US+PR: ' + us + (usPct != null ? ' (' + usPct.toFixed(1) + '%)' : '') }));
      chips.appendChild(el('span', { className: 'chip chip-cyan', textContent: 'Other Ext: ' + otherExt }));
      chips.appendChild(el('span', { className: 'chip ' + (ma > 0 ? 'chip-rose' : ''), textContent: 'MA Dev: ' + ma }));
      box.appendChild(chips);
    }

    const totals = (state.fleet && state.fleet.totals) || {};
    box.appendChild(
      el(
        'div',
        { className: 'mini-kpi-strip' },
        el('div', { className: 'mini-kpi' }, el('div', { className: 'k', textContent: 'Ext Clicks' }), el('div', { className: 'v', textContent: fmtNum(ext || totals.clicks || 0) })),
        el('div', { className: 'mini-kpi' }, el('div', { className: 'k', textContent: 'Lens ATC' }), el('div', { className: 'v', style: { color: 'var(--amber)' }, textContent: fmtNum(lt.added_to_cart || totals.added_to_cart || 0) })),
        el('div', { className: 'mini-kpi' }, el('div', { className: 'k', textContent: 'Buys / Rev' }), el('div', { className: 'v', style: { color: 'var(--emerald)' }, textContent: (lt.purchases || totals.purchases || 0) + ' · ' + fmtUsd(lt.sales_usd || totals.sales_usd || 0) }))
      )
    );
  }

  function renderCharts() {
    renderChartAccountBars();
    renderChartScatter();
    renderChartFunnel();
    renderChartGeo();
  }

  /* ======================== TAB 3: HEALTH & OPS ======================== */
  function renderOps() {
    const grid = $('opsGrid');
    clearNode(grid);
    const fleet = state.fleet || {};
    const totals = fleet.totals || {};
    const tel = fleet.telemetry || {};
    const rt = tel.runtime || {};
    const lt = tel.linktwin || {};
    const accs = getAllAccounts();

    // Card 1: Reply & ManyChat Engine (24h)
    const p2Err = Number(rt.p2_401_24h || 0);
    const c1 = el(
      'article',
      { className: 'ops-card' },
      el('h3', {}, 'Reply & ManyChat Engine (24h)', el('span', { className: 'chip ' + (p2Err === 0 ? 'chip-emerald' : 'chip-rose'), textContent: p2Err === 0 ? 'CLEAN' : (p2Err + ' 401s') })),
      el('div', { className: 'ops-kv' }, el('span', { textContent: 'ManyChat Phase 2 OK Events (24h)' }), el('span', { className: 'v', textContent: String(rt.p2_ok_24h || 0) })),
      el('div', { className: 'ops-kv' }, el('span', { textContent: 'Verified Brave Sends (24h)' }), el('span', { className: 'v', textContent: String(rt.brave_sends_24h || 0) })),
      el('div', { className: 'ops-kv' }, el('span', { textContent: 'Turn-Ownership / Dup Blocks (24h)' }), el('span', { className: 'v', textContent: String(rt.turn_blocks_24h || 0) })),
      el('div', { className: 'ops-kv' }, el('span', { textContent: 'Buyer Profiles (Total)' }), el('span', { className: 'v', textContent: fmtNum(rt.buyer_profiles_total || 0) })),
      el('div', { className: 'ops-kv' }, el('span', { textContent: 'Buyer Messages (In / Out · 24h)' }), el('span', { className: 'v', textContent: (rt.inbound_msgs_total || 0) + '/' + (rt.outbound_msgs_total || 0) + ' (+' + (rt.inbound_msgs_24h || 0) + '/+' + (rt.outbound_msgs_24h || 0) + ')' }))
    );

    // Card 2: Sync & Views Integrity
    const c2 = el(
      'article',
      { className: 'ops-card' },
      el('h3', {}, 'Fleet Sync & Views Integrity', el('span', { className: 'chip chip-cyan', textContent: (fleet.nodes || []).length + ' nodes' })),
      el('div', { className: 'ops-kv' }, el('span', { textContent: 'Meta Insights Synced' }), el('span', { className: 'v', textContent: fleet.meta_synced_at || '—' })),
      el('div', { className: 'ops-kv' }, el('span', { textContent: 'LinkTw.in API Synced' }), el('span', { className: 'v', textContent: lt.synced_at || '—' })),
      el('div', { className: 'ops-kv' }, el('span', { textContent: 'Deduped Reel Views Sum' }), el('span', { className: 'v', textContent: fmtNum(totals.video_views_sum || totals.views || 0) })),
      el('div', { className: 'ops-kv' }, el('span', { textContent: 'MBS 30d Unique Views' }), el('span', { className: 'v', textContent: fmtNum(totals.views || 0) })),
      el('div', { className: 'ops-kv' }, el('span', { textContent: 'Playable On-Device MP4s' }), el('span', { className: 'v', textContent: (totals.playable_videos || 0) + ' / ' + (totals.videos || 0) }))
    );

    // Card 3: 6-Account Matrix
    const c3 = el('article', { className: 'ops-card' }, el('h3', {}, 'Per-Account Replies & Clicks'));
    accs.forEach((a) => {
      const s = a.summary || {};
      const name = (a.page_name || a.page_key).split(' ')[0] + ' (' + shortNodeTag(a.node_label) + ')';
      const val = fmtNum(s.total_views || 0) + 'v · ' + fmtNum(s.linktwin_clicks || 0) + 'c · ' + (s.total_replies_sent || s.replied_count || 0) + ' rep' + (s.replied_24h ? ' (+' + s.replied_24h + ')' : '');
      c3.appendChild(el('div', { className: 'ops-kv' }, el('span', { textContent: name }), el('span', { className: 'v', textContent: val })));
    });

    // Card 4: Recent Warnings
    const warns = Array.isArray(rt.recent_warnings) ? rt.recent_warnings : [];
    const c4 = el(
      'article',
      { className: 'ops-card' },
      el('h3', {}, 'Recent Fleet Warnings (24h)', el('span', { className: 'chip ' + (warns.length ? 'chip-amber' : 'chip-emerald'), textContent: warns.length ? (warns.length + ' active') : 'ALL CLEAR' }))
    );
    if (!warns.length) {
      c4.appendChild(el('div', { className: 'muted', textContent: 'Zero warnings recorded across Phone #1 and Phone #2 in the last 24h.' }));
    } else {
      warns.forEach((w) => c4.appendChild(el('div', { className: 'warn-item', textContent: String(w) })));
    }

    grid.appendChild(c1);
    grid.appendChild(c2);
    grid.appendChild(c3);
    grid.appendChild(c4);
  }

  /* ======================== TAB 2: REELS & VIDEOS ======================== */
  function renderFilterPills() {
    const wrap = $('filterPills');
    clearNode(wrap);
    const defs = [
      ['all', 'All'],
      ['playable', '▶ Has Video'],
      ['breakout', '🔥 Breakout'],
      ['commented', '💬 Commented'],
      ['published', 'Published'],
      ['scheduled', 'Scheduled'],
    ];
    defs.forEach(([id, lbl]) => {
      wrap.appendChild(
        el('button', {
          className: 'filter-pill',
          type: 'button',
          'aria-pressed': state.filter === id ? 'true' : 'false',
          textContent: lbl,
          onClick: () => { state.filter = id; renderVideos(); renderFilterPills(); },
        })
      );
    });
  }

  function renderVideos() {
    const list = $('videoList');
    clearNode(list);
    const videos = collectVideos();
    if (!videos.length) {
      list.appendChild(el('div', { className: 'empty-box', textContent: 'No videos match this filter.' }));
      return;
    }

    videos.forEach((v) => {
      const thumbWrap = el('div', { className: 'reel-thumb-wrap' });
      if (v.thumb_url) {
        thumbWrap.appendChild(el('img', { className: 'reel-thumb', src: apiUrl(v.thumb_url), alt: '', loading: 'lazy' }));
      } else {
        thumbWrap.appendChild(el('span', { className: 'no-mp4-tag', textContent: v.video_url ? 'MP4\n9:16' : 'Meta\nReel' }));
      }
      if (v.video_url) {
        thumbWrap.appendChild(el('span', { className: 'play-badge', 'aria-hidden': 'true', textContent: '▶' }));
      }

      const cmCount = videoCommentCount(v);
      const cmRate = videoCommentRate(v);
      const vsAvg = Number(v.views_vs_avg || 0);
      const geneTxt = shortGene(v.hook_gene);

      const head = el(
        'div',
        { className: 'reel-head' },
        el('span', { className: 'chip chip-cyan', textContent: v._node_tag + ' · ' + v._page_name.split(' ')[0] }),
        el('span', { className: 'chip ' + statusTone(v.status), textContent: String(v.status || 'published') }),
        geneTxt ? el('span', { className: 'chip', textContent: geneTxt }) : null,
        vsAvg >= 1.5 ? el('span', { className: 'chip chip-emerald', textContent: vsAvg.toFixed(1) + '× avg' }) : null,
        cmRate > 0 ? el('span', { className: 'chip ' + (cmRate >= 0.15 ? 'chip-emerald' : 'chip-amber'), textContent: cmRate.toFixed(2) + '% cmt' }) : null
      );

      const metrics = el(
        'div',
        { className: 'reel-metrics' },
        el('div', { className: 'rm-item' }, el('span', { className: 'rm-k', textContent: 'Views' }), el('span', { className: 'rm-v views', textContent: fmtNum(v.views || 0) })),
        el('div', { className: 'rm-item' }, el('span', { className: 'rm-k', textContent: 'Est Clicks' }), el('span', { className: 'rm-v', textContent: fmtNum(v.est_clicks || 0) })),
        el('div', { className: 'rm-item' }, el('span', { className: 'rm-k', textContent: 'Comments' }), el('span', { className: 'rm-v', textContent: fmtNum(cmCount) })),
        el('div', { className: 'rm-item' }, el('span', { className: 'rm-k', textContent: 'Est Rev' }), el('span', { className: 'rm-v rev', textContent: fmtUsd(v.est_revenue_usd || 0) }))
      );

      const foot = el(
        'div',
        { className: 'reel-foot' },
        el('span', { textContent: v.filename || v.published || v.source || '' }),
        el('span', { className: 'open-hint', textContent: v.video_url ? 'Watch & Data →' : 'Full Data →' })
      );

      const card = el(
        'article',
        {
          className: 'reel-card',
          tabindex: '0',
          role: 'button',
          onClick: () => openVideoModal(v),
          onKeydown: (ev) => {
            if (ev.key === 'Enter' || ev.key === ' ') {
              ev.preventDefault();
              openVideoModal(v);
            }
          },
        },
        thumbWrap,
        el(
          'div',
          { className: 'reel-main' },
          head,
          el('h3', { className: 'reel-title', textContent: v.caption || v.filename || 'Untitled Reel' }),
          metrics,
          foot
        )
      );
      list.appendChild(card);
    });
  }

  function renderUnmatchedComments() {
    const wrap = $('unmatchedWrap');
    const list = $('unmatchedList');
    clearNode(list);
    const accs = getScopedAccounts();
    const all = [];
    accs.forEach((a) => {
      (a.unmatched_comments || []).forEach((c) => all.push(Object.assign({}, c, { _page: a.page_name })));
    });
    if (!all.length) {
      wrap.classList.add('hidden');
      return;
    }
    wrap.classList.remove('hidden');
    $('unmatchedSummary').textContent = 'Other Account Comments (' + all.length + ')';
    all.slice(0, 40).forEach((c) => list.appendChild(buildCommentCard(c)));
  }

  function buildCommentCard(c) {
    const st = String(c.status || '').toLowerCase();
    const stTone = st === 'replied' ? 'chip-emerald' : (st === 'waiting' ? 'chip-amber' : (st === 'skipped' ? 'chip-muted' : ''));
    const whyText = (st === 'skipped' || st === 'unconfirmed_locked' || st === 'failed_before_send')
      ? String(c.skip_summary || c.reason || '').trim()
      : '';
    return el(
      'div',
      { className: 'comment-card' },
      el(
        'div',
        { className: 'cm-top' },
        el('span', { className: 'cm-actor', textContent: (c.actor_name || 'Buyer') + (c._page ? ' · ' + c._page.split(' ')[0] : '') }),
        el(
          'div',
          { className: 'meta-chips' },
          c.score ? el('span', { className: 'chip', textContent: 'S:' + c.score }) : null,
          el('span', { className: 'chip ' + stTone, textContent: (c.channel || 'comment') + ' · ' + (c.status || '') })
        )
      ),
      c.inbound_text ? el('p', { className: 'cm-in', textContent: c.inbound_text }) : null,
      whyText ? el('p', { className: 'cm-why', textContent: 'Why: ' + whyText }) : null,
      c.outbound_text ? el('p', { className: 'cm-out', textContent: '↳ ' + c.outbound_text }) : null
    );
  }

  function openVideoModal(v) {
    const dlg = $('videoDialog');
    $('dlgBadge').textContent = v._node_tag + ' · ' + v._page_name;
    $('dlgTitle').textContent = v.filename || (v.caption || 'Reel').slice(0, 42);
    state.currentCaption = v.caption || '';

    const pWrap = $('dlgPlayerWrap');
    clearNode(pWrap);
    if (v.video_url) {
      const vid = el('video', {
        className: 'video-player',
        controls: true,
        playsinline: true,
        preload: 'metadata',
        poster: v.thumb_url ? apiUrl(v.thumb_url) : undefined,
      });
      vid.appendChild(el('source', { src: apiUrl(v.video_url), type: 'video/mp4' }));
      pWrap.appendChild(vid);
      pWrap.appendChild(
        el(
          'div',
          { className: 'player-links' },
          el('a', { className: 'btn-mini', href: apiUrl(v.video_url), target: '_blank', rel: 'noopener', textContent: 'Open MP4 ↗' }),
          v._bio_link ? el('a', { className: 'btn-mini', href: v._bio_link, target: '_blank', rel: 'noopener', textContent: 'Bio Link (' + v._bio_slug + ') ↗' }) : null
        )
      );
    } else {
      pWrap.appendChild(
        el('div', {
          className: 'no-video-banner',
          textContent: 'Archived Meta Reel (MP4 not on phone disk — all live analytics, estimated clicks, revenue & comments are shown below).',
        })
      );
    }

    const stats = $('dlgStats');
    clearNode(stats);
    const cmRate = videoCommentRate(v);
    const items = [
      ['Views', fmtNum(v.views || 0)],
      ['vs Avg', v.views_vs_avg ? Number(v.views_vs_avg).toFixed(2) + '×' : '—'],
      ['Cmt Rate', cmRate > 0 ? cmRate.toFixed(2) + '%' : '—'],
      ['Est Clicks', fmtNum(v.est_clicks || 0)],
      ['Est Rev', fmtUsd(v.est_revenue_usd || 0)],
      ['Comments', String(videoCommentCount(v))],
      ['Replied', String(v.comments_replied || 0) + ' / ' + String(v.ledger_comments_count || 0)],
      ['3s Hold', v.hold_3s_pct != null ? Number(v.hold_3s_pct).toFixed(1) + '%' : '—'],
      ['Likes / Sh', fmtNum(v.likes || 0) + ' / ' + fmtNum(v.shares || 0)],
    ];
    items.forEach(([k, val]) => {
      stats.appendChild(
        el('div', { className: 'dlg-stat' }, el('div', { className: 'k', textContent: k }), el('div', { className: 'v', textContent: val }))
      );
    });

    $('dlgCaption').textContent = v.caption || '(No caption recorded)';
    const mChips = $('dlgMetaChips');
    clearNode(mChips);
    [
      ['Status: ' + (v.status || 'published'), statusTone(v.status)],
      v.hook_gene ? ['Hook: ' + shortGene(v.hook_gene), 'chip-cyan'] : null,
      v.published ? ['Time: ' + v.published, ''] : null,
      v.filename ? ['File: ' + v.filename, ''] : null,
      v.error ? ['Err: ' + v.error, 'chip-rose'] : null,
    ].forEach((pair) => {
      if (!pair) return;
      mChips.appendChild(el('span', { className: 'chip ' + pair[1], textContent: pair[0] }));
    });

    const objs = v.top_objections || {};
    const objKeys = Object.keys(objs);
    const objSec = $('dlgObjSection');
    const objChips = $('dlgObjChips');
    clearNode(objChips);
    if (objKeys.length) {
      objSec.classList.remove('hidden');
      objKeys.forEach((k) => objChips.appendChild(el('span', { className: 'chip chip-amber', textContent: k + ' (' + objs[k] + ')' })));
    } else {
      objSec.classList.add('hidden');
    }

    const cList = v.comments_list || [];
    $('dlgCommentsTitle').textContent = 'Matched Comments & Replies (' + cList.length + ')';
    const cBox = $('dlgComments');
    clearNode(cBox);
    if (!cList.length) {
      cBox.appendChild(el('div', { className: 'muted', textContent: 'No matched ledger comments on this video yet.' }));
    } else {
      cList.forEach((c) => cBox.appendChild(buildCommentCard(c)));
    }

    dlg.showModal();
  }

  function stopDialogVideo() {
    const vid = $('dlgPlayerWrap').querySelector('video');
    if (vid) {
      try { vid.pause(); } catch (_) {}
    }
  }

  function renderAll() {
    renderAccountStrip();
    renderNodesBar();
    renderSummary();
    renderCharts();
    renderFilterPills();
    renderVideos();
    renderUnmatchedComments();
    renderOps();
    const totals = (state.fleet && state.fleet.totals) || {};
    const syncAt = (state.fleet && state.fleet.meta_synced_at) || '';
    const vSum = totals.video_views_sum || totals.views || 0;
    $('syncMeta').textContent =
      (totals.accounts || 0) + ' accounts · ' + (totals.videos || 0) + ' reels · ' + fmtNum(vSum) + ' views' + (syncAt ? ' · ' + syncAt : '');
  }

  async function loadFleet() {
    $('syncMeta').textContent = 'Refreshing both phones…';
    try {
      const data = dedupeFleetPayload(await apiFetch('/api/v1/reels/fleet'));
      state.fleet = data;
      showApp();
      renderAll();
    } catch (e) {
      if (e.message !== 'auth_required') {
        $('syncMeta').textContent = 'Error: ' + e.message;
      }
    }
  }

  function wireTabs() {
    const tablist = $('viewTablist');
    const tabs = Array.from(tablist.querySelectorAll('[role="tab"]'));
    tabs.forEach((btn, idx) => {
      btn.addEventListener('click', () => selectTab(btn.dataset.tab));
      btn.addEventListener('keydown', (ev) => {
        let nextIdx = -1;
        if (ev.key === 'ArrowRight') nextIdx = (idx + 1) % tabs.length;
        else if (ev.key === 'ArrowLeft') nextIdx = (idx - 1 + tabs.length) % tabs.length;
        else if (ev.key === 'Home') nextIdx = 0;
        else if (ev.key === 'End') nextIdx = tabs.length - 1;
        if (nextIdx >= 0) {
          ev.preventDefault();
          selectTab(tabs[nextIdx].dataset.tab, { focusTab: true });
        }
      });
      const panel = $('panel-' + btn.dataset.tab);
      if (panel) {
        panel.addEventListener('beforematch', () => selectTab(btn.dataset.tab));
      }
    });
  }

  function wireEvents() {
    $('qaLink').href = (API_BASE || '') + '/qa';
    $('refreshBtn').addEventListener('click', loadFleet);
    wireTabs();
    $('searchInput').addEventListener('input', (ev) => {
      state.query = ev.target.value || '';
      renderVideos();
    });
    $('sortSelect').addEventListener('change', (ev) => {
      state.sort = ev.target.value || 'views';
      renderVideos();
    });

    $('authForm').addEventListener('submit', async (ev) => {
      ev.preventDefault();
      $('authErr').classList.add('hidden');
      const pw = $('passInput').value.trim();
      if (!pw) return;
      try {
        await apiFetch('/api/v1/auth/login', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ passphrase: pw }),
        });
        $('passInput').value = '';
        await loadFleet();
      } catch (e) {
        $('authErr').textContent = e.message || 'Sign in failed';
        $('authErr').classList.remove('hidden');
      }
    });

    const dlg = $('videoDialog');
    $('dlgCloseBtn').addEventListener('click', () => dlg.close());
    dlg.addEventListener('close', stopDialogVideo);
    if (!('closedBy' in HTMLDialogElement.prototype)) {
      dlg.addEventListener('click', (event) => {
        if (event.target !== dlg) return;
        const rect = dlg.getBoundingClientRect();
        const inside =
          rect.top <= event.clientY &&
          event.clientY <= rect.top + rect.height &&
          rect.left <= event.clientX &&
          event.clientX <= rect.left + rect.width;
        if (!inside) dlg.close();
      });
    }

    $('dlgCopyBtn').addEventListener('click', async () => {
      if (!state.currentCaption) return;
      try {
        await navigator.clipboard.writeText(state.currentCaption);
        $('dlgCopyBtn').textContent = 'Copied ✓';
        setTimeout(() => { $('dlgCopyBtn').textContent = 'Copy Caption'; }, 1400);
      } catch (_) {}
    });
  }

  async function init() {
    wireEvents();
    selectTab('charts');
    try {
      const auth = await fetch(apiUrl('/api/v1/auth/status'), { credentials: 'same-origin' }).then((r) => r.json());
      if (auth && auth.authenticated) {
        await loadFleet();
      } else {
        showAuth();
      }
    } catch (_) {
      showAuth();
    }
  }

  init();
})();
