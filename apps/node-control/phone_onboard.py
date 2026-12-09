#!/usr/bin/env python3
"""
phone_onboard.py — Zero-Cable Mobile Onboarding Portal for Phone #3+ (e.g., Samsung Galaxy J6).

Token-gated mobile setup page, direct v13 APK download, and 1-line Termux SSH bootstrap script
so any new Android phone can join the Station v2 fleet with a single QR scan and zero USB cable.
"""
from __future__ import annotations

import hmac
import html
import os
import secrets
from pathlib import Path

DATA_DIR = Path(os.environ.get("NODE_CONTROL_DATA_DIR", str(Path(__file__).resolve().parent / "data")))
TOKEN_FILE = DATA_DIR / "onboard_token.txt"
PUBKEY_FILE = DATA_DIR / "onboard_ssh_pubkey.txt"
APK_FILE = DATA_DIR / "phone-station-v13.apk"


def ensure_onboard_token() -> str:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if TOKEN_FILE.is_file():
        tok = TOKEN_FILE.read_text(encoding="utf-8").strip()
        if len(tok) >= 16:
            return tok
    tok = secrets.token_urlsafe(18)
    TOKEN_FILE.write_text(tok + "\n", encoding="utf-8")
    try:
        os.chmod(TOKEN_FILE, 0o600)
    except OSError:
        pass
    return tok


def verify_onboard_token(candidate: str) -> bool:
    cand = (candidate or "").strip()
    if not cand or not TOKEN_FILE.is_file():
        return False
    expected = TOKEN_FILE.read_text(encoding="utf-8").strip()
    if not expected:
        return False
    return hmac.compare_digest(cand, expected)


def resolve_onboard_apk() -> Path | None:
    return APK_FILE if APK_FILE.is_file() else None


def render_bootstrap_sh() -> str:
    pubkey = ""
    if PUBKEY_FILE.is_file():
        for line in PUBKEY_FILE.read_text(encoding="utf-8").splitlines():
            s = line.strip()
            if s.startswith(("ssh-ed25519 ", "ssh-rsa ", "ecdsa-sha2-")):
                pubkey = s
                break

    key_block = ""
    if pubkey:
        safe_pub = pubkey.replace("'", "'\"'\"'")
        key_block = f"""
mkdir -p "$HOME/.ssh"
chmod 700 "$HOME/.ssh"
touch "$HOME/.ssh/authorized_keys"
chmod 600 "$HOME/.ssh/authorized_keys"
if ! grep -Fq '{safe_pub}' "$HOME/.ssh/authorized_keys" 2>/dev/null; then
  printf '%s\\n' '{safe_pub}' >> "$HOME/.ssh/authorized_keys"
fi
echo "[OK] Fleet SSH public key installed (passwordless SSH ready)"
"""
    else:
        key_block = """
echo "[INFO] No fleet pubkey staged; set a Termux SSH password:"
passwd
"""

    return f"""#!/data/data/com.termux/files/usr/bin/bash
set -uo pipefail
export DEBIAN_FRONTEND=noninteractive
echo "============================================"
echo "  Station v2 · Cable-Free Phone Bootstrap"
echo "============================================"
echo "[1/4] Upgrading base libs (fixes libc++/openssl/ffmpeg) & installing openssh + python..."
apt update -y || true
yes "" | apt full-upgrade -y -o Dpkg::Options::="--force-confold" || true
apt install -y openssh python curl termux-tools || true
apt install -y ffmpeg || dpkg --configure -a || true

echo "[2/4] Requesting storage permission (tap Allow if prompted)..."
termux-setup-storage || true
sleep 1

echo "[3/4] Configuring SSH access..."
{key_block}

echo "[4/4] Starting SSHD (port 8022) & acquiring wake-lock..."
termux-wake-lock || true
pkill sshd 2>/dev/null || true
sshd

ANDROID_VER=$(getprop ro.build.version.release 2>/dev/null || echo "unknown")
SDK_VER=$(getprop ro.build.version.sdk 2>/dev/null || echo "unknown")
MODEL=$(getprop ro.product.model 2>/dev/null || echo "Android")
USER_ID=$(whoami)
LAN_IP=$(ip -4 addr show wlan0 2>/dev/null | awk '/inet / {{print $2}}' | cut -d/ -f1 | head -n 1)

echo ""
echo "============================================"
echo "  READY! SEND THIS TO ANTIGRAVITY:"
echo "  Model:   $MODEL (Android $ANDROID_VER / API $SDK_VER)"
echo "  User:    $USER_ID"
echo "  Wi-Fi:   ${{LAN_IP:-unknown}} (port 8022)"
echo "  SSHD:    port 8022 RUNNING"
echo "  Next:    Open Tailscale app, flip switch ON & send 100.x.y.z"
echo "============================================"
"""


