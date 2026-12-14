#!/usr/bin/env python3
"""Sync MAVIS Python sources and launcher icons into the Android Chaquopy project."""
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[2]
APP_MAIN = ROOT / "packaging/android/app/app/src/main"
PY_DEST = APP_MAIN / "python/mavis_app"
RES_DIR = APP_MAIN / "res"

TOP_FILES = (
    "local_studio.py",
    "run_mavis.py",
    "configure_media.py",
    "studio.html",
    ".env.example",
    "LICENSE",
    "THIRD_PARTY_LICENSES.md",
)

TOP_DIRS = (
    "mavis",
    "examples",
    "voice-runtime",
)

EXTRA_ASSETS = (
    ("packaging/icon.png", "packaging/icon.png"),
    ("packaging/tomey-seal.png", "packaging/tomey-seal.png"),
    ("packaging/chromeos/manifest.webmanifest", "packaging/chromeos/manifest.webmanifest"),
)

MIPMAP_SIZES = {
    "mipmap-mdpi": 48,
    "mipmap-hdpi": 72,
    "mipmap-xhdpi": 96,
    "mipmap-xxhdpi": 144,
    "mipmap-xxxhdpi": 192,
}


def _ignore(_src, names):
    return {n for n in names if n == "__pycache__" or n.endswith((".pyc", ".pyo"))}


def sync_python_sources():
    if PY_DEST.exists():
        shutil.rmtree(PY_DEST)
    PY_DEST.mkdir(parents=True, exist_ok=True)

    for rel in TOP_FILES:
        src = ROOT / rel
        if src.is_file():
            shutil.copy2(src, PY_DEST / rel)

    for rel in TOP_DIRS:
        src = ROOT / rel
        if src.is_dir():
            shutil.copytree(src, PY_DEST / rel, ignore=_ignore)

    for src_rel, dst_rel in EXTRA_ASSETS:
        src = ROOT / src_rel
        if src.is_file():
            dst = PY_DEST / dst_rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)


def generate_launcher_icons():
    icon_src = ROOT / "packaging/icon.png"
    if not icon_src.is_file():
        return
    try:
        from PIL import Image
    except ImportError:
        return
    with Image.open(icon_src) as img:
        rgba = img.convert("RGBA")
        for bucket, size in MIPMAP_SIZES.items():
            out_dir = RES_DIR / bucket
            out_dir.mkdir(parents=True, exist_ok=True)
            resized = rgba.resize((size, size), Image.Resampling.LANCZOS)
            resized.save(out_dir / "ic_launcher.png", format="PNG")
            resized.save(out_dir / "ic_launcher_round.png", format="PNG")


def main():
    sync_python_sources()
    generate_launcher_icons()
    print(f"Synced MAVIS Python runtime to {PY_DEST}")


if __name__ == "__main__":
    main()
