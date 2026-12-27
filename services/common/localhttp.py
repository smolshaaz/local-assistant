"""Stdlib-only loopback JSON HTTP helpers shared by the model services.

Security model: bind 127.0.0.1 only, require the per-install bearer token,
reject any browser Origin and any Host that is not loopback, no CORS headers.
"""

import hmac
import json
import os
import secrets
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOKEN_FILE = ROOT / "var" / "secrets" / "token"
MAX_BODY = 256 * 1024
ALLOWED_HOSTS = {"127.0.0.1", "localhost"}


def load_token() -> str:
    """Read (or create on first run) the per-install token. Never logged."""
    if not TOKEN_FILE.exists():
        TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
        os.chmod(TOKEN_FILE.parent, 0o700)
        fd = os.open(TOKEN_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(secrets.token_urlsafe(32))
    return TOKEN_FILE.read_text().strip()


class HttpError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


class JsonHandler(BaseHTTPRequestHandler):
    """Subclasses set `routes = {("POST", "/path"): method_name}`."""

    routes: dict = {}
    token: str = ""
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):  # keep request bodies out of logs
        sys.stderr.write("%s %s\n" % (self.command, self.path.split("?")[0]))

    def _authorized(self) -> bool:
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
        if host not in ALLOWED_HOSTS:
            return False
        if self.headers.get("Origin"):  # browsers always send Origin on cross-site POST
            return False
        got = self.headers.get("Authorization", "")
        return hmac.compare_digest(got, "Bearer " + self.token)

    def send_json(self, status: int, payload) -> None:
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def read_json(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY:
            raise HttpError(413, "request too large")
        raw = self.rfile.read(length) if length else b"{}"
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            raise HttpError(400, "invalid json")

    def _dispatch(self):
        if not self._authorized():
            return self.send_json(403, {"error": "forbidden"})
        name = self.routes.get((self.command, self.path.split("?")[0]))
        if not name:
            return self.send_json(404, {"error": "not found"})
        try:
            getattr(self, name)()
        except HttpError as e:
            self.send_json(e.status, {"error": str(e)})
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:  # report, never crash the model process
            self.send_json(500, {"error": type(e).__name__ + ": " + str(e)[:300]})

    do_GET = _dispatch
    do_POST = _dispatch


def serve(handler_cls, port: int) -> None:
    handler_cls.token = load_token()
    server = ThreadingHTTPServer(("127.0.0.1", port), handler_cls)
    server.daemon_threads = True
    sys.stderr.write(f"listening on 127.0.0.1:{port}\n")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
