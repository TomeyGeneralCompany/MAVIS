"""Build a ChromeOS Crostini .deb package with standalone app window, PWA manifest, and systemd timer."""
import argparse
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
FILES = (
    "studio.html",
    "local_studio.py",
    "run_mavis.py",
    "configure_media.py",
    "requirements.txt",
    ".env.example",
    "LICENSE",
    "THIRD_PARTY_LICENSES.md",
)
DIRS = ("mavis", "examples", "voice-runtime")


def _ignore(_src, names):
    return {n for n in names if n == "__pycache__" or n.endswith((".pyc", ".pyo"))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", nargs="?", type=Path, default=Path("mavis-chromeos.deb"))
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        app = root / "usr/share/mavis"
        app.mkdir(parents=True)
        for name in FILES:
            shutil.copyfile(ROOT / name, app / name)
        for name in DIRS:
            shutil.copytree(ROOT / name, app / name, ignore=_ignore)
        mappings = (
            (ROOT / "packaging/provision.py", "usr/share/mavis/packaging/provision.py", 0o755),
            (ROOT / "packaging/icon.png", "usr/share/mavis/packaging/icon.png", 0o644),
            (ROOT / "packaging/tomey-seal.png", "usr/share/mavis/packaging/tomey-seal.png", 0o644),
            (ROOT / "packaging/chromeos/manifest.webmanifest", "usr/share/mavis/packaging/chromeos/manifest.webmanifest", 0o644),
            (ROOT / "packaging/chromeos/mavis-tick.service", "usr/share/mavis/packaging/chromeos/mavis-tick.service", 0o644),
            (ROOT / "packaging/chromeos/mavis-tick.timer", "usr/share/mavis/packaging/chromeos/mavis-tick.timer", 0o644),
            (ROOT / "packaging/chromeos/chromeos-launch.sh", "usr/bin/mavis-chromeos", 0o755),
            (ROOT / "packaging/chromeos/mavis-chromeos.desktop", "usr/share/applications/mavis.desktop", 0o644),
            (ROOT / "packaging/postinst", "DEBIAN/postinst", 0o755),
        )
        for source, target, mode in mappings:
            dest = root / target
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, dest)
            dest.chmod(mode)
        (root / "usr/bin/mavis").symlink_to("mavis-chromeos")
        (root / "DEBIAN").mkdir(exist_ok=True)
        (root / "DEBIAN/control").write_text(
            "Package: mavis\nVersion: 0.3.1\nArchitecture: all\n"
            "Maintainer: Tomey General Company LLC\n"
            "Depends: python3, python3-venv, ffmpeg, xdg-utils, util-linux, curl, git, cmake, build-essential, ca-certificates\n"
            "Description: MAVIS local video production studio for ChromeOS Linux (Crostini)\n",
            encoding="utf-8",
        )
        subprocess.run(["dpkg-deb", "--root-owner-group", "--build", directory, str(args.target)], check=True)
    print("Built ChromeOS package:", args.target)


if __name__ == "__main__":
    main()
