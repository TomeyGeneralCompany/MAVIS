"""Native paths, process locks, and scheduling for Windows, macOS, Linux, ChromeOS, and Android."""
import os
from pathlib import Path
import plistlib
import subprocess
import sys

WINDOWS = sys.platform == 'win32'
MACOS = sys.platform == 'darwin'
ANDROID = bool(os.environ.get('ANDROID_ROOT') or os.environ.get('TERMUX_VERSION') or Path('/system/build.prop').exists())
CHROMEOS = Path('/dev/.cros_milestone').exists()


def workspace():
    if WINDOWS:
        default = Path(os.environ.get('LOCALAPPDATA') or Path.home()) / 'MAVIS' / 'data'
    elif MACOS:
        default = Path.home() / 'Library' / 'Application Support' / 'MAVIS' / 'data'
    elif ANDROID:
        default = Path.home() / 'MAVIS' / 'data'
    else:
        default = Path.home() / '.tomey-media'
    return Path(os.environ.get('TUBE_WORKSPACE', default)).expanduser().resolve()


def voice_engine():
    if WINDOWS:
        default = workspace().parent / 'voice'
    elif MACOS:
        default = Path.home() / 'Library' / 'Application Support' / 'MAVIS' / 'voice'
    elif ANDROID:
        default = Path.home() / 'MAVIS' / 'voice'
    else:
        default = Path.home() / '.local/share/tomey-media-voice'
    return Path(os.environ.get('VOICE_ENGINE_DIR', default)).expanduser()


def voice_binary():
    override = os.environ.get('MAVIS_VOICE_BINARY')
    if override:
        return Path(override).expanduser()
    engine = voice_engine()
    if WINDOWS:
        return engine / 'source/build/Release/qwen-tts.exe'
    return engine / 'source/build/qwen-tts'


def lock_file(stream):
    if WINDOWS:
        import msvcrt
        stream.seek(0)
        try:
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            raise BlockingIOError('Another MAVIS job is running') from exc
    else:
        import fcntl
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)


def runner_busy(root):
    try:
        with (root / 'mavis.lock').open('a+b') as stream:
            lock_file(stream)
    except BlockingIOError:
        return True
    return False


def enable_windows_schedule(root):
    # Run only in this user's interactive session, where OAuth and local models live.
    action = subprocess.list2cmdline([
        sys.executable, '-X', 'utf8',
        str(Path(__file__).resolve().parents[1] / 'windows_launcher.py'),
        '--tick', '--workspace', str(root),
    ])
    subprocess.run([
        'schtasks.exe', '/Create', '/TN', 'MAVIS Production', '/TR', action,
        '/SC', 'MINUTE', '/MO', '5', '/IT', '/F',
    ], check=True)


def enable_macos_schedule(root):
    """Install a per-user launchd agent to run MAVIS scheduled ticks every 5 minutes."""
    agents = Path.home() / 'Library' / 'LaunchAgents'
    agents.mkdir(parents=True, exist_ok=True)
    plist_path = agents / 'com.tomeygeneral.mavis.plist'
    launcher = str(Path(__file__).resolve().parents[1] / 'packaging/macos/macos_launcher.py')
    plist = {
        'Label': 'com.tomeygeneral.mavis',
        'ProgramArguments': [sys.executable, '-X', 'utf8', launcher, '--tick'],
        'EnvironmentVariables': {'TUBE_WORKSPACE': str(root)},
        'StartInterval': 300,
        'RunAtLoad': False,
        'StandardOutPath': str(Path(root) / 'mavis-launchd.log'),
        'StandardErrorPath': str(Path(root) / 'mavis-launchd.log'),
    }
    with plist_path.open('wb') as handle:
        plistlib.dump(plist, handle)
    subprocess.run(['launchctl', 'unload', str(plist_path)], check=False)
    subprocess.run(['launchctl', 'load', '-w', str(plist_path)], check=True)
    return plist_path


def disable_macos_schedule():
    """Unload and remove the per-user macOS launchd agent if present."""
    plist_path = Path.home() / 'Library' / 'LaunchAgents' / 'com.tomeygeneral.mavis.plist'
    if plist_path.exists():
        subprocess.run(['launchctl', 'unload', str(plist_path)], check=False)
        plist_path.unlink(missing_ok=True)
        return True
    return False


def load_env_file(path):
    """Load simple KEY=VALUE pairs from a .env file without overriding existing env vars."""
    try:
        lines = Path(path).read_text(encoding='utf-8').splitlines()
    except OSError:
        return
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        key, value = line.split('=', 1)
        key = key.strip()
        if key.startswith('export '):
            key = key[7:].strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
            value = value[1:-1]
        if key:
            os.environ.setdefault(key, value)
