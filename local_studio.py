"""Run the local production dashboard: python3 local_studio.py."""
import argparse
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import threading
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, build_opener
import webbrowser

from mavis.activation import (
    ActivationRequired,
    install_activation,
    machine_code,
    require_activation,
    submit_appeal,
)
from mavis.activation_page import render_activation_page
from mavis.shorts import atomic_json
from mavis.upload_metadata import prepare_upload_snippet

SOURCE = Path(__file__).resolve().parent
JOB = re.compile(r'studio-[a-f0-9]{16}')


class Studio:
    def __init__(self, root):
        self.root = root
        self.runs = root / 'runs'
        self.lock = threading.Lock()
        self.process = None
        self.active = None

    def folder(self, job):
        if not JOB.fullmatch(job):
            raise ValueError('Invalid job.')
        folder = self.runs / job
        if folder.is_symlink() or not (folder / 'studio.json').is_file():
            raise ValueError('Unknown job.')
        return folder

    def start(self, data):
        require_activation(self.root)
        with self.lock:
            if self.process and self.process.poll() is None:
                raise ValueError('A local production job is already running.')
            job = data.get('resume')
            if job:
                folder = self.folder(job)
                if (folder / 'validation.json').exists() and (folder / 'short.mp4').exists():
                    raise ValueError('This job already has a finished video.')
                settings = json.loads((folder / 'studio.json').read_text())
            else:
                settings = {
                    'TUBE_OFFLINE': '0' if data.get('research') else '1',
                    'TUBE_CAPTIONS': '1' if data.get('captions') else '0',
                }
                for field, key in [('music', 'TUBE_MUSIC_FILE'), ('ffmpeg', 'FFMPEG_PATH'), ('ffprobe', 'FFPROBE_PATH')]:
                    value = str(data.get(field, '')).strip()
                    if value:
                        path = Path(value).expanduser()
                        path = (self.root / path).resolve()
                        if not path.is_file():
                            raise ValueError(f'{field}: file not found: {path}')
                        settings[key] = str(path)
                    elif field == 'music':
                        settings[key] = ''
                volume = float(data.get('volume', '0.1'))
                if not 0 <= volume <= 1:
                    raise ValueError('Music volume must be between 0 and 1.')
                settings['TUBE_MUSIC_VOLUME'] = str(volume)
                script = str(data.get('script', '')).strip()
                title = str(data.get('title', '')).strip()
                if not title:
                    raise ValueError('Enter a title or topic.')
                job = 'studio-' + secrets.token_hex(8)
                folder = self.runs / job
                folder.mkdir(parents=True)
                if script:
                    atomic_json(folder / 'editorial.json', {'title': title, 'script': script})
                else:
                    settings['MAVIS_JOB_TOPIC'] = title
                atomic_json(folder / 'studio.json', settings)
            env = {**os.environ, **settings, 'TUBE_WORKSPACE': str(self.root), 'PYTHONUNBUFFERED': '1'}
            cmd = [sys.executable, '-X', 'utf8', str(SOURCE / 'run_mavis.py'), 'run', '--job-id', job]
            if settings.get('MAVIS_JOB_TOPIC'):
                cmd.extend(['--topic', settings['MAVIS_JOB_TOPIC']])
            if (folder / 'editorial.json').is_file():
                cmd.extend(['--script', str(folder / 'editorial.json')])
            with (folder / 'studio.log').open('ab') as log:
                self.process = subprocess.Popen(cmd, cwd=self.root, env=env, stdout=log, stderr=subprocess.STDOUT)
            self.active = job
            return job

    def status(self, job):
        folder = self.folder(job)
        checkpoint = folder / 'checkpoint.json'
        state = json.loads(checkpoint.read_text()) if checkpoint.exists() else {}
        with self.lock:
            running = self.active == job and self.process.poll() is None
        ready = (folder / 'validation.json').is_file() and (folder / 'short.mp4').is_file()
        log = folder / 'studio.log'
        output = ''
        if log.is_file():
            with log.open('rb') as stream:
                stream.seek(max(0, log.stat().st_size - 5000))
                output = stream.read().decode(errors='replace')
        content = state.get('content') or {}
        metadata, metadata_error = None, None
        if content:
            try:
                metadata = prepare_upload_snippet(content)
            except ValueError as exc:
                metadata_error = str(exc)
        return {'job': job, 'running': running, 'ready': ready, 'script': content.get('script'),
                'metadata': metadata, 'metadata_error': metadata_error,
                'thumbnail_text': content.get('thumbnail_phrase') or content.get('title'),
                'stage': ('Preview' if ready else 'Render' if state.get('audio_done') else
                          'Narration' if state.get('content') else 'Script'), 'log': output}

    def setup(self):
        from mavis.ffmpeg_utils import ffmpeg_path, ffprobe_path
        from mavis.local_voice import BASE, CODEC, DESIGN, ENGINE, MODELS, profile
        from mavis.animation_guard import verify_approved_animation

        def check(fn, ok):
            try:
                return fn() or ok
            except Exception as exc:
                return str(exc)

        def voice():
            settings = profile()
            from mavis.platform_support import voice_binary
            binary = voice_binary()
            paths = [binary, MODELS / BASE, MODELS / CODEC]
            if settings.get('reference_wav'):
                paths.append(self.root / Path(settings['reference_wav']).expanduser())
            else:
                paths.append(MODELS / DESIGN)
            for path in paths:
                if not path.is_file():
                    return f'Missing {path}'
            return 'Ready' if os.access(binary, os.X_OK) else f'Cannot execute {binary}'

        def writer():
            try:
                with build_opener(ProxyHandler({})).open('http://127.0.0.1:11434/api/tags', timeout=2) as response:
                    models = json.load(response).get('models', [])
            except OSError:
                return 'Start Ollama to generate a script, or supply your own.'
            return ('Ready' if any(model.get('name') == 'qwen3:4b' for model in models)
                    else 'Install qwen3:4b in Ollama, or supply your own script.')

        def license_summary():
            payload = require_activation(self.root)
            kind = payload.get('license_type', 'perpetual').capitalize()
            return f"{kind} single-machine ({payload.get('license_id', 'active')})"

        return {'Workspace': str(self.root), 'License': check(license_summary, 'Active'),
                'FFmpeg': check(ffmpeg_path, 'Ready'),
                'FFprobe': check(ffprobe_path, 'Ready'), 'Local Qwen writer': check(writer, 'Ready'),
                'Local narration': check(voice, 'Ready'),
                'Animation': check(verify_approved_animation, 'Ready')}



