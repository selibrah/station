(function () {
  'use strict';

  const path = window.location.pathname;
  const BASE = (path.startsWith('/node-control/') || path === '/node-control') ? '/node-control' : '';
  const subPath = BASE ? path.slice(BASE.length) : path;
  const slugMatch = subPath.match(/^\/client\/([a-z0-9_-]{2,40})\/?$/i);
  const SLUG = slugMatch ? slugMatch[1].toLowerCase() : 'rootation';
  const TOKEN_STORAGE_KEY = 'cp_tok_' + SLUG;
  const AUTHOR_STORAGE_KEY = 'cp_author_name';

  const CATEGORY_LABELS = {
    revision: 'Edit / Revision',
    direction: 'Creative Direction',
    concept: 'New Concept',
    priority: 'Priority',
  };

  const STATUS_LABELS = {
    open: 'Open',
    in_progress: 'In Progress',
    resolved: 'Resolved',
  };

  const state = {
    token: '',
    activeView: 'overview',
    workspace: null,
    session: null,
    notes: [],
    openNotesCount: 0,
    bookmarks: new Set(),
    inspirationMeta: null,
    allInspiration: [],
    filteredInspiration: [],
    inspirationLoaded: false,
    inspirationLoading: false,
    trendMetric: 'views',
    reelAccountFilter: 'all',
    reelSort: 'views',
    reelSearch: '',
    noteStatusFilter: 'all',
    inspCategory: 'all',
    inspLang: 'all',
    inspSavedOnly: false,
    inspSearch: '',
    videoIndex: -1,
    modalTarget: null,
    refreshing: false,
    inspAbort: null,
    inspSearchTimer: null,
    toastTimer: null,
  };

  const dom = {};

  function $(id) {
    return document.getElementById(id);
  }

  function clearNode(node) {
    if (node) node.replaceChildren();
  }

  function el(tag, attrs, children) {
    const node = document.createElement(tag);
    if (attrs) {
      for (const [k, v] of Object.entries(attrs)) {
        if (v === undefined || v === null || v === false) continue;
        if (k === 'className') {
          node.className = v;
        } else if (k === 'text') {
          node.textContent = String(v);
        } else if (k === 'dataset' && typeof v === 'object') {
          for (const [dk, dv] of Object.entries(v)) {
            if (dv !== undefined && dv !== null) node.dataset[dk] = String(dv);
          }
        } else if (k.startsWith('on') && typeof v === 'function') {
          node.addEventListener(k.slice(2).toLowerCase(), v);
        } else if (v === true) {
          node.setAttribute(k, '');
        } else {
          node.setAttribute(k, String(v));
        }
      }
    }
    if (children !== undefined && children !== null) {
      const list = Array.isArray(children) ? children : [children];
      for (const child of list) {
        if (child === undefined || child === null || child === false) continue;
        if (typeof child === 'string' || typeof child === 'number') {
          node.appendChild(document.createTextNode(String(child)));
        } else {
          node.appendChild(child);
        }
      }
    }
    return node;
  }

  function svgEl(tag, attrs, children) {
    const node = document.createElementNS('http://www.w3.org/2000/svg', tag);
    if (attrs) {
      for (const [k, v] of Object.entries(attrs)) {
        if (v !== undefined && v !== null) node.setAttribute(k, String(v));
      }
    }
    if (children) {
      for (const child of children) {
        if (child) node.appendChild(child);
      }
    }
    return node;
  }

  function safeUrl(raw) {
    const s = String(raw || '').trim();
    if (s.startsWith('https://') || s.startsWith('http://')) return s;
    return '';
  }

  function safeReadStorage(storage, key) {
    try {
      return storage.getItem(key) || '';
    } catch (_) {
      return '';
    }
  }

  function safeWriteStorage(storage, key, val) {
    try {
      if (val) storage.setItem(key, val);
      else storage.removeItem(key);
    } catch (_) {
      // Ignore storage errors in restricted contexts
    }
  }

  function fmtInt(val) {
    const n = Number(val);
    if (!Number.isFinite(n)) return '0';
    return new Intl.NumberFormat('en-US').format(Math.round(n));
  }

  function fmtCompact(val) {
    const n = Number(val);
    if (!Number.isFinite(n)) return '0';
    if (n >= 1000000) return (n / 1000000).toFixed(n >= 10000000 ? 0 : 1).replace(/\.0$/, '') + 'M';
    if (n >= 1000) return (n / 1000).toFixed(n >= 100000 ? 0 : 1).replace(/\.0$/, '') + 'K';
    return String(Math.round(n));
  }

  function fmtUsd(val) {
    const n = Number(val);
    if (!Number.isFinite(n)) return '$0';
    const hasCents = Math.abs(n % 1) >= 0.005;
    return new Intl.NumberFormat('en-US', {
      style: 'currency',
      currency: 'USD',
      minimumFractionDigits: hasCents ? 2 : 0,
      maximumFractionDigits: 2,
    }).format(n);
  }

  function fmtPct(val) {
    if (val === null || val === undefined || val === '') return '—';
    const n = Number(val);
    if (!Number.isFinite(n)) return '—';
    return n.toFixed(1).replace(/\.0$/, '') + '%';
  }

  function fmtDuration(sec) {
    const s = Math.max(0, Math.round(Number(sec) || 0));
    if (!s) return '';
    const m = Math.floor(s / 60);
    const rem = s % 60;
    return m + ':' + String(rem).padStart(2, '0');
  }

  function fmtTime(iso) {
    if (!iso) return '';
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return String(iso);
    return d.toLocaleDateString('en-US', { month: 'short', day: 'numeric' }) +
      ', ' +
      d.toLocaleTimeString('en-US', { hour: '2-digit', minute: '2-digit', hour12: false });
  }

  function initialsOf(name) {
    const parts = String(name || 'AC').trim().split(/\s+/).filter(Boolean);
    if (parts.length === 0) return 'AC';
    if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
    return (parts[0][0] + parts[1][0]).toUpperCase();
  }

  function buildAvatar(avatarPath, name, small) {
    const wrap = el('span', { className: small ? 'avatar-wrap avatar-wrap--sm' : 'avatar-wrap' });
    wrap.appendChild(document.createTextNode(initialsOf(name)));
    if (avatarPath) {
      const cleanRel = String(avatarPath).replace(/^\/+/, '');
      const img = el('img', {
        className: 'avatar-img',
        src: `${BASE}/${cleanRel}`,
        alt: '',
        loading: 'lazy',
        decoding: 'async',
      });
      img.addEventListener('error', () => {
        img.remove();
      });
      wrap.appendChild(img);
    }
    return wrap;
  }

  function showToast(msg) {
    const t = dom.toast;
    if (!t) return;
    t.textContent = msg;
    t.hidden = false;
    window.clearTimeout(state.toastTimer);
    state.toastTimer = window.setTimeout(() => {
      t.hidden = true;
    }, 2600);
  }

  function initHeaderScrollFallback() {
    if (!CSS.supports('container-type', 'scroll-state')) {
      const bar = dom.topBar;
      let lastY = window.scrollY;
      window.addEventListener('scroll', () => {
        const maxY = Math.max(0, document.documentElement.scrollHeight - window.innerHeight);
        const y = Math.max(0, Math.min(window.scrollY, maxY));
        if (y === lastY) return;
        if (bar) {
          bar.classList.toggle('is-hidden', y > lastY && y > bar.offsetHeight);
        }
        lastY = y;
      }, { passive: true });
    }
  }

  function installDialogLightDismiss(dialog) {
    if (!dialog || ('closedBy' in HTMLDialogElement.prototype)) return;
    dialog.addEventListener('click', (event) => {
      if (event.target !== dialog) return;
      const rect = dialog.getBoundingClientRect();
      const inside =
        rect.top <= event.clientY &&
        event.clientY <= rect.top + rect.height &&
        rect.left <= event.clientX &&
        event.clientX <= rect.left + rect.width;
      if (!inside) {
        dialog.close();
      }
    });
  }

  async function apiFetch(endpoint, options) {
    const opts = options ? { ...options } : {};
    const sep = endpoint.includes('?') ? '&' : '?';
    const url = `${BASE}${endpoint}${sep}slug=${encodeURIComponent(SLUG)}`;
    const headers = {
      'X-Client-Token': state.token,
      ...(opts.headers || {}),
    };
    if (opts.body && typeof opts.body !== 'string') {
      headers['Content-Type'] = 'application/json';
      opts.body = JSON.stringify({ slug: SLUG, ...opts.body });
    }
    opts.headers = headers;

    const resp = await fetch(url, opts);
    let data = null;
    try {
      data = await resp.json();
    } catch (_) {
      data = null;
    }

    if (resp.status === 401) {
      state.token = '';
      safeWriteStorage(window.sessionStorage, TOKEN_STORAGE_KEY, '');
      showAccessGate('That access key was not recognized for this workspace.');
      throw new Error('Unauthorized');
    }

    if (!resp.ok || !data || data.ok === false) {
      throw new Error((data && data.error) || `Request failed (${resp.status})`);
    }
    return data;
  }

  function showAccessGate(errorMsg) {
    dom.portalApp.hidden = true;
    dom.accessGate.hidden = false;
    dom.gateSlugBadge.textContent = SLUG;
    if (errorMsg) {
      dom.gateStatus.textContent = errorMsg;
      dom.gateStatus.hidden = false;
    } else {
      dom.gateStatus.textContent = '';
      dom.gateStatus.hidden = true;
    }
  }

  function showPortalApp() {
    dom.accessGate.hidden = true;
    dom.portalApp.hidden = false;
  }

  async function loadBootstrap(isManualRefresh) {
    if (isManualRefresh) {
      state.refreshing = true;
      dom.refreshBtn.disabled = true;
    }
    try {
      const data = await apiFetch('/api/v1/client/bootstrap');
      state.workspace = data.workspace || { slug: SLUG, brand_name: SLUG, subtitle: '' };
      state.session = data.session || { summary: {}, accounts: [], reels: [], trend: [] };
      state.notes = Array.isArray(data.notes) ? data.notes : [];
      state.openNotesCount = Number(data.open_notes_count ?? state.notes.filter((n) => n.status !== 'resolved').length);
      state.bookmarks = new Set(Array.isArray(data.bookmarks) ? data.bookmarks : []);
      state.inspirationMeta = data.inspiration_meta || null;

      showPortalApp();
      renderWorkspaceChrome();
      renderOverview();
      renderNotesView();
      populateTargetSelects();

      if (isManualRefresh) {
        showToast('Workspace updated');
      }
      if (state.activeView === 'inspiration') {
        fetchInspiration(true);
      }
    } finally {
      state.refreshing = false;
      dom.refreshBtn.disabled = false;
    }
  }

  function renderWorkspaceChrome() {
    const ws = state.workspace || {};
    const brandName = ws.brand_name || 'Client Portal';
    document.title = `${brandName} — Client Portal`;
    dom.brandName.textContent = brandName;
    dom.brandSubtitle.textContent = ws.subtitle || ws.niche || '';
    updateNavBadges();
  }

  function updateNavBadges() {
    const openCount = state.notes.filter((n) => n.status !== 'resolved').length;
    state.openNotesCount = openCount;
    dom.navNotesBadge.textContent = String(openCount);
    dom.navNotesBadge.hidden = openCount === 0;
    dom.notesSummaryMeta.textContent = `${openCount} open`;

    const totalInsp = state.inspirationMeta ? state.inspirationMeta.total_count : state.allInspiration.length || 100;
    dom.navInspBadge.textContent = String(totalInsp);
    dom.inspSavedCount.textContent = String(state.bookmarks.size);
  }

  function switchView(viewName) {
    state.activeView = viewName;
    for (const btn of dom.navTabs) {
      const active = btn.dataset.view === viewName;
      if (active) btn.setAttribute('aria-current', 'page');
      else btn.removeAttribute('aria-current');
    }
    dom.viewOverview.hidden = viewName !== 'overview';
    dom.viewNotes.hidden = viewName !== 'notes';
    dom.viewInspiration.hidden = viewName !== 'inspiration';

    if (viewName === 'inspiration' && !state.inspirationLoaded && !state.inspirationLoading) {
      fetchInspiration(false);
    }
  }

  /* ------------------------------------------------------------------ */
  /* View 1: Overview                                                   */
  /* ------------------------------------------------------------------ */

  function renderOverview() {
    const session = state.session || {};
    const summary = session.summary || {};

    dom.metaDateRange.textContent = summary.date_range || 'Last 30 days';
    dom.metaSyncedAt.textContent = summary.synced_at_human ? `Synced ${summary.synced_at_human}` : 'Live session';

    renderKpiStrip(summary);
    renderTrendSection(session.trend || []);
    renderAccountsList(session.accounts || []);
    renderReelAccountPills(session.accounts || []);
    renderReelsTable();
  }

  function renderKpiStrip(summary) {
    clearNode(dom.kpiStrip);
    const items = [
      { label: 'Views', value: fmtInt(summary.views) },
      { label: '3s Hold', value: fmtPct(summary.hold_3s_pct) },
      { label: 'Link Clicks', value: fmtInt(summary.clicks) },
      { label: 'Add to Cart', value: fmtInt(summary.atc) },
      { label: 'Orders', value: fmtInt(summary.orders) },
      { label: 'Sales ($)', value: fmtUsd(summary.sales_usd) },
    ];
    for (const item of items) {
      dom.kpiStrip.appendChild(
        el('div', { className: 'kpi-cell' }, [
          el('span', { className: 'kpi-label', text: item.label }),
          el('span', { className: 'kpi-value', text: item.value }),
        ])
      );
    }

    clearNode(dom.kpiSubtleRow);
    const subItems = [
      { label: 'US Audience', value: fmtPct(summary.us_audience_pct) },
      { label: 'Watch time', value: summary.watch_time || '0s' },
      { label: 'Engagement rate', value: fmtPct(summary.engagement_rate_pct) },
      { label: 'Published Reels', value: fmtInt(summary.total_reels) },
    ];
    for (const s of subItems) {
      dom.kpiSubtleRow.appendChild(
        el('span', { className: 'kpi-sub-item' }, [
          el('span', { text: s.label }),
          el('span', { className: 'kpi-sub-val', text: s.value }),
        ])
      );
    }
  }

  function renderTrendSection(trend) {
    if (!Array.isArray(trend) || trend.length < 2) {
      dom.trendSection.hidden = true;
      return;
    }
    dom.trendSection.hidden = false;

    for (const btn of dom.trendSegBtns) {
      const active = btn.dataset.trendMetric === state.trendMetric;
      btn.classList.toggle('is-active', active);
      btn.setAttribute('aria-pressed', active ? 'true' : 'false');
    }

    clearNode(dom.trendChartHost);
    const metric = state.trendMetric;
    const values = trend.map((pt) => Number(pt[metric]) || 0);
    const maxVal = Math.max(...values, 0);
    const minVal = Math.min(...values, 0);
    const span = maxVal - minVal || 1;

    const W = 720;
    const H = 170;
    const padX = 14;
    const padTop = 14;
    const padBot = 14;
    const plotW = W - padX * 2;
    const plotH = H - padTop - padBot;

    const coords = trend.map((pt, idx) => {
      const x = padX + (idx / (trend.length - 1)) * plotW;
      const norm = maxVal === 0 && minVal === 0 ? 0 : (values[idx] - minVal) / span;
      const y = padTop + (1 - norm) * plotH;
      return { x, y, pt, val: values[idx] };
    });

    const svg = svgEl('svg', {
      class: 'trend-svg',
      viewBox: `0 0 ${W} ${H}`,
      preserveAspectRatio: 'none',
      role: 'img',
      'aria-label': `Performance trend for ${metric}`,
    });

    for (let i = 0; i < 3; i += 1) {
      const gy = padTop + (i / 2) * plotH;
      svg.appendChild(svgEl('line', {
        class: 'trend-grid-line',
        x1: padX,
        x2: W - padX,
        y1: gy.toFixed(1),
        y2: gy.toFixed(1),
      }));
    }

    const lineD = coords.map((c, i) => `${i === 0 ? 'M' : 'L'} ${c.x.toFixed(1)} ${c.y.toFixed(1)}`).join(' ');
    const areaD = `${lineD} L ${coords[coords.length - 1].x.toFixed(1)} ${(padTop + plotH).toFixed(1)} L ${coords[0].x.toFixed(1)} ${(padTop + plotH).toFixed(1)} Z`;

    svg.appendChild(svgEl('path', { class: 'trend-area', d: areaD }));
    svg.appendChild(svgEl('path', { class: 'trend-line', d: lineD }));

    const dots = [];
    function formatMetricVal(v) {
      return metric === 'sales_usd' ? fmtUsd(v) : fmtInt(v);
    }

    function setReadout(idx) {
      const item = coords[idx];
      if (!item) return;
      dom.trendReadout.textContent = `${item.pt.label || 'Point ' + (idx + 1)}: ${formatMetricVal(item.val)}`;
      dots.forEach((d, di) => {
        d.classList.toggle('is-active', di === idx);
        d.setAttribute('r', di === idx ? '4.5' : '3');
      });
    }

    coords.forEach((c, idx) => {
      const dot = svgEl('circle', {
        class: 'trend-point-dot',
        cx: c.x.toFixed(1),
        cy: c.y.toFixed(1),
        r: '3',
      });
      dots.push(dot);

      const hit = svgEl('circle', {
        class: 'trend-point-hit',
        cx: c.x.toFixed(1),
        cy: c.y.toFixed(1),
        r: '14',
        tabindex: '0',
        role: 'button',
        'aria-label': `${c.pt.label || 'Point ' + (idx + 1)} ${formatMetricVal(c.val)}`,
      });
      hit.addEventListener('pointerenter', () => setReadout(idx));
      hit.addEventListener('focus', () => setReadout(idx));
      svg.appendChild(dot);
      svg.appendChild(hit);
    });

    dom.trendChartHost.appendChild(svg);

    const midIdx = Math.floor((trend.length - 1) / 2);
    const axis = el('div', { className: 'trend-axis-labels' }, [
      el('span', { text: trend[0].label || '' }),
      trend.length > 2 ? el('span', { text: trend[midIdx].label || '' }) : null,
      el('span', { text: trend[trend.length - 1].label || '' }),
    ]);
    dom.trendChartHost.appendChild(axis);
    setReadout(coords.length - 1);
  }

  function stageClass(stage) {
    if (stage === 'Leading') return 'stage-badge stage-leading';
    if (stage === 'Growing') return 'stage-badge stage-growing';
    return 'stage-badge stage-muted';
  }

  function renderAccountsList(accounts) {
    clearNode(dom.accountsList);
    dom.accountsCountLabel.textContent = `${accounts.length} active`;
    dom.clearAccountFilterBtn.hidden = state.reelAccountFilter === 'all';

    if (!accounts.length) {
      dom.accountsList.appendChild(el('p', { className: 'empty-note', text: 'No active accounts synced yet.' }));
      return;
    }

    for (const acc of accounts) {
      const selected = state.reelAccountFilter === acc.page_key;
      const row = el('div', {
        className: selected ? 'account-row is-selected' : 'account-row',
      });

      const selectAccount = () => {
        state.reelAccountFilter = state.reelAccountFilter === acc.page_key ? 'all' : acc.page_key;
        renderAccountsList(accounts);
        renderReelAccountPills(accounts);
        renderReelsTable();
        if (state.reelAccountFilter !== 'all') {
          dom.reelsHeading.scrollIntoView({ behavior: 'smooth', block: 'start' });
        }
      };

      const identity = el('div', { className: 'account-identity', onClick: selectAccount }, [
        buildAvatar(acc.avatar_path, acc.name, false),
        el('div', { className: 'account-text' }, [
          el('button', {
            type: 'button',
            className: 'account-name-btn',
            text: acc.name || acc.page_key,
            onClick: (e) => {
              e.stopPropagation();
              selectAccount();
            },
          }),
          el('span', { className: 'account-audience', text: acc.audience || '' }),
        ]),
      ]);

      row.appendChild(identity);
      row.appendChild(el('span', { className: stageClass(acc.stage), text: acc.stage || 'Active' }));

      const metrics = [
        ['Views', fmtCompact(acc.views)],
        ['3s Hold', fmtPct(acc.hold_3s_pct)],
        ['Clicks', fmtInt(acc.clicks)],
        ['Orders', fmtInt(acc.orders)],
        ['Sales', fmtUsd(acc.sales_usd)],
        ['Reels', fmtInt(acc.reels_count)],
      ];
      for (const [label, val] of metrics) {
        row.appendChild(
          el('div', { className: 'acc-metric' }, [
            el('span', { className: 'acc-metric-label', text: label }),
            el('span', { className: 'acc-metric-val', text: val }),
          ])
        );
      }

      row.appendChild(
        el('button', {
          type: 'button',
          className: 'note-trigger-btn',
          text: 'Note',
          onClick: () => openNoteDialog({
            target_type: 'account',
            target_id: acc.page_key,
            target_label: acc.name || acc.page_key,
            target_url: '',
          }),
        })
      );

      dom.accountsList.appendChild(row);
    }
  }

  function renderReelAccountPills(accounts) {
    clearNode(dom.reelsAccountPills);
    const allActive = state.reelAccountFilter === 'all';
    dom.reelsAccountPills.appendChild(
      el('button', {
        type: 'button',
        className: allActive ? 'filter-pill is-active' : 'filter-pill',
        'aria-pressed': allActive ? 'true' : 'false',
        text: 'All accounts',
        onClick: () => {
          state.reelAccountFilter = 'all';
          renderAccountsList(accounts);
          renderReelAccountPills(accounts);
          renderReelsTable();
        },
      })
    );

    for (const acc of accounts) {
      const active = state.reelAccountFilter === acc.page_key;
      dom.reelsAccountPills.appendChild(
        el('button', {
          type: 'button',
          className: active ? 'filter-pill is-active' : 'filter-pill',
          'aria-pressed': active ? 'true' : 'false',
          text: acc.name || acc.page_key,
          onClick: () => {
            state.reelAccountFilter = active ? 'all' : acc.page_key;
            renderAccountsList(accounts);
            renderReelAccountPills(accounts);
            renderReelsTable();
          },
        })
      );
    }
  }

  function getFilteredReels() {
    const reels = (state.session && Array.isArray(state.session.reels)) ? state.session.reels : [];
    const q = state.reelSearch.trim().toLowerCase();
    const list = reels.filter((r) => {
      if (state.reelAccountFilter !== 'all' && r.page_key !== state.reelAccountFilter) return false;
      if (q) {
        const hay = `${r.caption || ''} ${r.account_name || ''} ${r.published || ''}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    list.sort((a, b) => {
      if (state.reelSort === 'hold') {
        return (Number(b.hold_3s_pct) || 0) - (Number(a.hold_3s_pct) || 0);
      }
      if (state.reelSort === 'engagement') {
        return (Number(b.engagement_rate_pct) || 0) - (Number(a.engagement_rate_pct) || 0);
      }
      return (Number(b.views) || 0) - (Number(a.views) || 0);
    });
    return list;
  }

  function renderReelsTable() {
    const list = getFilteredReels();
    dom.reelsCountLabel.textContent = String(list.length);
    clearNode(dom.reelsTbody);

    const hasRows = list.length > 0;
    dom.reelsTableRegion.hidden = !hasRows;
    dom.reelsEmpty.hidden = hasRows;

    if (!hasRows) return;

    for (const r of list) {
      const tr = el('tr');

      const th = el('th', { scope: 'row' }, [
        el('span', { className: 'reel-caption', text: r.caption || 'Untitled Reel' }),
        el('span', { className: 'reel-date', text: r.published || '' }),
      ]);
      tr.appendChild(th);

      const tdAcc = el('td', null, [
        el('span', { className: 'reel-account-cell' }, [
          buildAvatar(r.avatar_path, r.account_name, true),
          el('span', { text: r.account_name || r.page_key }),
        ]),
      ]);
      tr.appendChild(tdAcc);

      tr.appendChild(el('td', { className: 'num', text: fmtInt(r.views) }));
      tr.appendChild(el('td', { className: 'num', text: fmtPct(r.hold_3s_pct) }));

      const engParts = [
        el('span', { text: `${fmtInt(r.likes)} likes` }),
        el('span', { text: `${fmtInt(r.comments)} comments` }),
        el('span', { text: `${fmtInt(r.shares)} shares` }),
        el('span', { text: `${fmtInt(r.saves)} saves` }),
      ];
      if (r.engagement_rate_pct !== null && r.engagement_rate_pct !== undefined) {
        engParts.push(el('span', { className: 'reel-eng-rate', text: fmtPct(r.engagement_rate_pct) }));
      }
      tr.appendChild(el('td', null, el('div', { className: 'reel-eng-wrap' }, engParts)));

      const noteBtnChildren = [el('span', { text: 'Note' })];
      if (Number(r.notes_count) > 0) {
        noteBtnChildren.push(el('span', { className: 'inline-badge', text: String(r.notes_count) }));
      }
      const noteBtn = el('button', {
        type: 'button',
        className: 'note-trigger-btn',
        onClick: () => openNoteDialog({
          target_type: 'reel',
          target_id: r.reel_id,
          target_label: `${r.account_name || r.page_key}: ${String(r.caption || 'Reel').slice(0, 80)}`,
          target_url: '',
        }),
      }, noteBtnChildren);
      tr.appendChild(el('td', { className: 'action-col' }, noteBtn));

      dom.reelsTbody.appendChild(tr);
    }
  }

  /* ------------------------------------------------------------------ */
  /* View 2: Notes & Requests                                           */
  /* ------------------------------------------------------------------ */

  function populateTargetSelects() {
    const accounts = (state.session && Array.isArray(state.session.accounts)) ? state.session.accounts : [];
    const reels = (state.session && Array.isArray(state.session.reels)) ? state.session.reels : [];

    for (const select of [dom.pageTargetSelect, dom.modalTargetSelect]) {
      if (!select) continue;
      const prev = select.value;
      clearNode(select);
      select.appendChild(el('option', { value: 'general||', text: 'General workspace direction' }));

      if (accounts.length) {
        const grp = el('optgroup', { label: 'Accounts' });
        for (const acc of accounts) {
          const label = acc.name || acc.page_key;
          grp.appendChild(el('option', {
            value: `account|${acc.page_key}|${label}`,
            text: label,
          }));
        }
        select.appendChild(grp);
      }

      if (reels.length) {
        const grp = el('optgroup', { label: 'Published Reels' });
        for (const r of reels.slice(0, 60)) {
          const label = `${r.account_name || r.page_key}: ${String(r.caption || 'Reel').slice(0, 56)}`;
          grp.appendChild(el('option', {
            value: `reel|${r.reel_id}|${label}`,
            text: label,
          }));
        }
        select.appendChild(grp);
      }

      if (prev && Array.from(select.options).some((o) => o.value === prev)) {
        select.value = prev;
      }
    }
  }

  function parseTargetValue(raw) {
    const parts = String(raw || 'general||').split('|');
    const target_type = parts[0] || 'general';
    const target_id = parts[1] || '';
    const target_label = parts.slice(2).join('|') || '';
    return { target_type, target_id, target_label, target_url: '' };
  }

  function categoryTagClass(cat) {
    if (cat === 'priority') return 'tag-pill tag-rose';
    if (cat === 'concept') return 'tag-pill tag-accent';
    if (cat === 'direction') return 'tag-pill tag-amber';
    return 'tag-pill';
  }

  function renderNotesView() {
    updateNavBadges();

    for (const btn of dom.notesStatusBtns) {
      const active = btn.dataset.noteStatus === state.noteStatusFilter;
      btn.classList.toggle('is-active', active);
      btn.setAttribute('aria-pressed', active ? 'true' : 'false');
    }

    const filtered = state.notes.filter((n) => {
      if (state.noteStatusFilter === 'all') return true;
      return n.status === state.noteStatusFilter;
    });

    clearNode(dom.notesList);
    dom.notesEmpty.hidden = filtered.length > 0;

    for (const note of filtered) {
      const card = el('article', { className: 'note-card' });

      const statusSel = el('select', {
        className: 'note-status-select',
        'aria-label': 'Note status',
        onChange: async (e) => {
          const nextStatus = e.target.value;
          try {
            const res = await apiFetch('/api/v1/client/notes/status', {
              method: 'POST',
              body: { note_id: note.id, status: nextStatus },
            });
            state.notes = Array.isArray(res.notes) ? res.notes : state.notes;
            renderNotesView();
            showToast(`Status set to ${STATUS_LABELS[nextStatus] || nextStatus}`);
          } catch (err) {
            e.target.value = note.status || 'open';
            showToast(err.message || 'Could not update status');
          }
        },
      }, [
        el('option', { value: 'open', text: 'Open' }),
        el('option', { value: 'in_progress', text: 'In Progress' }),
        el('option', { value: 'resolved', text: 'Resolved' }),
      ]);
      statusSel.value = note.status || 'open';

      card.appendChild(
        el('div', { className: 'note-card-head' }, [
          el('div', { className: 'note-card-badges' }, [
            el('span', {
              className: categoryTagClass(note.category),
              text: CATEGORY_LABELS[note.category] || 'Note',
            }),
            el('span', { className: 'meta-item', text: note.author_name || 'Client Team' }),
          ]),
          statusSel,
        ])
      );

      if (note.target_type && note.target_type !== 'general' && note.target_label) {
        const chipLabel = note.target_type === 'inspiration'
          ? `Inspiration: ${note.target_label}`
          : note.target_type === 'reel'
            ? `Reel: ${note.target_label}`
            : `Account: ${note.target_label}`;

        if (note.target_type === 'inspiration' && note.target_id) {
          card.appendChild(
            el('button', {
              type: 'button',
              className: 'note-target-chip',
              onClick: () => openInspirationById(note.target_id),
            }, [
              el('span', { className: 'note-target-chip-text', text: chipLabel }),
            ])
          );
        } else {
          card.appendChild(
            el('div', { className: 'note-target-chip' }, [
              el('span', { className: 'note-target-chip-text', text: chipLabel }),
            ])
          );
        }
      }

      card.appendChild(el('p', { className: 'note-body', text: note.body || '' }));
      card.appendChild(
        el('div', { className: 'note-meta-line' }, [
          el('span', { text: fmtTime(note.created_at) }),
        ])
      );

      const replies = Array.isArray(note.replies) ? note.replies : [];
      if (replies.length > 0) {
        const repliesWrap = el('div', { className: 'note-replies' });
        for (const rep of replies) {
          const isStudio = rep.role === 'studio';
          repliesWrap.appendChild(
            el('div', { className: isStudio ? 'reply-item reply-item--studio' : 'reply-item' }, [
              el('div', { className: 'reply-head' }, [
                el('span', { className: 'reply-author', text: rep.author_name || (isStudio ? 'Studio Team' : 'Client Team') }),
                isStudio ? el('span', { className: 'reply-role-studio', text: 'Studio' }) : null,
                el('span', { className: 'reply-time', text: fmtTime(rep.created_at) }),
              ]),
              el('p', { className: 'reply-body', text: rep.body || '' }),
            ])
          );
        }
        card.appendChild(repliesWrap);
      }

      const replyInput = el('input', {
        type: 'text',
        className: 'reply-input',
        maxlength: '1500',
        placeholder: 'Write a reply...',
        'aria-label': 'Reply to note',
      });
      const replySubmit = el('button', {
        type: 'submit',
        className: 'btn btn-secondary btn-xs',
        text: 'Send reply',
      });
      const replyForm = el('form', {
        className: 'reply-form',
        onSubmit: async (e) => {
          e.preventDefault();
          const body = replyInput.value.trim();
          if (!body) return;
          replySubmit.disabled = true;
          try {
            const author = (dom.pageAuthorInput.value || safeReadStorage(window.localStorage, AUTHOR_STORAGE_KEY) || 'Client Team').trim();
            const res = await apiFetch('/api/v1/client/notes/reply', {
              method: 'POST',
              body: {
                note_id: note.id,
                author_name: author,
                body,
              },
            });
            state.notes = Array.isArray(res.notes) ? res.notes : state.notes;
            renderNotesView();
            showToast('Reply sent');
          } catch (err) {
            showToast(err.message || 'Could not send reply');
          } finally {
            replySubmit.disabled = false;
          }
        },
      }, [replyInput, replySubmit]);

      card.appendChild(replyForm);
      dom.notesList.appendChild(card);
    }
  }

  function syncAuthorInputs(val) {
    const clean = String(val || '').trim();
    safeWriteStorage(window.localStorage, AUTHOR_STORAGE_KEY, clean);
    if (dom.pageAuthorInput && dom.pageAuthorInput.value !== val) dom.pageAuthorInput.value = val;
    if (dom.modalAuthorInput && dom.modalAuthorInput.value !== val) dom.modalAuthorInput.value = val;
  }

  function bumpReelNoteCount(targetType, targetId) {
    if (targetType !== 'reel' || !targetId || !state.session || !Array.isArray(state.session.reels)) return;
    for (const r of state.session.reels) {
      if (r.reel_id === targetId) {
        r.notes_count = (Number(r.notes_count) || 0) + 1;
      }
    }
    renderReelsTable();
  }

  async function submitNewNote(payload) {
    const res = await apiFetch('/api/v1/client/notes', {
      method: 'POST',
      body: payload,
    });
    state.notes = Array.isArray(res.notes) ? res.notes : state.notes;
    bumpReelNoteCount(payload.target_type, payload.target_id);
    renderNotesView();
    return res;
  }

  /* ------------------------------------------------------------------ */
  /* View 3: Visual Feed (100 Niche Buzz Videos)                        */
  /* ------------------------------------------------------------------ */

  async function fetchInspiration(isRefresh) {
    if (state.inspAbort) {
      state.inspAbort.abort();
    }
    const controller = new AbortController();
    state.inspAbort = controller;
    state.inspirationLoading = true;

    const params = new URLSearchParams();
    params.set('category', state.inspCategory);
    params.set('lang', state.inspLang);
    if (state.inspSearch.trim()) params.set('q', state.inspSearch.trim());
    if (state.inspSavedOnly) params.set('saved_only', '1');

    try {
      const data = await apiFetch(`/api/v1/client/inspiration?${params.toString()}`, {
        signal: controller.signal,
      });
      state.inspirationLoaded = true;
      state.inspirationMeta = {
        niche: data.niche,
        total_count: data.total_count,
        saved_count: data.saved_count,
        categories: data.categories || [],
        lang_counts: data.lang_counts || {},
        updated_at: data.updated_at || '',
      };
      const videos = Array.isArray(data.videos) ? data.videos : [];
      state.filteredInspiration = videos;
      if (
        state.inspCategory === 'all' &&
        state.inspLang === 'all' &&
        !state.inspSearch.trim() &&
        !state.inspSavedOnly
      ) {
        state.allInspiration = videos;
      } else if (isRefresh && state.allInspiration.length === 0) {
        // Keep full catalog fallback synced when needed
        const full = await apiFetch('/api/v1/client/inspiration');
        state.allInspiration = Array.isArray(full.videos) ? full.videos : [];
      }

      for (const v of videos) {
        const vid = String(v.id || v.video_id || '');
        if (v.saved && vid) state.bookmarks.add(vid);
      }
      renderInspirationView();
    } catch (err) {
      if (err && err.name === 'AbortError') return;
      showToast(err.message || 'Could not load visual feed');
    } finally {
      if (state.inspAbort === controller) {
        state.inspirationLoading = false;
      }
    }
  }

  function renderInspirationView() {
    const meta = state.inspirationMeta || {};
    dom.inspNicheSubtitle.textContent = meta.niche || 'Curated short-form hooks and visual formats';
    updateNavBadges();

    clearNode(dom.inspCategoryPills);
    const cats = Array.isArray(meta.categories) && meta.categories.length
      ? meta.categories
      : [{ key: 'all', label: 'All Formats', count: meta.total_count || 0 }];

    for (const c of cats) {
      const active = state.inspCategory === c.key;
      const btn = el('button', {
        type: 'button',
        className: active ? 'filter-pill is-active' : 'filter-pill',
        'aria-pressed': active ? 'true' : 'false',
        onClick: () => {
          state.inspCategory = c.key;
          fetchInspiration(false);
        },
      }, [
        el('span', { text: c.label }),
        el('span', { className: 'pill-count', text: String(c.count ?? 0) }),
      ]);
      dom.inspCategoryPills.appendChild(btn);
    }

    for (const btn of dom.inspLangBtns) {
      const active = btn.dataset.lang === state.inspLang;
      btn.classList.toggle('is-active', active);
      btn.setAttribute('aria-pressed', active ? 'true' : 'false');
    }

    dom.inspSavedToggle.classList.toggle('is-active', state.inspSavedOnly);
    dom.inspSavedToggle.setAttribute('aria-pressed', state.inspSavedOnly ? 'true' : 'false');
    dom.inspSavedCount.textContent = String(state.bookmarks.size);

    const list = state.filteredInspiration;
    dom.inspShowingLabel.textContent = `Showing ${list.length} of ${meta.total_count || list.length} videos`;
    dom.scrollModeBtn.disabled = list.length === 0;

    clearNode(dom.inspGrid);
    dom.inspEmpty.hidden = list.length > 0;

    list.forEach((v, idx) => {
      const vidKey = String(v.id || v.video_id || '');
      const isSaved = state.bookmarks.has(vidKey) || Boolean(v.saved);
      const deferred = idx >= 8;

      const card = el('article', {
        className: deferred ? 'insp-card insp-card--deferred' : 'insp-card',
      });

      const thumbSrc = safeUrl(v.thumbnail_url);
      const durText = fmtDuration(v.duration_sec);

      const playIcon = svgEl('svg', { viewBox: '0 0 16 16', width: '16', height: '16', 'aria-hidden': 'true', fill: 'currentColor' }, [
        svgEl('path', { d: 'M4.5 3.25a.75.75 0 0 1 1.14-.64l7.5 4.75a.75.75 0 0 1 0 1.28l-7.5 4.75a.75.75 0 0 1-1.14-.64V3.25Z' }),
      ]);

      const bottomPills = [
        el('span', { className: 'insp-views-pill', text: fmtCompact(v.views) }),
      ];
      if (durText) {
        bottomPills.push(el('span', { className: 'insp-dur-pill', text: durText }));
      }

      const thumbBtn = el('button', {
        type: 'button',
        className: 'insp-thumb-btn',
        'aria-label': `Watch ${v.hook || v.title || 'video'}`,
        onClick: () => openVideoDialog(idx),
      }, [
        thumbSrc ? el('img', {
          className: 'insp-thumb-img',
          src: thumbSrc,
          alt: '',
          width: '320',
          height: '480',
          loading: deferred ? 'lazy' : 'eager',
          decoding: 'async',
        }) : null,
        el('span', { className: 'insp-thumb-scrim', 'aria-hidden': 'true' }),
        el('span', { className: 'insp-lang-pill', text: String(v.language || 'EN').toUpperCase() }),
        el('span', { className: 'insp-bottom-pills' }, bottomPills),
        el('span', { className: 'insp-play-badge', 'aria-hidden': 'true' }, [playIcon]),
      ]);

      const saveBtn = el('button', {
        type: 'button',
        className: isSaved ? 'insp-act-btn is-saved' : 'insp-act-btn',
        'aria-pressed': isSaved ? 'true' : 'false',
        text: isSaved ? 'Saved' : 'Save',
        onClick: () => toggleInspirationBookmark(v),
      });

      const body = el('div', { className: 'insp-card-body' }, [
        el('h3', { className: 'insp-hook', text: v.hook || v.title || '' }),
        el('div', { className: 'insp-creator-row' }, [
          el('span', { className: 'insp-creator', text: v.creator || '' }),
          el('span', { className: 'insp-tier', text: v.buzz_tier || '' }),
        ]),
        el('p', { className: 'insp-why', text: v.why_it_works || '' }),
        el('div', { className: 'insp-card-actions' }, [
          el('button', {
            type: 'button',
            className: 'insp-act-btn',
            text: 'Watch',
            onClick: () => openVideoDialog(idx),
          }),
          saveBtn,
          el('button', {
            type: 'button',
            className: 'insp-act-btn insp-act-request',
            text: 'Request similar',
            onClick: () => openNoteDialog({
              target_type: 'inspiration',
              target_id: vidKey,
              target_label: v.hook || v.title || vidKey,
              target_url: safeUrl(v.watch_url),
            }),
          }),
        ]),
      ]);

      card.appendChild(thumbBtn);
      card.appendChild(body);
      dom.inspGrid.appendChild(card);
    });
  }

  async function toggleInspirationBookmark(video) {
    const vidKey = String(video.id || video.video_id || '');
    if (!vidKey) return;
    try {
      const res = await apiFetch('/api/v1/client/inspiration/bookmark', {
        method: 'POST',
        body: { video_id: vidKey },
      });
      state.bookmarks = new Set(Array.isArray(res.bookmarks) ? res.bookmarks : []);
      const saved = Boolean(res.saved);
      for (const list of [state.filteredInspiration, state.allInspiration]) {
        for (const item of list) {
          if (String(item.id || item.video_id || '') === vidKey) {
            item.saved = saved;
          }
        }
      }
      if (state.inspSavedOnly && !saved) {
        state.filteredInspiration = state.filteredInspiration.filter(
          (item) => String(item.id || item.video_id || '') !== vidKey
        );
      }
      renderInspirationView();
      if (dom.videoDialog.open && state.videoIndex >= 0) {
        syncVideoDialogBookmarkBtn();
      }
      showToast(saved ? 'Saved to inspiration list' : 'Removed from saved');
    } catch (err) {
      showToast(err.message || 'Could not update bookmark');
    }
  }

  async function openInspirationById(targetId) {
    if (!state.allInspiration.length) {
      try {
        const data = await apiFetch('/api/v1/client/inspiration');
        state.allInspiration = Array.isArray(data.videos) ? data.videos : [];
        if (!state.filteredInspiration.length) {
          state.filteredInspiration = state.allInspiration;
        }
      } catch (err) {
        showToast(err.message || 'Could not load video');
        return;
      }
    }
    let idx = state.filteredInspiration.findIndex((v) => String(v.id || v.video_id || '') === targetId);
    if (idx < 0) {
      const found = state.allInspiration.find((v) => String(v.id || v.video_id || '') === targetId);
      if (!found) {
        showToast('Referenced inspiration video not found');
        return;
      }
      state.filteredInspiration = state.allInspiration;
      idx = state.filteredInspiration.findIndex((v) => String(v.id || v.video_id || '') === targetId);
    }
    openVideoDialog(idx);
  }

  /* ------------------------------------------------------------------ */
  /* Dialogs: Video Focus Player & Add Note Modal                       */
  /* ------------------------------------------------------------------ */

  function openVideoDialog(index) {
    const list = state.filteredInspiration;
    if (!list.length || index < 0 || index >= list.length) return;
    state.videoIndex = index;
    renderCurrentVideoInDialog();
    if (!dom.videoDialog.open) {
      dom.videoDialog.showModal();
    }
  }

  function renderCurrentVideoInDialog() {
    const list = state.filteredInspiration;
    const v = list[state.videoIndex];
    if (!v) return;

    const embed = safeUrl(v.embed_url);
    const thumb = safeUrl(v.thumbnail_url);
    if (dom.videoDialogIframe.parentElement) {
      dom.videoDialogIframe.parentElement.style.backgroundImage = thumb ? `url("${thumb}")` : 'none';
      dom.videoDialogIframe.parentElement.style.backgroundSize = 'cover';
      dom.videoDialogIframe.parentElement.style.backgroundPosition = 'center';
    }
    dom.videoDialogIframe.src = embed || 'about:blank';
    dom.videoDialogPosition.textContent = `${state.videoIndex + 1} of ${list.length}`;
    dom.videoDialogCategory.textContent = v.category_label || v.category || 'Inspiration';
    dom.videoDialogLang.textContent = String(v.language || 'EN').toUpperCase();
    dom.videoDialogTier.textContent = v.buzz_tier || 'Trending';
    dom.videoDialogTitle.textContent = v.hook || v.title || 'Inspiration video';

    const dur = fmtDuration(v.duration_sec);
    const metaBits = [v.creator || 'Creator', `${fmtCompact(v.views)} views`];
    if (dur) metaBits.push(dur);
    dom.videoDialogCreator.textContent = metaBits.join(', ');
    dom.videoDialogWhy.textContent = v.why_it_works || 'Strong short-form retention structure.';

    const watch = safeUrl(v.watch_url);
    if (watch) {
      dom.videoDialogExternal.href = watch;
      dom.videoDialogExternal.hidden = false;
    } else {
      dom.videoDialogExternal.href = '#';
      dom.videoDialogExternal.hidden = true;
    }

    dom.videoPrevBtn.disabled = state.videoIndex <= 0;
    dom.videoNextBtn.disabled = state.videoIndex >= list.length - 1;
    syncVideoDialogBookmarkBtn();
  }

  function syncVideoDialogBookmarkBtn() {
    const v = state.filteredInspiration[state.videoIndex];
    if (!v) return;
    const vidKey = String(v.id || v.video_id || '');
    const saved = state.bookmarks.has(vidKey) || Boolean(v.saved);
    dom.videoDialogSaveBtn.textContent = saved ? 'Saved' : 'Save';
    dom.videoDialogSaveBtn.classList.toggle('is-saved', saved);
    dom.videoDialogSaveBtn.setAttribute('aria-pressed', saved ? 'true' : 'false');
  }

  function stepVideoDialog(delta) {
    const next = state.videoIndex + delta;
    if (next < 0 || next >= state.filteredInspiration.length) return;
    state.videoIndex = next;
    renderCurrentVideoInDialog();
  }

  function openNoteDialog(target) {
    state.modalTarget = target || null;
    dom.modalNoteFeedback.hidden = true;
    dom.modalNoteFeedback.textContent = '';
    dom.modalNoteBody.value = '';

    const savedAuthor = safeReadStorage(window.localStorage, AUTHOR_STORAGE_KEY);
    if (savedAuthor && !dom.modalAuthorInput.value) {
      dom.modalAuthorInput.value = savedAuthor;
    }

    if (target && target.target_type && target.target_type !== 'general') {
      dom.modalTargetPreview.hidden = false;
      dom.modalTargetPickerRow.hidden = true;
      dom.modalTargetType.textContent =
        target.target_type === 'inspiration' ? 'Inspiration' :
        target.target_type === 'reel' ? 'Reel' : 'Account';
      dom.modalTargetLabel.textContent = target.target_label || target.target_id || '';
      if (target.target_type === 'inspiration') {
        dom.modalCategorySelect.value = 'concept';
      }
    } else {
      dom.modalTargetPreview.hidden = true;
      dom.modalTargetPickerRow.hidden = false;
      dom.modalTargetSelect.value = 'general||';
    }

    if (!dom.noteDialog.open) {
      dom.noteDialog.showModal();
    }
    dom.modalNoteBody.focus();
  }

  /* ------------------------------------------------------------------ */
  /* Wiring & Init                                                      */
  /* ------------------------------------------------------------------ */

  function cacheDom() {
    dom.accessGate = $('accessGate');
    dom.gateSlugBadge = $('gateSlugBadge');
    dom.gateForm = $('gateForm');
    dom.gateTokenInput = $('gateTokenInput');
    dom.gateStatus = $('gateStatus');
    dom.gateSubmitBtn = $('gateSubmitBtn');

    dom.portalApp = $('portalApp');
    dom.topBar = $('topBar');
    dom.brandName = $('brandName');
    dom.brandSubtitle = $('brandSubtitle');
    dom.navTabs = Array.from(document.querySelectorAll('.nav-tab'));
    dom.navNotesBadge = $('navNotesBadge');
    dom.navInspBadge = $('navInspBadge');
    dom.refreshBtn = $('refreshBtn');
    dom.openAddNoteBtn = $('openAddNoteBtn');

    dom.viewOverview = $('view-overview');
    dom.viewNotes = $('view-notes');
    dom.viewInspiration = $('view-inspiration');

    dom.metaDateRange = $('metaDateRange');
    dom.metaSyncedAt = $('metaSyncedAt');
    dom.kpiStrip = $('kpiStrip');
    dom.kpiSubtleRow = $('kpiSubtleRow');

    dom.trendSection = $('trendSection');
    dom.trendReadout = $('trendReadout');
    dom.trendChartHost = $('trendChartHost');
    dom.trendSegBtns = Array.from(document.querySelectorAll('[data-trend-metric]'));

    dom.accountsCountLabel = $('accountsCountLabel');
    dom.clearAccountFilterBtn = $('clearAccountFilterBtn');
    dom.accountsList = $('accountsList');

    dom.reelsHeading = $('reelsHeading');
    dom.reelsCountLabel = $('reelsCountLabel');
    dom.reelsSearchInput = $('reelsSearchInput');
    dom.reelsSortSelect = $('reelsSortSelect');
    dom.reelsAccountPills = $('reelsAccountPills');
    dom.reelsTableRegion = $('reelsTableRegion');
    dom.reelsTbody = $('reelsTbody');
    dom.reelsEmpty = $('reelsEmpty');

    dom.notesSummaryMeta = $('notesSummaryMeta');
    dom.pageNoteForm = $('pageNoteForm');
    dom.pageAuthorInput = $('pageAuthorInput');
    dom.pageCategorySelect = $('pageCategorySelect');
    dom.pageTargetSelect = $('pageTargetSelect');
    dom.pageNoteBody = $('pageNoteBody');
    dom.pageNoteFeedback = $('pageNoteFeedback');
    dom.pageNoteSubmit = $('pageNoteSubmit');
    dom.notesStatusBtns = Array.from(document.querySelectorAll('[data-note-status]'));
    dom.notesList = $('notesList');
    dom.notesEmpty = $('notesEmpty');

    dom.inspNicheSubtitle = $('inspNicheSubtitle');
    dom.scrollModeBtn = $('scrollModeBtn');
    dom.inspCategoryPills = $('inspCategoryPills');
    dom.inspLangBtns = Array.from(document.querySelectorAll('[data-lang]'));
    dom.inspSavedToggle = $('inspSavedToggle');
    dom.inspSavedCount = $('inspSavedCount');
    dom.inspSearchInput = $('inspSearchInput');
    dom.inspShowingLabel = $('inspShowingLabel');
    dom.inspGrid = $('inspGrid');
    dom.inspEmpty = $('inspEmpty');

    dom.videoDialog = $('videoDialog');
    dom.videoDialogIframe = $('videoDialogIframe');
    dom.videoDialogPosition = $('videoDialogPosition');
    dom.videoDialogClose = $('videoDialogClose');
    dom.videoDialogCategory = $('videoDialogCategory');
    dom.videoDialogLang = $('videoDialogLang');
    dom.videoDialogTier = $('videoDialogTier');
    dom.videoDialogTitle = $('videoDialogTitle');
    dom.videoDialogCreator = $('videoDialogCreator');
    dom.videoDialogWhy = $('videoDialogWhy');
    dom.videoDialogSaveBtn = $('videoDialogSaveBtn');
    dom.videoDialogRequestBtn = $('videoDialogRequestBtn');
    dom.videoDialogExternal = $('videoDialogExternal');
    dom.videoPrevBtn = $('videoPrevBtn');
    dom.videoNextBtn = $('videoNextBtn');

    dom.noteDialog = $('noteDialog');
    dom.noteDialogClose = $('noteDialogClose');
    dom.modalNoteForm = $('modalNoteForm');
    dom.modalTargetPreview = $('modalTargetPreview');
    dom.modalTargetType = $('modalTargetType');
    dom.modalTargetLabel = $('modalTargetLabel');
    dom.modalTargetPickerRow = $('modalTargetPickerRow');
    dom.modalTargetSelect = $('modalTargetSelect');
    dom.modalAuthorInput = $('modalAuthorInput');
    dom.modalCategorySelect = $('modalCategorySelect');
    dom.modalNoteBody = $('modalNoteBody');
    dom.modalNoteFeedback = $('modalNoteFeedback');
    dom.modalNoteCancel = $('modalNoteCancel');
    dom.modalNoteSubmit = $('modalNoteSubmit');

    dom.toast = $('portalToast');
  }

  function bindEvents() {
    dom.gateForm.addEventListener('submit', async (e) => {
      e.preventDefault();
      const val = dom.gateTokenInput.value.trim();
      if (!val) {
        dom.gateStatus.textContent = 'Please paste your workspace access key.';
        dom.gateStatus.hidden = false;
        return;
      }
      state.token = val;
      safeWriteStorage(window.sessionStorage, TOKEN_STORAGE_KEY, val);
      dom.gateSubmitBtn.disabled = true;
      dom.gateStatus.hidden = true;
      try {
        await loadBootstrap(false);
        dom.gateTokenInput.value = '';
      } catch (_) {
        // 401 handler displays status message on gate
      } finally {
        dom.gateSubmitBtn.disabled = false;
      }
    });

    for (const btn of dom.navTabs) {
      btn.addEventListener('click', () => switchView(btn.dataset.view));
    }

    dom.refreshBtn.addEventListener('click', () => {
      loadBootstrap(true).catch((err) => {
        if (err && err.message !== 'Unauthorized') {
          showToast(err.message || 'Refresh failed');
        }
      });
    });

    dom.openAddNoteBtn.addEventListener('click', () => openNoteDialog(null));

    for (const btn of dom.trendSegBtns) {
      btn.addEventListener('click', () => {
        state.trendMetric = btn.dataset.trendMetric;
        renderTrendSection((state.session && state.session.trend) || []);
      });
    }

    dom.clearAccountFilterBtn.addEventListener('click', () => {
      state.reelAccountFilter = 'all';
      const accounts = (state.session && state.session.accounts) || [];
      renderAccountsList(accounts);
      renderReelAccountPills(accounts);
      renderReelsTable();
    });

    dom.reelsSearchInput.addEventListener('input', (e) => {
      state.reelSearch = e.target.value || '';
      renderReelsTable();
    });

    dom.reelsSortSelect.addEventListener('change', (e) => {
      state.reelSort = e.target.value;
      renderReelsTable();
    });

    const savedAuthor = safeReadStorage(window.localStorage, AUTHOR_STORAGE_KEY);
    if (savedAuthor) {
      dom.pageAuthorInput.value = savedAuthor;
      dom.modalAuthorInput.value = savedAuthor;
    }

    dom.pageAuthorInput.addEventListener('input', (e) => syncAuthorInputs(e.target.value));
    dom.modalAuthorInput.addEventListener('input', (e) => syncAuthorInputs(e.target.value));

    dom.pageNoteForm.addEventListener('submit', async (e) => {
      e.preventDefault();
      const body = dom.pageNoteBody.value.trim();
      if (body.length < 2) {
        dom.pageNoteFeedback.textContent = 'Please write a short note before saving.';
        dom.pageNoteFeedback.hidden = false;
        return;
      }
      dom.pageNoteFeedback.hidden = true;
      dom.pageNoteSubmit.disabled = true;
      const target = parseTargetValue(dom.pageTargetSelect.value);
      const author = dom.pageAuthorInput.value.trim() || 'Client Team';
      syncAuthorInputs(author);
      try {
        await submitNewNote({
          author_name: author,
          category: dom.pageCategorySelect.value,
          target_type: target.target_type,
          target_id: target.target_id,
          target_label: target.target_label,
          target_url: '',
          body,
        });
        dom.pageNoteBody.value = '';
        showToast('Note saved');
      } catch (err) {
        dom.pageNoteFeedback.textContent = err.message || 'Could not save note.';
        dom.pageNoteFeedback.hidden = false;
      } finally {
        dom.pageNoteSubmit.disabled = false;
      }
    });

    for (const btn of dom.notesStatusBtns) {
      btn.addEventListener('click', () => {
        state.noteStatusFilter = btn.dataset.noteStatus;
        renderNotesView();
      });
    }

    dom.scrollModeBtn.addEventListener('click', () => {
      if (state.filteredInspiration.length > 0) {
        openVideoDialog(0);
      }
    });

    for (const btn of dom.inspLangBtns) {
      btn.addEventListener('click', () => {
        state.inspLang = btn.dataset.lang;
        fetchInspiration(false);
      });
    }

    dom.inspSavedToggle.addEventListener('click', () => {
      state.inspSavedOnly = !state.inspSavedOnly;
      fetchInspiration(false);
    });

    dom.inspSearchInput.addEventListener('input', (e) => {
      state.inspSearch = e.target.value || '';
      window.clearTimeout(state.inspSearchTimer);
      state.inspSearchTimer = window.setTimeout(() => {
        fetchInspiration(false);
      }, 180);
    });

    // Dialog controls + audio cleanup + Safari light-dismiss fallback
    installDialogLightDismiss(dom.videoDialog);
    installDialogLightDismiss(dom.noteDialog);

    dom.videoDialog.addEventListener('close', () => {
      dom.videoDialogIframe.src = 'about:blank';
    });

    dom.videoDialogClose.addEventListener('click', () => dom.videoDialog.close());
    dom.videoPrevBtn.addEventListener('click', () => stepVideoDialog(-1));
    dom.videoNextBtn.addEventListener('click', () => stepVideoDialog(1));

    dom.videoDialogSaveBtn.addEventListener('click', () => {
      const v = state.filteredInspiration[state.videoIndex];
      if (v) toggleInspirationBookmark(v);
    });

    dom.videoDialogRequestBtn.addEventListener('click', () => {
      const v = state.filteredInspiration[state.videoIndex];
      if (!v) return;
      const vidKey = String(v.id || v.video_id || '');
      dom.videoDialog.close();
      openNoteDialog({
        target_type: 'inspiration',
        target_id: vidKey,
        target_label: v.hook || v.title || vidKey,
        target_url: safeUrl(v.watch_url),
      });
    });

    window.addEventListener('keydown', (e) => {
      if (!dom.videoDialog.open) return;
      if (e.key === 'ArrowDown') {
        e.preventDefault();
        stepVideoDialog(1);
      } else if (e.key === 'ArrowUp') {
        e.preventDefault();
        stepVideoDialog(-1);
      }
    });

    let touchStartY = null;
    dom.videoDialog.addEventListener('touchstart', (e) => {
      if (e.touches && e.touches.length === 1) {
        touchStartY = e.touches[0].clientY;
      }
    }, { passive: true });
    dom.videoDialog.addEventListener('touchend', (e) => {
      if (touchStartY === null || !e.changedTouches || !e.changedTouches.length) return;
      const dy = e.changedTouches[0].clientY - touchStartY;
      touchStartY = null;
      if (dy <= -52) stepVideoDialog(1);
      else if (dy >= 52) stepVideoDialog(-1);
    }, { passive: true });

    dom.noteDialogClose.addEventListener('click', () => dom.noteDialog.close());
    dom.modalNoteCancel.addEventListener('click', () => dom.noteDialog.close());

    dom.modalNoteForm.addEventListener('submit', async (e) => {
      e.preventDefault();
      const body = dom.modalNoteBody.value.trim();
      if (body.length < 2) {
        dom.modalNoteFeedback.textContent = 'Please write a short note before saving.';
        dom.modalNoteFeedback.hidden = false;
        return;
      }
      dom.modalNoteFeedback.hidden = true;
      dom.modalNoteSubmit.disabled = true;

      const target = (state.modalTarget && state.modalTarget.target_type && state.modalTarget.target_type !== 'general')
        ? state.modalTarget
        : parseTargetValue(dom.modalTargetSelect.value);
      const author = dom.modalAuthorInput.value.trim() || 'Client Team';
      syncAuthorInputs(author);

      try {
        await submitNewNote({
          author_name: author,
          category: dom.modalCategorySelect.value,
          target_type: target.target_type,
          target_id: target.target_id,
          target_label: target.target_label,
          target_url: target.target_url || '',
          body,
        });
        dom.noteDialog.close();
        showToast('Note saved');
      } catch (err) {
        dom.modalNoteFeedback.textContent = err.message || 'Could not save note.';
        dom.modalNoteFeedback.hidden = false;
      } finally {
        dom.modalNoteSubmit.disabled = false;
      }
    });
  }

  function init() {
    cacheDom();
    initHeaderScrollFallback();
    bindEvents();

    const params = new URLSearchParams(window.location.search);
    const urlToken = (params.get('token') || '').trim();
    if (urlToken) {
      safeWriteStorage(window.sessionStorage, TOKEN_STORAGE_KEY, urlToken);
      state.token = urlToken;
    } else {
      state.token = safeReadStorage(window.sessionStorage, TOKEN_STORAGE_KEY).trim();
    }

    if (!state.token) {
      showAccessGate('');
      return;
    }

    loadBootstrap(false).catch((err) => {
      if (err && err.message !== 'Unauthorized') {
        showAccessGate('Unable to load workspace right now. Please verify your access key.');
      }
    });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
