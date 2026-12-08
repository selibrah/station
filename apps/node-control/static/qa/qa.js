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
    activeView: 'triage',
    selectedAccountKey: 'all',
    activeFilter: 'action_needed',
    selectedExceptionId: '',
    loading: false,
    actionBusy: false,
    flagTarget: null,
    freezeTarget: null,
    toastTimer: null,
    operatorsData: null,
    issuedPassphrase: '',
    issuedPassphraseName: '',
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
    principalPill: $('principalPill'),
    principalName: $('principalName'),
    principalRoleBadge: $('principalRoleBadge'),
    principalPages: $('principalPages'),
    fleetAqsValue: $('fleetAqsValue'),
    refreshBtn: $('refreshBtn'),
    logoutBtn: $('logoutBtn'),
    mainConsoleLink: $('mainConsoleLink'),

    viewSwitcher: $('viewSwitcher'),
    viewAlertsBadge: $('viewAlertsBadge'),
    teamViewTab: $('teamViewTab'),
    triageView: $('triageView'),
    intelligenceView: $('intelligenceView'),
    teamView: $('teamView'),

    alertsQuietBadge: $('alertsQuietBadge'),
    alertsP1Badge: $('alertsP1Badge'),
    alertsChannelsRow: $('alertsChannelsRow'),
    alertsOwnerActions: $('alertsOwnerActions'),
    sendTestP0Btn: $('sendTestP0Btn'),
    flushP1Btn: $('flushP1Btn'),
    alertsLogList: $('alertsLogList'),

    goldReplayBadge: $('goldReplayBadge'),
    driftWatchdogBadge: $('driftWatchdogBadge'),
    dynamicRulesCountBadge: $('dynamicRulesCountBadge'),
    promoteClosedLoopBtn: $('promoteClosedLoopBtn'),
    runDriftCheckBtn: $('runDriftCheckBtn'),
    runReplayEvalBtn: $('runReplayEvalBtn'),
    geneModifiersList: $('geneModifiersList'),
    driftCheckedAt: $('driftCheckedAt'),
    driftsList: $('driftsList'),
    dynamicLintList: $('dynamicLintList'),
    feedbackTotalLabel: $('feedbackTotalLabel'),
    feedbackReasonCounts: $('feedbackReasonCounts'),

    operatorsCountBadge: $('operatorsCountBadge'),
    issuedPassphraseBanner: $('issuedPassphraseBanner'),
    issuedPassphraseMeta: $('issuedPassphraseMeta'),
    copyPassphraseBtn: $('copyPassphraseBtn'),
    dismissPassphraseBtn: $('dismissPassphraseBtn'),
    issuedPassphraseValue: $('issuedPassphraseValue'),
    addOperatorForm: $('addOperatorForm'),
    opNameInput: $('opNameInput'),
    opRoleSelect: $('opRoleSelect'),
    opPagesCheckboxes: $('opPagesCheckboxes'),
    opPassphraseInput: $('opPassphraseInput'),
    addOperatorBtn: $('addOperatorBtn'),
    opFormStatus: $('opFormStatus'),
    operatorsListWrap: $('operatorsListWrap'),

    auditChainBadge: $('auditChainBadge'),
    auditHeadHash: $('auditHeadHash'),
    refreshAuditBtn: $('refreshAuditBtn'),
    auditChainList: $('auditChainList'),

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

    openTranslateBtn: $('openTranslateBtn'),
    translateDialog: $('translateDialog'),
    translateDialogClose: $('translateDialogClose'),
    translateSourceInput: $('translateSourceInput'),
    translateToDarijaBtn: $('translateToDarijaBtn'),
    translateToEnBtn: $('translateToEnBtn'),
    translateCopyBtn: $('translateCopyBtn'),
    translateModalResult: $('translateModalResult'),
    translateModalStatus: $('translateModalStatus'),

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

  function getPrincipal() {
    const p = state.dashboard && state.dashboard.principal;
    if (p && typeof p === 'object') return p;
    return { id: 'owner', name: 'Studio Owner', role: 'owner', assigned_pages: ['*'] };
  }

  function isOwner() {
    return String(getPrincipal().role || '').toLowerCase() === 'owner';
  }

  function renderPrincipalBar() {
    const p = getPrincipal();
    const role = String(p.role || 'owner').toLowerCase();
    const owner = role === 'owner';
    if (dom.principalPill) {
      dom.principalPill.hidden = false;
      dom.principalPill.className = owner ? 'principal-pill' : `principal-pill role-${role}`;
    }
    if (dom.principalName) {
      dom.principalName.textContent = p.name || p.id || 'Operator';
    }
    if (dom.principalRoleBadge) {
      dom.principalRoleBadge.textContent = owner ? 'OWNER' : 'QA MANAGER';
    }
    if (dom.principalPages) {
      const pages = Array.isArray(p.assigned_pages) ? p.assigned_pages : [];
      if (!owner && pages.length && !pages.includes('*')) {
        dom.principalPages.textContent = pages.join(', ');
        dom.principalPages.hidden = false;
      } else {
        dom.principalPages.hidden = true;
      }
    }
    if (dom.mainConsoleLink) {
      dom.mainConsoleLink.hidden = !owner;
    }
    if (dom.teamViewTab) {
      dom.teamViewTab.hidden = !owner;
    }
    if (!owner && state.activeView === 'team') {
      state.activeView = 'triage';
    }
  }

  function renderViewVisibility() {
    const owner = isOwner();
    if (!owner && state.activeView === 'team') {
      state.activeView = 'triage';
    }
    if (dom.viewSwitcher) {
      dom.viewSwitcher.querySelectorAll('[data-view]').forEach((tab) => {
        const active = tab.dataset.view === state.activeView;
        tab.setAttribute('aria-selected', active ? 'true' : 'false');
        tab.tabIndex = active ? 0 : -1;
      });
    }
    if (dom.triageView) dom.triageView.hidden = state.activeView !== 'triage';
    if (dom.intelligenceView) dom.intelligenceView.hidden = state.activeView !== 'intelligence';
    if (dom.teamView) dom.teamView.hidden = state.activeView !== 'team' || !owner;
  }

  function selectView(viewKey) {
    const next = viewKey === 'intelligence' || viewKey === 'team' ? viewKey : 'triage';
    if (next === 'team' && !isOwner()) {
      state.activeView = 'triage';
    } else {
      state.activeView = next;
    }
    renderViewVisibility();
    if (state.activeView === 'team' && isOwner()) {
      loadOperatorsAndAudit(false);
    }
  }

  function renderTopBar() {
    const dash = state.dashboard || {};
    const summary = dash.summary || {};
    const nodes = Array.isArray(dash.nodes) ? dash.nodes : [];

    renderPrincipalBar();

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

  const translationCache = new Map();

  async function requestTranslation(rawText, targetLang) {
    const clean = String(rawText || '').trim();
    if (!clean) {
      throw new Error('No text to translate');
    }
    const lang = targetLang === 'en' ? 'en' : 'darija';
    const key = `${lang}:${clean}`;
    if (translationCache.has(key)) {
      return { translation: translationCache.get(key), target_lang: lang, cached: true };
    }
    const data = await apiFetch('/api/v1/translate', {
      method: 'POST',
      body: JSON.stringify({ text: clean, target_lang: lang }),
    });
    const out = String(data.translation || '').trim();
    if (!out) {
      throw new Error('Empty translation returned');
    }
    translationCache.set(key, out);
    return { translation: out, target_lang: lang, cached: Boolean(data.cached), latency_ms: data.latency_ms };
  }

  function renderTranslationBox(box, payload, errMsg) {
    clearNode(box);
    box.hidden = false;
    box.classList.remove('translation-result-error');
    if (errMsg) {
      box.dir = 'ltr';
      box.classList.add('translation-result-error');
      box.textContent = errMsg;
      return;
    }
    const isDarija = payload.target_lang === 'darija';
    box.dir = isDarija ? 'rtl' : 'ltr';
    const metaRow = el('div', 'translation-result-meta');
    metaRow.dir = 'ltr';
    metaRow.appendChild(el('span', '', isDarija ? '🇲🇦 الدارجة المغربية' : '🇬🇧 English'));
    const rightMeta = payload.cached ? 'cached' : (payload.latency_ms ? `${payload.latency_ms}ms` : 'ready');
    metaRow.appendChild(el('span', 'mono', rightMeta));
    box.appendChild(metaRow);
    box.appendChild(el('div', '', payload.translation));
  }

  function createInlineTranslator(getTextFn) {
    const controls = el('div', 'translate-btn-group');
    const outputBox = el('div', 'translation-result');
    outputBox.hidden = true;

    const btnDarija = el('button', 'btn-tr', '🇲🇦 دارجة');
    btnDarija.type = 'button';
    btnDarija.title = 'ترجم للدارجة المغربية';
    const btnEn = el('button', 'btn-tr', '🇬🇧 EN');
    btnEn.type = 'button';
    btnEn.title = 'Translate to English';

    let activeLang = '';

    async function trigger(lang) {
      const txt = typeof getTextFn === 'function' ? String(getTextFn() || '').trim() : String(getTextFn || '').trim();
      if (!txt) {
        showToast('No Spanish text to translate', true);
        return;
      }
      if (activeLang === lang && !outputBox.hidden && !outputBox.classList.contains('translation-result-error')) {
        outputBox.hidden = true;
        activeLang = '';
        btnDarija.setAttribute('aria-pressed', 'false');
        btnEn.setAttribute('aria-pressed', 'false');
        return;
      }
      btnDarija.disabled = true;
      btnEn.disabled = true;
      outputBox.hidden = false;
      outputBox.classList.remove('translation-result-error');
      outputBox.dir = 'ltr';
      outputBox.textContent = lang === 'darija' ? 'Translating to Darija…' : 'Translating to English…';
      try {
        const res = await requestTranslation(txt, lang);
        activeLang = lang;
        btnDarija.setAttribute('aria-pressed', lang === 'darija' ? 'true' : 'false');
        btnEn.setAttribute('aria-pressed', lang === 'en' ? 'true' : 'false');
        renderTranslationBox(outputBox, res, '');
      } catch (err) {
        activeLang = '';
        btnDarija.setAttribute('aria-pressed', 'false');
        btnEn.setAttribute('aria-pressed', 'false');
        if (!err.authRequired) {
          renderTranslationBox(outputBox, null, err.message || 'Translation unavailable');
        }
      } finally {
        btnDarija.disabled = false;
        btnEn.disabled = false;
      }
    }

    btnDarija.addEventListener('click', () => trigger('darija'));
    btnEn.addEventListener('click', () => trigger('en'));
    controls.appendChild(btnDarija);
    controls.appendChild(btnEn);
    return { controls, outputBox, trigger };
  }

  function openTranslateModal(prefillText = '') {
    if (!dom.translateDialog) return;
    if (prefillText && dom.translateSourceInput) {
      dom.translateSourceInput.value = prefillText;
    }
    if (dom.translateModalStatus) dom.translateModalStatus.hidden = true;
    dom.translateDialog.showModal();
    if (dom.translateSourceInput) dom.translateSourceInput.focus();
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
    state.activeTranslateFn = null;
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
      const capHead = el('div', 'translate-row-head');
      const capLabel = el('label', 'field-label', 'Caption (editable before approval)');
      capLabel.htmlFor = 'inspCaptionInput';
      const capInput = el('textarea', 'textarea-input');
      capInput.id = 'inspCaptionInput';
      capInput.rows = 4;
      capInput.value = meta.caption || '';
      capInput.dataset.originalCaption = meta.caption || '';
      const capTr = createInlineTranslator(() => capInput.value);
      capHead.appendChild(capLabel);
      capHead.appendChild(capTr.controls);
      capRow.appendChild(capHead);
      capRow.appendChild(capInput);
      capRow.appendChild(capTr.outputBox);
      dom.inspectorCard.appendChild(capRow);
      state.activeTranslateFn = (lang) => capTr.trigger(lang || 'darija');

      const actions = el('div', 'insp-actions');
      actions.appendChild(createActionBtn('Approve Reel', 'btn-success', 'A', () => handlePrimaryAction(ex)));
      actions.appendChild(createActionBtn('Reject', 'btn-danger-outline', 'F', () => openFlagModal(ex)));
      dom.inspectorCard.appendChild(actions);
    } else if (ex.kind === 'locked_send' || ex.kind === 'spot_audit') {
      const buyerText = String(meta.inbound_text || '').trim();
      const botText = String(meta.outbound_text || '').trim();
      const buyerTr = createInlineTranslator(() => buyerText);
      const botTr = createInlineTranslator(() => botText);

      const bothBar = el('div', 'translate-both-bar');
      bothBar.appendChild(el('span', 'translate-both-label', '🌐 Translate Spanish conversation'));
      const bothBtns = el('div', 'translate-btn-group');
      const bothDarija = el('button', 'btn-tr', '🇲🇦 ترجم بجوج (دارجة)');
      bothDarija.type = 'button';
      bothDarija.addEventListener('click', () => {
        if (buyerText) buyerTr.trigger('darija');
        if (botText) botTr.trigger('darija');
      });
      const bothEn = el('button', 'btn-tr', '🇬🇧 Translate Both (EN)');
      bothEn.type = 'button';
      bothEn.addEventListener('click', () => {
        if (buyerText) buyerTr.trigger('en');
        if (botText) botTr.trigger('en');
      });
      bothBtns.appendChild(bothDarija);
      bothBtns.appendChild(bothEn);
      bothBar.appendChild(bothBtns);
      dom.inspectorCard.appendChild(bothBar);

      state.activeTranslateFn = (lang) => {
        const l = lang || 'darija';
        if (buyerText) buyerTr.trigger(l);
        if (botText) botTr.trigger(l);
      };

      const diffGrid = el('div', 'diff-grid');

      const buyerCard = el('div', 'diff-card');
      const buyerHead = el('div', 'translate-row-head');
      buyerHead.appendChild(el('span', 'diff-card-label', `Buyer Said (${meta.actor_name || 'Buyer'})`));
      if (buyerText) buyerHead.appendChild(buyerTr.controls);
      buyerCard.appendChild(buyerHead);
      buyerCard.appendChild(el('p', 'diff-card-text', buyerText || '(No inbound text recorded)'));
      buyerCard.appendChild(buyerTr.outputBox);

      const botCard = el('div', 'diff-card');
      const botHead = el('div', 'translate-row-head');
      botHead.appendChild(el('span', 'diff-card-label', `Bot Sent (${meta.channel || 'DM'})`));
      if (botText) botHead.appendChild(botTr.controls);
      botCard.appendChild(botHead);
      botCard.appendChild(el('p', 'diff-card-text', botText || '(No outbound text recorded)'));
      botCard.appendChild(botTr.outputBox);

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

      const noteBodyText = String(meta.text || ex.summary || '').trim();
      const noteWrap = el('div', 'insp-summary-box');
      const noteHead = el('div', 'translate-row-head');
      noteHead.appendChild(el('span', 'field-label', 'Client Message'));
      const noteTr = createInlineTranslator(() => noteBodyText);
      if (noteBodyText) noteHead.appendChild(noteTr.controls);
      noteWrap.appendChild(noteHead);
      noteWrap.appendChild(el('div', '', noteBodyText));
      noteWrap.appendChild(noteTr.outputBox);
      dom.inspectorCard.appendChild(noteWrap);
      state.activeTranslateFn = (lang) => noteTr.trigger(lang || 'darija');

      const replies = Array.isArray(meta.replies) ? meta.replies : [];
      if (replies.length) {
        const timeline = el('div', 'replies-timeline');
        timeline.appendChild(el('span', 'field-label', `Replies (${replies.length})`));
        replies.forEach((rep) => {
          const repText = String(rep.body || rep.text || '').trim();
          const item = el('div', 'reply-item');
          const head = el('div', 'reply-head');
          head.appendChild(el('span', 'reply-author', rep.author_name || rep.author || 'Studio Team'));
          const rightTools = el('div', 'translate-btn-group');
          const repTr = createInlineTranslator(() => repText);
          if (repText) rightTools.appendChild(repTr.controls);
          rightTools.appendChild(el('span', 'mono', String(rep.created_at || '').slice(0, 19)));
          head.appendChild(rightTools);
          item.appendChild(head);
          item.appendChild(el('p', 'reply-body', repText));
          item.appendChild(repTr.outputBox);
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

  function renderAlertsCard() {
    const alerts = (state.dashboard && state.dashboard.alerts) || {};
    const owner = isOwner();
    const quiet = Boolean(alerts.quiet_hours_now);
    const p1Count = Number(alerts.p1_queued_count || 0);
    const recentAlerts = Array.isArray(alerts.recent_alerts) ? alerts.recent_alerts : [];

    if (dom.viewAlertsBadge) {
      if (p1Count > 0) {
        dom.viewAlertsBadge.textContent = String(p1Count);
        dom.viewAlertsBadge.hidden = false;
      } else {
        dom.viewAlertsBadge.hidden = true;
      }
    }

    if (dom.alertsQuietBadge) {
      dom.alertsQuietBadge.textContent = quiet ? 'Quiet Hours: Active' : 'Quiet Hours: Off';
      dom.alertsQuietBadge.className = quiet ? 'status-pill pill-warn' : 'status-pill pill-ok';
    }
    if (dom.alertsP1Badge) {
      dom.alertsP1Badge.textContent = `P1 Queued: ${p1Count}`;
    }

    if (dom.alertsChannelsRow) {
      clearNode(dom.alertsChannelsRow);
      const ch = alerts.channels || {};
      [
        ['telegram', 'Telegram'],
        ['ntfy', 'ntfy'],
        ['webhook', 'Webhook'],
      ].forEach(([key, label]) => {
        const active = Boolean(ch[key]);
        dom.alertsChannelsRow.appendChild(
          el('span', active ? 'status-pill pill-ok' : 'status-pill', `${label}: ${active ? 'On' : 'Off'}`)
        );
      });
      if (alerts.push_configured === false) {
        dom.alertsChannelsRow.appendChild(el('span', 'meta-chip', 'Local log only'));
      }
    }

    if (dom.alertsOwnerActions) {
      dom.alertsOwnerActions.hidden = !owner;
    }

    if (dom.alertsLogList) {
      clearNode(dom.alertsLogList);
      if (!recentAlerts.length) {
        dom.alertsLogList.appendChild(el('div', 'media-placeholder', 'No live alerts logged yet.'));
      } else {
        recentAlerts.forEach((item) => {
          const tierRaw = String(item.tier || 'P1').toUpperCase();
          const tierClass = tierRaw === 'P0' ? 'tier-p0' : tierRaw === 'P1' ? 'tier-p1' : 'tier-p2';
          const card = el('div', 'list-item-card');

          const top = el('div', 'list-item-top');
          const leftChips = el('div', 'chip-row');
          leftChips.appendChild(el('span', `tier-badge ${tierClass}`, tierRaw));
          if (item.status) {
            leftChips.appendChild(el('span', 'meta-chip mono', String(item.status)));
          }
          if (item.page_key) {
            leftChips.appendChild(el('span', 'meta-chip mono', String(item.page_key)));
          }
          top.appendChild(leftChips);
          top.appendChild(el('span', 'mono muted-xs', String(item.ts_iso || '').replace('T', ' ').slice(0, 19)));
          card.appendChild(top);

          card.appendChild(el('div', 'list-item-title', item.title || 'Alert'));
          if (item.body) {
            card.appendChild(el('p', 'list-item-body', item.body));
          }
          dom.alertsLogList.appendChild(card);
        });
      }
    }
  }

  function renderClosedLoopCard() {
    const cl = (state.dashboard && state.dashboard.closed_loop) || {};
    const owner = isOwner();
    const replay = cl.gold_replay || {};
    const drift = cl.drift || {};
    const drifts = Array.isArray(drift.drifts) ? drift.drifts : [];
    const rules = Array.isArray(cl.dynamic_lint_rules) ? cl.dynamic_lint_rules : [];
    const geneMods = cl.gene_modifiers || {};

    if (dom.goldReplayBadge) {
      if (replay.total_cases !== undefined && replay.total_cases !== null) {
        const passed = Boolean(replay.passed);
        dom.goldReplayBadge.textContent = `${passed ? 'PASS' : 'FAIL'} · ${replay.total_cases} cases`;
        dom.goldReplayBadge.className = passed ? 'status-pill pill-ok' : 'status-pill pill-bad';
        dom.goldReplayBadge.title = `QA regression cases: ${replay.qa_regression_cases ?? 0}`;
      } else {
        dom.goldReplayBadge.textContent = 'Replay: Not run';
        dom.goldReplayBadge.className = 'status-pill';
      }
    }

    if (dom.driftWatchdogBadge) {
      dom.driftWatchdogBadge.textContent = `${drifts.length} drifting`;
      dom.driftWatchdogBadge.className = drifts.length > 0 ? 'status-pill pill-warn' : 'status-pill pill-ok';
    }

    if (dom.dynamicRulesCountBadge) {
      dom.dynamicRulesCountBadge.textContent = `${rules.length} rules`;
    }

    if (dom.promoteClosedLoopBtn) dom.promoteClosedLoopBtn.hidden = !owner;
    if (dom.runDriftCheckBtn) dom.runDriftCheckBtn.hidden = !owner;

    if (dom.geneModifiersList) {
      clearNode(dom.geneModifiersList);
      const multipliers = geneMods.multipliers && typeof geneMods.multipliers === 'object' ? geneMods.multipliers : {};
      const statuses = geneMods.statuses && typeof geneMods.statuses === 'object' ? geneMods.statuses : {};
      const keys = Array.from(new Set([...Object.keys(multipliers), ...Object.keys(statuses)]));
      if (!keys.length) {
        dom.geneModifiersList.appendChild(el('span', 'muted-xs', 'No active gene weight modifiers.'));
      } else {
        keys.forEach((key) => {
          const mult = multipliers[key];
          const st = statuses[key];
          const labelParts = [key];
          if (mult !== undefined && mult !== null) labelParts.push(`x${mult}`);
          if (st !== undefined && st !== null && typeof st !== 'object') labelParts.push(String(st));
          const isReduced = typeof mult === 'number' && mult < 1;
          const isBoosted = typeof mult === 'number' && mult > 1;
          const cls = isReduced ? 'status-pill pill-warn mono' : isBoosted ? 'status-pill pill-info mono' : 'meta-chip mono';
          dom.geneModifiersList.appendChild(el('span', cls, labelParts.join(' · ')));
        });
      }
    }

    if (dom.driftCheckedAt) {
      dom.driftCheckedAt.textContent = drift.checked_at
        ? 'Checked ' + String(drift.checked_at).replace('T', ' ').slice(0, 19)
        : '';
    }

    if (dom.driftsList) {
      clearNode(dom.driftsList);
      if (!drifts.length) {
        dom.driftsList.appendChild(el('div', 'media-placeholder', 'No drifting accounts detected.'));
      } else {
        drifts.forEach((d) => {
          const card = el('div', 'list-item-card');
          const top = el('div', 'list-item-top');
          const left = el('div', 'chip-row');
          left.appendChild(el('span', 'tier-badge tier-p1', d.page_key || 'page'));
          left.appendChild(
            el(
              'span',
              d.escalated_to_100_gate ? 'status-pill pill-bad' : 'status-pill pill-warn',
              d.escalated_to_100_gate ? 'Escalated: 100% Gate' : 'Drift Warning'
            )
          );
          top.appendChild(left);
          top.appendChild(el('span', 'mono muted-xs', String(d.detected_at || '').replace('T', ' ').slice(0, 19)));
          card.appendChild(top);
          const triggers = Array.isArray(d.triggers) ? d.triggers.join(' · ') : String(d.triggers || '');
          if (triggers) {
            card.appendChild(el('p', 'list-item-body mono', triggers));
          }
          dom.driftsList.appendChild(card);
        });
      }
    }

    if (dom.dynamicLintList) {
      clearNode(dom.dynamicLintList);
      if (!rules.length) {
        dom.dynamicLintList.appendChild(el('div', 'media-placeholder', 'No dynamic lint rules promoted yet.'));
      } else {
        rules.forEach((rule) => {
          const card = el('div', 'list-item-card');
          const top = el('div', 'list-item-top');
          const left = el('div', 'chip-row');
          left.appendChild(el('span', 'status-pill pill-info mono', rule.reason_code || rule.id || 'rule'));
          if (rule.channel) left.appendChild(el('span', 'meta-chip mono', rule.channel));
          if (rule.source_occurrences !== undefined) {
            left.appendChild(el('span', 'meta-chip mono', `${rule.source_occurrences}x hits`));
          }
          top.appendChild(left);
          top.appendChild(el('span', 'mono muted-xs', String(rule.promoted_at || '').replace('T', ' ').slice(0, 19)));
          card.appendChild(top);
          if (rule.message) card.appendChild(el('div', 'list-item-title', rule.message));
          if (rule.pattern) card.appendChild(el('p', 'list-item-body mono', `Pattern: ${rule.pattern}`));
          dom.dynamicLintList.appendChild(card);
        });
      }
    }

    if (dom.feedbackTotalLabel) {
      dom.feedbackTotalLabel.textContent = `${cl.feedback_total ?? 0} total`;
    }
    if (dom.feedbackReasonCounts) {
      clearNode(dom.feedbackReasonCounts);
      const byCode = cl.feedback_by_code && typeof cl.feedback_by_code === 'object' ? cl.feedback_by_code : {};
      const entries = Object.entries(byCode);
      if (!entries.length) {
        dom.feedbackReasonCounts.appendChild(el('span', 'muted-xs', 'No feedback reason codes recorded yet.'));
      } else {
        entries.forEach(([code, cnt]) => {
          dom.feedbackReasonCounts.appendChild(el('span', 'meta-chip mono', `${code}: ${cnt}`));
        });
      }
    }
  }

  function renderTeamAndAudit() {
    if (!isOwner()) return;
    const data = state.operatorsData || {};
    const operators = Array.isArray(data.operators) ? data.operators : [];
    const chain = data.audit_chain || (state.dashboard && state.dashboard.audit_chain) || {};
    const entries = Array.isArray(data.recent_audit) ? data.recent_audit : [];
    const currentPrincipal = getPrincipal();

    if (dom.issuedPassphraseBanner) {
      if (state.issuedPassphrase) {
        dom.issuedPassphraseBanner.hidden = false;
        dom.issuedPassphraseValue.textContent = state.issuedPassphrase;
        dom.issuedPassphraseMeta.textContent = state.issuedPassphraseName
          ? `Issued for ${state.issuedPassphraseName}. Copy now — this is shown once.`
          : 'Copy and deliver this passphrase now; it will not be shown again.';
      } else {
        dom.issuedPassphraseBanner.hidden = true;
      }
    }

    if (dom.operatorsCountBadge) {
      dom.operatorsCountBadge.textContent = `${operators.length} operators`;
    }

    if (dom.operatorsListWrap) {
      clearNode(dom.operatorsListWrap);
      if (!operators.length) {
        dom.operatorsListWrap.appendChild(el('div', 'media-placeholder', 'Loading operators…'));
      } else {
        const list = el('div', 'operators-list');
        operators.forEach((op) => {
          const row = el('div', 'operator-row-card');
          const info = el('div', 'operator-row-info');
          const head = el('div', 'operator-row-head');
          const role = String(op.role || 'qa_manager').toLowerCase();
          const active = op.active !== false;

          head.appendChild(el('span', 'operator-row-name', op.name || op.id));
          head.appendChild(el('span', role === 'owner' ? 'status-pill pill-info mono' : 'status-pill pill-warn mono', role.toUpperCase()));
          head.appendChild(el('span', active ? 'status-pill pill-ok' : 'status-pill pill-bad', active ? 'Active' : 'Revoked'));
          if (op.token_ver !== undefined) {
            head.appendChild(el('span', 'meta-chip mono', `v${op.token_ver}`));
          }
          info.appendChild(head);

          const pagesRow = el('div', 'chip-row');
          const pages = Array.isArray(op.assigned_pages) ? op.assigned_pages : [];
          if (!pages.length || pages.includes('*')) {
            pagesRow.appendChild(el('span', 'meta-chip mono', 'All Pages (*)'));
          } else {
            pages.forEach((pg) => pagesRow.appendChild(el('span', 'meta-chip mono', pg)));
          }
          info.appendChild(pagesRow);
          row.appendChild(info);

          const actions = el('div', 'inline-actions');
          if (op.id === currentPrincipal.id) {
            actions.appendChild(el('span', 'meta-chip', 'Current session'));
          } else {
            if (active) {
              const revokeBtn = el('button', 'btn btn-amber-outline btn-xs', 'Revoke');
              revokeBtn.type = 'button';
              revokeBtn.addEventListener('click', () => handleRevokeOperator(op, false));
              actions.appendChild(revokeBtn);
            }
            const delBtn = el('button', 'btn btn-danger-outline btn-xs', 'Delete');
            delBtn.type = 'button';
            delBtn.addEventListener('click', () => handleRevokeOperator(op, true));
            actions.appendChild(delBtn);
          }
          row.appendChild(actions);
          list.appendChild(row);
        });
        dom.operatorsListWrap.appendChild(list);
      }
    }

    if (dom.auditChainBadge) {
      if (chain.valid === true) {
        dom.auditChainBadge.textContent = `CHAIN VALID ✓ · ${chain.entries ?? entries.length} entries`;
        dom.auditChainBadge.className = 'status-pill pill-ok mono';
      } else if (chain.valid === false) {
        const broken = chain.broken_seq !== undefined && chain.broken_seq !== null ? ` (#${chain.broken_seq})` : '';
        dom.auditChainBadge.textContent = `TAMPER DETECTED${broken}`;
        dom.auditChainBadge.className = 'status-pill pill-bad mono';
      } else {
        dom.auditChainBadge.textContent = 'Chain status unknown';
        dom.auditChainBadge.className = 'status-pill';
      }
    }

    if (dom.auditHeadHash) {
      const hh = String(chain.head_hash || '');
      dom.auditHeadHash.textContent = hh ? hh.slice(0, 16) + '…' : 'No head hash';
      dom.auditHeadHash.title = hh;
    }

    if (dom.auditChainList) {
      clearNode(dom.auditChainList);
      if (!entries.length) {
        dom.auditChainList.appendChild(el('div', 'media-placeholder', 'No audit chain entries recorded yet.'));
      } else {
        entries.forEach((entry) => {
          const card = el('div', 'list-item-card');
          const top = el('div', 'list-item-top');
          const left = el('div', 'chip-row');
          left.appendChild(el('span', 'meta-chip mono', `#${entry.seq ?? '--'}`));
          left.appendChild(el('span', 'list-item-title', entry.action || 'action'));
          if (entry.page_key) {
            left.appendChild(el('span', 'meta-chip mono', entry.page_key));
          }
          top.appendChild(left);
          top.appendChild(el('span', 'mono muted-xs', String(entry.ts_iso || '').replace('T', ' ').slice(0, 19)));
          card.appendChild(top);

          const foot = el('div', 'list-item-foot');
          foot.appendChild(el('span', '', `${entry.actor_name || 'system'} (${entry.role || 'unknown'})`));
          if (entry.target_id) {
            foot.appendChild(el('span', 'mono', `target:${entry.target_id}`));
          }
          if (entry.hash) {
            const hSpan = el('span', 'mono', `sha256:${String(entry.hash).slice(0, 12)}`);
            hSpan.title = String(entry.hash);
            foot.appendChild(hSpan);
          }
          card.appendChild(foot);
          dom.auditChainList.appendChild(card);
        });
      }
    }
  }

  function renderAll() {
    renderTopBar();
    renderViewVisibility();
    renderKpis();
    renderRoster();
    renderAccountStrip();
    renderTabs();
    renderExceptionList();
    renderInspector();
    renderFeedback();
    renderAlertsCard();
    renderClosedLoopCard();
    if (isOwner()) {
      renderTeamAndAudit();
    }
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

  async function loadOperatorsAndAudit(showToastOnDone = false) {
    if (!isOwner()) return;
    try {
      const data = await apiFetch('/api/v1/rbac/operators');
      state.operatorsData = data;
      renderTeamAndAudit();
      if (showToastOnDone) showToast('Operators & audit chain refreshed');
    } catch (err) {
      if (!err.authRequired) {
        showToast(err.message || 'Failed to load RBAC operators', true);
      }
    }
  }

  async function verifyAuditChain() {
    if (!isOwner()) return;
    if (dom.refreshAuditBtn) dom.refreshAuditBtn.disabled = true;
    try {
      const res = await apiFetch('/api/v1/qa/audit-chain');
      state.operatorsData = {
        ...(state.operatorsData || {}),
        audit_chain: res.chain || {},
        recent_audit: Array.isArray(res.entries) ? res.entries : [],
      };
      renderTeamAndAudit();
      const valid = res.chain && res.chain.valid === true;
      showToast(valid ? 'SHA-256 audit chain verified' : 'Audit chain tamper detected!', !valid);
    } catch (err) {
      if (!err.authRequired) {
        showToast(err.message || 'Failed to verify audit chain', true);
      }
    } finally {
      if (dom.refreshAuditBtn) dom.refreshAuditBtn.disabled = false;
    }
  }

  async function handleRevokeOperator(op, hardDelete) {
    if (!op || !op.id || state.actionBusy) return;
    state.actionBusy = true;
    try {
      await apiFetch('/api/v1/rbac/operators/revoke', {
        method: 'POST',
        body: JSON.stringify({ id: op.id, delete: Boolean(hardDelete) }),
      });
      showToast(hardDelete ? `Deleted operator ${op.name || op.id}` : `Revoked operator ${op.name || op.id}`);
      await loadOperatorsAndAudit(false);
    } catch (err) {
      if (!err.authRequired) {
        showToast(err.message || 'Operator update failed', true);
      }
    } finally {
      state.actionBusy = false;
    }
  }

  async function runAlertAction(mode, btnEl) {
    if (state.actionBusy) return;
    state.actionBusy = true;
    if (btnEl) btnEl.disabled = true;
    try {
      const body = mode === 'p0'
        ? { mode: 'p0', title: 'QA Cockpit Test P0 Alert', body: 'Manual P0 live alert test triggered from /qa.' }
        : { mode };
      await apiFetch('/api/v1/qa/alerts/test', {
        method: 'POST',
        body: JSON.stringify(body),
      });
      showToast(mode === 'p0' ? 'Test P0 alert dispatched' : 'P1 digest flushed');
      await loadDashboard(false);
    } catch (err) {
      if (!err.authRequired) {
        showToast(err.message || 'Alert action failed', true);
      }
    } finally {
      state.actionBusy = false;
      if (btnEl) btnEl.disabled = false;
    }
  }

  async function runClosedLoopAction(endpoint, payload, btnEl, onSuccessToast) {
    if (state.actionBusy) return;
    state.actionBusy = true;
    if (btnEl) btnEl.disabled = true;
    try {
      const res = await apiFetch(endpoint, {
        method: 'POST',
        body: JSON.stringify(payload || {}),
      });
      showToast(typeof onSuccessToast === 'function' ? onSuccessToast(res) : 'Closed-loop task completed');
      await loadDashboard(false);
    } catch (err) {
      if (!err.authRequired) {
        showToast(err.message || 'Closed-loop action failed', true);
      }
    } finally {
      state.actionBusy = false;
      if (btnEl) btnEl.disabled = false;
    }
  }

  async function handleLogout() {
    try {
      await apiFetch('/api/v1/auth/logout', {
        method: 'POST',
        body: JSON.stringify({}),
      });
    } catch (_) {
      // Clear local session state regardless of response
    }
    state.dashboard = null;
    state.operatorsData = null;
    state.issuedPassphrase = '';
    state.issuedPassphraseName = '';
    state.activeView = 'triage';
    state.selectedAccountKey = 'all';
    state.selectedExceptionId = '';
    showAuthGate();
    showToast('Signed out');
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
      if (state.activeView === 'team' && isOwner()) {
        loadOperatorsAndAudit(false);
      }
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
    setupDialogDismiss(dom.translateDialog);

    dom.flagDialogClose.addEventListener('click', () => dom.flagDialog.close());
    dom.flagCancelBtn.addEventListener('click', () => dom.flagDialog.close());
    dom.freezeDialogClose.addEventListener('click', () => dom.freezeDialog.close());
    dom.freezeCancelBtn.addEventListener('click', () => dom.freezeDialog.close());
    dom.lightboxClose.addEventListener('click', () => dom.lightboxDialog.close());
    if (dom.translateDialogClose) {
      dom.translateDialogClose.addEventListener('click', () => dom.translateDialog.close());
    }
    if (dom.openTranslateBtn) {
      dom.openTranslateBtn.addEventListener('click', () => openTranslateModal(''));
    }

    async function runModalTranslate(lang) {
      const txt = dom.translateSourceInput ? dom.translateSourceInput.value.trim() : '';
      if (!txt) {
        if (dom.translateModalStatus) {
          dom.translateModalStatus.textContent = 'Paste Spanish text first.';
          dom.translateModalStatus.hidden = false;
        }
        return;
      }
      if (dom.translateModalStatus) dom.translateModalStatus.hidden = true;
      if (dom.translateToDarijaBtn) dom.translateToDarijaBtn.disabled = true;
      if (dom.translateToEnBtn) dom.translateToEnBtn.disabled = true;
      if (dom.translateModalResult) {
        dom.translateModalResult.hidden = false;
        dom.translateModalResult.classList.remove('translation-result-error');
        dom.translateModalResult.dir = 'ltr';
        dom.translateModalResult.textContent = lang === 'darija' ? 'Translating to Moroccan Darija…' : 'Translating to English…';
      }
      try {
        const res = await requestTranslation(txt, lang);
        state.lastModalTranslation = res.translation;
        if (dom.translateModalResult) renderTranslationBox(dom.translateModalResult, res, '');
        if (dom.translateCopyBtn) dom.translateCopyBtn.hidden = false;
      } catch (err) {
        if (!err.authRequired && dom.translateModalResult) {
          renderTranslationBox(dom.translateModalResult, null, err.message || 'Translation failed');
        }
      } finally {
        if (dom.translateToDarijaBtn) dom.translateToDarijaBtn.disabled = false;
        if (dom.translateToEnBtn) dom.translateToEnBtn.disabled = false;
      }
    }

    if (dom.translateToDarijaBtn) {
      dom.translateToDarijaBtn.addEventListener('click', () => runModalTranslate('darija'));
    }
    if (dom.translateToEnBtn) {
      dom.translateToEnBtn.addEventListener('click', () => runModalTranslate('en'));
    }
    if (dom.translateCopyBtn) {
      dom.translateCopyBtn.addEventListener('click', async () => {
        if (!state.lastModalTranslation) return;
        try {
          await navigator.clipboard.writeText(state.lastModalTranslation);
          showToast('Translation copied');
        } catch (_) {
          showToast('Could not copy to clipboard', true);
        }
      });
    }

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
    if (dom.logoutBtn) {
      dom.logoutBtn.addEventListener('click', handleLogout);
    }

    if (dom.viewSwitcher) {
      const viewTabs = Array.from(dom.viewSwitcher.querySelectorAll('[data-view]'));
      viewTabs.forEach((tab, idx) => {
        tab.addEventListener('click', () => selectView(tab.dataset.view));
        tab.addEventListener('keydown', (e) => {
          const visibleTabs = viewTabs.filter((t) => !t.hidden);
          const vIdx = visibleTabs.indexOf(tab);
          if (vIdx < 0) return;
          if (e.key === 'ArrowRight') {
            e.preventDefault();
            const next = visibleTabs[(vIdx + 1) % visibleTabs.length];
            next.focus();
            selectView(next.dataset.view);
          } else if (e.key === 'ArrowLeft') {
            e.preventDefault();
            const prev = visibleTabs[(vIdx - 1 + visibleTabs.length) % visibleTabs.length];
            prev.focus();
            selectView(prev.dataset.view);
          }
        });
      });
    }

    if (dom.sendTestP0Btn) {
      dom.sendTestP0Btn.addEventListener('click', () => runAlertAction('p0', dom.sendTestP0Btn));
    }
    if (dom.flushP1Btn) {
      dom.flushP1Btn.addEventListener('click', () => runAlertAction('flush_p1', dom.flushP1Btn));
    }

    if (dom.promoteClosedLoopBtn) {
      dom.promoteClosedLoopBtn.addEventListener('click', () =>
        runClosedLoopAction('/api/v1/qa/closed-loop/promote', { min_occurrences: 2 }, dom.promoteClosedLoopBtn, (res) => {
          const promo = res.promotion || {};
          const count = promo.promoted_rules ?? promo.promoted_count ?? promo.rules_added ?? 0;
          return `Promotion complete (${count} rules updated)`;
        })
      );
    }
    if (dom.runDriftCheckBtn) {
      dom.runDriftCheckBtn.addEventListener('click', () =>
        runClosedLoopAction('/api/v1/qa/closed-loop/drift-check', { auto_escalate: true }, dom.runDriftCheckBtn, (res) => {
          const drifts = (res.drift && Array.isArray(res.drift.drifts)) ? res.drift.drifts.length : 0;
          return `Drift watchdog complete (${drifts} drifting)`;
        })
      );
    }
    if (dom.runReplayEvalBtn) {
      dom.runReplayEvalBtn.addEventListener('click', () =>
        runClosedLoopAction('/api/v1/qa/closed-loop/replay-eval', {}, dom.runReplayEvalBtn, (res) => {
          return `Gold Replay ${res.passed ? 'PASS' : 'FAIL'} · ${res.total_cases ?? 0} cases`;
        })
      );
    }

    if (dom.copyPassphraseBtn) {
      dom.copyPassphraseBtn.addEventListener('click', async () => {
        if (!state.issuedPassphrase) return;
        try {
          await navigator.clipboard.writeText(state.issuedPassphrase);
          showToast('Passphrase copied to clipboard');
        } catch (_) {
          showToast('Copy failed — select and copy manually', true);
        }
      });
    }
    if (dom.dismissPassphraseBtn) {
      dom.dismissPassphraseBtn.addEventListener('click', () => {
        state.issuedPassphrase = '';
        state.issuedPassphraseName = '';
        if (dom.issuedPassphraseBanner) dom.issuedPassphraseBanner.hidden = true;
      });
    }

    if (dom.addOperatorForm) {
      dom.addOperatorForm.addEventListener('submit', async (event) => {
        event.preventDefault();
        if (dom.opFormStatus) dom.opFormStatus.hidden = true;
        const name = (dom.opNameInput && dom.opNameInput.value.trim()) || '';
        const role = (dom.opRoleSelect && dom.opRoleSelect.value) || 'qa_manager';
        const passphrase = (dom.opPassphraseInput && dom.opPassphraseInput.value.trim()) || '';
        const checkedPages = dom.opPagesCheckboxes
          ? Array.from(dom.opPagesCheckboxes.querySelectorAll('input[type="checkbox"]:checked')).map((cb) => cb.value)
          : [];

        if (!name) {
          if (dom.opFormStatus) {
            dom.opFormStatus.textContent = 'Operator name is required.';
            dom.opFormStatus.hidden = false;
          }
          return;
        }
        if (role === 'qa_manager' && !checkedPages.length) {
          if (dom.opFormStatus) {
            dom.opFormStatus.textContent = 'Select at least one assigned page for a QA Manager.';
            dom.opFormStatus.hidden = false;
          }
          return;
        }

        const payload = {
          name,
          role,
          assigned_pages: role === 'owner' && !checkedPages.length ? ['*'] : checkedPages,
        };
        if (passphrase) payload.passphrase = passphrase;

        if (dom.addOperatorBtn) dom.addOperatorBtn.disabled = true;
        try {
          const res = await apiFetch('/api/v1/rbac/operators', {
            method: 'POST',
            body: JSON.stringify(payload),
          });
          if (res.issued_passphrase) {
            state.issuedPassphrase = res.issued_passphrase;
            state.issuedPassphraseName = (res.operator && res.operator.name) || name;
          } else {
            state.issuedPassphrase = '';
            state.issuedPassphraseName = '';
          }
          if (dom.opNameInput) dom.opNameInput.value = '';
          if (dom.opPassphraseInput) dom.opPassphraseInput.value = '';
          if (dom.opPagesCheckboxes) {
            dom.opPagesCheckboxes.querySelectorAll('input[type="checkbox"]').forEach((cb) => {
              cb.checked = false;
            });
          }
          if (Array.isArray(res.operators)) {
            state.operatorsData = {
              ...(state.operatorsData || {}),
              operators: res.operators,
            };
            renderTeamAndAudit();
          }
          await loadOperatorsAndAudit(false);
          showToast(`Operator ${name} added`);
        } catch (err) {
          if (!err.authRequired && dom.opFormStatus) {
            dom.opFormStatus.textContent = err.message || 'Failed to add operator';
            dom.opFormStatus.hidden = false;
          }
        } finally {
          if (dom.addOperatorBtn) dom.addOperatorBtn.disabled = false;
        }
      });
    }

    if (dom.refreshAuditBtn) {
      dom.refreshAuditBtn.addEventListener('click', verifyAuditChain);
    }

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
      if (k === 'r') {
        event.preventDefault();
        loadDashboard(true);
        return;
      }
      if (k === 't') {
        event.preventDefault();
        if (state.activeView === 'triage' && typeof state.activeTranslateFn === 'function') {
          state.activeTranslateFn('darija');
        } else {
          openTranslateModal('');
        }
        return;
      }

      if (state.activeView !== 'triage') return;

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
