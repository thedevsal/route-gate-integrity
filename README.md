# route-gate-integrity

[![ci](https://github.com/thedevsal/route-gate-integrity/actions/workflows/ci.yml/badge.svg)](https://github.com/thedevsal/route-gate-integrity/actions/workflows/ci.yml)

Two safety nets for a Python web server, both built to fail closed:

1. **A route gate.** Every POST route must be declared in a policy file with its auth level,
   roles and CSRF rule. A route that is not declared is refused with 403, even if its handler
   exists. An unreadable policy refuses every POST. At startup the gate prints the counts.
2. **An integrity manifest.** The sha256 of every deployed file, plus file counts pinned by a
   person. The checker flags any changed, missing or unexpected file, and the manifest cannot be
   rebuilt over an added or deleted file until someone changes the pin on purpose.

Both answer the same question from two sides: *is the server running exactly what was reviewed?*
The gate covers the routes someone adds without writing down who may call them; the manifest
covers the files someone edits by hand on the server, or leaves behind.

```mermaid
flowchart LR
    subgraph gate [route gate, every request]
        RQ[POST /path] --> D{declared in<br/>route_policy.conf?}
        D -->|no| F1[403 undeclared]
        D -->|yes| S{session?}
        S -->|needed, none| F2[401]
        S --> RO{role allowed?}
        RO -->|no| F3[403]
        RO --> C{CSRF token<br/>of this session?}
        C -->|no| F4[403]
        C -->|yes| H[handler]
    end
    subgraph integ [integrity, every deploy and on a timer]
        P[integrity.pins<br/>written by a person] --> B[build: counts must<br/>equal the pins]
        B --> M[(manifest<br/>sha256 per file)]
        M --> K[check: changed / missing /<br/>unexpected / pin mismatch]
    end
```

## The policy file

```
# method  path                     auth     roles          csrf
POST      /api/login               public   -              no
POST      /api/timesheets/approve  session  owner,manager  yes
POST      /api/salary/change       session  owner          yes
```

A malformed line, a duplicate path, a public route with roles or a method other than POST makes
the whole file invalid, and an invalid file gives a gate that refuses every POST. The gate runs
before the handler is looked up, so "I forgot to declare it" becomes a 403 in testing, not an
open route in production.

## The pins file

```toml
[pins]
"*.py" = 1
"*.conf" = 1
"static/*.html" = 1
```

```
python -m routegate build <app> --pins <app>/integrity.pins --out MANIFEST.json   # exit 2 if counts != pins
python -m routegate check <app> MANIFEST.json                                     # exit 1 on any finding
```

## Demo

`demo/run_demo.py` copies a fictional timesheet service to a temporary folder, starts it on a
free port behind the gate and sends real HTTP requests; then it tampers with the deployed files.
Full output: [docs/demo-output.txt](docs/demo-output.txt), checked byte for byte by CI.

```text
== startup
route gate: 4 POST routes registered, 4 declared in policy, 1 undeclared, 1 stale
  undeclared (refused with 403): /api/debug/reset
  stale (declared, no such route): /api/export/legacy
route gate: FAIL
== requests
  200  GET health (GET is not gated): {'status': 'ok'}
  403  owner calls the undeclared debug route: {'error': 'undeclared POST route'}
  401  approve without a session: {'error': 'session required'}
  403  manager changes a salary: {'error': 'role not allowed'}
  403  manager approves without CSRF token: {'error': 'missing or wrong CSRF token'}
  403  manager approves with ana's CSRF token: {'error': 'missing or wrong CSRF token'}
  200  manager approves: {'approved': 'T1', 'by': 'beto'}
== policy file deleted: the gate closes, it does not open
route gate: 4 POST routes registered, 0 declared in policy, 4 undeclared, 0 stale
  policy unreadable, every POST is refused: [Errno 2] No such file or directory: '<app>/route_policy.conf'
  ...
== after a hand hot-fix, a deleted page and a stray file
integrity: 3 files in manifest, 1 changed, 1 missing, 1 unexpected, 2 pin mismatches
  changed: app.py
  missing: static/index.html
  unexpected: tools.py
  pins: *.py: 2 files, pinned 1
  pins: static/*.html: 0 files, pinned 1
integrity: FAIL
== rebuilding the manifest without changing the pins
  refused: *.py: 2 files, pinned 1; static/*.html: 0 files, pinned 1. If the change is intended, update the pin.
```

Even the owner, with a valid session and CSRF token, cannot reach the undeclared debug route.

## Tests

```
pip install -e ".[dev]"
pytest -q        # 29 passed
```

Policy parsing and each malformed-line error; every gate decision (undeclared, public, no
session, wrong role, missing CSRF, allowed, GET); a missing or invalid policy refusing every POST;
the startup counts; a real HTTP server where an undeclared handler that would fail the test is
never reached and a forged session or another session's CSRF token is refused. For the manifest:
clean build and check; build refusing when counts differ from the pins; a changed, a missing and
an unexpected file each flagged; untracked patterns and cache folders ignored; CLI exit codes.

## What I learned building the real version of this

- **A gate must fail per route, closed.** In the real system a single undeclared route once
  switched the whole gatekeeper off. Here a missing declaration refuses that route, and a broken
  policy refuses everything: the failure mode is "too strict", which someone notices in minutes.
- **Print the counts at startup and after every deploy.** "4 registered, 4 declared, 1
  undeclared" is a line a person reads; a silent gate is one nobody knows is off.
- **Pin the counts by hand.** A manifest regenerated automatically after every change only
  proves the files match themselves. A pin turns "a new file appeared" into a decision someone
  has to make and can be asked about.
- **Unexpected files matter as much as changed ones.** A leftover script nobody reviewed is a
  route, a job or a backdoor waiting for a caller.

## Limits

The gate covers POST, the method that changes state here; other methods need their own rules. The
manifest is only as trustworthy as where you keep it: store it, and the pins, outside the deployed
tree or under version control. Matching uses `fnmatch` patterns, where `*` also crosses folders.

## License

MIT
