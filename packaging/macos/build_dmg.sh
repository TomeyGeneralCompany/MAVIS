#!/usr/bin/env bash
# Build native macOS MAVIS.app bundle (Swift AppKit/WKWebView + menu bar) and dist/MAVIS-macOS.dmg.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
APP_VER="0.3.1"
BUILD_DIR="$ROOT/build/macos"
APP_BUNDLE="$BUILD_DIR/MAVIS.app"
APP_RES="$APP_BUNDLE/Contents/Resources/app"
DIST_DIR="$ROOT/dist"

rm -rf "$BUILD_DIR"
mkdir -p "$APP_BUNDLE/Contents/MacOS" "$APP_RES" "$DIST_DIR"

# Explicit allowlist: never bundle workspace data, credentials, or private keys.
for f in studio.html local_studio.py run_mavis.py configure_media.py requirements.txt .env.example LICENSE THIRD_PARTY_LICENSES.md; do
  cp "$ROOT/$f" "$APP_RES/$f"
done
for d in mavis examples voice-runtime; do
  cp -R "$ROOT/$d" "$APP_RES/$d"
done
mkdir -p "$APP_RES/packaging/macos" "$APP_RES/packaging/chromeos"
cp "$ROOT/packaging/provision.py" "$APP_RES/packaging/provision.py"
cp "$ROOT/packaging/icon.png" "$APP_RES/packaging/icon.png"
cp "$ROOT/packaging/tomey-seal.png" "$APP_RES/packaging/tomey-seal.png"
cp "$ROOT/packaging/chromeos/manifest.webmanifest" "$APP_RES/packaging/chromeos/manifest.webmanifest"
cp "$ROOT/packaging/macos/macos_launcher.py" "$APP_RES/packaging/macos/macos_launcher.py"
cp "$ROOT/packaging/macos/provision.py" "$APP_RES/packaging/macos/provision.py"
cp "$ROOT/packaging/macos/MavisNativeApp.swift" "$APP_RES/packaging/macos/MavisNativeApp.swift"
cp "$ROOT/packaging/macos/INSTALL.txt" "$APP_RES/INSTALL.txt"
find "$APP_RES" -type d -name '__pycache__' -exec rm -rf {} +

# Compile native Swift AppKit + WKWebView + menu bar shell on macOS
if command -v swiftc >/dev/null 2>&1 && [ "$(uname -s)" = "Darwin" ]; then
  swiftc -O     -framework AppKit     -framework WebKit     "$ROOT/packaging/macos/MavisNativeApp.swift"     -o "$APP_BUNDLE/Contents/MacOS/MAVIS-Native"
  chmod +x "$APP_BUNDLE/Contents/MacOS/MAVIS-Native"
fi

if command -v sips >/dev/null 2>&1 && command -v iconutil >/dev/null 2>&1; then
  ICONSET="$BUILD_DIR/MAVIS.iconset"
  mkdir -p "$ICONSET"
  for sz in 16 32 64 128 256 512; do
    sips -z "$sz" "$sz" "$ROOT/packaging/icon.png" --out "$ICONSET/icon_${sz}x${sz}.png" >/dev/null
    dbl=$((sz * 2))
    sips -z "$dbl" "$dbl" "$ROOT/packaging/icon.png" --out "$ICONSET/icon_${sz}x${sz}@2x.png" >/dev/null
  done
  iconutil -c icns "$ICONSET" -o "$APP_BUNDLE/Contents/Resources/MAVIS.icns"
fi

cat > "$APP_BUNDLE/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleDevelopmentRegion</key><string>en</string>
  <key>CFBundleDisplayName</key><string>MAVIS</string>
  <key>CFBundleExecutable</key><string>MAVIS</string>
  <key>CFBundleIconFile</key><string>MAVIS</string>
  <key>CFBundleIdentifier</key><string>com.tomeygeneral.mavis</string>
  <key>CFBundleInfoDictionaryVersion</key><string>6.0</string>
  <key>CFBundleName</key><string>MAVIS</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>${APP_VER}</string>
  <key>CFBundleVersion</key><string>${APP_VER}</string>
  <key>LSMinimumSystemVersion</key><string>13.0</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSAppTransportSecurity</key>
  <dict>
    <key>NSAllowsLocalNetworking</key><true/>
  </dict>
</dict>
</plist>
PLIST

cat > "$APP_BUNDLE/Contents/MacOS/MAVIS" <<'LAUNCHER'
#!/usr/bin/env bash
set -euo pipefail
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
BIN_DIR="$(cd "$(dirname "$0")" && pwd)"
APP_RES="$(cd "$BIN_DIR/../Resources/app" && pwd)"
DATA_DIR="$HOME/Library/Application Support/MAVIS"
VENV="$DATA_DIR/runtime"
mkdir -p "$DATA_DIR/data"

# If launched normally from Finder/Dock with no CLI flags, start the native Swift AppKit/WKWebView shell.
if [ "$#" -eq 0 ] && [ -x "$BIN_DIR/MAVIS-Native" ]; then
  exec "$BIN_DIR/MAVIS-Native"
fi

PY="$(command -v python3 || true)"
if [ -z "$PY" ]; then
  osascript -e 'display alert "MAVIS" message "Python 3 is required. Install Python 3.11+ from python.org or Homebrew, then reopen MAVIS." as critical'
  exit 1
fi
if ! cmp -s "$APP_RES/requirements.txt" "$DATA_DIR/.installed-requirements" || [ ! -x "$VENV/bin/python" ]; then
  "$PY" -m venv "$VENV"
  "$VENV/bin/python" -m pip install --disable-pip-version-check -r "$APP_RES/requirements.txt"
  cp "$APP_RES/requirements.txt" "$DATA_DIR/.installed-requirements"
fi
exec "$VENV/bin/python" -X utf8 "$APP_RES/packaging/macos/macos_launcher.py" "$@"
LAUNCHER
chmod +x "$APP_BUNDLE/Contents/MacOS/MAVIS"

cat > "$BUILD_DIR/MAVIS Setup.command" <<'SETUP'
#!/usr/bin/env bash
set -euo pipefail
APP="/Applications/MAVIS.app/Contents/MacOS/MAVIS"
[ -x "$APP" ] || APP="$(dirname "$0")/MAVIS.app/Contents/MacOS/MAVIS"
exec "$APP" --setup
SETUP
chmod +x "$BUILD_DIR/MAVIS Setup.command"

if command -v hdiutil >/dev/null 2>&1; then
  STAGE="$BUILD_DIR/dmg-stage"
  mkdir -p "$STAGE"
  cp -R "$APP_BUNDLE" "$STAGE/MAVIS.app"
  cp "$BUILD_DIR/MAVIS Setup.command" "$STAGE/MAVIS Setup.command"
  cp "$ROOT/packaging/macos/INSTALL.txt" "$STAGE/INSTALL.txt"
  ln -s /Applications "$STAGE/Applications"
  rm -f "$DIST_DIR/MAVIS-macOS.dmg"
  hdiutil create -volname "MAVIS ${APP_VER}" -srcfolder "$STAGE" -ov -format UDZO "$DIST_DIR/MAVIS-macOS.dmg"
  shasum -a 256 "$DIST_DIR/MAVIS-macOS.dmg" > "$DIST_DIR/MAVIS-macOS-SHA256SUMS.txt"
  echo "Built $DIST_DIR/MAVIS-macOS.dmg"
else
  echo "Built $APP_BUNDLE (run on macOS with hdiutil to create DMG)."
fi
