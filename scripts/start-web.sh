#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
LOG=/tmp/eda-mcp-web.log
PIDFILE=/tmp/eda-mcp-web.pid
if [[ -f "$PIDFILE" ]] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
  echo "eda-mcp-web already running (pid $(cat "$PIDFILE"))"
  echo "  http://127.0.0.1:8080"
  exit 0
fi
nohup uv run eda-mcp-web >>"$LOG" 2>&1 &
echo $! >"$PIDFILE"
disown 2>/dev/null || true
sleep 2
if kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
  echo "Started eda-mcp-web (pid $(cat "$PIDFILE"))"
  echo "  http://127.0.0.1:8080"
else
  echo "Failed — see $LOG"
  tail -20 "$LOG"
  exit 1
fi
