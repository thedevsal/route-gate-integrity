"""Start the demo app behind the route gate, try the routes, then tamper with the deployed files."""

import importlib.util
import json
import shutil
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from routegate import integrity  # noqa: E402


def load_app(root: Path):
    spec = importlib.util.spec_from_file_location("demo_app", root / "app.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.build_app(root / "route_policy.conf")


def request(base, method, path, body=None, cookie="", csrf=""):
    headers = {"Content-Type": "application/json"}
    if cookie:
        headers["Cookie"] = cookie
    if csrf:
        headers["X-CSRF-Token"] = csrf
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(base + path, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read()), r.headers.get("Set-Cookie", "")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read()), ""


def main():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "app"
        shutil.copytree(REPO / "demo" / "app", root)
        print("== startup")
        app = load_app(root)
        for line in app.startup():
            print(line)
        server = app.make_server()
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{server.server_address[1]}"
        try:
            print("== requests")

            def show(label, *args, **kw):
                status, body, _ = request(base, *args, **kw)
                print(f"  {status}  {label}: {body}")

            _, ana, cookie = request(base, "POST", "/api/login", {"user": "ana"})
            ana_cookie = cookie.split(";")[0]
            _, beto, cookie = request(base, "POST", "/api/login", {"user": "beto"})
            beto_cookie = cookie.split(";")[0]
            show("GET health (GET is not gated)", "GET", "/api/health")
            show("owner calls the undeclared debug route", "POST", "/api/debug/reset", {},
                 cookie=ana_cookie, csrf=ana["csrf"])
            show("approve without a session", "POST", "/api/timesheets/approve", {"timesheet_id": "T1"})
            show("manager changes a salary", "POST", "/api/salary/change", {"employee_id": "E1"},
                 cookie=beto_cookie, csrf=beto["csrf"])
            show("manager approves without CSRF token", "POST", "/api/timesheets/approve", {"timesheet_id": "T1"},
                 cookie=beto_cookie)
            show("manager approves with ana's CSRF token", "POST", "/api/timesheets/approve", {"timesheet_id": "T1"},
                 cookie=beto_cookie, csrf=ana["csrf"])
            show("manager approves", "POST", "/api/timesheets/approve", {"timesheet_id": "T1"},
                 cookie=beto_cookie, csrf=beto["csrf"])
        finally:
            server.shutdown()
            server.server_close()

        print("== policy file deleted: the gate closes, it does not open")
        (root / "route_policy.conf").rename(root / "route_policy.conf.bak")
        for line in load_app(root).startup():
            print(line.replace(str(root), "<app>"))
        (root / "route_policy.conf.bak").rename(root / "route_policy.conf")

        print("== integrity manifest")
        pins = integrity.load_pins(root / "integrity.pins")
        manifest = integrity.build(root, pins)
        print(f"  built: {len(manifest['files'])} files, pins {pins}")
        for line in integrity.check(root, manifest).lines():
            print(line)
        print("== after a hand hot-fix, a deleted page and a stray file")
        with (root / "app.py").open("a") as f:
            f.write("# quick fix\n")
        (root / "static" / "index.html").unlink()
        (root / "tools.py").write_text("print('left behind')\n")
        for line in integrity.check(root, manifest).lines():
            print(line)
        print("== rebuilding the manifest without changing the pins")
        try:
            integrity.build(root, pins)
        except integrity.PinMismatch as e:
            print(f"  refused: {e}")


if __name__ == "__main__":
    main()
