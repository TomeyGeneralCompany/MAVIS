#!/usr/bin/env bash
# Deploy standalone on-device MAVIS runtime + KaiOS app packages to a BLU / Nokia / TCL KaiOS flip phone via ADB.
set -euo pipefail

BUNDLE_DIR="${1:-$(cd "$(dirname "$0")" && pwd)}"
GGUF_MODEL="${2:-}"

command -v adb >/dev/null 2>&1 || { echo "Install Android Platform Tools (adb) first." >&2; exit 1; }

echo "Waiting for KaiOS flip phone over USB ADB (enable debug via *#*#33284#*#* or Wallace Toolbox)..."
adb wait-for-device

ABI="$(adb shell getprop ro.product.cpu.abi | tr -d '
')"
echo "Detected phone ABI: $ABI"
case "$ABI" in
  arm64*|aarch64*) ARCH="arm64" ;;
  *)               ARCH="armv7" ;;
esac

BIN_SRC="$BUNDLE_DIR/$ARCH"
if [ ! -f "$BIN_SRC/mavis-kaiosd" ]; then
  echo "Expected compiled binary at $BIN_SRC/mavis-kaiosd (download the MAVIS KaiOS Standalone Bundle from GitHub Actions)." >&2
  exit 1
fi

adb shell "mkdir -p /data/local/mavis/bin /sdcard/mavis/models /sdcard/downloads"
for tool in mavis-kaiosd flite ffmpeg llama-cli; do
  if [ -f "$BIN_SRC/$tool" ]; then
    echo "Pushing $ARCH/$tool..."
    adb push "$BIN_SRC/$tool" "/data/local/mavis/bin/$tool"
    adb shell "chmod 755 /data/local/mavis/bin/$tool"
  fi
done

adb push "$BUNDLE_DIR/mavis-kaios-start.sh" "/data/local/mavis/mavis-kaios-start.sh"
adb shell "chmod 755 /data/local/mavis/mavis-kaios-start.sh"

if [ -n "$GGUF_MODEL" ] && [ -f "$GGUF_MODEL" ]; then
  echo "Pushing compact GGUF model to /sdcard/mavis/models/..."
  adb push "$GGUF_MODEL" "/sdcard/mavis/models/$(basename "$GGUF_MODEL")"
fi

for pkg in mavis-kaios-2.5.zip mavis-kaios-3.zip; do
  if [ -f "$BUNDLE_DIR/$pkg" ]; then
    adb push "$BUNDLE_DIR/$pkg" "/sdcard/downloads/$pkg"
  fi
done

echo "Starting MAVIS on-device daemon on the flip phone..."
adb shell "sh /data/local/mavis/mavis-kaios-start.sh stop || true"
adb shell "sh /data/local/mavis/mavis-kaios-start.sh start"
sleep 1
adb shell "sh /data/local/mavis/mavis-kaios-start.sh status"

echo ""
echo "MAVIS native engine is LIVE on-device at http://127.0.0.1:8765!"
echo "Install /sdcard/downloads/mavis-kaios-2.5.zip (OmniSD / WebIDE on KaiOS 2.5)"
echo "or /sdcard/downloads/mavis-kaios-3.zip (KaiOS 3.x), then open MAVIS on the phone."
