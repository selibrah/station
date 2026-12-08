(function () {
  'use strict';

  const API_BASE = (() => {
    const b = window.location.pathname.replace(/\/qa(?:\/.*)?$/, '');
    return b === '/' ? '' : b;
  })();

  const VALID_TABS = [
    'action_needed',
    'pending_qa_reel',
    'locked_send',
    'client_note',
    'spot_audit',
    'all',
  ];

  const KIND_LABELS = {
    hw_fault: 'Hardware Fault',
    breaker_open: 'Breaker Open',
    pending_qa_reel: 'Pending Reel',
    locked_send: 'Locked Send',
    client_note: 'Client Note',
    spot_audit: 'Spot Audit',
  };

  const state = {
    dashboard: null,
    selectedAccountKey: 'all',
    activeFilter: 'action_needed',
    selectedExceptionId: '',
    loading: false,
    actionBusy: false,
    flagTarget: null,
    freezeTarget: null,
    toastTimer: null,
  };

  const $ = (id) => document.getElementById(id);

  const dom = {
    authGate: $('authGate'),
    authForm: $('authForm'),
    authPassphrase: $('authPassphrase'),
    authStatus: $('authStatus'),
    authSubmitBtn: $('authSubmitBtn'),
    qaApp: $('qaApp'),
    lastSyncedLabel: $('lastSyncedLabel'),
    fleetNodesStrip: $('fleetNodesStrip'),
    fleetAqsValue: $('fleetAqsValue'),
    refreshBtn: $('refreshBtn'),
    mainConsoleLink: $('mainConsoleLink'),

    kpiRedAccounts: $('kpiRedAccounts'),
    kpiAmberAccounts: $('kpiAmberAccounts'),
    kpiPendingReels: $('kpiPendingReels'),
    kpiLockedSends: $('kpiLockedSends'),
    kpiClientNotes: $('kpiClientNotes'),
    kpiGreenAccounts: $('kpiGreenAccounts'),

    rosterTotalCount: $('rosterTotalCount'),
    allAccountsBtn: $('allAccountsBtn'),
    allAccountsExceptionsBadge: $('allAccountsExceptionsBadge'),
    priorityRosterList: $('priorityRosterList'),
    greenDrawer: $('greenDrawer'),
    greenDrawerLabel: $('greenDrawerLabel'),
    greenRosterList: $('greenRosterList'),

    accountControlStrip: $('accountControlStrip'),
    stripTrafficPill: $('stripTrafficPill'),
    stripAccountName: $('stripAccountName'),
    stripNodeLabel: $('stripNodeLabel'),
    stripSamplingTier: $('stripSamplingTier'),
    stripFrozenBadge: $('stripFrozenBadge'),
    policyAutoBtn: $('policyAutoBtn'),
    policyGateBtn: $('policyGateBtn'),
    freezeAccountBtn: $('freezeAccountBtn'),
    freezeAccountBtnLabel: $('freezeAccountBtnLabel'),
    stripAqsScore: $('stripAqsScore'),
    pillarSafeVal: $('pillarSafeVal'),
    pillarSafeFill: $('pillarSafeFill'),
    pillarProdVal: $('pillarProdVal'),
    pillarProdFill: $('pillarProdFill'),
    pillarRetVal: $('pillarRetVal'),
    pillarRetFill: $('pillarRetFill'),
    pillarExecVal: $('pillarExecVal'),
    pillarExecFill: $('pillarExecFill'),
    stripReasonsRow: $('stripReasonsRow'),

    queueTablist: $('queueTablist'),
    tabCountAction: $('tabCountAction'),
    tabCountReels: $('tabCountReels'),
    tabCountLocked: $('tabCountLocked'),
    tabCountNotes: $('tabCountNotes'),
    tabCountSpot: $('tabCountSpot'),
    tabCountAll: $('tabCountAll'),

    exceptionList: $('exceptionList'),
    inspectorEmptyState: $('inspectorEmptyState'),
    emptyStateTitle: $('emptyStateTitle'),
    emptyStateBody: $('emptyStateBody'),
    emptySwitchSpotBtn: $('emptySwitchSpotBtn'),
    emptyExpandGreenBtn: $('emptyExpandGreenBtn'),
    inspectorCard: $('inspectorCard'),

    feedbackDrawerTitle: $('feedbackDrawerTitle'),
    feedbackTableWrap: $('feedbackTableWrap'),

    flagDialog: $('flagDialog'),
    flagDialogTitle: $('flagDialogTitle'),
    flagDialogClose: $('flagDialogClose'),
    flagForm: $('flagForm'),
    flagContextLabel: $('flagContextLabel'),
    flagReasonSelect: $('flagReasonSelect'),
    flagNoteInput: $('flagNoteInput'),
    flagDemoteRow: $('flagDemoteRow'),
    flagDemoteCheckbox: $('flagDemoteCheckbox'),
    flagFormStatus: $('flagFormStatus'),
    flagCancelBtn: $('flagCancelBtn'),
    flagSubmitBtn: $('flagSubmitBtn'),

    freezeDialog: $('freezeDialog'),
    freezeDialogTitle: $('freezeDialogTitle'),
    freezeDialogClose: $('freezeDialogClose'),
    freezeForm: $('freezeForm'),
    freezeDialogDesc: $('freezeDialogDesc'),
    freezeReasonRow: $('freezeReasonRow'),
    freezeReasonInput: $('freezeReasonInput'),
    freezeCancelBtn: $('freezeCancelBtn'),
    freezeConfirmBtn: $('freezeConfirmBtn'),

    lightboxDialog: $('lightboxDialog'),
    lightboxTitle: $('lightboxTitle'),
    lightboxClose: $('lightboxClose'),
    lightboxImg: $('lightboxImg'),
    lightboxCaption: $('lightboxCaption'),

    qaToast: $('qaToast'),
  };

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function clearNode(node) {
    if (!node) return;
    while (node.firstChild) {
      node.removeChild(node.firstChild);
    }
  }

  function apiUrl(path) {
    const raw = String(path || '').trim();
    if (!raw) return '';
    if (/^https?:\/\//i.test(raw) || raw.startsWith('data:')) return raw;
    const normalized = raw.startsWith('/') ? raw : '/' + raw;
    if (API_BASE && (normalized === API_BASE || normalized.startsWith(API_BASE + '/'))) {
      return normalized;
    }
    return API_BASE + normalized;
  }

  function showToast(message, isError = false) {
    if (!dom.qaToast) return;
    dom.qaToast.textContent = String(message || '');
    dom.qaToast.className = isError ? 'qa-toast toast-error' : 'qa-toast';
    dom.qaToast.hidden = false;
    window.clearTimeout(state.toastTimer);
    state.toastTimer = window.setTimeout(() => {
      dom.qaToast.hidden = true;
    }, 3400);
  }

  function initialsFor(name) {
    const parts = String(name || '?').trim().split(/\s+/);
    if (parts.length >= 2) {
      return (parts[0][0] + parts[1][0]).toUpperCase();
    }
    return String(name || '?').slice(0, 2).toUpperCase();
  }

  function formatRelativeTime(createdTs, isoFallback) {
    const ts = Number(createdTs);
    if (!Number.isFinite(ts) || ts <= 0) {
      return isoFallback ? String(isoFallback).slice(11, 19) : 'now';
    }
    const diff = Math.max(0, Math.floor(Date.now() / 1000 - ts));
    if (diff < 60) return diff + 's ago';
    if (diff < 3600) return Math.floor(diff / 60) + 'm ago';
    if (diff < 86400) return Math.floor(diff / 3600) + 'h ago';
    return Math.floor(diff / 86400) + 'd ago';
  }

  function setupDialogDismiss(dialog) {
    if (!dialog) return;
    if (!('closedBy' in HTMLDialogElement.prototype)) {
      dialog.addEventListener('click', (event) => {
        if (event.target !== dialog) return;
        const rect = dialog.getBoundingClientRect();
        const inside =
          rect.top <= event.clientY &&
          event.clientY <= rect.top + rect.height &&
          rect.left <= event.clientX &&
          event.clientX <= rect.left + rect.width;
        if (!inside) dialog.close();
      });
    }
  }

  async function apiFetch(path, options = {}) {
    const resp = await fetch(apiUrl(path), {
      credentials: 'same-origin',
      headers: {
        'Content-Type': 'application/json',
        Accept: 'application/json',
        ...(options.headers || {}),
      },
      ...options,
    });
    let data = {};
    try {
      data = await resp.json();
    } catch (_) {
      data = {};
    }
    if (resp.status === 401 && data && data.auth_required) {
      showAuthGate();
      const err = new Error('Authentication required');
      err.authRequired = true;
      throw err;
    }
    if (!resp.ok || data.ok === false) {
      const msg = data.error || `Request failed (${resp.status})`;
      throw new Error(msg);
    }
    return data;
  }

  function showAuthGate() {
    dom.qaApp.hidden = true;
    dom.authGate.hidden = false;
    dom.authStatus.hidden = true;
    window.setTimeout(() => dom.authPassphrase.focus(), 40);
  }

  function showAppShell() {
    dom.authGate.hidden = true;
    dom.qaApp.hidden = false;
  }

  function getAccounts() {
    return (state.dashboard && Array.isArray(state.dashboard.accounts)) ? state.dashboard.accounts : [];
  }

  function getExceptions() {
    return (state.dashboard && Array.isArray(state.dashboard.exceptions)) ? state.dashboard.exceptions : [];
  }

  function findAccount(pageKey) {
    const pk = String(pageKey || '').toLowerCase();
    return getAccounts().find((a) => String(a.page_key || '').toLowerCase() === pk) || null;
  }

  function getScopedExceptions() {
    const all = getExceptions();
    if (state.selectedAccountKey === 'all') return all;
    const pk = state.selectedAccountKey.toLowerCase();
    return all.filter((ex) => String(ex.page_key || '').toLowerCase() === pk);
  }

  function matchesFilter(ex, filterKey) {
    if (filterKey === 'action_needed') {
      return ex.severity === 'red' || ex.severity === 'amber';
    }
    if (filterKey === 'all') return true;
    return ex.kind === filterKey;
  }

  function getFilteredExceptions() {
    return getScopedExceptions().filter((ex) => matchesFilter(ex, state.activeFilter));
  }

  function getSelectedException() {
    const list = getFilteredExceptions();
    if (!list.length) return null;
    const found = list.find((ex) => ex.id === state.selectedExceptionId);
    return found || list[0];
  }

  function getActionableCountForAccount(acc) {
    const c = acc.counts || {};
    return Number(c.red || 0) + Number(c.amber || 0);
  }

  function renderTopBar() {
    const dash = state.dashboard || {};
    const summary = dash.summary || {};
    const nodes = Array.isArray(dash.nodes) ? dash.nodes : [];

    dom.lastSyncedLabel.textContent = dash.generated_iso
      ? 'Synced ' + String(dash.generated_iso).slice(11, 19) + ' UTC'
      : 'Live';

    const avg = summary.fleet_aqs_avg;
    dom.fleetAqsValue.textContent = avg !== undefined && avg !== null ? String(avg) : '--';

    clearNode(dom.fleetNodesStrip);
    nodes.forEach((nd) => {
      const status = String(nd.status || 'ok').toLowerCase();
      const pill = el('div', `node-pill node-pill-${status}`);
      const reasons = Array.isArray(nd.degraded_reasons) ? nd.degraded_reasons : [];
      if (reasons.length) {
        pill.title = reasons.join(' | ');
      }
      pill.appendChild(el('span', 'status-dot'));
      pill.appendChild(el('span', '', nd.label || nd.node_id || 'Node'));
      if (nd.latency_ms !== undefined && nd.latency_ms !== null && status !== 'offline') {
        pill.appendChild(el('span', 'mono', Math.round(Number(nd.latency_ms)) + 'ms'));
      }
      if (reasons.length) {
        const shortReason = String(reasons[0]).split(':')[0];
        pill.appendChild(el('span', 'node-reason', shortReason));
      } else if (status === 'offline') {
        pill.appendChild(el('span', 'node-reason', 'Offline'));
      }
      dom.fleetNodesStrip.appendChild(pill);
    });
  }

  function renderKpis() {
    const s = (state.dashboard && state.dashboard.summary) || {};
    dom.kpiRedAccounts.textContent = String(s.red_count ?? 0);
    dom.kpiAmberAccounts.textContent = String(s.amber_count ?? 0);
    dom.kpiPendingReels.textContent = String(s.pending_qa_reels ?? 0);
    dom.kpiLockedSends.textContent = String(s.locked_sends ?? 0);
    dom.kpiClientNotes.textContent = String(s.open_client_notes ?? 0);
    dom.kpiGreenAccounts.textContent = String(s.green_count ?? 0);
  }

  function buildRosterCard(acc) {
    const aqs = acc.aqs || {};
    const light = String(aqs.traffic_light || 'green').toLowerCase();
    const score = aqs.score ?? '--';
    const freeze = acc.freeze || {};
    const counts = acc.counts || {};
    const isSelected = state.selectedAccountKey === acc.page_key;

    const btn = el('button', 'roster-card');
    btn.type = 'button';
    btn.setAttribute('role', 'listitem');
    btn.dataset.light = light;
    btn.dataset.pageKey = acc.page_key;
    btn.setAttribute('aria-pressed', isSelected ? 'true' : 'false');

    const avatarWrap = el('div', 'avatar-wrap');
    avatarWrap.appendChild(el('span', '', initialsFor(acc.page_name || acc.page_key)));
    if (acc.avatar_url) {
      const img = el('img', 'avatar-img');
      img.alt = '';
      img.loading = 'lazy';
      img.src = apiUrl(acc.avatar_url);
      img.addEventListener('error', () => {
        img.remove();
      });
      avatarWrap.appendChild(img);
    }
    btn.appendChild(avatarWrap);

    const body = el('div', 'roster-card-body');
    const top = el('div', 'roster-card-top');
    top.appendChild(el('span', 'roster-name', acc.page_name || acc.page_key));
    top.appendChild(el('span', `aqs-pill aqs-${light} mono`, `AQS ${score}`));
    body.appendChild(top);

    const metaRow = el('div', 'roster-meta-row');
    metaRow.appendChild(el('span', '', acc.node_label || acc.node_id || 'Local'));
    if (aqs.sampling_tier) {
      metaRow.appendChild(el('span', 'mono', aqs.sampling_tier));
    }
    body.appendChild(metaRow);

    const badgesRow = el('div', 'roster-badges-row');
    if (freeze.qa_frozen) {
      badgesRow.appendChild(el('span', 'frozen-pill', 'FROZEN'));
    }
    if (Number(counts.red || 0) > 0) {
      badgesRow.appendChild(el('span', 'mini-badge mini-badge-red mono', `${counts.red} red`));
    }
    if (Number(counts.pending_qa_reels || 0) > 0) {
      badgesRow.appendChild(el('span', 'mini-badge mini-badge-amber mono', `${counts.pending_qa_reels} reel`));
    }
    if (Number(counts.locked_sends || 0) > 0) {
      badgesRow.appendChild(el('span', 'mini-badge mini-badge-amber mono', `${counts.locked_sends} locked`));
    }
    if (Number(counts.open_client_notes || 0) > 0) {
      badgesRow.appendChild(el('span', 'mini-badge mini-badge-amber mono', `${counts.open_client_notes} note`));
    }
    if (badgesRow.childNodes.length) {
      body.appendChild(badgesRow);
    }

    btn.appendChild(body);
    btn.addEventListener('click', () => {
      selectAccount(acc.page_key);
    });
    return btn;
  }

  function renderRoster() {
    const accounts = getAccounts();
    const exceptions = getExceptions();
    const actionableTotal = exceptions.filter((ex) => ex.severity === 'red' || ex.severity === 'amber').length;

    dom.rosterTotalCount.textContent = String(accounts.length);
    dom.allAccountsBtn.setAttribute('aria-pressed', state.selectedAccountKey === 'all' ? 'true' : 'false');
    dom.allAccountsExceptionsBadge.textContent = String(actionableTotal);

    const priorityAccounts = [];
    const greenAccounts = [];
    accounts.forEach((acc) => {
      const light = String((acc.aqs && acc.aqs.traffic_light) || 'green').toLowerCase();
      const isFrozen = Boolean(acc.freeze && acc.freeze.qa_frozen);
      if (light === 'red' || light === 'amber' || isFrozen || getActionableCountForAccount(acc) > 0) {
        priorityAccounts.push(acc);
      } else {
        greenAccounts.push(acc);
      }
    });

    clearNode(dom.priorityRosterList);
    if (!priorityAccounts.length) {
      const cleanNote = el('div', 'media-placeholder', 'No Red or Amber accounts.');
      dom.priorityRosterList.appendChild(cleanNote);
    } else {
      priorityAccounts.forEach((acc) => dom.priorityRosterList.appendChild(buildRosterCard(acc)));
    }

    dom.greenDrawerLabel.textContent = `Healthy Green Accounts (${greenAccounts.length}) — No action needed`;
    clearNode(dom.greenRosterList);
    if (greenAccounts.length) {
      greenAccounts.forEach((acc) => dom.greenRosterList.appendChild(buildRosterCard(acc)));
    }
  }

  function setPillarBar(valEl, fillEl, rawScore) {
    const n = Math.max(0, Math.min(100, Math.round(Number(rawScore || 0))));
    valEl.textContent = String(n);
    fillEl.style.width = n + '%';
    fillEl.className = 'pillar-fill' + (n < 60 ? ' danger' : n < 80 ? ' warn' : '');
  }

  function renderAccountStrip() {
    if (state.selectedAccountKey === 'all') {
      dom.accountControlStrip.hidden = true;
      return;
    }
    const acc = findAccount(state.selectedAccountKey);
    if (!acc) {
      dom.accountControlStrip.hidden = true;
      return;
    }
    dom.accountControlStrip.hidden = false;
    const aqs = acc.aqs || {};
    const light = String(aqs.traffic_light || 'green').toLowerCase();
    const freeze = acc.freeze || {};

    dom.stripTrafficPill.textContent = light.toUpperCase();
    dom.stripTrafficPill.className = `traffic-pill traffic-${light}`;
    dom.stripAccountName.textContent = acc.page_name || acc.page_key;
    dom.stripNodeLabel.textContent = acc.node_label || acc.node_id || 'Local';
    dom.stripSamplingTier.textContent = aqs.sampling_tier || '12% Spot';
    dom.stripFrozenBadge.hidden = !freeze.qa_frozen;

    const policyVal = freeze.require_pre_publish_qa;
    dom.policyAutoBtn.setAttribute('aria-pressed', policyVal === true ? 'false' : 'true');
    dom.policyGateBtn.setAttribute('aria-pressed', policyVal === true ? 'true' : 'false');

    const isFrozen = Boolean(freeze.qa_frozen);
    dom.freezeAccountBtnLabel.textContent = isFrozen ? 'Resume Account' : 'Freeze Account';
    dom.freezeAccountBtn.className = isFrozen ? 'btn btn-success' : 'btn btn-danger';

    dom.stripAqsScore.textContent = String(aqs.score ?? '--');
    setPillarBar(dom.pillarSafeVal, dom.pillarSafeFill, aqs.s_safe);
    setPillarBar(dom.pillarProdVal, dom.pillarProdFill, aqs.s_prod);
    setPillarBar(dom.pillarRetVal, dom.pillarRetFill, aqs.s_ret);
    setPillarBar(dom.pillarExecVal, dom.pillarExecFill, aqs.s_exec);

    const loopBlocks = {
      dm: Boolean(freeze.dm_paused),
      comments: Boolean(freeze.comments_paused),
      publish: Boolean(freeze.publish_paused),
      autopilot: Boolean(freeze.autopilot_paused),
    };
    dom.accountControlStrip.querySelectorAll('[data-loop-block]').forEach((btn) => {
      const blk = btn.dataset.loopBlock;
      const paused = Boolean(loopBlocks[blk]);
      btn.setAttribute('aria-pressed', paused ? 'true' : 'false');
      const label = blk === 'dm' ? 'DM' : blk.charAt(0).toUpperCase() + blk.slice(1);
      const textSpan = btn.querySelector('span:last-child');
      if (textSpan) textSpan.textContent = paused ? `${label}: Paused` : `${label}: Live`;
    });

    const reasons = Array.isArray(aqs.reasons) ? aqs.reasons : [];
    clearNode(dom.stripReasonsRow);
    if (reasons.length) {
      dom.stripReasonsRow.hidden = false;
      reasons.forEach((r) => dom.stripReasonsRow.appendChild(el('span', 'reason-chip', r)));
    } else {
      dom.stripReasonsRow.hidden = true;
    }
  }

  function renderTabs() {
    const scoped = getScopedExceptions();
    const counts = {
      action_needed: scoped.filter((e) => e.severity === 'red' || e.severity === 'amber').length,
      pending_qa_reel: scoped.filter((e) => e.kind === 'pending_qa_reel').length,
      locked_send: scoped.filter((e) => e.kind === 'locked_send').length,
      client_note: scoped.filter((e) => e.kind === 'client_note').length,
      spot_audit: scoped.filter((e) => e.kind === 'spot_audit').length,
      all: scoped.length,
    };
    dom.tabCountAction.textContent = String(counts.action_needed);
    dom.tabCountReels.textContent = String(counts.pending_qa_reel);
    dom.tabCountLocked.textContent = String(counts.locked_send);
    dom.tabCountNotes.textContent = String(counts.client_note);
    dom.tabCountSpot.textContent = String(counts.spot_audit);
    dom.tabCountAll.textContent = String(counts.all);

    dom.queueTablist.querySelectorAll('[role="tab"]').forEach((tab) => {
      const active = tab.dataset.filter === state.activeFilter;
      tab.setAttribute('aria-selected', active ? 'true' : 'false');
      tab.tabIndex = active ? 0 : -1;
    });
  }

  function renderExceptionList() {
    const list = getFilteredExceptions();
    const selected = getSelectedException();
    state.selectedExceptionId = selected ? selected.id : '';

    clearNode(dom.exceptionList);
    if (!list.length) {
      const emptyMsg = el('div', 'media-placeholder', 'No exceptions in this view.');
      emptyMsg.style.margin = '12px';
      dom.exceptionList.appendChild(emptyMsg);
      return;
    }

    list.forEach((ex) => {
      const sev = String(ex.severity || 'spot').toLowerCase();
      const isSelected = selected && ex.id === selected.id;
      const row = el('button', 'exception-row');
      row.type = 'button';
      row.setAttribute('role', 'option');
      row.setAttribute('aria-selected', isSelected ? 'true' : 'false');
      row.dataset.severity = sev;
      row.dataset.exceptionId = ex.id;

      const top = el('div', 'ex-row-top');
      const kindLabel = KIND_LABELS[ex.kind] || ex.kind;
      top.appendChild(el('span', `kind-badge kind-${sev}`, kindLabel));
      top.appendChild(el('span', 'ex-time mono', formatRelativeTime(ex.created_ts, ex.created_iso)));
      row.appendChild(top);

      row.appendChild(el('div', 'ex-title', ex.title || 'Untitled exception'));
      if (ex.summary) {
        row.appendChild(el('div', 'ex-sub', ex.summary));
      }

      const foot = el('div', 'ex-foot');
      foot.appendChild(el('span', '', ex.page_name || ex.page_key || 'Fleet'));
      foot.appendChild(el('span', '', '•'));
      foot.appendChild(el('span', 'mono', ex.node_label || ex.node_id || 'Local'));
      row.appendChild(foot);

      row.addEventListener('click', () => {
        state.selectedExceptionId = ex.id;
        renderExceptionList();
        renderInspector();
      });

      dom.exceptionList.appendChild(row);
    });
  }

  function openLightbox(src, title, caption) {
    if (!src) return;
    dom.lightboxTitle.textContent = title || 'Evidence inspection';
    dom.lightboxImg.src = src;
    dom.lightboxCaption.textContent = caption || '';
    dom.lightboxDialog.showModal();
  }

  function createActionBtn(label, className, shortcut, handler) {
    const btn = el('button', `btn ${className}`);
    btn.type = 'button';
    btn.appendChild(el('span', '', label));
    if (shortcut) {
      const classes = String(className || '').split(/\s+/);
      const kbdClass = classes.includes('btn-primary') || classes.includes('btn-success') || classes.includes('btn-danger')
        ? 'kbd kbd-on-dark'
        : 'kbd';
      btn.appendChild(el('kbd', kbdClass, shortcut));
    }
    btn.addEventListener('click', handler);
    return btn;
  }

  function renderProofImageBlock(imageUrl, title, caption) {
    if (!imageUrl) {
      return el('div', 'media-placeholder', 'No screenshot captured for this item.');
    }
    const resolved = apiUrl(imageUrl);
    const wrap = el('div');
    const btn = el('button', 'media-btn');
    btn.type = 'button';
    btn.title = 'Click to enlarge screenshot';
    const img = el('img', 'proof-screenshot-img');
    img.src = resolved;
    img.alt = title || 'QA proof screenshot';
    img.addEventListener('error', () => {
      clearNode(wrap);
      wrap.appendChild(el('div', 'media-placeholder', 'Screenshot proof unavailable or expired on node.'));
    });
    btn.addEventListener('click', () => openLightbox(resolved, title, caption));
    btn.appendChild(img);
    wrap.appendChild(btn);
    return wrap;
  }

  function renderInspector() {
    const ex = getSelectedException();
    clearNode(dom.inspectorCard);

    if (!ex) {
      dom.inspectorCard.hidden = true;
      dom.inspectorEmptyState.hidden = false;
      if (state.activeFilter === 'action_needed') {
        dom.emptyStateTitle.textContent = 'All assigned accounts clear';
        dom.emptyStateBody.textContent = '0 Red/Amber exceptions. Switch to 12% Spot Audit or expand Green accounts if needed.';
      } else {
        dom.emptyStateTitle.textContent = 'Queue clear';
        dom.emptyStateBody.textContent = 'No items match the current account and filter selection.';
      }
      return;
    }

    dom.inspectorEmptyState.hidden = true;
    dom.inspectorCard.hidden = false;

    const meta = ex.meta || {};
    const sev = String(ex.severity || 'spot').toLowerCase();

    // Header
    const header = el('div', 'insp-header');
    const titleRow = el('div', 'insp-title-row');
    titleRow.appendChild(el('h3', 'insp-title', ex.title || 'Exception'));
    titleRow.appendChild(el('span', `kind-badge kind-${sev}`, KIND_LABELS[ex.kind] || ex.kind));
    header.appendChild(titleRow);

    const metaRow = el('div', 'insp-meta-row');
    metaRow.appendChild(el('span', 'meta-chip', ex.page_name || ex.page_key));
    metaRow.appendChild(el('span', 'meta-chip mono', ex.node_label || ex.node_id || 'Local'));
    metaRow.appendChild(el('span', 'meta-chip mono', formatRelativeTime(ex.created_ts, ex.created_iso)));
    header.appendChild(metaRow);
    dom.inspectorCard.appendChild(header);

    // Tailored Body by Kind
    if (ex.kind === 'pending_qa_reel') {
      const sheetUrl = meta.contact_sheet_url ? apiUrl(meta.contact_sheet_url) : '';
      if (sheetUrl) {
        const mediaBtn = el('button', 'media-btn');
        mediaBtn.type = 'button';
        mediaBtn.title = 'Open 3-frame contact sheet';
        const img = el('img', 'contact-sheet-img');
        img.src = sheetUrl;
        img.alt = '3-frame contact sheet for ' + (meta.filename || 'Reel');
        img.addEventListener('error', () => {
          mediaBtn.replaceWith(el('div', 'media-placeholder', 'Contact sheet image not available.'));
        });
        mediaBtn.addEventListener('click', () => {
          openLightbox(sheetUrl, meta.filename || 'Contact Sheet', ex.summary || '');
        });
        mediaBtn.appendChild(img);
        dom.inspectorCard.appendChild(mediaBtn);
      } else {
        dom.inspectorCard.appendChild(el('div', 'media-placeholder', '3-frame contact sheet not generated for this draft.'));
      }

      if (meta.audio_preview_url) {
        const audioBox = el('div', 'audio-box');
        audioBox.appendChild(el('span', 'field-label', '5s Audio Clip Preview'));
        const audio = el('audio', 'audio-player');
        audio.controls = true;
        audio.preload = 'none';
        audio.src = apiUrl(meta.audio_preview_url);
        audioBox.appendChild(audio);
        dom.inspectorCard.appendChild(audioBox);
      }

      const techRow = el('div', 'sentinel-list');
      if (meta.lufs !== undefined && meta.lufs !== null) {
        techRow.appendChild(el('span', 'hw-chip', `LUFS ${meta.lufs}`));
      }
      if (meta.duration_sec !== undefined && meta.duration_sec !== null) {
        techRow.appendChild(el('span', 'hw-chip', `${meta.duration_sec}s`));
      }
      if (meta.scheduled_human) {
        techRow.appendChild(el('span', 'hw-chip', `Sched: ${meta.scheduled_human}`));
      }
      techRow.appendChild(
        el(
          'span',
          `sentinel-pill ${meta.sentinel_passed === false ? 'sentinel-fail' : 'sentinel-pass'}`,
          meta.sentinel_passed === false ? 'Sentinel: Flagged' : 'Sentinel: Passed'
        )
      );
      if (Array.isArray(meta.sentinel_checks)) {
        meta.sentinel_checks.forEach((chk) => {
          if (typeof chk === 'string') {
            techRow.appendChild(el('span', 'sentinel-pill', chk));
          } else if (chk && typeof chk === 'object') {
            const ok = chk.passed !== false && chk.ok !== false;
            const label = chk.name || chk.label || chk.check || 'Check';
            techRow.appendChild(el('span', `sentinel-pill ${ok ? 'sentinel-pass' : 'sentinel-fail'}`, label));
          }
        });
      }
      dom.inspectorCard.appendChild(techRow);

      const capRow = el('div', 'form-row');
      const capLabel = el('label', 'field-label', 'Caption (editable before approval)');
      capLabel.htmlFor = 'inspCaptionInput';
      const capInput = el('textarea', 'textarea-input');
      capInput.id = 'inspCaptionInput';
      capInput.rows = 4;
      capInput.value = meta.caption || '';
      capInput.dataset.originalCaption = meta.caption || '';
      capRow.appendChild(capLabel);
      capRow.appendChild(capInput);
      dom.inspectorCard.appendChild(capRow);

      const actions = el('div', 'insp-actions');
      actions.appendChild(createActionBtn('Approve Reel', 'btn-success', 'A', () => handlePrimaryAction(ex)));
      actions.appendChild(createActionBtn('Reject', 'btn-danger-outline', 'F', () => openFlagModal(ex)));
      dom.inspectorCard.appendChild(actions);
    } else if (ex.kind === 'locked_send' || ex.kind === 'spot_audit') {
      const diffGrid = el('div', 'diff-grid');

      const buyerCard = el('div', 'diff-card');
      buyerCard.appendChild(el('span', 'diff-card-label', `Buyer Said (${meta.actor_name || 'Buyer'})`));
      buyerCard.appendChild(el('p', 'diff-card-text', meta.inbound_text || '(No inbound text recorded)'));

      const botCard = el('div', 'diff-card');
      botCard.appendChild(el('span', 'diff-card-label', `Bot Sent (${meta.channel || 'DM'})`));
      botCard.appendChild(el('p', 'diff-card-text', meta.outbound_text || '(No outbound text recorded)'));

      diffGrid.appendChild(buyerCard);
      diffGrid.appendChild(botCard);
      dom.inspectorCard.appendChild(diffGrid);

      dom.inspectorCard.appendChild(
        renderProofImageBlock(meta.qa_image_url, ex.title, `${ex.page_name} • ${meta.channel || ''}`)
      );

      const actions = el('div', 'insp-actions');
      if (ex.kind === 'locked_send') {
        actions.appendChild(createActionBtn('Mark Delivered', 'btn-success', 'A', () => handlePrimaryAction(ex)));
        actions.appendChild(createActionBtn('Flag', 'btn-danger-outline', 'F', () => openFlagModal(ex)));
        actions.appendChild(
          createActionBtn('Lock Never', 'btn-secondary', '', () =>
            runQaAction({
              action: 'resolve_locked',
              page_key: ex.page_key,
              node_endpoint: ex.node_endpoint || '',
              item_id: meta.item_id ?? ex.target_id,
              resolution: 'lock_never',
            }, 'Marked Lock Never', true)
          )
        );
        actions.appendChild(
          createActionBtn('Retry Now', 'btn-quiet', '', () =>
            runQaAction({
              action: 'resolve_locked',
              page_key: ex.page_key,
              node_endpoint: ex.node_endpoint || '',
              item_id: meta.item_id ?? ex.target_id,
              resolution: 'retry_now',
            }, 'Queued for retry', true)
          )
        );
      } else {
        actions.appendChild(createActionBtn('Pass Spot Audit', 'btn-success', 'A', () => handlePrimaryAction(ex)));
        actions.appendChild(createActionBtn('Flag', 'btn-danger-outline', 'F', () => openFlagModal(ex)));
      }
      dom.inspectorCard.appendChild(actions);
    } else if (ex.kind === 'client_note') {
      const badgeRow = el('div', 'insp-meta-row');
      badgeRow.appendChild(el('span', 'meta-chip', `Author: ${meta.author || 'Client Team'}`));
      badgeRow.appendChild(el('span', 'kind-badge kind-amber', String(meta.category || 'revision').toUpperCase()));
      if (meta.reel_title) {
        badgeRow.appendChild(el('span', 'meta-chip', `Target: ${meta.reel_title}`));
      }
      dom.inspectorCard.appendChild(badgeRow);

      dom.inspectorCard.appendChild(el('div', 'insp-summary-box', meta.text || ex.summary || ''));

      const replies = Array.isArray(meta.replies) ? meta.replies : [];
      if (replies.length) {
        const timeline = el('div', 'replies-timeline');
        timeline.appendChild(el('span', 'field-label', `Replies (${replies.length})`));
        replies.forEach((rep) => {
          const item = el('div', 'reply-item');
          const head = el('div', 'reply-head');
          head.appendChild(el('span', 'reply-author', rep.author_name || rep.author || 'Studio Team'));
          head.appendChild(el('span', 'mono', String(rep.created_at || '').slice(0, 19)));
          item.appendChild(head);
          item.appendChild(el('p', 'reply-body', rep.body || rep.text || ''));
          timeline.appendChild(item);
        });
        dom.inspectorCard.appendChild(timeline);
      }

      const replyRow = el('div', 'form-row');
      const replyLabel = el('label', 'field-label', 'Studio Reply');
      replyLabel.htmlFor = 'inspReplyInput';
      const replyInput = el('textarea', 'textarea-input');
      replyInput.id = 'inspReplyInput';
      replyInput.rows = 3;
      replyInput.placeholder = 'Write a studio reply for the client portal (or leave blank to resolve silently)...';
      replyRow.appendChild(replyLabel);
      replyRow.appendChild(replyInput);
      dom.inspectorCard.appendChild(replyRow);

      const actions = el('div', 'insp-actions');
      actions.appendChild(createActionBtn('Send & Resolve', 'btn-success', 'A', () => handlePrimaryAction(ex)));
      actions.appendChild(
        createActionBtn('Reply Only', 'btn-secondary', '', () => {
          const text = replyInput.value.trim();
          if (!text) {
            showToast('Enter a reply before sending', true);
            replyInput.focus();
            return;
          }
          runQaAction({
            action: 'reply_client_note',
            page_key: ex.page_key,
            workspace_slug: meta.workspace_slug || 'rootation',
            note_id: meta.note_id || ex.target_id,
            text,
            mark_resolved: false,
          }, 'Reply posted to Client Portal', false);
        })
      );
      dom.inspectorCard.appendChild(actions);
    } else if (ex.kind === 'breaker_open') {
      const box = el('div', 'insp-summary-box');
      box.appendChild(el('div', '', `Channel: ${meta.channel || 'unknown'} • Cooldown remaining: ${Math.round(Number(meta.remaining_sec || 0))}s`));
      box.appendChild(el('div', 'mono', `Reason: ${meta.last_reason || meta.last_error_code || ex.summary || 'Breaker tripped'}`));
      dom.inspectorCard.appendChild(box);

      const actions = el('div', 'insp-actions');
      actions.appendChild(createActionBtn('Reset Breaker', 'btn-primary', 'A', () => handlePrimaryAction(ex)));
      actions.appendChild(createActionBtn('Flag', 'btn-danger-outline', 'F', () => openFlagModal(ex)));
      dom.inspectorCard.appendChild(actions);
    } else if (ex.kind === 'hw_fault') {
      const banner = el('div', 'hw-banner');
      banner.appendChild(el('h4', 'hw-banner-title', ex.title || 'Hardware / OS Fault'));
      const rawSum = String(ex.summary || '');
      const fixParts = rawSum.split('->');
      const fixText = fixParts.length > 1 ? 'Fix: ' + fixParts.slice(1).join(' -> ').trim() : rawSum;
      banner.appendChild(el('p', 'hw-banner-fix', fixText));
      dom.inspectorCard.appendChild(banner);

      const hw = meta.hw_gates || {};
      const chips = el('div', 'hw-chips');
      const entries = [
        ['A11y', hw.a11y_ok === false ? 'DOWN' : hw.a11y_ok === true ? 'OK' : '--', hw.a11y_ok === false],
        ['Temp', hw.temp_c !== undefined && hw.temp_c !== null ? `${Number(hw.temp_c).toFixed(1)}C` : '--', Number(hw.temp_c || 0) >= 41],
        ['Battery', hw.battery_pct !== undefined && hw.battery_pct !== null ? `${hw.battery_pct}%${hw.plugged ? ' (Plugged)' : ''}` : '--', hw.battery_pct !== undefined && hw.battery_pct !== null && !hw.plugged && Number(hw.battery_pct) <= 25],
        ['Free GB', hw.free_gb !== undefined && hw.free_gb !== null ? `${Number(hw.free_gb).toFixed(1)} GB` : '--', hw.free_gb !== undefined && hw.free_gb !== null && Number(hw.free_gb) < 2],
        ['Brave Lock', hw.brave_lock_held ? 'HELD' : 'Clear', Boolean(hw.brave_lock_held)],
      ];
      entries.forEach(([label, val, isBad]) => {
        chips.appendChild(el('span', `hw-chip ${isBad ? 'hw-chip-bad' : ''}`, `${label}: ${val}`));
      });
      dom.inspectorCard.appendChild(chips);

      const actions = el('div', 'insp-actions');
      actions.appendChild(createActionBtn('Re-check Hardware', 'btn-secondary', 'R', () => loadDashboard(true)));
      dom.inspectorCard.appendChild(actions);
    }
  }

  function renderFeedback() {
    const rows = (state.dashboard && Array.isArray(state.dashboard.recent_feedback))
      ? state.dashboard.recent_feedback
      : [];
    dom.feedbackDrawerTitle.textContent = `Recent QA Decisions (${rows.length})`;
    clearNode(dom.feedbackTableWrap);

    if (!rows.length) {
      dom.feedbackTableWrap.appendChild(el('div', 'media-placeholder', 'No recent QA decisions logged yet.'));
      return;
    }

    const table = el('table', 'feedback-table');
    const thead = el('thead');
    const hrow = el('tr');
    ['Time', 'Account', 'Action', 'Reason', 'Note', 'Actor'].forEach((h) => hrow.appendChild(el('th', '', h)));
    thead.appendChild(hrow);
    table.appendChild(thead);

    const tbody = el('tbody');
    rows.forEach((r) => {
      const tr = el('tr');
      tr.appendChild(el('td', 'mono', String(r.ts_iso || '').replace('T', ' ').slice(0, 19)));
      tr.appendChild(el('td', 'mono', r.page_key || '--'));
      tr.appendChild(el('td', '', r.action || '--'));
      tr.appendChild(el('td', 'mono', r.reason_code || '--'));
      tr.appendChild(el('td', '', r.note || ''));
      tr.appendChild(el('td', '', r.actor || 'qa_operator'));
      tbody.appendChild(tr);
    });
    table.appendChild(tbody);
    dom.feedbackTableWrap.appendChild(table);
  }

  function renderAll() {
    renderTopBar();
    renderKpis();
    renderRoster();
    renderAccountStrip();
    renderTabs();
    renderExceptionList();
    renderInspector();
    renderFeedback();
  }

  function selectAccount(pageKey) {
    state.selectedAccountKey = pageKey || 'all';
    state.selectedExceptionId = '';
    renderRoster();
    renderAccountStrip();
    renderTabs();
    renderExceptionList();
    renderInspector();
  }

  function selectTab(filterKey) {
    if (!VALID_TABS.includes(filterKey)) return;
    state.activeFilter = filterKey;
    state.selectedExceptionId = '';
    renderTabs();
    const activeTab = dom.queueTablist.querySelector(`[data-filter="${filterKey}"]`);
    if (activeTab) {
      activeTab.scrollIntoView({ block: 'nearest', inline: 'nearest' });
    }
    renderExceptionList();
    renderInspector();
  }

  function stepSelection(delta) {
    const list = getFilteredExceptions();
    if (!list.length) return;
    const idx = list.findIndex((e) => e.id === state.selectedExceptionId);
    const nextIdx = idx < 0 ? 0 : Math.max(0, Math.min(list.length - 1, idx + delta));
    state.selectedExceptionId = list[nextIdx].id;
    renderExceptionList();
    renderInspector();
    const row = dom.exceptionList.querySelector(`[data-exception-id="${CSS.escape(state.selectedExceptionId)}"]`);
    if (row) row.scrollIntoView({ block: 'nearest' });
  }

  function getNextExceptionIdAfterCurrent(currentId) {
    const list = getFilteredExceptions();
    const idx = list.findIndex((e) => e.id === currentId);
    if (idx >= 0 && idx + 1 < list.length) return list[idx + 1].id;
    if (idx - 1 >= 0) return list[idx - 1].id;
    return '';
  }

  async function runQaAction(payload, successMsg, advanceQueue = false) {
    if (state.actionBusy) return;
    state.actionBusy = true;
    const nextId = advanceQueue ? getNextExceptionIdAfterCurrent(state.selectedExceptionId) : state.selectedExceptionId;
    try {
      await apiFetch('/api/v1/qa/action', {
        method: 'POST',
        body: JSON.stringify(payload),
      });
      if (advanceQueue) {
        state.selectedExceptionId = nextId;
      }
      showToast(successMsg || 'Action completed');
      await loadDashboard(false);
    } catch (err) {
      if (!err.authRequired) {
        showToast(err.message || 'Action failed', true);
      }
    } finally {
      state.actionBusy = false;
    }
  }

  function handlePrimaryAction(ex) {
    if (!ex) return;
    const meta = ex.meta || {};
    if (ex.kind === 'pending_qa_reel') {
      const capEl = $('inspCaptionInput');
      const editedCaption = capEl && capEl.value !== capEl.dataset.originalCaption ? capEl.value : undefined;
      const body = {
        action: 'approve_reel',
        page_key: ex.page_key,
        node_endpoint: ex.node_endpoint || '',
        item_id: meta.item_id || ex.target_id,
      };
      if (editedCaption !== undefined) body.edited_caption = editedCaption;
      runQaAction(body, 'Reel approved for publish', true);
      return;
    }
    if (ex.kind === 'locked_send') {
      runQaAction({
        action: 'resolve_locked',
        page_key: ex.page_key,
        node_endpoint: ex.node_endpoint || '',
        item_id: meta.item_id ?? ex.target_id,
        resolution: 'mark_replied',
      }, 'Marked delivered', true);
      return;
    }
    if (ex.kind === 'spot_audit') {
      runQaAction({
        action: 'resolve_locked',
        page_key: ex.page_key,
        node_endpoint: ex.node_endpoint || '',
        item_id: meta.item_id ?? ex.target_id,
        resolution: 'approve_spot',
      }, 'Spot audit passed', true);
      return;
    }
    if (ex.kind === 'client_note') {
      const replyEl = $('inspReplyInput');
      const text = replyEl ? replyEl.value.trim() : '';
      runQaAction({
        action: 'reply_client_note',
        page_key: ex.page_key,
        workspace_slug: meta.workspace_slug || 'rootation',
        note_id: meta.note_id || ex.target_id,
        text,
        mark_resolved: true,
      }, text ? 'Reply sent & note resolved' : 'Client note resolved', true);
      return;
    }
    if (ex.kind === 'breaker_open') {
      runQaAction({
        action: 'reset_breaker',
        page_key: ex.page_key,
        node_endpoint: ex.node_endpoint || '',
        channel: meta.channel || 'all',
      }, `Reset ${meta.channel || ''} breaker`, true);
    }
  }

  function populateReasonCodes(ex) {
    const codes = (state.dashboard && Array.isArray(state.dashboard.reason_codes))
      ? state.dashboard.reason_codes
      : [];
    clearNode(dom.flagReasonSelect);
    const isReel = ex && ex.kind === 'pending_qa_reel';
    const sorted = [...codes].sort((a, b) => {
      const aMatch = isReel ? a.group === 'creative' : a.group === 'closer';
      const bMatch = isReel ? b.group === 'creative' : b.group === 'closer';
      if (aMatch !== bMatch) return aMatch ? -1 : 1;
      return 0;
    });
    sorted.forEach((rc) => {
      const opt = el('option', '', `${rc.label} (${rc.code})`);
      opt.value = rc.code;
      dom.flagReasonSelect.appendChild(opt);
    });
  }

  function openFlagModal(ex) {
    if (!ex) return;
    state.flagTarget = ex;
    const isReel = ex.kind === 'pending_qa_reel';
    dom.flagDialogTitle.textContent = isReel ? 'Reject scheduled Reel' : 'Flag item for QA review';
    dom.flagContextLabel.textContent = `${ex.page_name || ex.page_key} — ${ex.title}`;
    populateReasonCodes(ex);
    dom.flagNoteInput.value = '';
    dom.flagFormStatus.hidden = true;
    dom.flagDemoteRow.hidden = !isReel;
    dom.flagDemoteCheckbox.checked = true;
    dom.flagSubmitBtn.textContent = isReel ? 'Reject Reel' : 'Submit Flag';
    dom.flagDialog.showModal();
    window.setTimeout(() => dom.flagReasonSelect.focus(), 30);
  }

  function openFreezeModal(acc) {
    if (!acc) return;
    const isFrozen = Boolean(acc.freeze && acc.freeze.qa_frozen);
    state.freezeTarget = acc;
    if (isFrozen) {
      dom.freezeDialogTitle.textContent = `Resume ${acc.page_name || acc.page_key}?`;
      dom.freezeDialogDesc.textContent = 'This clears the atomic 4-loop QA freeze so DM, Comments, Publish, and Autopilot can run according to their loop settings.';
      dom.freezeReasonRow.hidden = true;
      dom.freezeConfirmBtn.textContent = 'Confirm Resume';
      dom.freezeConfirmBtn.className = 'btn btn-success';
    } else {
      dom.freezeDialogTitle.textContent = `Freeze ${acc.page_name || acc.page_key}?`;
      dom.freezeDialogDesc.textContent = 'Atomic 4-loop freeze immediately pauses DM, Comments, Publish, and Autopilot for this account.';
      dom.freezeReasonRow.hidden = false;
      dom.freezeReasonInput.value = '';
      dom.freezeConfirmBtn.textContent = 'Confirm Freeze';
      dom.freezeConfirmBtn.className = 'btn btn-danger';
    }
    dom.freezeDialog.showModal();
  }

  function resolveFreezeTargetAccount() {
    if (state.selectedAccountKey !== 'all') {
      return findAccount(state.selectedAccountKey);
    }
    const ex = getSelectedException();
    if (ex && ex.page_key && ex.page_key !== '_node' && ex.page_key !== 'general') {
      return findAccount(ex.page_key);
    }
    return null;
  }

  async function loadDashboard(showToastOnDone = false) {
    if (state.loading) return;
    state.loading = true;
    dom.refreshBtn.disabled = true;
    try {
      const data = await apiFetch('/api/v1/qa/dashboard');
      state.dashboard = data;
      showAppShell();
      renderAll();
      if (showToastOnDone) showToast('Dashboard refreshed');
    } catch (err) {
      if (!err.authRequired) {
        showToast(err.message || 'Failed to load QA dashboard', true);
      }
    } finally {
      state.loading = false;
      dom.refreshBtn.disabled = false;
    }
  }

  function isTypingTarget(target) {
    if (!target || !(target instanceof HTMLElement)) return false;
    const tag = target.tagName;
    return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || target.isContentEditable;
  }

  function hasOpenDialog() {
    return Boolean(document.querySelector('dialog[open]'));
  }

  function bindEvents() {
    if (dom.mainConsoleLink) {
      dom.mainConsoleLink.href = (API_BASE || '') + '/';
    }

    setupDialogDismiss(dom.flagDialog);
    setupDialogDismiss(dom.freezeDialog);
    setupDialogDismiss(dom.lightboxDialog);

    dom.flagDialogClose.addEventListener('click', () => dom.flagDialog.close());
    dom.flagCancelBtn.addEventListener('click', () => dom.flagDialog.close());
    dom.freezeDialogClose.addEventListener('click', () => dom.freezeDialog.close());
    dom.freezeCancelBtn.addEventListener('click', () => dom.freezeDialog.close());
    dom.lightboxClose.addEventListener('click', () => dom.lightboxDialog.close());

    dom.authForm.addEventListener('submit', async (event) => {
      event.preventDefault();
      const passphrase = dom.authPassphrase.value;
      if (!passphrase) {
        dom.authStatus.textContent = 'Enter your operator passphrase.';
        dom.authStatus.hidden = false;
        return;
      }
      dom.authSubmitBtn.disabled = true;
      dom.authStatus.hidden = true;
      try {
        await apiFetch('/api/v1/auth/login', {
          method: 'POST',
          body: JSON.stringify({ passphrase }),
        });
        dom.authPassphrase.value = '';
        await loadDashboard(false);
      } catch (err) {
        dom.authStatus.textContent = err.message || 'Authentication failed';
        dom.authStatus.hidden = false;
      } finally {
        dom.authSubmitBtn.disabled = false;
      }
    });

    dom.refreshBtn.addEventListener('click', () => loadDashboard(true));
    dom.allAccountsBtn.addEventListener('click', () => selectAccount('all'));

    document.querySelectorAll('[data-kpi-filter]').forEach((btn) => {
      btn.addEventListener('click', () => selectTab(btn.dataset.kpiFilter));
    });
    document.querySelectorAll('[data-kpi-action="toggle-green"]').forEach((btn) => {
      btn.addEventListener('click', () => {
        dom.greenDrawer.open = !dom.greenDrawer.open;
        dom.greenDrawer.scrollIntoView({ block: 'nearest' });
      });
    });

    dom.emptySwitchSpotBtn.addEventListener('click', () => selectTab('spot_audit'));
    dom.emptyExpandGreenBtn.addEventListener('click', () => {
      dom.greenDrawer.open = true;
      dom.greenDrawer.scrollIntoView({ block: 'nearest' });
    });

    // Tab clicks & keyboard arrow navigation across tabs
    const tabs = Array.from(dom.queueTablist.querySelectorAll('[role="tab"]'));
    tabs.forEach((tab, idx) => {
      tab.addEventListener('click', () => selectTab(tab.dataset.filter));
      tab.addEventListener('keydown', (e) => {
        if (e.key === 'ArrowRight') {
          e.preventDefault();
          const next = tabs[(idx + 1) % tabs.length];
          next.focus();
          selectTab(next.dataset.filter);
        } else if (e.key === 'ArrowLeft') {
          e.preventDefault();
          const prev = tabs[(idx - 1 + tabs.length) % tabs.length];
          prev.focus();
          selectTab(prev.dataset.filter);
        }
      });
    });

    // Account control strip controls
    dom.accountControlStrip.querySelectorAll('[data-loop-block]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const acc = findAccount(state.selectedAccountKey);
        if (!acc) return;
        const blk = btn.dataset.loopBlock;
        const currentlyPaused = btn.getAttribute('aria-pressed') === 'true';
        runQaAction({
          action: 'set_loop_pause',
          page_key: acc.page_key,
          node_endpoint: acc.node_endpoint || '',
          block: blk,
          paused: !currentlyPaused,
        }, `${blk.toUpperCase()} ${!currentlyPaused ? 'paused' : 'resumed'}`, false);
      });
    });

    dom.policyAutoBtn.addEventListener('click', () => {
      const acc = findAccount(state.selectedAccountKey);
      if (!acc) return;
      runQaAction({
        action: 'set_pre_publish_policy',
        page_key: acc.page_key,
        node_endpoint: acc.node_endpoint || '',
        require_pre_publish_qa: null,
      }, 'Pre-publish policy set to Auto', false);
    });

    dom.policyGateBtn.addEventListener('click', () => {
      const acc = findAccount(state.selectedAccountKey);
      if (!acc) return;
      runQaAction({
        action: 'set_pre_publish_policy',
        page_key: acc.page_key,
        node_endpoint: acc.node_endpoint || '',
        require_pre_publish_qa: true,
      }, 'Pre-publish policy locked to 100% Gate', false);
    });

    dom.freezeAccountBtn.addEventListener('click', () => {
      const acc = findAccount(state.selectedAccountKey);
      if (acc) openFreezeModal(acc);
    });

    dom.flagForm.addEventListener('submit', async (event) => {
      event.preventDefault();
      const ex = state.flagTarget;
      if (!ex) return;
      const reasonCode = dom.flagReasonSelect.value;
      const note = dom.flagNoteInput.value.trim();
      if (!reasonCode) {
        dom.flagFormStatus.textContent = 'Select a reason code.';
        dom.flagFormStatus.hidden = false;
        return;
      }
      dom.flagDialog.close();
      const meta = ex.meta || {};
      if (ex.kind === 'pending_qa_reel') {
        await runQaAction({
          action: 'reject_reel',
          page_key: ex.page_key,
          node_endpoint: ex.node_endpoint || '',
          item_id: meta.item_id || ex.target_id,
          reason_code: reasonCode,
          note,
          demote_page: dom.flagDemoteCheckbox.checked,
        }, 'Reel rejected & feedback logged', true);
      } else {
        await runQaAction({
          action: 'flag_item',
          page_key: ex.page_key,
          node_endpoint: ex.node_endpoint || '',
          target_type: ex.kind === 'breaker_open' ? 'breaker' : 'engagement',
          target_id: String(meta.item_id ?? ex.target_id ?? ex.id),
          reason_code: reasonCode,
          note,
          actor_name: meta.actor_name || '',
          inbound_text: meta.inbound_text || '',
          outbound_text: meta.outbound_text || '',
        }, 'Flag logged to QA ledger', true);
      }
    });

    dom.freezeForm.addEventListener('submit', async (event) => {
      event.preventDefault();
      const acc = state.freezeTarget;
      if (!acc) return;
      const currentlyFrozen = Boolean(acc.freeze && acc.freeze.qa_frozen);
      const reason = dom.freezeReasonInput.value.trim();
      dom.freezeDialog.close();
      await runQaAction({
        action: 'freeze_page',
        page_key: acc.page_key,
        node_endpoint: acc.node_endpoint || '',
        frozen: !currentlyFrozen,
        reason: reason || (!currentlyFrozen ? 'Frozen from /qa Cockpit' : 'Resumed from /qa Cockpit'),
      }, !currentlyFrozen ? `${acc.page_name || acc.page_key} frozen` : `${acc.page_name || acc.page_key} resumed`, false);
    });

    // Global Triage Keyboard Shortcuts
    document.addEventListener('keydown', (event) => {
      if (dom.qaApp.hidden) return;
      if (hasOpenDialog()) return;
      if (isTypingTarget(event.target)) return;
      if (event.ctrlKey || event.metaKey || event.altKey) return;

      const k = event.key.toLowerCase();
      if (k === 'j' || event.key === 'ArrowDown') {
        event.preventDefault();
        stepSelection(1);
        return;
      }
      if (k === 'k' || event.key === 'ArrowUp') {
        event.preventDefault();
        stepSelection(-1);
        return;
      }
      if (k === 'r') {
        event.preventDefault();
        loadDashboard(true);
        return;
      }
      if (k === 'x') {
        event.preventDefault();
        const acc = resolveFreezeTargetAccount();
        if (acc) {
          openFreezeModal(acc);
        } else {
          showToast('Select an account or exception first to freeze/resume', true);
        }
        return;
      }

      const ex = getSelectedException();
      if (!ex) return;

      if (k === 'a') {
        event.preventDefault();
        handlePrimaryAction(ex);
      } else if (k === 'f') {
        event.preventDefault();
        if (ex.kind === 'hw_fault') {
          showToast('Hardware faults are resolved on the host/phone node', true);
        } else {
          openFlagModal(ex);
        }
      } else if (k === 'e') {
        if (ex.kind === 'pending_qa_reel') {
          const cap = $('inspCaptionInput');
          if (cap) {
            event.preventDefault();
            cap.focus();
          }
        } else if (ex.kind === 'client_note') {
          const rep = $('inspReplyInput');
          if (rep) {
            event.preventDefault();
            rep.focus();
          }
        }
      }
    });
  }

  bindEvents();
  loadDashboard(false);
})();
