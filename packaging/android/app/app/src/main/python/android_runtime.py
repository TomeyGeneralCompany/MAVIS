"""Embedded Chaquopy runtime for MAVIS on Android and ChromeOS (ARC++).

Runs two loopback-only HTTP servers in-process:
1. MAVIS Control Room (local_studio.serve) on http://127.0.0.1:8765
2. Ollama-compatible bridge on http://127.0.0.1:11434 that proxies MAVIS's
   /api/chat and /api/generate calls either to the bundled on-device
   llama-server (http://127.0.0.1:18080/v1/chat/completions) or to an
   optional user-configured LAN Ollama endpoint.
"""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import sys
import threading
import urllib.error
import urllib.request

_HERE = Path(__file__).resolve().parent
_APP_ROOT = _HERE / "mavis_app"
if _APP_ROOT.is_dir() and str(_APP_ROOT) not in sys.path:
    sys.path.insert(0, str(_APP_ROOT))

_LOCK = threading.Lock()
_STUDIO_SERVER = None
_STUDIO_THREAD = None
_STUDIO_URL = ""
_BRIDGE_SERVER = None
_BRIDGE_THREAD = None
_UPSTREAM_MODE = "llama_cpp"
_UPSTREAM_URL = "http://127.0.0.1:18080"


def _configure_env(workspace_dir: str, voice_dir: str, native_lib_dir: str, android_id: str):
    ws = Path(workspace_dir)
    ws.mkdir(parents=True, exist_ok=True)
    vd = Path(voice_dir)
    vd.mkdir(parents=True, exist_ok=True)

    os.environ["PYTHONUTF8"] = "1"
    os.environ["TUBE_WORKSPACE"] = str(ws)
    os.environ["VOICE_ENGINE_DIR"] = str(vd)
    os.environ.setdefault("X264_PRESET", "ultrafast")
    os.environ.setdefault("FFMPEG_THREADS", "2")
    if android_id:
        os.environ["MAVIS_ANDROID_ID"] = android_id.strip().lower()

    if native_lib_dir:
        lib = Path(native_lib_dir)
        ffmpeg = lib / "libffmpeg.so"
        ffprobe = lib / "libffprobe.so"
        qwen_tts = lib / "libqwen_tts.so"
        if ffmpeg.is_file():
            os.environ["FFMPEG_PATH"] = str(ffmpeg)
        if ffprobe.is_file():
            os.environ["FFPROBE_PATH"] = str(ffprobe)
        if qwen_tts.is_file():
            os.environ["MAVIS_VOICE_BINARY"] = str(qwen_tts)

    from mavis.platform_support import load_env_file
    load_env_file(ws / ".env")


def set_ai_upstream(mode: str, url: str = ""):
    """Switch the local 11434 Ollama bridge between on-device llama-server and LAN Ollama."""
    global _UPSTREAM_MODE, _UPSTREAM_URL
    clean_mode = (mode or "llama_cpp").strip().lower()
    if clean_mode not in ("llama_cpp", "ollama"):
        clean_mode = "llama_cpp"
    _UPSTREAM_MODE = clean_mode
    if url:
        _UPSTREAM_URL = url.strip().rstrip("/")
    elif clean_mode == "llama_cpp":
        _UPSTREAM_URL = "http://127.0.0.1:18080"


def _http_json(url: str, payload: dict | None = None, timeout: int = 1800):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers, method="POST" if data is not None else "GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))


