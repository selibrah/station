#!/usr/bin/env node
/**
 * sync-pocket-cookies.mjs
 *
 * Keeps the Galaxy S20 FE Pocket Station (`pocket.mjs`) continuously authenticated
 * by reading fresh, Chrome-rotated Google/Gemini cookies from your local Chrome
 * profile ("other" / selibrah13@gmail.com) via official Chrome DevTools Protocol
 * (127.0.0.1:9222) and pushing them to the S20 FE whenever cookies rotate or
 * Pocket Station drops out of authenticated mode.
 *
 * Security:
 * - Strictly verifies the active tab belongs to EXPECTED_EMAIL before reading cookies.
 * - Never prints, logs, or writes plaintext cookies on macOS (stores only a SHA-256 hash).
 */

import crypto from 'node:crypto';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

const CDP_HOST = (process.env.POCKET_CDP_URL || 'http://127.0.0.1:9222').replace(/\/$/, '');
const EXPECTED_EMAIL = (process.env.POCKET_COOKIE_EMAIL || 'selibrah13@gmail.com').toLowerCase().trim();
const STATE_FILE = path.join(os.homedir(), '.flossi', 'pocket-cookie-sync.state.json');
const FORCE = process.argv.includes('--force');

const TARGET_ENDPOINTS = (
  process.env.POCKET_SYNC_TARGETS ||
  'http://192.168.100.117:3000,https://jazolino-pocket.taile2f93c.ts.net'
)
  .split(',')
  .map((s) => s.trim().replace(/\/$/, ''))
  .filter(Boolean);

const KEEP_COOKIE_NAMES = new Set([
  '__Secure-1PSID',
  '__Secure-1PSIDTS',
  '__Secure-1PSIDCC',
  '__Secure-3PSID',
  '__Secure-3PSIDTS',
  '__Secure-3PSIDCC',
  '__Secure-OSID',
  'OSID',
  'SID',
  'HSID',
  'SSID',
  'APISID',
  'SAPISID',
  '__Secure-1PAPISID',
  '__Secure-3PAPISID',
  'SIDCC',
  'NID',
  'AEC',
  'SEARCH_SAMESITE',
]);

function readAdminPin() {
  if (process.env.ADMIN_MASTER_PIN?.trim()) return process.env.ADMIN_MASTER_PIN.trim();
  for (const fname of ['.env.local', '.env']) {
    const p = path.join(process.cwd(), fname);
    if (!fs.existsSync(p)) continue;
    for (const line of fs.readFileSync(p, 'utf8').split(/\r?\n/)) {
      const m = line.match(/^\s*ADMIN_MASTER_PIN\s*=\s*['"]?([^'"#\s]+)['"]?/);
      if (m) return m[1].trim();
    }
  }
  return '2026';
}

function log(msg) {
  console.log(`[${new Date().toISOString()}] [CookieSync] ${msg}`);
}

async function cdpSession(wsUrl) {
  const ws = new WebSocket(wsUrl);
  await new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error('CDP WebSocket connect timeout')), 5000);
    ws.onopen = () => {
      clearTimeout(timer);
      resolve();
    };
    ws.onerror = (err) => {
      clearTimeout(timer);
      reject(err instanceof Error ? err : new Error('CDP WebSocket error'));
    };
  });

  let seq = 1;
  const send = (method, params = {}) =>
    new Promise((resolve, reject) => {
      const id = seq++;
      const timer = setTimeout(() => {
        ws.removeEventListener('message', onMsg);
        reject(new Error(`CDP timeout: ${method}`));
      }, 8000);
      const onMsg = (ev) => {
        try {
          const msg = JSON.parse(String(ev.data));
          if (msg.id !== id) return;
          clearTimeout(timer);
          ws.removeEventListener('message', onMsg);
          if (msg.error) reject(new Error(msg.error.message || `CDP error in ${method}`));
          else resolve(msg.result);
        } catch {
          // ignore non-JSON frames
        }
      };
      ws.addEventListener('message', onMsg);
      ws.send(JSON.stringify({ id, method, params }));
    });

  return {
    send,
    close: () => {
      try {
        ws.close();
      } catch {
        // ignore
      }
    },
  };
}

