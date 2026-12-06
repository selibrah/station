#!/usr/bin/env bash
# One-Command macOS / Linux PC Node Provisioner for Station Node Control (All 12 Blocks)
set -euo pipefail

PAGE_KEY="sofia"
PAGE_NAME="Sofía Bienestar"
ASSET_ID=""
BIO_LINK="https://linktw.in/lpsneg"
NO_LAUNCH=0

while [ $# -gt 0 ]; do
  case "$1" in
    --page-key) PAGE_KEY="$2"; shift 2 ;;
    --page-name) PAGE_NAME="$2"; shift 2 ;;
    --asset-id) ASSET_ID="$2"; shift 2 ;;
    --bio-link) BIO_LINK="$2"; shift 2 ;;
    --no-launch) NO_LAUNCH=1; shift 1 ;;
    *) echo "Unknown arg: $1" >&2; exit 2 ;;
  esac
done

REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
APP_DIR="$REPO_ROOT/apps/node-control"
DATA_DIR="$APP_DIR/data"
ROOT_DIR="${ROOTATION_DIR:-$HOME/rootation}"
REF_DIR="$ROOT_DIR/assets/RootationRef"

mkdir -p "$DATA_DIR" "$REF_DIR" "$ROOT_DIR/ready_to_post" "$ROOT_DIR/assets/masters"

echo "[1/3] Checking Python 3, Pillow & FFmpeg..."
python3 -c "import PIL" 2>/dev/null || python3 -m pip install --quiet pillow || true
command -v ffmpeg >/dev/null 2>&1 || echo "[warn] Install ffmpeg (brew install ffmpeg / sudo apt install ffmpeg) for Block 6 Video Factory"

echo "[2/3] Writing node.env & syncing locked Rootation reference assets..."
PLAT="pc_linux"
[ "$(uname -s)" = "Darwin" ] && PLAT="pc_mac"
HOST_LOW="$(hostname -s 2>/dev/null | tr '[:upper:]' '[:lower:]' || echo pc)"
cat > "$DATA_DIR/node.env" <<EOF
export NODE_CONTROL_PLATFORM="$PLAT"
export NODE_CONTROL_NODE_ID="pc-${PAGE_KEY}-${HOST_LOW}"
export ROOTATION_PAGE_KEY="$PAGE_KEY"
export ROOTATION_PAGE_NAME="$PAGE_NAME"
export ROOTATION_ASSET_ID="$ASSET_ID"
export ROOTATION_BIO_LINK="$BIO_LINK"
export ROOTATION_DIR="$ROOT_DIR"
export ROOTATION_FLOW_REF_DIR="$REF_DIR"
EOF

LOCAL_ASSETS="${ROOTATION_ASSETS_DIR:-$HOME/Projects/Rootation/assets}"
if [ -d "$LOCAL_ASSETS" ]; then
  [ -f "$LOCAL_ASSETS/AMZ_MAIN_upload.jpg" ] && cp -f "$LOCAL_ASSETS/AMZ_MAIN_upload.jpg" "$REF_DIR/01_Rootation_Jar_Official.jpg"
  [ -f "$LOCAL_ASSETS/Persona_Sofia_ES.jpg" ] && cp -f "$LOCAL_ASSETS/Persona_Sofia_ES.jpg" "$REF_DIR/02_Persona_Sofia_ES.jpg"
  [ -f "$LOCAL_ASSETS/Persona_Carlos_ES.jpg" ] && cp -f "$LOCAL_ASSETS/Persona_Carlos_ES.jpg" "$REF_DIR/03_Persona_Carlos_ES.jpg"
  [ -f "$LOCAL_ASSETS/persona_maya_en.jpg" ] && cp -f "$LOCAL_ASSETS/persona_maya_en.jpg" "$REF_DIR/04_Persona_Maya_EN.jpg"
  [ -f "$LOCAL_ASSETS/Persona_Lupita_ES.jpg" ] && cp -f "$LOCAL_ASSETS/Persona_Lupita_ES.jpg" "$REF_DIR/05_Persona_Lupita_ES.jpg"
  for mv in "$LOCAL_ASSETS"/IMG_*.MOV; do
    [ -f "$mv" ] && cp -f "$mv" "$ROOT_DIR/assets/"
  done
fi

echo "[3/3] PC Node provisioned!"
if [ "$NO_LAUNCH" -eq 0 ]; then
  exec python3 "$APP_DIR/start_pc.py"
fi
