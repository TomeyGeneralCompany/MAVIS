#!/usr/bin/env bash
# Launch MAVIS inside ChromeOS Linux (Crostini) as a standalone app window,
# plus CLI support for --tick, --setup, --headless, --install-schedule, --uninstall-schedule.
set -euo pipefail

source_dir="/usr/share/mavis"
data="${XDG_DATA_HOME:-$HOME/.local/share}/mavis"
mkdir -p "$data"

export TUBE_WORKSPACE="${TUBE_WORKSPACE:-$data/workspace}"
export PIP_DISABLE_PIP_VERSION_CHECK=1
export VOICE_ENGINE_DIR="${VOICE_ENGINE_DIR:-/var/lib/mavis/voice}"
export PYTHONUTF8=1

ensure_venv() {
  (
    flock 9
    if ! cmp -s "$source_dir/requirements.txt" "$data/.installed-requirements" || [ ! -x "$data/runtime/bin/python" ]; then
      python3 -m venv "$data/runtime"
      "$data/runtime/bin/python" -m pip install -r "$source_dir/requirements.txt"
      cp "$source_dir/requirements.txt" "$data/.installed-requirements"
    fi
  ) 9>"$data/.install-lock"
}

ensure_ollama() {
  if command -v ollama >/dev/null 2>&1; then
    if ! curl -fsS --max-time 2 http://127.0.0.1:11434/api/tags >/dev/null 2>&1; then
      nohup ollama serve >>"$data/ollama.log" 2>&1 &
    fi
  fi
}

install_schedule() {
  local unit_dir="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
  mkdir -p "$unit_dir"
  cp "$source_dir/packaging/chromeos/mavis-tick.service" "$unit_dir/mavis-tick.service"
  cp "$source_dir/packaging/chromeos/mavis-tick.timer" "$unit_dir/mavis-tick.timer"
  if command -v systemctl >/dev/null 2>&1; then
    systemctl --user daemon-reload
    systemctl --user enable --now mavis-tick.timer
    echo "Enabled MAVIS 5-minute ChromeOS systemd user timer."
  else
    echo "Installed systemd user units in $unit_dir (enable with systemctl --user enable --now mavis-tick.timer)."
  fi
}

uninstall_schedule() {
  local unit_dir="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
  if command -v systemctl >/dev/null 2>&1; then
    systemctl --user disable --now mavis-tick.timer 2>/dev/null || true
    systemctl --user daemon-reload 2>/dev/null || true
  fi
  rm -f "$unit_dir/mavis-tick.service" "$unit_dir/mavis-tick.timer"
  echo "Removed MAVIS ChromeOS scheduled timer."
}

case "${1:-}" in
  --install-schedule)
    install_schedule
    exit 0
    ;;
  --uninstall-schedule)
    uninstall_schedule
    exit 0
    ;;
  --setup)
    ensure_venv
    exec "$data/runtime/bin/python" -X utf8 "$source_dir/packaging/provision.py"
    ;;
  --tick)
    ensure_venv
    ensure_ollama
    exec "$data/runtime/bin/python" -X utf8 "$source_dir/run_mavis.py" tick >>"$data/mavis-tick.log" 2>&1
    ;;
  --headless)
    shift
    ensure_venv
    ensure_ollama
    exec "$data/runtime/bin/python" -X utf8 "$source_dir/local_studio.py" --port 0 --no-browser "$@"
    ;;
esac

ensure_venv
ensure_ollama

url_file="$data/last-studio-url"
rm -f "$url_file"

# Start MAVIS headless so we can launch a dedicated standalone app window on ChromeOS.
"$data/runtime/bin/python" -X utf8 "$source_dir/local_studio.py" --port 0 --no-browser "$@" >"$url_file" 2>>"$data/mavis.log" &
server_pid=$!

cleanup() {
  if kill -0 "$server_pid" 2>/dev/null; then
    kill "$server_pid" 2>/dev/null || true
  fi
}
trap cleanup EXIT INT TERM

studio_url=""
for _ in $(seq 1 60); do
  if [ -s "$url_file" ]; then
    studio_url="$(head -n 1 "$url_file" | tr -d '\r\n')"
    if [[ "$studio_url" == http://127.0.0.1:* ]]; then
      break
    fi
  fi
  if ! kill -0 "$server_pid" 2>/dev/null; then
    exit 1
  fi
  sleep 0.2
done

if [ -z "$studio_url" ]; then
  echo "MAVIS failed to bind loopback studio URL. See $data/mavis.log" >&2
  exit 1
fi

open_app_window() {
  local target="$1"
  for chrome_bin in google-chrome google-chrome-stable chromium chromium-browser; do
    if command -v "$chrome_bin" >/dev/null 2>&1; then
      "$chrome_bin" --app="$target" --class=MAVIS --user-data-dir="$data/chrome-app-profile" >/dev/null 2>&1 &
      return 0
    fi
  done
  if command -v garcon-url-handler >/dev/null 2>&1; then
    garcon-url-handler "$target" >/dev/null 2>&1 &
    return 0
  fi
  if command -v xdg-open >/dev/null 2>&1; then
    xdg-open "$target" >/dev/null 2>&1 &
    return 0
  fi
  echo "MAVIS Control Room running at $target"
}

open_app_window "$studio_url"
wait "$server_pid"
