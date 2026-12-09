(function () {
  'use strict';

  const API_BASE = (() => {
    const b = window.location.pathname.replace(/\/reels(?:\/.*)?$/, '');
    return b === '/' ? '' : b;
  })();

  const state = {
    fleet: null,
    selectedKey: 'all',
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

  function clearNode(node) {
    while (node && node.firstChild) node.removeChild(node.firstChild);
  }

  function fmtNum(n) {
    const v = Number(n || 0);
    if (v >= 1000000) return (v / 1000000).toFixed(2) + 'M';
    if (v >= 10000) return (v / 1000).toFixed(1) + 'K';
    if (v >= 1000) return (v / 1000).toFixed(1) + 'K';
    return String(Math.round(v));
  }

  function fmtUsd(n) {
    const v = Number(n || 0);
    return '$' + v.toFixed(v >= 100 ? 0 : 2);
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

  function getScopedAccounts() {
    const accs = (state.fleet && state.fleet.accounts) || [];
    if (state.selectedKey === 'all') return accs;
    return accs.filter((a) => a.page_key === state.selectedKey);
  }

  function collectVideos() {
    const accs = getScopedAccounts();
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

    const q = state.query.trim().toLowerCase();
    let filtered = out.filter((v) => {
      if (state.filter === 'playable' && !v.video_url) return false;
      if (state.filter === 'published' && String(v.status || '').toLowerCase() !== 'published') return false;
      if (state.filter === 'scheduled' && String(v.status || '').toLowerCase() !== 'scheduled') return false;
      if (q) {
        const hay = [v.caption, v.filename, v.hook_gene, v._page_name, v.published].join(' ').toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    filtered.sort((a, b) => {
      if (state.sort === 'clicks') return (Number(b.est_clicks || 0) - Number(a.est_clicks || 0)) || (Number(b.views || 0) - Number(a.views || 0));
      if (state.sort === 'comments') {
        const ca = Number(a.comments || 0) + Number(a.ledger_comments_count || 0);
        const cb = Number(b.comments || 0) + Number(b.ledger_comments_count || 0);
        return (cb - ca) || (Number(b.views || 0) - Number(a.views || 0));
      }
      if (state.sort === 'revenue') return (Number(b.est_revenue_usd || 0) - Number(a.est_revenue_usd || 0)) || (Number(b.views || 0) - Number(a.views || 0));
      if (state.sort === 'playable') return ((b.video_url ? 1 : 0) - (a.video_url ? 1 : 0)) || (Number(b.views || 0) - Number(a.views || 0));
      return (Number(b.views || 0) - Number(a.views || 0)) || ((b.video_url ? 1 : 0) - (a.video_url ? 1 : 0));
    });
    return filtered;
  }

  function renderAccountStrip() {
    const strip = $('accountStrip');
    clearNode(strip);
    const accs = (state.fleet && state.fleet.accounts) || [];
    const totals = (state.fleet && state.fleet.totals) || {};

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
        el('span', { className: 'pill-meta', textContent: fmtNum(totals.views || 0) })
      )
    );

    accs.forEach((acc) => {
      const sum = acc.summary || {};
      const views = Number(sum.page_views_30d || sum.total_views || 0);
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
  }

  function renderSummary() {
    const grid = $('summaryGrid');
    clearNode(grid);
    const accs = getScopedAccounts();
    const totalVideos = accs.reduce((s, a) => s + Number((a.summary || {}).total_videos || 0), 0);
    const playable = accs.reduce((s, a) => s + (a.videos || []).filter((v) => !!v.video_url).length, 0);
    const views = accs.reduce((s, a) => s + Number((a.summary || {}).page_views_30d || (a.summary || {}).total_views || 0), 0);
    const clicks = accs.reduce((s, a) => s + Number((a.summary || {}).linktwin_clicks || (a.summary || {}).est_clicks || 0), 0);
    const commentsLedger = accs.reduce((s, a) => s + Number((a.summary || {}).total_comments_ledger || 0), 0);
    const replied = accs.reduce((s, a) => s + Number((a.summary || {}).replied_count || 0), 0);
    const dms = accs.reduce((s, a) => s + Number((a.summary || {}).dm_count || 0), 0);
    const sales = accs.reduce((s, a) => s + Number((a.summary || {}).sales_usd_30d || (a.summary || {}).est_revenue_usd || 0), 0);
    const single = accs.length === 1 ? accs[0] : null;
    const holdSub = single && single.summary && single.summary.hold_3s_pct != null
      ? '3s Hold ' + Number(single.summary.hold_3s_pct).toFixed(1) + '%'
      : playable + ' MP4 playable';

    const tiles = [
      { k: 'Views (30d)', v: fmtNum(views), sub: totalVideos + ' Reels · ' + holdSub, cls: 'cyan' },
      { k: 'Bio / Est Clicks', v: fmtNum(clicks), sub: single && single.bio_slug ? 'slug: ' + single.bio_slug : 'LinkTw.in US bio clicks', cls: '' },
      { k: 'Comments & DMs', v: fmtNum(commentsLedger), sub: replied + ' replied · ' + dms + ' DMs', cls: 'amber' },
      { k: 'Revenue (30d)', v: fmtUsd(sales), sub: single && single.summary && single.summary.orders_30d ? single.summary.orders_30d + ' orders' : 'Amazon 150% CC', cls: 'emerald' },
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

  function renderFilterPills() {
    const wrap = $('filterPills');
    clearNode(wrap);
    const defs = [
      ['all', 'All'],
      ['playable', '▶ Has Video'],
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

      const cmCount = Math.max(Number(v.comments || 0), Number(v.ledger_comments_count || 0));
      const vsAvg = Number(v.views_vs_avg || 0);
      const geneTxt = shortGene(v.hook_gene);

      const head = el(
        'div',
        { className: 'reel-head' },
        el('span', { className: 'chip chip-cyan', textContent: v._node_tag + ' · ' + v._page_name.split(' ')[0] }),
        el('span', { className: 'chip ' + statusTone(v.status), textContent: String(v.status || 'published') }),
        geneTxt ? el('span', { className: 'chip', textContent: geneTxt }) : null,
        vsAvg >= 1.5 ? el('span', { className: 'chip chip-emerald', textContent: vsAvg.toFixed(1) + '× avg' }) : null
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
    const items = [
      ['Views', fmtNum(v.views || 0)],
      ['vs Avg', v.views_vs_avg ? Number(v.views_vs_avg).toFixed(2) + '×' : '—'],
      ['Est Clicks', fmtNum(v.est_clicks || 0)],
      ['Est Rev', fmtUsd(v.est_revenue_usd || 0)],
      ['Comments', String(Math.max(Number(v.comments || 0), Number(v.ledger_comments_count || 0)))],
      ['Replied', String(v.comments_replied || 0) + ' / ' + String(v.ledger_comments_count || 0)],
      ['3s Hold', v.hold_3s_pct != null ? Number(v.hold_3s_pct).toFixed(1) + '%' : '—'],
      ['Likes', fmtNum(v.likes || 0)],
      ['Shares', fmtNum(v.shares || 0)],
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
    renderFilterPills();
    renderVideos();
    renderUnmatchedComments();
    const totals = (state.fleet && state.fleet.totals) || {};
    const syncAt = (state.fleet && state.fleet.meta_synced_at) || '';
    $('syncMeta').textContent =
      (totals.accounts || 0) + ' accounts · ' + (totals.videos || 0) + ' videos · ' + fmtNum(totals.views || 0) + ' views' + (syncAt ? ' · ' + syncAt : '');
  }

  async function loadFleet() {
    $('syncMeta').textContent = 'Refreshing both phones…';
    try {
      const data = await apiFetch('/api/v1/reels/fleet');
      state.fleet = data;
      showApp();
      renderAll();
    } catch (e) {
      if (e.message !== 'auth_required') {
        $('syncMeta').textContent = 'Error: ' + e.message;
      }
    }
  }

  function wireEvents() {
    $('qaLink').href = (API_BASE || '') + '/qa';
    $('refreshBtn').addEventListener('click', loadFleet);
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
    // Light-dismiss fallback for Safari / browsers without closedby="any"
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
