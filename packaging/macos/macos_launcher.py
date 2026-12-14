"""Native macOS launcher for MAVIS.app, MAVIS Setup, and launchd scheduled ticks."""
import os
from pathlib import Path
import subprocess
import sys

APP_DIR = Path(__file__).resolve().parents[2]
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))


def _ensure_path():
    extra = ["/opt/homebrew/bin", "/usr/local/bin", str(Path.home() / ".local/bin")]
    current = os.environ.get("PATH", "").split(os.pathsep)
    merged = [p for p in extra if p not in current] + current
    os.environ["PATH"] = os.pathsep.join(p for p in merged if p)


def main():
    _ensure_path()
    os.environ["PYTHONUTF8"] = "1"
    from mavis.platform_support import (
        disable_macos_schedule,
        enable_macos_schedule,
        load_env_file,
        voice_engine,
        workspace,
    )

    root = workspace()
    root.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("TUBE_WORKSPACE", str(root))
    os.environ.setdefault("VOICE_ENGINE_DIR", str(voice_engine()))
    load_env_file(root / ".env")

    if "--tick" in sys.argv:
        import run_mavis
        sys.argv = [sys.argv[0], "tick"]
        run_mavis.main()
    elif "--setup" in sys.argv:
        import runpy
        runpy.run_path(str(APP_DIR / "packaging/macos/provision.py"), run_name="__main__")
    elif "--install-schedule" in sys.argv:
        plist = enable_macos_schedule(root)
        print(f"Enabled MAVIS 5-minute macOS launchd schedule: {plist}", flush=True)
    elif "--uninstall-schedule" in sys.argv:
        removed = disable_macos_schedule()
        print("Removed MAVIS macOS launchd schedule." if removed else "No MAVIS launchd schedule was installed.", flush=True)
    elif "--headless" in sys.argv:
        import local_studio
        sys.argv = [sys.argv[0], "--port", "0", "--no-browser"]
        local_studio.main()
    else:
        import local_studio
        sys.argv = [sys.argv[0], "--port", "0"]
        local_studio.main()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        import traceback
        from mavis.platform_support import workspace
        root = workspace()
        root.mkdir(parents=True, exist_ok=True)
        log_path = root / "macos-error.log"
        with log_path.open("a", encoding="utf-8") as log:
            traceback.print_exc(file=log)
        headless_or_cli = any(
            flag in sys.argv
            for flag in ("--tick", "--setup", "--headless", "--install-schedule", "--uninstall-schedule")
        )
        if sys.platform == "darwin" and not headless_or_cli:
            msg = f"MAVIS could not start. See {log_path}"
            subprocess.run(
                ["osascript", "-e", 'on run argv\ndisplay alert "MAVIS" message (item 1 of argv) as critical\nend run', msg],
                check=False,
            )
        raise