def render_onboard_html(public_base: str, token: str) -> str:
    base = public_base.rstrip("/")
    tok_esc = html.escape(token, quote=True)
    apk_ready = resolve_onboard_apk() is not None
    apk_href = f"{base}/onboard/phone-station-v13.apk?t={tok_esc}"
    boot_cmd = f'dpkg --configure -a --force-confold; apt update -y && yes "" | apt full-upgrade -y -o Dpkg::Options::="--force-confold" && curl -fsSL "{base}/onboard/bootstrap.sh?t={token}" | bash'
    boot_cmd_esc = html.escape(boot_cmd, quote=True)
    apk_btn_label = "3. Download Phone Station v2 (v13) APK" if apk_ready else "3. Phone Station APK (not staged yet)"
    apk_btn_extra = "" if apk_ready else ' style="opacity:0.5;pointer-events:none"'

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover" />
  <title>Station v2 · 1-Tap Phone Setup</title>
  <style>
    :root {{
      --bg: #0b1120;
      --card: #131c31;
      --border: #24324d;
      --ink: #f1f5f9;
      --muted: #94a3b8;
      --accent: #22d3ee;
      --accent-dark: #083344;
      --ok: #34d399;
      --warn: #fbbf24;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      padding: 18px 14px 40px;
      background: var(--bg);
      color: var(--ink);
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      line-height: 1.45;
    }}
    .wrap {{ max-width: 520px; margin: 0 auto; }}
    .badge {{
      display: inline-block;
      padding: 4px 10px;
      border-radius: 999px;
      background: rgba(34, 211, 238, 0.14);
      color: var(--accent);
      font-weight: 700;
      font-size: 12px;
      letter-spacing: 0.04em;
      text-transform: uppercase;
    }}
    h1 {{ font-size: 24px; margin: 10px 0 6px; line-height: 1.2; }}
    .sub {{ color: var(--muted); font-size: 14px; margin: 0 0 18px; }}
    .card {{
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 16px;
      padding: 16px;
      margin-bottom: 14px;
    }}
    .card h2 {{ font-size: 16px; margin: 0 0 6px; }}
    .card p {{ font-size: 13px; color: var(--muted); margin: 0 0 12px; }}
    .btn {{
      display: block;
      width: 100%;
      text-align: center;
      text-decoration: none;
      padding: 14px 16px;
      border-radius: 12px;
      font-weight: 700;
      font-size: 15px;
      border: 1px solid var(--border);
      background: #1c2842;
      color: var(--ink);
      cursor: pointer;
    }}
    .btn-primary {{
      background: var(--accent);
      color: var(--accent-dark);
      border-color: var(--accent);
    }}
    .btn-ok {{
      background: var(--ok);
      color: #052e16;
      border-color: var(--ok);
    }}
    .btn + .btn {{ margin-top: 10px; }}
    .cmd-box {{
      width: 100%;
      background: #070c17;
      color: #67e8f9;
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 12px;
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
      font-size: 12px;
      word-break: break-all;
      margin-bottom: 10px;
      user-select: all;
      -webkit-user-select: all;
    }}
    .tip {{
      font-size: 12px;
      color: var(--warn);
      background: rgba(251, 191, 36, 0.08);
      border: 1px solid rgba(251, 191, 36, 0.25);
      border-radius: 12px;
      padding: 10px 12px;
      margin-bottom: 14px;
    }}
    .copied {{ color: var(--ok); font-size: 13px; font-weight: 700; margin-top: 8px; display: none; }}
  </style>
