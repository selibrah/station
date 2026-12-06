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
  let pendingConfirmAction = null;
  let pollTimer = null;
  let inFlight = false;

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
        }
        if (entry.intersectionRatio === 1) {
          drawerOpenBtn?.setAttribute('aria-expanded', 'true');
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
  function notify(message) {
    const region = document.getElementById('toast-region');
    const toast = document.createElement('div');
    toast.className = 'toast-item';
    toast.setAttribute('popover', 'manual');
    const id = 'toast-' + Math.random().toString(36).slice(2, 8);
    toast.id = id;

    const text = document.createElement('span');
    text.textContent = message;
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

    toast.append(text, closeBtn);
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
      live.textContent = '';
      requestAnimationFrame(() => { live.textContent = message; });
    }

    setTimeout(() => {
      if (!toast.isConnected || toast.contains(document.activeElement)) return;
      try { toast.hidePopover(); } catch (_) {}
      toast.remove();
    }, 4500);
  }

  // Mode Switcher (Easy Peek vs Full Control) persisted in localStorage
  function setMode(mode) {
    const isPeek = mode === 'peek';
    document.getElementById('tab-peek').setAttribute('aria-selected', String(isPeek));
    document.getElementById('tab-control').setAttribute('aria-selected', String(!isPeek));
    document.getElementById('panel-peek').hidden = !isPeek;
    document.getElementById('panel-control').hidden = isPeek;
    try { localStorage.setItem('snc_mode', mode); } catch (_) {}
  }

  document.getElementById('tab-peek').addEventListener('click', () => setMode('peek'));
  document.getElementById('tab-control').addEventListener('click', () => setMode('control'));
  document.getElementById('peek-open-control').addEventListener('click', () => setMode('control'));
  document.getElementById('peek-goto-control-2').addEventListener('click', () => setMode('control'));

  try {
    const saved = localStorage.getItem('snc_mode');
    if (saved === 'control' || saved === 'peek') setMode(saved);
  } catch (_) {}

  // Confirmation Dialog
  const confirmDialog = document.getElementById('confirm-dialog');
  function openConfirm(title, message, confirmLabel, onConfirm) {
    document.getElementById('confirm-title').textContent = title;
    document.getElementById('confirm-message').textContent = message;
    document.getElementById('confirm-ok-btn').textContent = confirmLabel;
    pendingConfirmAction = onConfirm;
    confirmDialog.showModal();
  }

  confirmDialog.addEventListener('close', () => {
    const val = confirmDialog.returnValue;
    confirmDialog.returnValue = '';
    if (val === 'confirm' && typeof pendingConfirmAction === 'function') {
      pendingConfirmAction();
    }
    pendingConfirmAction = null;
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
      await refreshRuntime(true, true);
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
    if (body !== undefined) {
      opts.headers['Content-Type'] = 'application/json';
      opts.body = JSON.stringify(body);
    }
    const resp = await fetch(cleanUrl, opts);
    const data = await resp.json();
    if (resp.status === 401 && data.auth_required) {
      showAuthGate('');
      throw new Error('AUTH_REQUIRED');
    }
    if (!resp.ok) throw new Error(data.error || `HTTP ${resp.status}`);
    return data;
  }

  function renderRuntime(rt) {
    latestRuntime = rt;
    document.getElementById('offline-banner').hidden = true;

    const h = rt.humanized;
    const node = rt.node;
    const ps = rt.phone_station;
    const batt = rt.hardware.battery;
    const ram = rt.hardware.ram;

    // Header & Rail sync
    document.getElementById('mobile-node-name').textContent = `${node.name} · ${node.page_name.split(' ')[0]}`;
    document.getElementById('mobile-led').className = `led ${h.level}`;
    document.getElementById('mobile-live-pill').textContent = 'Live';
    document.getElementById('rail-led-s20fe').className = `led ${h.level}`;
    document.getElementById('rail-node-name').textContent = `${node.name} · ${node.page_name}`;
    document.getElementById('rail-node-ip').textContent = `${node.tailscale_ip} · ${node.id.split('-')[0]}`;
    document.getElementById('sync-status').textContent = `Live · ${new Date().toTimeString().slice(0, 8)}`;

    // VIEW 1: EASY PEEK
    document.getElementById('peek-hero').className = `peek-hero ${h.level}`;
    document.getElementById('peek-badge').className = `status-badge ${h.level}`;
    document.getElementById('peek-led').className = `led ${h.level}`;
    document.getElementById('peek-badge-text').textContent = h.badge;
    document.getElementById('peek-verdict').textContent = h.verdict;
    document.getElementById('peek-explain').textContent = h.explain;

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
      document.getElementById(`pk-${key}-human`).textContent = c.headline;
      document.getElementById(`pk-${key}-why`).textContent = c.detail;
    }
    document.getElementById('peek-last-check').textContent = h.footer;

    // VIEW 2: FULL CONTROL
    const alertStrip = document.getElementById('alert-strip');
    if (h.level !== 'ok') {
      alertStrip.hidden = false;
      alertStrip.className = `alert-strip ${h.level}`;
      document.getElementById('alert-title').textContent = h.verdict;
      document.getElementById('alert-desc').textContent = h.explain;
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
    document.getElementById('twin-batt').textContent = batt.available ? `${batt.percentage}% · ${batt.temperature}°C` : 'n/a';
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
      batt.available ? `${batt.percentage}% · ${batt.temperature}°C` : 'Sensor n/a',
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

  async function refreshRuntime(force = false, silent = true) {
    if (inFlight) return;
    inFlight = true;
    try {
      const rt = await api('GET', `/api/v1/runtime${force ? '?force=1' : ''}`);
      renderRuntime(rt);
      if (!silent) notify('Phone telemetry updated');
    } catch (err) {
      if (err.message === 'AUTH_REQUIRED') return;
      document.getElementById('offline-banner').hidden = false;
      document.getElementById('offline-reason').textContent = err.message;
      document.getElementById('sync-status').textContent = 'Disconnected';
      document.getElementById('mobile-live-pill').textContent = 'Offline';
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
  document.getElementById('btn-top-refresh').addEventListener('click', () => refreshRuntime(true, false));
  document.getElementById('mobile-refresh').addEventListener('click', () => refreshRuntime(true, false));
  document.getElementById('btn-retry-conn').addEventListener('click', () => refreshRuntime(true, false));
  document.getElementById('peek-recheck').addEventListener('click', () => refreshRuntime(true, false));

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
      notify('Run ops/provision-brave-phone-node.sh on any new Android phone over ADB');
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

  // Live polling (pauses when tab is hidden to save mobile battery)
  function startPolling() {
    stopPolling();
    pollTimer = setInterval(() => {
      if (document.visibilityState === 'visible') refreshRuntime(false, true);
    }, 8000);
  }
  function stopPolling() {
    if (pollTimer) { clearInterval(pollTimer); pollTimer = null; }
  }
  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'visible') {
      refreshRuntime(false, true);
      startPolling();
    } else {
      stopPolling();
    }
  });

  refreshRuntime(true, true);
  startPolling();
})();
