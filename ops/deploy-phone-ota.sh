#!/usr/bin/env bash
set -euo pipefail

# One-command remote build + wireless deploy for Phone Station v2 APK
# Usage: ./ops/deploy-phone-ota.sh [PHONE_IP_OR_TAILSCALE_IP]

PHONE_IP="${1:-192.168.100.117}"
PHONE_PORT="${PHONE_ADB_PORT:-5555}"
REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
APP_DIR="$REPO_ROOT/mobile/android-app"
APK="$APP_DIR/app/build/outputs/apk/debug/app-debug.apk"

export JAVA_HOME="${JAVA_HOME:-/opt/homebrew/opt/openjdk@21/libexec/openjdk.jdk/Contents/Home}"
export ANDROID_HOME="${ANDROID_HOME:-/Users/rocket/Library/Android/sdk}"
export PATH="$JAVA_HOME/bin:$ANDROID_HOME/platform-tools:/opt/homebrew/bin:$PATH"

echo "[1/3] Running unit tests & building APK..."
(cd "$APP_DIR" && ./gradlew testDebugUnitTest assembleDebug --console=plain -q)

echo "[2/3] Connecting wireless ADB to ${PHONE_IP}:${PHONE_PORT}..."
adb connect "${PHONE_IP}:${PHONE_PORT}" >/dev/null

echo "[3/3] Streaming APK install wirelessly..."
adb -s "${PHONE_IP}:${PHONE_PORT}" install -r "$APK"

sleep 2
echo "Gateway status:"
curl -s http://127.0.0.1:19829/health
echo ""
