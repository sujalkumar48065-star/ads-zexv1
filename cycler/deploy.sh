#!/usr/bin/env bash
# file: deploy.sh
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

VENV="$ROOT/venv"
PY="$VENV/bin/python"
PIDFILE="$ROOT/cycler.pid"
SCREEN_NAME="cycler"
TELEGRAM_VERSION="1.36.0"

usage() {
  cat <<'EOF'
usage: bash deploy.sh [start|stop|status|test|verify]

  start   install deps, validate config, run tests, launch the stack
  stop    stop the screen session or pidfile process
  status  show process state and the last log lines
  test    run pytest only
  verify  run the offline acceptance harness
EOF
}

ensure_venv() {
  if [ ! -x "$PY" ] || ! "$PY" -m pip --version >/dev/null 2>&1; then
    echo "[deploy] creating venv at $VENV"
    rm -rf "$VENV"
    if ! python3 -m venv "$VENV" >/dev/null 2>&1 || ! "$VENV/bin/python" -m pip --version >/dev/null 2>&1; then
      echo "[deploy] venv module unavailable; falling back to system Python"
      rm -rf "$VENV"
      VENV=""
      PY="$(command -v python3)"
    fi
  fi

  if [ -n "$VENV" ]; then
    echo "[deploy] installing pinned dependencies"
    "$PY" -m pip install --quiet --upgrade pip
    "$PY" -m pip install --quiet "telethon==${TELEGRAM_VERSION}" pytest pytest-asyncio
  elif "$PY" -c "import telethon, pytest" >/dev/null 2>&1; then
    echo "[deploy] system Python already has telethon and pytest"
  else
    echo "[deploy] installing dependencies into system Python"
    "$PY" -m pip install --quiet "telethon==${TELEGRAM_VERSION}" pytest pytest-asyncio
  fi
}

validate_json() {
  "$PY" - <<'PY'
import json
import pathlib
import sys

required = ["config.json", "groups.json", "sessions.json", "proxies.json"]
missing = []
for name in required:
    path = pathlib.Path(name)
    if not path.exists():
        missing.append(name)
        continue
    try:
        json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        print("[deploy] %s is not valid JSON: %s" % (name, exc))
        sys.exit(1)
if missing:
    print("[deploy] missing required files: %s" % ", ".join(missing))
    sys.exit(1)
PY
}

validate_secrets() {
  "$PY" - <<'PY'
import json
import sys

config = json.load(open("config.json", encoding="utf-8"))
if not config.get("api_id") or not str(config.get("api_hash") or "").strip():
    print("[deploy] config.json api_id/api_hash are empty.")
    print("[deploy] Fill them from https://my.telegram.org, then re-run bash deploy.sh")
    sys.exit(1)
PY
}

validate_sessions() {
  "$PY" - <<'PY'
import json
import sys

sessions = json.load(open("sessions.json", encoding="utf-8"))
if not isinstance(sessions, dict) or not sessions:
    print("[deploy] sessions.json is empty.")
    print("[deploy] Run: python session_generator.py acc1 acc2")
    print("[deploy] Then paste the generated values into sessions.json.")
    sys.exit(1)
PY
}

write_systemd_unit() {
  mkdir -p "$ROOT/systemd"
  cat > "$ROOT/systemd/telegram-cycler.service" <<'UNIT'
# file: systemd/telegram-cycler.service
[Unit]
# Start only after the network stack is usable.
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
# The project root must contain config.json, sessions.json and the venv.
WorkingDirectory=/opt/telegram-cycler
# Run the cycler with the venv interpreter, not the system Python.
ExecStart=/opt/telegram-cycler/venv/bin/python ghost_cycler.py
# Restart forever so a crash resumes from state.json.
Restart=always
RestartSec=10
# Flush stdout/stderr immediately for the dashboard and journal.
Environment=PYTHONUNBUFFERED=1
StandardOutput=append:/var/log/telegram-cycler.log
StandardError=append:/var/log/telegram-cycler.log
# Create this unprivileged user first:
#   useradd --system --home /opt/telegram-cycler --shell /usr/sbin/nologin cycler
User=cycler
Group=cycler

[Install]
WantedBy=multi-user.target
UNIT
  echo "[deploy] wrote $ROOT/systemd/telegram-cycler.service"
}

start_stack() {
  write_systemd_unit

  if command -v screen >/dev/null 2>&1; then
    if screen -ls 2>/dev/null | grep -q "[.]${SCREEN_NAME}[[:space:]]"; then
      echo "[deploy] screen session '$SCREEN_NAME' is already running"
      exit 1
    fi
    screen -dmS "$SCREEN_NAME" bash -c "cd '$ROOT' && exec '$PY' ghost_cycler.py"
    echo "[deploy] started in screen session '$SCREEN_NAME'"
  else
    if [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
      echo "[deploy] already running with pid $(cat "$PIDFILE")"
      exit 1
    fi
    nohup "$PY" ghost_cycler.py >> "$ROOT/cycler.out" 2>&1 &
    echo $! > "$PIDFILE"
    echo "[deploy] started with nohup, pid $(cat "$PIDFILE")"
  fi

  echo "[deploy] log: $ROOT/cycler.log"
  echo "[deploy] dashboard: cd '$ROOT' && $PY status_dashboard.py"
}

stop_stack() {
  stopped=0
  if command -v screen >/dev/null 2>&1 && screen -ls 2>/dev/null | grep -q "[.]${SCREEN_NAME}[[:space:]]"; then
    screen -S "$SCREEN_NAME" -X quit || true
    echo "[deploy] stopped screen session '$SCREEN_NAME'"
    stopped=1
  fi
  if [ -f "$PIDFILE" ]; then
    pid="$(cat "$PIDFILE")"
    if kill -0 "$pid" 2>/dev/null; then
      kill -TERM "$pid" || true
      echo "[deploy] sent SIGTERM to pid $pid"
      stopped=1
    fi
    rm -f "$PIDFILE"
  fi
  if [ "$stopped" -eq 0 ]; then
    echo "[deploy] nothing running"
  fi
}

status_stack() {
  if command -v screen >/dev/null 2>&1; then
    screen -ls 2>/dev/null | grep "[.]${SCREEN_NAME}[[:space:]]" || true
  fi
  if [ -f "$PIDFILE" ]; then
    pid="$(cat "$PIDFILE")"
    if kill -0 "$pid" 2>/dev/null; then
      echo "[deploy] pidfile process alive: $pid"
    else
      echo "[deploy] stale pidfile: $PIDFILE"
    fi
  fi
  if [ -f "$ROOT/cycler.log" ]; then
    tail -n 20 "$ROOT/cycler.log"
  else
    echo "[deploy] no cycler.log yet"
  fi
}

COMMAND="${1:-start}"
case "$COMMAND" in
  start)
    ensure_venv
    validate_json
    validate_secrets
    validate_sessions
    echo "[deploy] running test suite"
    "$PY" -m pytest -q tests/
    start_stack
    ;;
  stop)
    stop_stack
    ;;
  status)
    status_stack
    ;;
  test)
    ensure_venv
    "$PY" -m pytest -q tests/
    ;;
  verify)
    ensure_venv
    "$PY" verify_acceptance.py
    ;;
  -h|--help|help)
    usage
    ;;
  *)
    usage
    exit 2
    ;;
esac
