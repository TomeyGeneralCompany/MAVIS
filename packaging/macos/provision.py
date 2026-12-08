"""Provision local AI models, native qwen-tts binary, and FFmpeg on macOS."""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import time
from urllib.request import urlopen

APP_DIR = Path(__file__).resolve().parents[2]
REPO = "https://github.com/ServeurpersoCom/qwentts.cpp.git"
REPO_COMMIT = "2edb35f87b709a070b2d5379f77e5c52a1daa585"


def _load_common():
    spec = importlib.util.spec_from_file_location("provision_common", APP_DIR / "packaging/provision.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _ensure_brew_tool(name, formula=None):
    if shutil.which(name):
        return
    brew = shutil.which("brew")
    if not brew:
        raise RuntimeError(
            f"{name} is required. Install Homebrew (https://brew.sh) or install {name} manually, then re-run MAVIS Setup."
        )
    subprocess.run([brew, "install", formula or name], check=True)


def main():
    common = _load_common()
    from mavis.platform_support import voice_binary, voice_engine

    _ensure_brew_tool("ffmpeg")
    _ensure_brew_tool("cmake")

    engine = voice_engine()
    models = engine / "models"
    manifest = json.loads((APP_DIR / "voice-runtime/model-files.json").read_text(encoding="utf-8"))
    for entry in manifest["files"]:
        name = entry["rfilename"]
        common.download(
            f"https://huggingface.co/{common.MODEL_REPO}/resolve/{manifest['revision']}/{name}",
            models / name,
            entry["lfs"]["sha256"],
        )

    binary = voice_binary()
    source = engine / "source"
    if not binary.is_file():
        if not (source / ".git").is_dir():
            source.parent.mkdir(parents=True, exist_ok=True)
            common.command("git", "clone", "--recurse-submodules", REPO, source)
        common.command("git", "-C", source, "checkout", REPO_COMMIT)
        common.command("git", "-C", source, "submodule", "update", "--init", "--recursive")
        common.command("cmake", "-S", source, "-B", source / "build", "-DCMAKE_BUILD_TYPE=Release")
        common.command("cmake", "--build", source / "build", "--target", "qwen-tts", "-j", str(os.cpu_count() or 2))
    if not binary.is_file():
        raise RuntimeError("qwen-tts build completed without producing the binary.")

    ollama = shutil.which("ollama") or "/Applications/Ollama.app/Contents/Resources/ollama"
    if not Path(ollama).is_file():
        _ensure_brew_tool("ollama")
        ollama = shutil.which("ollama") or "/Applications/Ollama.app/Contents/Resources/ollama"
    if not Path(ollama).is_file():
        raise RuntimeError("Install Ollama for macOS (https://ollama.com/download/mac), then re-run MAVIS Setup.")

    for attempt in range(30):
        try:
            with urlopen("http://127.0.0.1:11434/api/tags", timeout=2):
                break
        except OSError:
            if attempt == 0:
                subprocess.Popen([ollama, "serve"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if attempt == 29:
                raise RuntimeError("Ollama did not start. Open Ollama and re-run MAVIS Setup.")
            time.sleep(2)
    subprocess.run([ollama, "pull", "qwen3:4b"], check=True)
    print("MAVIS macOS local runtimes are ready.", flush=True)


if __name__ == "__main__":
    main()
