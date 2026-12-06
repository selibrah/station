#!/usr/bin/env bash
set -euo pipefail

# One-Command Multi-Phone Fleet Provisioner (Brave + Phone Station v0.5.6 + Station Node Control v2.0 11-Block OS + Termux:Boot)
# Zero Linux Chromium, Zero Meta App Review, Zero Mac Dependency after setup!
#
# Usage:
#   ./ops/provision-brave-phone-node.sh --serial <ADB_SERIAL_OR_IP:5555> \
#       [--ssh-host rootation-carlos] [--page-key carlos] [--page-name "Carlos Rutina Real"] \
#       [--asset-id <META_ASSET_ID>] [--bio-link https://linktwin.co/slgfhg]

SERIAL=""
SSH_HOST=""
PAGE_KEY="sofia"
PAGE_NAME="Sofía Bienestar"
ASSET_ID=""
BIO_LINK=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --serial) SERIAL="$2"; shift 2 ;;
    --ssh-host) SSH_HOST="$2"; shift 2 ;;
    --page-key) PAGE_KEY="$2"; shift 2 ;;
    --page-name) PAGE_NAME="$2"; shift 2 ;;
    --asset-id) ASSET_ID="$2"; shift 2 ;;
    --bio-link) BIO_LINK="$2"; shift 2 ;;
    *) echo "Unknown arg: $1" >&2; exit 2 ;;
  esac
done

export PATH="/Users/rocket/Library/Android/sdk/platform-tools:/opt/homebrew/bin:$PATH"
STATION_REPO="/Users/rocket/Downloads/Station v2"
ROOTATION_REPO="/Users/rocket/Projects/Rootation"
APK="$STATION_REPO/mobile/android-app/app/build/outputs/apk/debug/app-debug.apk"

if [ -z "$SERIAL" ]; then
  SERIAL=$(adb devices | awk 'NR>1 && $2=="device" {print $1; exit}')
fi
[ -n "$SERIAL" ] || { echo "ERROR: No ADB device found. Connect USB or pass --serial <ip:5555>." >&2; exit 1; }
[ -f "$APK" ] || { echo "ERROR: APK not built at $APK. Run ./ops/deploy-phone-ota.sh first." >&2; exit 1; }

echo "[1/4] Installing Phone Station v0.5.2-brave-deep APK onto $SERIAL..."
adb -s "$SERIAL" install -r "$APK"

echo "[2/4] Hardening Android power, Doze, lock timeout, Phantom Process Killer & Wi-Fi ADB..."
adb -s "$SERIAL" shell "
  settings put secure lock_screen_lock_after_timeout 2147483647
  settings put global stay_on_while_plugged_in 7
  settings put system screen_off_timeout 1800000
  dumpsys deviceidle whitelist +dev.phonestation.v2 +com.termux +com.termux.boot +com.brave.browser >/dev/null 2>&1 || true
  cmd appops set --user 0 dev.phonestation.v2 RUN_IN_BACKGROUND allow 2>/dev/null || true
  cmd appops set --user 0 com.termux RUN_IN_BACKGROUND allow 2>/dev/null || true
  device_config set_sync_disabled_for_tests persistent 2>/dev/null || true
  device_config put activity_manager max_phantom_processes 2147483647 2>/dev/null || true
  settings put global settings_enable_monitor_phantom_procs false 2>/dev/null || true
"
adb -s "$SERIAL" tcpip 5555 >/dev/null 2>&1 || true

