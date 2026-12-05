#!/usr/bin/env bash
# Safe, atomic cutover installer for Station v2 LaunchAgents.
# Backs up existing plists to ~/.station/plist-backups/<ts>/ before installing.
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
AGENTS_DIR="$HOME/Library/LaunchAgents"
BACKUP_DIR="$HOME/.station/plist-backups/$(date -u +%Y%m%dT%H%M%SZ)"
UID_NUM="$(id -u)"

mkdir -p "$HOME/.station/bin" "$HOME/.station/logs" "$HOME/.station/telemetry" "$BACKUP_DIR"

cp "${ROOT_DIR}/ops/station-supervisor.sh" "$HOME/.station/bin/station-supervisor.sh"
chmod +x "$HOME/.station/bin/station-supervisor.sh"

if [[ ! -x "${ROOT_DIR}/daemon/target/release/station" ]]; then
  echo "ERROR: release binary missing at ${ROOT_DIR}/daemon/target/release/station" >&2
  echo "Run: cargo build --manifest-path \"${ROOT_DIR}/daemon/Cargo.toml\" --release" >&2
  exit 1
fi

for plist in com.jazolino.station.plist com.station.supervisor.plist com.station.evolve-tune.plist; do
  src="${ROOT_DIR}/ops/launchd/${plist}"
  dst="${AGENTS_DIR}/${plist}"
  label="${plist%.plist}"
  if [[ -f "$dst" ]]; then
    cp "$dst" "${BACKUP_DIR}/${plist}"
    launchctl bootout "gui/${UID_NUM}/${label}" 2>/dev/null || true
  fi
  cp "$src" "$dst"
  launchctl bootstrap "gui/${UID_NUM}" "$dst"
  echo "Installed & bootstrapped ${label}"
done

# Disable old duplicate phone-station watchdog if present (replaced by single-owner com.station.supervisor)
if [[ -f "${AGENTS_DIR}/com.jazolino.phone-station-watchdog.plist" ]]; then
  cp "${AGENTS_DIR}/com.jazolino.phone-station-watchdog.plist" "${BACKUP_DIR}/"
  launchctl bootout "gui/${UID_NUM}/com.jazolino.phone-station-watchdog" 2>/dev/null || true
  echo "Retired duplicate com.jazolino.phone-station-watchdog (now owned by com.station.supervisor)"
fi

echo "Done! Backups saved to ${BACKUP_DIR}"
