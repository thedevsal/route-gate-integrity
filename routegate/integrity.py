"""Integrity manifest: the sha256 of every deployed file, plus pinned file counts.

The pins file is written by a person (`integrity.pins`, TOML):

    [pins]
    "*.py" = 4
    "static/*.html" = 2

`build` refuses when the files on disk do not match the pins, so adding or deleting a file means
changing a pin on purpose. `check` compares a deployed tree with its manifest and reports every
changed, missing and unexpected file.
"""

import fnmatch
import hashlib
import json
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

SKIP_DIRS = {".git", "__pycache__", ".pytest_cache", ".venv"}


class PinMismatch(Exception):
    pass


def load_pins(path: Path) -> dict[str, int]:
    pins = tomllib.loads(Path(path).read_text(encoding="utf-8")).get("pins", {})
    if not pins or not all(isinstance(v, int) and v >= 0 for v in pins.values()):
        raise ValueError("pins file needs a [pins] table of pattern = count")
    return pins


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def scan(root: Path, patterns) -> dict[str, tuple[str, str]]:
    """{relative path: (first matching pattern, sha256)} for every file under root that matches a pattern."""
    root = Path(root)
    found = {}
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root)
        if not path.is_file() or SKIP_DIRS & set(rel.parts):
            continue
        pattern = next((p for p in patterns if fnmatch.fnmatch(rel.as_posix(), p)), None)
        if pattern is not None:
            found[rel.as_posix()] = (pattern, _sha256(path))
    return found


def _counts(found: dict, patterns) -> dict[str, int]:
    return {p: sum(1 for pat, _ in found.values() if pat == p) for p in patterns}


def _pin_problems(counts: dict[str, int], pins: dict[str, int]) -> list[str]:
    return [f"{p}: {counts[p]} files, pinned {pins[p]}" for p in pins if counts[p] != pins[p]]


def build(root: Path, pins: dict[str, int]) -> dict:
    found = scan(root, list(pins))
    problems = _pin_problems(_counts(found, list(pins)), pins)
    if problems:
        raise PinMismatch("; ".join(problems) + ". If the change is intended, update the pin.")
    return {"pins": pins, "files": {rel: sha for rel, (_, sha) in found.items()}}


def write_manifest(manifest: dict, path: Path) -> None:
    Path(path).write_text(json.dumps(manifest, indent=1, sort_keys=True) + "\n", encoding="utf-8")


@dataclass
class CheckResult:
    checked: int
    changed: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    unexpected: list[str] = field(default_factory=list)
    pins: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not (self.changed or self.missing or self.unexpected or self.pins)

    def lines(self) -> list[str]:
        out = [f"integrity: {self.checked} files in manifest, {len(self.changed)} changed, "
               f"{len(self.missing)} missing, {len(self.unexpected)} unexpected, {len(self.pins)} pin mismatches"]
        for kind in ("changed", "missing", "unexpected", "pins"):
            out += [f"  {kind}: {item}" for item in getattr(self, kind)]
        out.append("integrity: OK" if self.ok else "integrity: FAIL")
        return out


def check(root: Path, manifest: dict) -> CheckResult:
    pins = manifest["pins"]
    expected = manifest["files"]
    found = scan(root, list(pins))
    result = CheckResult(len(expected))
    result.changed = sorted(r for r in expected if r in found and found[r][1] != expected[r])
    result.missing = sorted(r for r in expected if r not in found)
    result.unexpected = sorted(r for r in found if r not in expected)
    result.pins = _pin_problems(_counts(found, list(pins)), pins)
    return result