def _make_ollama_bridge_handler():
    class OllamaBridgeHandler(BaseHTTPRequestHandler):
        def _send_json(self, status: int, body: dict):
            raw = json.dumps(body).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            if self.path == "/api/version":
                return self._send_json(200, {"version": "0.5.0-mavis-android-bridge"})
            if self.path == "/api/tags":
                if _UPSTREAM_MODE == "ollama":
                    try:
                        status, data = _http_json(f"{_UPSTREAM_URL}/api/tags", timeout=5)
                        return self._send_json(status, data)
                    except Exception as exc:
                        return self._send_json(502, {"error": f"LAN Ollama unreachable: {exc}"})
                # Check if on-device llama-server is alive
                try:
                    _http_json(f"{_UPSTREAM_URL}/health", timeout=2)
                    return self._send_json(200, {
                        "models": [{"name": "qwen3:4b", "model": "qwen3:4b", "details": {"family": "llama.cpp"}}]
                    })
                except Exception:
                    return self._send_json(200, {"models": []})
            self.send_error(404)

        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0") or 0)
            if length < 0 or length > 4_000_000:
                return self._send_json(400, {"error": "Payload size out of bounds"})
            try:
                body = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
            except Exception as exc:
                return self._send_json(400, {"error": f"Invalid JSON: {exc}"})

            # Handle MAVIS memory-unload ping cleanly
            if self.path == "/api/generate" and body.get("keep_alive") == 0 and not body.get("prompt"):
                return self._send_json(200, {"done": True})

            if _UPSTREAM_MODE == "ollama":
                try:
                    status, data = _http_json(f"{_UPSTREAM_URL}{self.path}", body, timeout=1800)
                    return self._send_json(status, data)
                except urllib.error.HTTPError as exc:
                    return self._send_json(exc.code, {"error": exc.read().decode("utf-8", errors="replace")})
                except Exception as exc:
                    return self._send_json(502, {"error": f"LAN Ollama error: {exc}"})

            # Translate Ollama /api/chat or /api/generate -> llama-server /v1/chat/completions
            if self.path == "/api/chat":
                messages = body.get("messages") or []
                options = body.get("options") or {}
                req_payload = {
                    "model": body.get("model", "qwen3:4b"),
                    "messages": messages,
                    "stream": False,
                    "temperature": options.get("temperature", 0.7),
                    "max_tokens": options.get("num_predict", 2048),
                }
                try:
                    _, resp = _http_json(f"{_UPSTREAM_URL}/v1/chat/completions", req_payload, timeout=1800)
                    content = (
                        resp.get("choices", [{}])[0]
                        .get("message", {})
                        .get("content", "")
                    )
                    return self._send_json(200, {
                        "model": body.get("model", "qwen3:4b"),
                        "message": {"role": "assistant", "content": content},
                        "done": True,
                    })
                except Exception as exc:
                    return self._send_json(503, {"error": f"On-device llama-server unavailable: {exc}"})

            if self.path == "/api/generate":
                prompt = body.get("prompt", "")
                req_payload = {
                    "model": body.get("model", "qwen3:4b"),
                    "messages": [{"role": "user", "content": prompt}],
                    "stream": False,
                }
                try:
                    _, resp = _http_json(f"{_UPSTREAM_URL}/v1/chat/completions", req_payload, timeout=1800)
                    content = (
                        resp.get("choices", [{}])[0]
                        .get("message", {})
                        .get("content", "")
                    )
                    return self._send_json(200, {
                        "model": body.get("model", "qwen3:4b"),
                        "response": content,
                        "done": True,
                    })
                except Exception as exc:
                    return self._send_json(503, {"error": f"On-device llama-server unavailable: {exc}"})

            self.send_error(404)

        def log_message(self, *_):
            pass

    return OllamaBridgeHandler


def _ensure_bridge():
    global _BRIDGE_SERVER, _BRIDGE_THREAD
    if _BRIDGE_SERVER is not None:
        return
    try:
        server = ThreadingHTTPServer(("127.0.0.1", 11434), _make_ollama_bridge_handler())
        thread = threading.Thread(target=server.serve_forever, name="mavis-ollama-bridge", daemon=True)
        thread.start()
        _BRIDGE_SERVER = server
        _BRIDGE_THREAD = thread
    except OSError:
        # Another local Ollama server (e.g. Termux) is already bound to 127.0.0.1:11434.
        pass


def start_server(
    workspace_dir: str,
    voice_dir: str,
    native_lib_dir: str = "",
    android_id: str = "",
    port: int = 8765,
) -> str:
    """Start the embedded MAVIS studio server and local AI bridge; returns loopback URL."""
    global _STUDIO_SERVER, _STUDIO_THREAD, _STUDIO_URL
    with _LOCK:
        _configure_env(workspace_dir, voice_dir, native_lib_dir, android_id)
        _ensure_bridge()
        if _STUDIO_SERVER is not None and _STUDIO_URL:
            return _STUDIO_URL

        import local_studio
        import run_mavis

        run_mavis.boot()
        ws = Path(workspace_dir)
        try:
            server = local_studio.serve(local_studio.Studio(ws), port)
        except OSError:
            server = local_studio.serve(local_studio.Studio(ws), 0)

        thread = threading.Thread(target=server.serve_forever, name="mavis-studio", daemon=True)
        thread.start()
        _STUDIO_SERVER = server
        _STUDIO_THREAD = thread
        _STUDIO_URL = f"http://127.0.0.1:{server.server_port}"
        return _STUDIO_URL


def server_url() -> str:
    return _STUDIO_URL


def stop_server():
    global _STUDIO_SERVER, _STUDIO_THREAD, _STUDIO_URL, _BRIDGE_SERVER, _BRIDGE_THREAD
    with _LOCK:
        if _STUDIO_SERVER is not None:
            try:
                _STUDIO_SERVER.shutdown()
                _STUDIO_SERVER.server_close()
            finally:
                _STUDIO_SERVER = None
                _STUDIO_THREAD = None
                _STUDIO_URL = ""
        if _BRIDGE_SERVER is not None:
            try:
                _BRIDGE_SERVER.shutdown()
                _BRIDGE_SERVER.server_close()
            finally:
                _BRIDGE_SERVER = None
                _BRIDGE_THREAD = None


def get_machine_code(workspace_dir: str, voice_dir: str, native_lib_dir: str = "", android_id: str = "") -> str:
    _configure_env(workspace_dir, voice_dir, native_lib_dir, android_id)
    from mavis.activation import machine_code
    return machine_code()


def run_scheduled_tick(workspace_dir: str, voice_dir: str, native_lib_dir: str = "", android_id: str = "") -> str:
    _configure_env(workspace_dir, voice_dir, native_lib_dir, android_id)
    _ensure_bridge()
    import run_mavis
    prev = list(sys.argv)
    try:
        sys.argv = ["run_mavis.py", "tick"]
        run_mavis.main()
        return "ok"
    except SystemExit as exc:
        return f"exit:{exc.code}"
    finally:
        sys.argv = prev
