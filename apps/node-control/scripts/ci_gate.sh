#!/usr/bin/env bash
# Offline 1-Command CI Gate for Station v2 apps/node-control
# Enforces:
#   1. Zero Python syntax errors across all modules and scripts (py_compile)
#   2. Zero macOS AppleDouble (._*) junk files inside repo
#   3. Full stdlib unittest suite with ZERO errors, ZERO failures, and ZERO unclosed SQLite ResourceWarnings
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${APP_DIR}"

echo "[ci-gate] 1/3 Checking for leaked AppleDouble (._*) files..."
APPLE_JUNK="$(find . -maxdepth 3 -name '._*' ! -path './data/*' ! -path './logs/*' || true)"
if [[ -n "${APPLE_JUNK}" ]]; then
  echo "[ci-gate] FAIL: Found macOS AppleDouble junk files:"
  echo "${APPLE_JUNK}"
  exit 2
fi

echo "[ci-gate] 2/3 Compiling all Python modules and scripts..."
python3 -m py_compile *.py scripts/*.py

echo "[ci-gate] 3/3 Running full unittest suite (strict SQLite ResourceWarning gate)..."
PYTHONPATH="${APP_DIR}" python3 \
  -W "error:unclosed database:ResourceWarning" \
  -m unittest discover -s tests -p "test_*.py"

echo "[ci-gate] PASS: All syntax, hygiene, SQLite-leak, and unit/integration/E2E gates green."
