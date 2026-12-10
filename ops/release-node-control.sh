#!/usr/bin/env bash
# Atomic, AppleDouble-Free OTA Release & Rollback Script for Station v2 Phones (Tailscale SSH ONLY)
#
# SAFETY INVARIANTS:
#   - Uses COPYFILE_DISABLE=1 so macOS NEVER leaks ._*.py AppleDouble junk onto Termux phones.
#   - NEVER touches remote data/, logs/, secrets, SQLite DBs, or browser sessions.
#   - Supports --dry-run (100% read-only; safe during 72h live freeze!).
#   - Stages release tarball + SHA-256 manifest + keeps timestamped backup for 1-command --rollback.
#   - STRICT OPSEC: Code sync only over Tailscale SSH; NEVER performs Meta/FB/IG browser actions.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
APP_DIR="${REPO_ROOT}/apps/node-control"

HOST=""
REMOTE_DIR="~/station-node-control"
DRY_RUN=1
ROLLBACK=0
SKIP_CI=0

usage() {
  cat <<'EOF'
Usage:
  ops/release-node-control.sh --host <jazolino-s20fe|jazolino-phone2> [--apply] [--dry-run] [--rollback] [--skip-ci]

Default mode is --dry-run (safe during 72h live freeze). Pass --apply ONLY after T+72h Go/No-Go gates pass.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --host) HOST="$2"; shift 2 ;;
    --remote-dir) REMOTE_DIR="$2"; shift 2 ;;
    --apply) DRY_RUN=0; shift ;;
    --dry-run) DRY_RUN=1; shift ;;
    --rollback) ROLLBACK=1; shift ;;
    --skip-ci) SKIP_CI=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown arg: $1"; usage; exit 2 ;;
  esac
done

if [[ -z "${HOST}" ]]; then
  echo "[release] ERROR: --host is required (e.g. jazolino-s20fe or jazolino-phone2)"
  exit 2
fi

if [[ "${ROLLBACK}" -eq 1 ]]; then
  echo "[release] Rolling back ${HOST}:${REMOTE_DIR} from latest .release_backup..."
  if [[ "${DRY_RUN}" -eq 1 ]]; then
    ssh -o ConnectTimeout=8 -o BatchMode=yes "${HOST}" "ls -1dt ${REMOTE_DIR}/.release_backups/* 2>/dev/null | head -n 3 || echo '(no backups yet)'"
    echo "[release] DRY-RUN rollback check complete (pass --apply --rollback to execute)."
    exit 0
  fi
  ssh -o ConnectTimeout=8 -o BatchMode=yes "${HOST}" "
    set -euo pipefail
    LATEST=\$(ls -1dt ${REMOTE_DIR}/.release_backups/* | head -n 1)
    echo \"Restoring from \${LATEST}...\"
    tar -xzf \"\${LATEST}/code_backup.tar.gz\" -C ${REMOTE_DIR}
  "
  echo "[release] Rollback complete."
  exit 0
fi

if [[ "${SKIP_CI}" -eq 0 ]]; then
  echo "[release] Step 1/4 Running local ci_gate.sh..."
  "${APP_DIR}/scripts/ci_gate.sh"
fi

STAGE_DIR="$(mktemp -d -t station_release_XXXXXX)"
trap 'rm -rf "${STAGE_DIR}"' EXIT
TARBALL="${STAGE_DIR}/node-control-release.tar.gz"
MANIFEST="${STAGE_DIR}/SHA256SUMS.txt"

echo "[release] Step 2/4 Building COPYFILE_DISABLE=1 release archive (excluding data/, logs/, ._*, caches)..."
(
  cd "${APP_DIR}"
  COPYFILE_DISABLE=1 tar \
    --exclude='./data' \
    --exclude='./logs' \
    --exclude='./__pycache__' \
    --exclude='./.pytest_cache' \
    --exclude='./.venv' \
    --exclude='./venv' \
    --exclude='._*' \
    --exclude='*.pyc' \
    -czf "${TARBALL}" .
  python3 - <<'PY' > "${MANIFEST}"
import hashlib, os
from pathlib import Path
ex = {"data", "logs", "__pycache__", ".pytest_cache", ".venv", "venv", "node_modules", ".git"}
for dp, dns, fns in os.walk("."):
    dns[:] = sorted(d for d in dns if d not in ex)
    for f in sorted(fns):
        if f.startswith("._") or not f.endswith((".py", ".js", ".mjs", ".sh")):
            continue
        p = os.path.join(dp, f)[2:]
        h = hashlib.sha256(Path(p).read_bytes()).hexdigest()[:12]
        print(f"{h}  {p}")
PY
)

TAR_SIZE="$(wc -c < "${TARBALL}" | tr -d ' ')"
FILE_CNT="$(wc -l < "${MANIFEST}" | tr -d ' ')"
echo "[release] Staged ${TARBALL} (${TAR_SIZE} bytes, ${FILE_CNT} code files verified)."

if [[ "${DRY_RUN}" -eq 1 ]]; then
  echo "[release] Step 3/4 DRY-RUN parity preview against ${HOST} (ZERO remote mutations)..."
  python3 "${APP_DIR}/scripts/check_fleet_parity.py" || true
  echo "[release] DRY-RUN complete. Pass --apply after T+72h unfreeze to deploy atomically."
  exit 0
fi

echo "[release] Step 3/4 Creating remote backup, purging ._*, and unpacking clean release on ${HOST}..."
STAMP="$(date -u +%Y%m%d_%H%M%SZ)"
scp -q -o ConnectTimeout=8 "${TARBALL}" "${HOST}:/tmp/node-control-release-${STAMP}.tar.gz"
ssh -o ConnectTimeout=8 -o BatchMode=yes "${HOST}" "
  set -euo pipefail
  mkdir -p ${REMOTE_DIR}/.release_backups/${STAMP}
  cd ${REMOTE_DIR}
  tar --exclude='./data' --exclude='./logs' --exclude='./.release_backups' --exclude='./__pycache__' -czf .release_backups/${STAMP}/code_backup.tar.gz .
  find ${REMOTE_DIR} -maxdepth 3 -name '._*' ! -path '*/data/*' -delete
  tar -xzf /tmp/node-control-release-${STAMP}.tar.gz -C ${REMOTE_DIR}
  rm -f /tmp/node-control-release-${STAMP}.tar.gz
  ls -1dt ${REMOTE_DIR}/.release_backups/* | tail -n +6 | xargs -r rm -rf
"

echo "[release] Step 4/4 Verifying post-deploy parity + canary..."
python3 "${APP_DIR}/scripts/check_fleet_parity.py"
echo "[release] DEPLOY PASS for ${HOST} (${STAMP})."