async function readCookiesFromTargetProfile() {
  let pages;
  try {
    pages = await fetch(`${CDP_HOST}/json/list`, { signal: AbortSignal.timeout(4000) }).then((r) =>
      r.json()
    );
  } catch (err) {
    throw new Error(`Chrome CDP unreachable at ${CDP_HOST}: ${err instanceof Error ? err.message : err}`);
  }

  const candidatePages = pages.filter(
    (p) =>
      p.type === 'page' &&
      typeof p.webSocketDebuggerUrl === 'string' &&
      (p.url.includes('gemini.google.com') || p.url.includes('google.com'))
  );

  // Prefer gemini.google.com tabs first
  candidatePages.sort((a, b) => {
    const aGem = a.url.includes('gemini.google.com') ? 0 : 1;
    const bGem = b.url.includes('gemini.google.com') ? 0 : 1;
    return aGem - bGem;
  });

  if (candidatePages.length === 0) {
    throw new Error('No open gemini.google.com tab found in Chrome (profile "other").');
  }

  for (const page of candidatePages) {
    const cdp = await cdpSession(page.webSocketDebuggerUrl);
    try {
      const evalRes = await cdp.send('Runtime.evaluate', {
        returnByValue: true,
        expression: `(() => {
          const wiz = window.WIZ_global_data || {};
          const acct = document.querySelector('a[aria-label*="Google Account" i], a[aria-label*="@" i], button[aria-label*="@" i]');
          const label = acct?.getAttribute('aria-label') || '';
          const match = label.match(/[\\w.+-]+@[\\w.-]+/);
          return {
            email: (wiz.oPEP7c || (match ? match[0] : '') || '').toLowerCase().trim(),
          };
        })()`,
      });

      const email = evalRes?.result?.value?.email || '';
      if (email !== EXPECTED_EMAIL) {
        continue;
      }

      const cookieRes = await cdp.send('Network.getCookies', {
        urls: [
          'https://gemini.google.com',
          'https://www.google.com',
          'https://accounts.google.com',
        ],
      });

      const byName = new Map();
      for (const c of cookieRes?.cookies || []) {
        if (!c?.name || !c?.value || !KEEP_COOKIE_NAMES.has(c.name)) continue;
        // Prefer exact gemini.google.com or .google.com entries
        if (!byName.has(c.name) || c.domain === 'gemini.google.com') {
          byName.set(c.name, {
            domain: c.domain,
            name: c.name,
            value: c.value,
            path: c.path || '/',
            secure: Boolean(c.secure),
            httpOnly: Boolean(c.httpOnly),
          });
        }
      }

      const cookies = Array.from(byName.values());
      const hasPsid = byName.has('__Secure-1PSID');
      const hasPsidts = byName.has('__Secure-1PSIDTS');
      if (!hasPsid || !hasPsidts) {
        throw new Error(`Matched ${email} but missing __Secure-1PSID or __Secure-1PSIDTS.`);
      }

      return { email, cookies, pageUrl: page.url };
    } finally {
      cdp.close();
    }
  }

  throw new Error(
    `No open Gemini tab signed in as ${EXPECTED_EMAIL} found on ${CDP_HOST}. Keep Chrome profile "other" open on gemini.google.com.`
  );
}

function fingerprintCookies(cookies) {
  const canonical = [...cookies]
    .sort((a, b) => a.name.localeCompare(b.name))
    .map((c) => `${c.name}=${c.value}`)
    .join(';');
  return crypto.createHash('sha256').update(canonical).digest('hex');
}

function loadState() {
  try {
    return JSON.parse(fs.readFileSync(STATE_FILE, 'utf8'));
  } catch {
    return {};
  }
}

function saveState(state) {
  fs.mkdirSync(path.dirname(STATE_FILE), { recursive: true });
  fs.writeFileSync(STATE_FILE, JSON.stringify(state, null, 2) + '\n', { mode: 0o600 });
}

async function resolveReachableEndpoint(pin) {
  for (const base of TARGET_ENDPOINTS) {
    try {
      const res = await fetch(`${base}/api/admin/traces?limit=1&slim=1`, {
        headers: { 'x-admin-pin': pin },
        signal: AbortSignal.timeout(4500),
      });
      if (!res.ok) continue;
      const data = await res.json();
      if (data?.ok) {
        return { base, pocketStation: data.pocketStation };
      }
    } catch {
      // try next endpoint
    }
  }
  return null;
}

async function main() {
  const pin = readAdminPin();
  const { email, cookies } = await readCookiesFromTargetProfile();
  const hash = fingerprintCookies(cookies);
  const prev = loadState();

  const target = await resolveReachableEndpoint(pin);
  if (!target) {
    throw new Error(`S20 FE Pocket unreachable on all endpoints (${TARGET_ENDPOINTS.join(', ')})`);
  }

  const remoteAuthOk =
    target.pocketStation?.mode === 'authenticated' &&
    target.pocketStation?.ready === true &&
    !target.pocketStation?.inCooldown;

  const unchanged = prev.hash === hash && prev.email === email;
  if (!FORCE && unchanged && remoteAuthOk) {
    log(
      `SKIP: ${email} (${cookies.length} cookies unchanged) & S20 FE already AUTHENTICATED via ${target.base}`
    );
    return;
  }

  const reason = FORCE
    ? 'forced'
    : !remoteAuthOk
    ? `S20 FE in ${target.pocketStation?.mode || 'unknown'} mode`
    : 'cookies rotated';

  const pushRes = await fetch(`${target.base}/api/admin/traces`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'x-admin-pin': pin,
    },
    body: JSON.stringify({
      action: 'pocket_station_save_cookies',
      rawJson: JSON.stringify(cookies),
    }),
    signal: AbortSignal.timeout(30_000),
  });

  const body = await pushRes.json();
  const test = body?.test || {};
  const ps = body?.pocketStation || {};

  if (!body?.ok || test?.mode !== 'authenticated') {
    throw new Error(
      `Push to ${target.base} did not authenticate (mode=${test?.mode || ps?.mode}, error=${test?.error || body?.error || 'unknown'})`
    );
  }

  saveState({
    email,
    hash,
    cookieCount: cookies.length,
    endpoint: target.base,
    syncedAt: Date.now(),
    syncedAtIso: new Date().toISOString(),
    latencyMs: test.latencyMs,
  });

  log(
    `SYNCED OK (${reason}): ${email} (${cookies.length} cookies) -> ${target.base} | mode=${test.mode} | liveTest=${test.latencyMs}ms`
  );
}

main().catch((err) => {
  console.error(`[${new Date().toISOString()}] [CookieSync] ERROR: ${err instanceof Error ? err.message : err}`);
  process.exit(1);
});