</head>
<body>
  <div class="wrap">
    <span class="badge">Station v2 · Zero-Cable Onboarding</span>
    <h1>1-Tap New Phone Setup</h1>
    <p class="sub">No USB cable needed. Tap steps 1 → 4 in order on this phone, then paste the 1-line command in Termux.</p>

    <div class="tip">
      <strong>Galaxy J6 check:</strong> Verify <em>Settings → About phone → Software info</em> is <strong>Android 10</strong>, and switch to its own <strong>4G SIM</strong> before logging into any Facebook account.
    </div>

    <div class="card">
      <h2>Step 1 · Tailscale + Brave</h2>
      <p>Install Tailscale first, sign in with your tailnet account, and flip it <strong>ON</strong>. For <strong>Galaxy J6 (Android 10)</strong>, use the direct official Brave GitHub APK below (Play Store blocks Android 10).</p>
      <a class="btn btn-primary" href="https://play.google.com/store/apps/details?id=com.tailscale.ipn">1. Install Tailscale (Play Store)</a>
      <a class="btn btn-primary" href="https://github.com/brave/brave-browser/releases/download/v1.77.101/BraveMonoarm.apk">2. Download Brave APK (Android 10 / Galaxy J6 Direct)</a>
      <a class="btn" href="https://play.google.com/store/apps/details?id=com.brave.browser">2b. Brave Play Store (Android 11+ only)</a>
    </div>

    <div class="card">
      <h2>Step 2 · Phone Station v2 (v13 Pipe-Shield)</h2>
      <p>Direct download from your fleet. If <strong>Google Play Protect</strong> blocks install: open <em>Play Store → Profile → Play Protect → ⚙️ → turn OFF "Scan apps with Play Protect"</em>, then tap Install. After install, enable <strong>Settings → Accessibility → Installed services → Phone Station v2 Engine</strong>.</p>
      <a class="btn btn-primary" href="{apk_href}"{apk_btn_extra}>{apk_btn_label}</a>
    </div>

    <div class="card">
      <h2>Step 3 · Install Termux (F-Droid)</h2>
      <p>Install the official F-Droid APK (do not use Play Store Termux). Scroll down on F-Droid and tap <strong>Download APK</strong>.</p>
      <a class="btn" href="https://f-droid.org/packages/com.termux/">4. Open Termux on F-Droid</a>
    </div>

    <div class="card">
      <h2>Step 4 · Paste 1-Line Setup in Termux</h2>
      <p>Open <strong>Termux</strong>, paste this single line, and press Enter. It installs SSH + Python + FFmpeg + your Mac SSH key automatically (no password needed).</p>
      <div class="cmd-box" id="cmd">{boot_cmd_esc}</div>
      <button type="button" class="btn btn-ok" id="copyBtn">📋 Copy 1-Line Termux Command</button>
      <div class="copied" id="copiedMsg">Copied! Open Termux → long-press → Paste → Enter.</div>
    </div>
  </div>
  <script>
    const cmdText = document.getElementById('cmd').textContent;
    const btn = document.getElementById('copyBtn');
    const msg = document.getElementById('copiedMsg');
    btn.addEventListener('click', async () => {{
      try {{
        await navigator.clipboard.writeText(cmdText);
      }} catch (_) {{
        const ta = document.createElement('textarea');
        ta.value = cmdText;
        document.body.appendChild(ta);
        ta.select();
        document.execCommand('copy');
        document.body.removeChild(ta);
      }}
      msg.style.display = 'block';
      btn.textContent = '✓ Copied! Paste into Termux';
    }});
  </script>
</body>
</html>
"""