if [ -n "$SSH_HOST" ]; then
  echo "[3/4] Deploying 12-Block Station Node Control v2.1 + Locked Rootation Brand Assets to $SSH_HOST..."
  ssh -o ConnectTimeout=8 "$SSH_HOST" "mkdir -p ~/station-node-control/static ~/station-node-control/data ~/phone-station ~/.termux/boot ~/rootation/assets/masters ~/rootation/ready_to_post /sdcard/Pictures/RootationRef"
  scp -q -o ConnectTimeout=8 "$STATION_REPO/apps/node-control/"*.py "$STATION_REPO/apps/node-control/start.sh" "$SSH_HOST:~/station-node-control/"
  scp -q -o ConnectTimeout=8 "$STATION_REPO/apps/node-control/static/"* "$SSH_HOST:~/station-node-control/static/"
  scp -q -o ConnectTimeout=8 "$STATION_REPO/mobile/mcp-gateway/server.mjs" "$SSH_HOST:~/phone-station/server.mjs"

  # Auto-provision official matte-burgundy Rootation jar, Persona sheets & 4K real jar B-roll onto EVERY phone!
  ROOT_ASSETS="${ROOTATION_ASSETS_DIR:-$HOME/Projects/Rootation/assets}"
  if [ -d "$ROOT_ASSETS" ]; then
    echo "  -> Syncing locked Rootation Jar + Persona sheets + 4K real jar B-roll..."
    [ -f "$ROOT_ASSETS/AMZ_MAIN_upload.jpg" ] && scp -q "$ROOT_ASSETS/AMZ_MAIN_upload.jpg" "$SSH_HOST:/sdcard/Pictures/RootationRef/01_Rootation_Jar_Official.jpg"
    [ -f "$ROOT_ASSETS/AMZ_MAIN_upload.jpg" ] && scp -q "$ROOT_ASSETS/AMZ_MAIN_upload.jpg" "$SSH_HOST:~/rootation/assets/Rootation_Jar_Official.jpg"
    [ -f "$ROOT_ASSETS/Persona_Sofia_ES.jpg" ] && scp -q "$ROOT_ASSETS/Persona_Sofia_ES.jpg" "$SSH_HOST:/sdcard/Pictures/RootationRef/02_Persona_Sofia_ES.jpg"
    [ -f "$ROOT_ASSETS/Persona_Carlos_ES.jpg" ] && scp -q "$ROOT_ASSETS/Persona_Carlos_ES.jpg" "$SSH_HOST:/sdcard/Pictures/RootationRef/03_Persona_Carlos_ES.jpg"
    [ -f "$ROOT_ASSETS/persona_maya_en.jpg" ] && scp -q "$ROOT_ASSETS/persona_maya_en.jpg" "$SSH_HOST:/sdcard/Pictures/RootationRef/04_Persona_Maya_EN.jpg"
    [ -f "$ROOT_ASSETS/Persona_Lupita_ES.jpg" ] && scp -q "$ROOT_ASSETS/Persona_Lupita_ES.jpg" "$SSH_HOST:/sdcard/Pictures/RootationRef/05_Persona_Lupita_ES.jpg"
    for mv in "$ROOT_ASSETS"/IMG_*.MOV; do
      [ -f "$mv" ] && scp -q "$mv" "$SSH_HOST:~/rootation/assets/"
    done
    [ -d "$ROOT_ASSETS/masters" ] && scp -q "$ROOT_ASSETS/masters/"*.mp4 "$SSH_HOST:~/rootation/assets/masters/" 2>/dev/null || true
  fi

  ssh -o ConnectTimeout=8 "$SSH_HOST" "
    chmod +x ~/station-node-control/start.sh
    command -v termux-media-scan >/dev/null 2>&1 && termux-media-scan -r /sdcard/Pictures/RootationRef >/dev/null 2>&1 || true
    cat > ~/station-node-control/data/node.env <<EOF
export ROOTATION_PAGE_KEY=\"$PAGE_KEY\"
export ROOTATION_PAGE_NAME=\"$PAGE_NAME\"
export ROOTATION_ASSET_ID=\"$ASSET_ID\"
export ROOTATION_BIO_LINK=\"$BIO_LINK\"
export NODE_CONTROL_NODE_ID=\"phone-$PAGE_KEY\"
EOF
    ~/station-node-control/start.sh restart || true
  "
else
  echo "[3/4] Skipping Termux SSH sync (pass --ssh-host <host> once Termux SSH is configured)."
fi

echo "[4/4] Done! Final 1-minute human onboarding on phone $SERIAL:"
echo "  1. Open Brave (com.brave.browser) on the phone & log into your Facebook Page ($PAGE_KEY)."
echo "  2. Open Brave Menu -> check 'Desktop site' ON, then visit:"
echo "     https://business.facebook.com/latest/inbox/all${ASSET_ID:+?asset_id=$ASSET_ID}"
echo "  3. Enable Accessibility for 'Phone Station v2 Engine' (if new phone)."
echo "  4. Verify read-only from Termux: python3 ~/rootation/scripts/brave_phone_transport.py --probe"
