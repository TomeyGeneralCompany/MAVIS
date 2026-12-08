#!/bin/sh
# Launch MAVIS inside ChromeOS Linux (Crostini) and open the local studio in Chrome.
set -eu
source_dir=/usr/share/mavis
data="${XDG_DATA_HOME:-$HOME/.local/share}/mavis"
mkdir -p "$data"
export TUBE_WORKSPACE="${TUBE_WORKSPACE:-$data/workspace}"
export PIP_DISABLE_PIP_VERSION_CHECK=1
export VOICE_ENGINE_DIR="${VOICE_ENGINE_DIR:-/var/lib/mavis/voice}"

if command -v ollama >/dev/null 2>&1; then
  if ! curl -fsS --max-time 2 http://127.0.0.1:11434/api/tags >/dev/null 2>&1; then
    nohup ollama serve >>"$data/ollama.log" 2>&1 &
  fi
fi

(
  flock 9
  if ! cmp -s "$source_dir/requirements.txt" "$data/.installed-requirements" || [ ! -x "$data/runtime/bin/python" ]; then
    python3 -m venv "$data/runtime"
    "$data/runtime/bin/python" -m pip install -r "$source_dir/requirements.txt"
    cp "$source_dir/requirements.txt" "$data/.installed-requirements"
  fi
) 9>"$data/.install-lock"

if command -v garcon-url-handler >/dev/null 2>&1; then
  export BROWSER=garcon-url-handler
fi

exec "$data/runtime/bin/python" -X utf8 "$source_dir/local_studio.py" --port 0 "$@" >>"$data/mavis.log" 2>&1
