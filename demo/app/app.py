"""Fictional timesheet service used by the demo. One POST route is left undeclared on purpose."""

from pathlib import Path

from routegate.policy import RouteGate
from routegate.server import GatedApp

USERS = {"ana": frozenset({"owner"}), "beto": frozenset({"manager"})}


def build_app(policy_path: Path) -> GatedApp:
    app = GatedApp(RouteGate.from_file(policy_path), USERS)

    @app.route("GET", "/api/health")
    def health(app, user, body):
        return 200, {"status": "ok"}, []

    @app.route("POST", "/api/login")
    def login(app, user, body):
        name = body.get("user")
        if name not in app.users:
            return 401, {"error": "unknown user"}, []
        sid, csrf = app.new_session(name)
        return 200, {"csrf": csrf}, [("Set-Cookie", f"sid={sid}; HttpOnly; SameSite=Strict")]

    @app.route("POST", "/api/timesheets/approve")
    def approve(app, user, body):
        return 200, {"approved": body.get("timesheet_id"), "by": user}, []

    @app.route("POST", "/api/salary/change")
    def salary(app, user, body):
        return 200, {"changed": body.get("employee_id"), "by": user}, []

    @app.route("POST", "/api/debug/reset")  # added during debugging, never declared
    def debug_reset(app, user, body):
        return 200, {"reset": True}, []

    return app
