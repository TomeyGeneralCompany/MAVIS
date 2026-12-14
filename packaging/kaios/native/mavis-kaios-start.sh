#!/system/bin/sh
# Start/stop MAVIS standalone on-device daemon on KaiOS 2.5 / 3.x (Gonk Linux)
ROOT="/data/local/mavis"
BIN="$ROOT/bin"
DATA="/sdcard/mavis"
[ -d "/sdcard" ] || DATA="$ROOT/data"
mkdir -p "$DATA/models" "$DATA/jobs"
PIDFILE="$ROOT/mavis-kaiosd.pid"

case "${1:-start}" in
  stop)
    if [ -f "$PIDFILE" ]; then
      kill "$(cat "$PIDFILE")" 2>/dev/null || true
      rm -f "$PIDFILE"
    fi
    ;;
  status)
    if [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
      echo "running (pid $(cat "$PIDFILE"))"
      exit 0
    fi
    echo "stopped"
    exit 1
    ;;
  start|*)
    if [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
      echo "MAVIS daemon already running (pid $(cat "$PIDFILE"))"
      exit 0
    fi
    export PATH="$BIN:$PATH"
    nohup "$BIN/mavis-kaiosd"       --port 8765       --data-dir "$DATA"       --bin-dir "$BIN"       --models-dir "$DATA/models"       ${MAVIS_EXTRA_ARGS:-}       >"$DATA/mavis-kaiosd.log" 2>&1 &
    echo $! >"$PIDFILE"
    echo "Started MAVIS on-device daemon (pid $!) on http://127.0.0.1:8765"
    ;;
esac
