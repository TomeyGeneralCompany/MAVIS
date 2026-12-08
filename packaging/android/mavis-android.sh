#!/data/data/com.termux/files/usr/bin/bash
# Start MAVIS local studio on Android (Termux) and open in browser or MAVIS Android wrapper app.
set -euo pipefail
APP_DIR="$(cd "$(dirname "$0")/../.." && pwd)"
export TUBE_WORKSPACE="${TUBE_WORKSPACE:-$HOME/MAVIS/data}"
export VOICE_ENGINE_DIR="${VOICE_ENGINE_DIR:-$HOME/MAVIS/voice}"
export PYTHONUTF8=1
mkdir -p "$TUBE_WORKSPACE"

if command -v ollama >/dev/null 2>&1; then
  if ! curl -fsS --max-time 2 http://127.0.0.1:11434/api/tags >/dev/null 2>&1; then
    nohup ollama serve >>"$TUBE_WORKSPACE/ollama.log" 2>&1 &
  fi
fi

if command -v termux-open-url >/dev/null 2>&1 && [ "${MAVIS_NO_BROWSER:-0}" != "1" ]; then
  (sleep 2 && termux-open-url "http://127.0.0.1:8765") &
fi

exec python3 -X utf8 "$APP_DIR/local_studio.py" --port 8765 --no-browser "$@"
