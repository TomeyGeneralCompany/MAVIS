#!/data/data/com.termux/files/usr/bin/bash
# Install MAVIS native local runtime inside Termux on Android (arm64, 8 GB+ RAM recommended).
set -euo pipefail

APP_DIR="$(cd "$(dirname "$0")/../.." && pwd)"
VOICE_DIR="$HOME/MAVIS/voice"
MODELS_DIR="$VOICE_DIR/models"
DATA_DIR="$HOME/MAVIS/data"
REPO="https://github.com/ServeurpersoCom/qwentts.cpp.git"
REPO_COMMIT="2edb35f87b709a070b2d5379f77e5c52a1daa585"

mkdir -p "$DATA_DIR" "$MODELS_DIR" "$PREFIX/etc"

if [ ! -f "$PREFIX/etc/machine-id" ]; then
  python3 -c "import secrets; print(secrets.token_hex(16))" > "$PREFIX/etc/machine-id"
  chmod 600 "$PREFIX/etc/machine-id"
fi

pkg update -y
pkg install -y python python-pillow ffmpeg git cmake clang make curl

python3 -m pip install --disable-pip-version-check \
  google-api-python-client google-auth-oauthlib google-auth

python3 - "$APP_DIR/voice-runtime/model-files.json" "$MODELS_DIR" <<'DL_MODELS'
import hashlib, json, shutil, sys
from pathlib import Path
from urllib.request import urlopen

manifest = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
dest_dir = Path(sys.argv[2])
rev = manifest["revision"]
for entry in manifest["files"]:
    name = entry["rfilename"]
    digest = entry["lfs"]["sha256"]
    dest = dest_dir / name
    if dest.is_file():
        h = hashlib.sha256()
        with dest.open("rb") as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                h.update(chunk)
        if h.hexdigest() == digest:
            continue
    url = f"https://huggingface.co/Serveurperso/Qwen3-TTS-GGUF/resolve/{rev}/{name}"
    part = dest.with_name(name + ".partial")
    print("[MAVIS Android] Downloading", name, flush=True)
    try:
        with urlopen(url, timeout=60) as src, part.open("wb") as dst:
            shutil.copyfileobj(src, dst, length=1024 * 1024)
        h = hashlib.sha256()
        with part.open("rb") as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                h.update(chunk)
        if h.hexdigest() != digest:
            raise RuntimeError("Checksum mismatch for " + name)
        part.replace(dest)
    finally:
        part.unlink(missing_ok=True)
DL_MODELS

SRC="$VOICE_DIR/source"
if [ ! -x "$SRC/build/qwen-tts" ]; then
  if [ ! -d "$SRC/.git" ]; then
    git clone --recurse-submodules "$REPO" "$SRC"
  fi
  git -C "$SRC" checkout "$REPO_COMMIT"
  git -C "$SRC" submodule update --init --recursive
  cmake -S "$SRC" -B "$SRC/build" -DCMAKE_BUILD_TYPE=Release
  cmake --build "$SRC/build" --target qwen-tts -j 2
fi

cat > "$PREFIX/bin/mavis" <<EOF
#!/data/data/com.termux/files/usr/bin/bash
exec "$APP_DIR/packaging/android/mavis-android.sh" "\$@"
EOF
chmod +x "$PREFIX/bin/mavis"

echo "MAVIS Android Termux setup complete. Run 'mavis' to start local studio on http://127.0.0.1:8765"