def _lan_token(root):
    path = Path(root) / '.lan-pair-token'
    if path.is_file():
        token = path.read_text(encoding='ascii').strip()
        if len(token) >= 24:
            return token
    token = secrets.token_urlsafe(24)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name('.lan-pair-token.tmp')
    try:
        with tmp.open('w', encoding='ascii') as handle:
            os.chmod(tmp, 0o600)
            handle.write(token + '\n')
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)
    return token


def serve(studio, port, *, lan_pair=False, bind_host='127.0.0.1', pair_token=None):
    key = (pair_token or _lan_token(studio.root)) if lan_pair else secrets.token_urlsafe(32)
    listen_host = '0.0.0.0' if lan_pair and bind_host == '127.0.0.1' else bind_host

    class Handler(BaseHTTPRequestHandler):
        def _is_loopback_client(self):
            return (self.client_address[0] or '') in ('127.0.0.1', '::1')

        def _has_token(self):
            return hmac.compare_digest(self.headers.get('X-Studio-Token', ''), key)

        def valid_host(self):
            host = self.headers.get('Host', '')
            if not lan_pair:
                return host == f'127.0.0.1:{self.server.server_port}'
            return bool(host) and (self._is_loopback_client() or self._has_token())

        def _send_cors(self):
            if not lan_pair:
                return
            origin = self.headers.get('Origin', '')
            if origin.startswith(('app://', 'http://127.0.0.1', 'http://localhost')):
                self.send_header('Access-Control-Allow-Origin', origin)
                self.send_header('Vary', 'Origin')
                self.send_header('Access-Control-Allow-Headers', 'Content-Type, X-Studio-Token')
                self.send_header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')

        def do_OPTIONS(self):
            if not lan_pair:
                return self.send_error(403)
            self.send_response(204)
            self._send_cors()
            self.send_header('Content-Length', '0')
            self.end_headers()

        def respond(self, status, content, mime):
            self.send_response(status)
            self.send_header('Content-Type', mime)
            self.send_header('Content-Length', str(len(content)))
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Cache-Control', 'no-store')
            self._send_cors()
            self.end_headers()
            self.wfile.write(content)

        def json(self, status, data):
            self.respond(status, json.dumps(data).encode(), 'application/json')

        def do_GET(self):
            if not self.valid_host():
                return self.send_error(403)
            path = urlsplit(self.path).path
            if path == '/manifest.webmanifest':
                manifest_file = SOURCE / 'packaging' / 'chromeos' / 'manifest.webmanifest'
                if manifest_file.is_file():
                    return self.respond(200, manifest_file.read_bytes(), 'application/manifest+json')
                fallback = json.dumps({
                    'name': 'MAVIS Control Room',
                    'short_name': 'MAVIS',
                    'start_url': '/',
                    'display': 'standalone',
                    'background_color': '#c90823',
                    'theme_color': '#c90823',
                    'icons': [{'src': '/icon.png', 'sizes': '512x512', 'type': 'image/png'}],
                }).encode('utf-8')
                return self.respond(200, fallback, 'application/manifest+json')
            if path == '/icon.png':
                icon_file = SOURCE / 'packaging' / 'icon.png'
                if icon_file.is_file():
                    return self.respond(200, icon_file.read_bytes(), 'image/png')
                return self.send_error(404)
            if path == '/':
                if lan_pair and not self._is_loopback_client():
                    return self.json(200, {'service': 'MAVIS', 'mode': 'lan-pair'})
                try:
                    require_activation(studio.root)
                except ActivationRequired as exc:
                    try:
                        page = render_activation_page(
                            machine_code(),
                            key,
                            status={'code': getattr(exc, 'code', 'missing'), 'reason': str(exc)},
                        )
                        return self.respond(200, page.encode(), 'text/html; charset=utf-8')
                    except ActivationRequired as hw_exc:
                        return self.json(503, {'error': str(hw_exc)})
                page = (SOURCE / 'studio.html').read_text().replace('__STUDIO_TOKEN__', key)
                return self.respond(200, page.encode(), 'text/html; charset=utf-8')
            try:
                license_payload = require_activation(studio.root)
            except ActivationRequired as exc:
                return self.json(403, {'error': str(exc), 'code': getattr(exc, 'code', 'invalid')})
            if path == '/license':
                device = license_payload.get('device', '')
                return self.json(200, {
                    'active': True,
                    'license_type': license_payload.get('license_type', 'perpetual'),
                    'license_id': license_payload.get('license_id', ''),
                    'customer': license_payload.get('customer', ''),
                    'order_ref': license_payload.get('order_ref', ''),
                    'issued_at': license_payload.get('issued_at', ''),
                    'device_short': (device[:12] + '…' + device[-8:]) if len(device) == 64 else '',
                })
            if path == '/overview':
                from mavis.production_status import overview
                try:
                    return self.json(200, overview(studio.root))
                except (ValueError, OSError, KeyError) as exc:
                    return self.json(400, {'error': str(exc)})
            if path == '/setup':
                return self.json(200, studio.setup())
            match = re.fullmatch(r'/(status|video)/(studio-[a-f0-9]{16})', path)
            if not match:
                return self.send_error(404)
            mode, job = match.groups()
            try:
                state = studio.status(job)
                if mode == 'status':
                    return self.json(200, state)
                if state['ready']:
                    with (studio.folder(job) / 'short.mp4').open('rb') as video:
                        self.send_response(200)
                        self.send_header('Content-Type', 'video/mp4')
                        self.send_header('Content-Length', str(os.fstat(video.fileno()).st_size))
                        self.end_headers()
                        shutil.copyfileobj(video, self.wfile)
                    return
            except ValueError:
                pass
            self.send_error(404)

        def do_POST(self):
            if (not self.valid_host()
                    or self.path not in ('/jobs', '/activation', '/activation/appeal', '/schedule')
                    or not hmac.compare_digest(self.headers.get('X-Studio-Token', ''), key)):
                return self.send_error(403)
            try:
                if self.path in ('/jobs', '/schedule'):
                    require_activation(studio.root)
                size = int(self.headers.get('Content-Length', 0))
                if not 0 < size <= 100_000:
                    raise ValueError('Invalid job size.')
                data = json.loads(self.rfile.read(size))
                if self.path == '/schedule':
                    if not isinstance(data, dict) or set(data) != {'videos_per_day'}:
                        raise ValueError('Expected videos_per_day only.')
                    count = data['videos_per_day']
                    if type(count) is not int or not 1 <= count <= 5:
                        raise ValueError('Choose a whole number from 1 to 5.')
                    from run_mavis import config
                    cfg = config(studio.root)
                    cfg['videos_per_day'] = count
                    atomic_json(studio.root / 'mavis.json', cfg)
                    return self.json(200, {'videos_per_day': count})
                if self.path == '/activation':
                    if not isinstance(data, dict) or set(data) != {'license'}:
                        raise ValueError('Expected a signed activation.')
                    payload = install_activation(studio.root, data['license'])
                    return self.json(200, {
                        'active': True,
                        'license_type': payload.get('license_type', 'perpetual'),
                        'license_id': payload.get('license_id', ''),
                    })
                if self.path == '/activation/appeal':
                    if not isinstance(data, dict) or not set(data).issubset({'email', 'note'}):
                        raise ValueError('Expected email and optional note.')
                    return self.json(200, submit_appeal(studio.root, data.get('email', ''), data.get('note', '')))
                if not isinstance(data, dict):
                    raise ValueError('Invalid job.')
                return self.json(200, {'job': studio.start(data)})
            except ActivationRequired as exc:
                self.json(403, {'error': str(exc)})
            except (ValueError, TypeError, OSError) as exc:
                self.json(400, {'error': str(exc)})

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer((listen_host, port), Handler)
    server.studio_token = key
    return server


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--no-browser', action='store_true')
    parser.add_argument('--lan-pair', action='store_true',
                        help='Allow paired LAN companion clients (such as KaiOS) using X-Studio-Token.')
    args = parser.parse_args()
    from run_mavis import ROOT, boot
    boot()
    lan_mode = args.lan_pair or os.environ.get('MAVIS_LAN_PAIR') == '1'
    with serve(Studio(ROOT), args.port, lan_pair=lan_mode) as server:
        url = f'http://127.0.0.1:{server.server_port}'
        print(url, flush=True)
        if lan_mode:
            print(f'LAN companion pairing enabled on port {server.server_port}', flush=True)
            print(f'Pairing token: {server.studio_token}', flush=True)
        if not args.no_browser:
            webbrowser.open(url)
        server.serve_forever()


if __name__ == '__main__':
    main()
