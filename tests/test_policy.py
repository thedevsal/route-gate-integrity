import json
import threading
import urllib.error
import urllib.request

import pytest

from routegate.policy import PolicyError, RouteGate, parse_policy
from routegate.server import GatedApp

POLICY = """
# comment
POST /api/login    public  -              no
POST /api/approve  session owner,manager  yes   # trailing comment
POST /api/salary   session owner          yes
POST /api/ping     session -              no
"""
OWNER, MANAGER = frozenset({"owner"}), frozenset({"manager"})


@pytest.fixture
def gate():
    return RouteGate(parse_policy(POLICY))


def test_parse(gate):
    r = gate.rules["/api/approve"]
    assert (r.auth, r.roles, r.csrf) == ("session", frozenset({"owner", "manager"}), True)
    assert gate.rules["/api/ping"].roles == frozenset()
    assert len(gate.rules) == 4


@pytest.mark.parametrize("line,msg", [
    ("POST /a session owner", "5 columns"),
    ("GET /a session owner yes", "only POST"),
    ("POST a session owner yes", "start with /"),
    ("POST /a token owner yes", "public or session"),
    ("POST /a public owner no", "cannot require roles"),
    ("POST /a session owner maybe", "yes or no"),
    ("POST /a session - no\nPOST /a session - yes", "declared twice"),
])
def test_parse_errors(line, msg):
    with pytest.raises(PolicyError, match=msg):
        parse_policy(line)


@pytest.mark.parametrize("method,path,roles,csrf,expected", [
    ("POST", "/api/undeclared", OWNER, True, (False, 403, "undeclared POST route")),
    ("POST", "/api/login", None, False, (True, 200, "declared and allowed")),
    ("POST", "/api/approve", None, True, (False, 401, "session required")),
    ("POST", "/api/salary", MANAGER, True, (False, 403, "role not allowed")),
    ("POST", "/api/approve", MANAGER, False, (False, 403, "missing or wrong CSRF token")),
    ("POST", "/api/approve", MANAGER, True, (True, 200, "declared and allowed")),
    ("POST", "/api/ping", frozenset(), False, (True, 200, "declared and allowed")),
    ("POST", "/api/ping", None, False, (False, 401, "session required")),
    ("GET", "/anything", None, False, (True, 200, "not a POST")),
])
def test_gate_decisions(gate, method, path, roles, csrf, expected):
    d = gate.check(method, path, roles, csrf)
    assert (d.allowed, d.status, d.reason) == expected


def test_unreadable_or_invalid_policy_refuses_every_post(tmp_path):
    for gate in (RouteGate.from_file(tmp_path / "missing.conf"),
                 RouteGate.from_file(_write(tmp_path / "bad.conf", "POST /a nonsense"))):
        assert gate.policy_error
        assert gate.check("POST", "/api/login", None, False).status == 403
        assert not gate.startup_report(["/api/login"]).ok


def _write(path, text):
    path.write_text(text)
    return path


def test_startup_report_counts(gate):
    rep = gate.startup_report(["/api/login", "/api/approve", "/api/salary", "/api/debug"])
    assert (rep.registered, rep.declared, rep.undeclared, rep.stale) == (4, 4, ["/api/debug"], ["/api/ping"])
    assert not rep.ok
    assert rep.lines()[0] == ("route gate: 4 POST routes registered, 4 declared in policy, "
                              "1 undeclared, 1 stale")
    assert gate.startup_report(["/api/login", "/api/approve", "/api/salary", "/api/ping"]).ok


def _post(base, path, body, cookie="", csrf=""):
    headers = {"Content-Type": "application/json", "Cookie": cookie, "X-CSRF-Token": csrf}
    req = urllib.request.Request(base + path, json.dumps(body).encode(), headers, method="POST")
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read()), r.headers.get("Set-Cookie", "")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read()), ""


def test_server_refuses_undeclared_handler_and_enforces_csrf(gate):
    app = GatedApp(gate, {"ana": OWNER})

    @app.route("POST", "/api/login")
    def login(app, user, body):
        sid, csrf = app.new_session(body["user"])
        return 200, {"csrf": csrf}, [("Set-Cookie", f"sid={sid}")]

    @app.route("POST", "/api/approve")
    def approve(app, user, body):
        return 200, {"by": user}, []

    @app.route("POST", "/api/debug")
    def debug(app, user, body):
        raise AssertionError("an undeclared handler must never run")

    server = app.make_server()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        _, body, cookie = _post(base, "/api/login", {"user": "ana"})
        cookie = cookie.split(";")[0]
        assert _post(base, "/api/debug", {}, cookie, body["csrf"])[:2] == (403, {"error": "undeclared POST route"})
        assert _post(base, "/api/approve", {}, cookie, "wrong")[0] == 403
        assert _post(base, "/api/approve", {}, "sid=forged", body["csrf"])[0] == 401
        assert _post(base, "/api/approve", {}, cookie, body["csrf"])[:2] == (200, {"by": "ana"})
    finally:
        server.shutdown()
        server.server_close()
