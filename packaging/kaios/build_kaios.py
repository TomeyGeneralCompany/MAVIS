"""Build sideloadable KaiOS 2.5 (OmniSD/WebIDE) and KaiOS 3.x MAVIS companion packages."""
import argparse
import io
import json
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parents[2]
APP_DIR = ROOT / "packaging/kaios/app"
ICON_SRC = ROOT / "packaging/icon.png"


def _icon_bytes(size):
    raw = ICON_SRC.read_bytes()
    try:
        from PIL import Image
        buf = io.BytesIO()
        with Image.open(io.BytesIO(raw)) as img:
            img.convert("RGBA").resize((size, size)).save(buf, format="PNG")
        return buf.getvalue()
    except ImportError:
        return raw


def _write_app_zip(zip_path, *, include_v2=True, include_v3=True):
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for rel in ("index.html", "style.css", "avi_muxer.js", "app.js"):
            zf.write(APP_DIR / rel, rel)
        if include_v2:
            zf.write(APP_DIR / "manifest.webapp", "manifest.webapp")
        if include_v3:
            zf.write(APP_DIR / "manifest.webmanifest", "manifest.webmanifest")
        zf.writestr("icons/icon-56.png", _icon_bytes(56))
        zf.writestr("icons/icon-112.png", _icon_bytes(112))


def build(out_dir=None):
    dist = Path(out_dir) if out_dir else ROOT / "dist"
    dist.mkdir(parents=True, exist_ok=True)

    # KaiOS 2.5 OmniSD / Wallace Toolbox package (metadata.json + application.zip)
    inner_buf = io.BytesIO()
    with zipfile.ZipFile(inner_buf, "w", compression=zipfile.ZIP_DEFLATED) as inner:
        for rel in ("index.html", "style.css", "avi_muxer.js", "app.js", "manifest.webapp"):
            inner.write(APP_DIR / rel, rel)
        inner.writestr("icons/icon-56.png", _icon_bytes(56))
        inner.writestr("icons/icon-112.png", _icon_bytes(112))

    v2_path = dist / "mavis-kaios-2.5.zip"
    metadata = {
        "version": 1,
        "manifestURL": "app://mavis.tomeygeneral.com/manifest.webapp",
    }
    with zipfile.ZipFile(v2_path, "w", compression=zipfile.ZIP_DEFLATED) as outer:
        outer.writestr("metadata.json", json.dumps(metadata, indent=2) + "\n")
        outer.writestr("application.zip", inner_buf.getvalue())

    # KaiOS 3.0 / 3.1 sideload zip (manifest.webmanifest)
    v3_path = dist / "mavis-kaios-3.zip"
    _write_app_zip(v3_path, include_v2=False, include_v3=True)
    return v2_path, v3_path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", type=Path, default=ROOT / "dist")
    args = parser.parse_args()
    v2_path, v3_path = build(args.out_dir)
    print("Built KaiOS 2.5 package:", v2_path)
    print("Built KaiOS 3.x package:", v3_path)


if __name__ == "__main__":
    main()
