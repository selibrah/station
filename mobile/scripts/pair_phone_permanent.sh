#!/usr/bin/env bash
set -euo pipefail
# One-time USB pairing: points Phone Station APK permanently to wss://jazolino.taile2f93c.ts.net/phone-station/ws/device
SERIAL="${1:-RFCR708JM5A}"
WSS_URL="wss://jazolino.taile2f93c.ts.net/phone-station/ws/device"
TOKEN="$(tr -d '\r\n' < "/Users/rocket/Downloads/phone station v2/mcp-gateway/state/device.token")"

adb -s "$SERIAL" forward tcp:19827 tcp:19827
adb -s "$SERIAL" shell am start -n dev.phonestation.v2/dev.phonestation.v2.MainActivity >/dev/null
sleep 1.5
curl -sf -X POST http://127.0.0.1:19827/config \
  -H "Content-Type: application/json" \
  -d "{\"gateway_url\":\"${WSS_URL}\",\"device_token\":\"${TOKEN}\"}"
echo ""
sleep 2.0
curl -sf https://jazolino.taile2f93c.ts.net/phone-station/health
echo ""
