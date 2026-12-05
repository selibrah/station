#!/usr/bin/env bash
set -euo pipefail
# Installs v0.3.0-selfheal APK onto SM-G781B (preserving saved WSS SharedPreferences)
# and cleanly rebinds StationAccessibilityService so Android 13 Crashed services stays empty.
SERIAL="${1:-RFCR708JM5A}"
PKG="dev.phonestation.v2"
APK="/Users/rocket/Downloads/phone station v2/android-app/app/build/outputs/apk/debug/app-debug.apk"
AUTOCLICKER="com.truedevelopersstudio.automatictap.autoclicker/com.truedevelopersstudio.autoclicker.WorkerService"
A11Y_SHORT="${PKG}/.StationAccessibilityService"

adb -s "$SERIAL" install -r -t "$APK"
adb -s "$SERIAL" shell dumpsys deviceidle whitelist "+${PKG}" >/dev/null 2>&1 || true
adb -s "$SERIAL" shell settings put secure enabled_accessibility_services "${AUTOCLICKER}"
sleep 1.8
adb -s "$SERIAL" shell settings put secure enabled_accessibility_services "${AUTOCLICKER}:${A11Y_SHORT}"
adb -s "$SERIAL" shell settings put secure accessibility_enabled 1
adb -s "$SERIAL" shell am start -n "${PKG}/${PKG}.MainActivity" >/dev/null
sleep 2.5
curl -sf https://jazolino.taile2f93c.ts.net/phone-station/health && echo ""
