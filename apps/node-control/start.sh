#!/usr/bin/env bash
# Station Node Control — Idempotent Termux & Termux:Boot launcher
set -euo pipefail

export HOME="${HOME:-/data/data/com.termux/files/home}"
export PREFIX="${PREFIX:-/data/data/com.termux/files/usr}"
export PATH="$PREFIX/bin:$HOME/rootation-bin:$PATH"

APP_DIR="${NODE_CONTROL_DIR:-$HOME/station-node-control}"
DATA_DIR="${NODE_CONTROL_DATA_DIR:-$APP_DIR/data}"
PID_FILE="$DATA_DIR/node-control.pid"
LOG_FILE="$DATA_DIR/node-control.log"
PORT="${NODE_CONTROL_PORT:-19840}"

if [ -f "$HOME/rootation/.env.node3" ]; then
  set -a
  # shellcheck disable=SC1091
  . "$HOME/rootation/.env.node3"
  set +a
fi
if [ -f "$DATA_DIR/node.env" ]; then
  set -a
  # shellcheck disable=SC1091
  . "$DATA_DIR/node.env"
  set +a
fi

mkdir -p "$DATA_DIR"

is_running() {
  if [ -f "$PID_FILE" ]; then
    local pid
    pid="$(tr -dc '0-9' < "$PID_FILE" 2>/dev/null || true)"
    if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
      return 0
    fi
  fi
  return 1
}

start_app() {
  if is_running; then
    echo "station-node-control already running (pid $(cat "$PID_FILE"))"
    return 0
  fi
  pkill -f "station-node-control/server.py" 2>/dev/null || true
  command -v termux-wake-lock >/dev/null 2>&1 && termux-wake-lock 2>/dev/null || true
  nohup python3 "$APP_DIR/server.py" >> "$LOG_FILE" 2>&1 &
  echo $! > "$PID_FILE"
  for _ in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15; do
    if curl -fsS -m 2 "http://127.0.0.1:${PORT}/api/v1/health" >/dev/null 2>&1; then
      echo "station-node-control started on :${PORT} (pid $(cat "$PID_FILE"))"
      return 0
    fi
    sleep 0.4
  done
  echo "station-node-control failed health check — see $LOG_FILE" >&2
  return 1
}

stop_app() {
  if is_running; then
    kill "$(cat "$PID_FILE")" 2>/dev/null || true
    rm -f "$PID_FILE"
  fi
  pkill -f "station-node-control/server.py" 2>/dev/null || true
  echo "station-node-control stopped"
}

case "${1:-start}" in
  start) start_app ;;
  stop) stop_app ;;
  restart) stop_app; sleep 0.5; start_app ;;
  status)
    if is_running; then
      echo "running (pid $(cat "$PID_FILE"))"
      curl -fsS -m 2 "http://127.0.0.1:${PORT}/api/v1/health" && echo ""
    else
      echo "stopped"
      exit 1
    fi
    ;;
  *) echo "Usage: $0 {start|stop|restart|status}" >&2; exit 2 ;;
esac
