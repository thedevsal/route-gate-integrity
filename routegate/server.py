"""A small `http.server` app with the route gate in front of every handler.

Sessions are a cookie; each session has its own CSRF token, sent back in `X-CSRF-Token`.
The gate runs before the handler is looked up, so a handler that exists but was never declared
is still refused.
"""

import hmac
import json
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .policy import RouteGate


class GatedApp:
    def __init__(self, gate: RouteGate, users: dict[str, frozenset[str]]):
        self.gate = gate
        self.users = users
        self.routes: dict[tuple[str, str], object] = {}
        self.sessions: dict[str, tuple[str, str]] = {}  # session id -> (user, csrf token)

    def route(self, method: str, path: str):
        def deco(fn):
            self.routes[(method, path)] = fn
            return fn
        return deco

    def post_paths(self) -> list[str]:
        return [p for m, p in self.routes if m == "POST"]

    def new_session(self, user: str) -> tuple[str, str]:
        sid, csrf = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
        self.sessions[sid] = (user, csrf)
        return sid, csrf

    def startup(self) -> list[str]:
        return self.gate.startup_report(self.post_paths()).lines()

    def make_server(self, port: int = 0) -> ThreadingHTTPServer:
        app = self

        class Handler(BaseHTTPRequestHandler):
            def _session(self):
                cookie = self.headers.get("Cookie", "")
                sid = next((c.split("=", 1)[1] for c in cookie.split("; ") if c.startswith("sid=")), "")
                return app.sessions.get(sid)

            def _send(self, status, body, headers=()):
                data = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                for k, v in headers:
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(data)

            def _handle(self, method):
                path = self.path.split("?", 1)[0]
                session = self._session()
                roles = app.users.get(session[0]) if session else None
                sent = self.headers.get("X-CSRF-Token", "")
                csrf_ok = bool(session) and hmac.compare_digest(sent, session[1])
                decision = app.gate.check(method, path, roles, csrf_ok)
                if not decision.allowed:
                    return self._send(decision.status, {"error": decision.reason})
                handler = app.routes.get((method, path))
                if handler is None:
                    return self._send(404, {"error": "not found"})
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length) or b"{}") if method == "POST" else {}
                status, out, headers = handler(app, session[0] if session else None, body)
                self._send(status, out, headers)

            def do_GET(self):
                self._handle("GET")

            def do_POST(self):
                self._handle("POST")

            def log_message(self, *args):
                pass

        return ThreadingHTTPServer(("127.0.0.1", port), Handler)
