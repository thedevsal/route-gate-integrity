"""Route gate: every POST route must be declared in a policy file, or it is refused.

Policy file, one route per line (`#` starts a comment):

    POST  /api/login               public   -              no
    POST  /api/timesheets/approve  session  owner,manager  yes

Columns: method (POST only), path, auth (`public` or `session`), roles (`-` for any, or a
comma list), csrf (`yes` or `no`).
"""

from dataclasses import dataclass
from pathlib import Path


class PolicyError(Exception):
    pass


@dataclass(frozen=True)
class Rule:
    path: str
    auth: str
    roles: frozenset[str]
    csrf: bool


@dataclass(frozen=True)
class Decision:
    allowed: bool
    status: int
    reason: str


@dataclass(frozen=True)
class StartupReport:
    registered: int
    declared: int
    undeclared: list[str]
    stale: list[str]
    policy_error: str = ""

    @property
    def ok(self) -> bool:
        return not self.undeclared and not self.policy_error

    def lines(self) -> list[str]:
        out = [f"route gate: {self.registered} POST routes registered, {self.declared} declared in policy, "
               f"{len(self.undeclared)} undeclared, {len(self.stale)} stale"]
        if self.policy_error:
            out.append(f"  policy unreadable, every POST is refused: {self.policy_error}")
        out += [f"  undeclared (refused with 403): {p}" for p in self.undeclared]
        out += [f"  stale (declared, no such route): {p}" for p in self.stale]
        out.append("route gate: OK" if self.ok else "route gate: FAIL")
        return out


def parse_policy(text: str) -> dict[str, Rule]:
    rules: dict[str, Rule] = {}
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        cols = line.split()
        if len(cols) != 5:
            raise PolicyError(f"line {n}: want 5 columns (method path auth roles csrf), got {len(cols)}")
        method, path, auth, roles, csrf = cols
        if method != "POST":
            raise PolicyError(f"line {n}: only POST routes are declared here, got {method}")
        if not path.startswith("/"):
            raise PolicyError(f"line {n}: path must start with /")
        if auth not in ("public", "session"):
            raise PolicyError(f"line {n}: auth must be public or session")
        if auth == "public" and roles != "-":
            raise PolicyError(f"line {n}: a public route cannot require roles")
        if csrf not in ("yes", "no"):
            raise PolicyError(f"line {n}: csrf must be yes or no")
        if path in rules:
            raise PolicyError(f"line {n}: {path} declared twice")
        role_set = frozenset() if roles == "-" else frozenset(r for r in roles.split(",") if r)
        rules[path] = Rule(path, auth, role_set, csrf == "yes")
    return rules


class RouteGate:
    def __init__(self, rules: dict[str, Rule], policy_error: str = ""):
        self.rules = rules
        self.policy_error = policy_error

    @classmethod
    def from_file(cls, path: Path) -> "RouteGate":
        """An unreadable or invalid policy gives a gate that refuses every POST, never one that allows all."""
        try:
            return cls(parse_policy(Path(path).read_text(encoding="utf-8")))
        except (OSError, UnicodeDecodeError, PolicyError) as e:
            return cls({}, policy_error=str(e))

    def check(self, method: str, path: str, roles: frozenset[str] | None, csrf_ok: bool) -> Decision:
        """`roles` is None when there is no valid session."""
        if method != "POST":
            return Decision(True, 200, "not a POST")
        rule = self.rules.get(path)
        if rule is None:
            return Decision(False, 403, "undeclared POST route")
        if rule.auth == "session" and roles is None:
            return Decision(False, 401, "session required")
        if rule.roles and not (roles or frozenset()) & rule.roles:
            return Decision(False, 403, "role not allowed")
        if rule.csrf and not csrf_ok:
            return Decision(False, 403, "missing or wrong CSRF token")
        return Decision(True, 200, "declared and allowed")

    def startup_report(self, registered_post_paths) -> StartupReport:
        registered = set(registered_post_paths)
        return StartupReport(len(registered), len(self.rules), sorted(registered - set(self.rules)),
                             sorted(set(self.rules) - registered), self.policy_error)
