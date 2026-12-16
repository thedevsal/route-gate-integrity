# route-gate-integrity

[![ci](https://github.com/thedevsal/route-gate-integrity/actions/workflows/ci.yml/badge.svg)](https://github.com/thedevsal/route-gate-integrity/actions/workflows/ci.yml)

Two fail-closed safety nets for a Python web server, a POST route gate and a file integrity
manifest, for teams who need to know the server runs exactly what was reviewed.

## Why it matters

Routes get added without anyone writing down who may call them, and files get edited by hand on
the server or left behind. The gate refuses any POST route that is not declared; the manifest
flags any changed, missing or unexpected file. Both fail toward "too strict", which someone notices.

## Quick start

```bash
pip install -e ".[dev]"
pytest -q
python demo/run_demo.py      # a fictional timesheet service behind the gate, then tampered with
python -m routegate build <app> --pins <app>/integrity.pins --out MANIFEST.json   # exit 2 if counts != pins
python -m routegate check <app> MANIFEST.json                                     # exit 1 on any finding
```

The policy file declares every POST route:

```text
# method  path                     auth     roles          csrf
POST      /api/login               public   -              no
POST      /api/timesheets/approve  session  owner,manager  yes
POST      /api/salary/change       session  owner          yes
```

The pins file holds file counts set by a person, for example `"*.py" = 1` under `[pins]`.

## How it works

**The route gate** runs before the handler is looked up, on every POST, and prints its counts at
startup ("4 registered, 4 declared, 1 undeclared, 1 stale"). GET is not gated.

| refused when | response |
|---|---|
| the route is not declared in the policy | 403 |
| the policy file is missing or invalid (malformed line, duplicate path, public route with roles) | 403 on every POST |
| the route needs a session and there is none | 401 |
| the user's role is not listed | 403 |
| the CSRF token is missing or belongs to another session | 403 |

**The integrity manifest** stores the sha256 of every deployed file. `check` reports changed,
missing and unexpected files, and any pattern whose file count differs from its pin. `build`
refuses to write a new manifest while counts differ from the pins, so an added or deleted file
becomes a decision someone has to make on purpose.

## Results

From `python demo/run_demo.py`: real HTTP requests to the service on a free port, then
tampering with the deployed copy. Full output: [docs/demo-output.txt](docs/demo-output.txt),
checked byte for byte by CI.

| attempt | result |
|---|---|
| startup | 4 routes registered, 4 declared, 1 undeclared, 1 stale: gate FAIL printed |
| owner calls the undeclared debug route | 403 undeclared POST route |
| approve without a session | 401 |
| manager changes a salary | 403 role not allowed |
| manager approves without a CSRF token, or with another user's | 403 |
| manager approves correctly | 200 |
| policy file deleted | 0 declared; every POST refused |
| hand hot-fix, a deleted page and a stray file | 1 changed, 1 missing, 1 unexpected, 2 pin mismatches: FAIL |
| rebuild the manifest without changing the pins | refused |

Even the owner, with a valid session and CSRF token, cannot reach the undeclared route.
Tests: 29 pass, including a real HTTP server where an undeclared handler that would fail the
test is never reached.

## What I learned

- A gate must fail per route, closed. In the real system a single undeclared route once switched
  the whole gatekeeper off. Here it refuses that route, and a broken policy refuses everything.
- Print the counts at startup and after every deploy. A silent gate is one nobody knows is off.
- Pin the counts by hand. A manifest regenerated after every change only proves the files match
  themselves.
- Unexpected files matter as much as changed ones. A leftover script nobody reviewed is a route,
  a job or a backdoor waiting for a caller.

## Limits

The gate covers POST only; other state-changing methods need their own rules. Keep the manifest
and pins outside the deployed tree or under version control, or they can be edited with it.
Patterns use `fnmatch`, where `*` also crosses folders.

## License

MIT
