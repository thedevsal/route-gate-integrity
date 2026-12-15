import json

import pytest

from routegate import integrity
from routegate.__main__ import main


@pytest.fixture
def tree(tmp_path):
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "a.py").write_text("A = 1\n")
    (tmp_path / "pkg" / "b.py").write_text("B = 2\n")
    (tmp_path / "static").mkdir()
    (tmp_path / "static" / "index.html").write_text("<p>hi</p>\n")
    (tmp_path / "server.log").write_text("not tracked\n")
    (tmp_path / "pkg" / "__pycache__").mkdir()
    (tmp_path / "pkg" / "__pycache__" / "x.py").write_text("cache\n")
    return tmp_path


PINS = {"*.py": 2, "static/*.html": 1}


def test_build_and_clean_check(tree):
    m = integrity.build(tree, PINS)
    assert sorted(m["files"]) == ["pkg/a.py", "pkg/b.py", "static/index.html"]
    r = integrity.check(tree, m)
    assert r.ok and r.checked == 3
    assert r.lines()[-1] == "integrity: OK"


def test_build_refuses_when_counts_differ_from_pins(tree):
    with pytest.raises(integrity.PinMismatch, match=r"\*\.py: 2 files, pinned 3"):
        integrity.build(tree, {"*.py": 3, "static/*.html": 1})
    (tree / "pkg" / "c.py").write_text("C = 3\n")
    with pytest.raises(integrity.PinMismatch, match=r"\*\.py: 3 files, pinned 2"):
        integrity.build(tree, PINS)


def test_changed_file_is_flagged(tree):
    m = integrity.build(tree, PINS)
    (tree / "pkg" / "a.py").write_text("A = 999\n")
    r = integrity.check(tree, m)
    assert (r.changed, r.missing, r.unexpected, r.pins, r.ok) == (["pkg/a.py"], [], [], [], False)


def test_missing_file_is_flagged(tree):
    m = integrity.build(tree, PINS)
    (tree / "static" / "index.html").unlink()
    r = integrity.check(tree, m)
    assert r.missing == ["static/index.html"] and r.pins == ["static/*.html: 0 files, pinned 1"]


def test_unexpected_file_is_flagged(tree):
    m = integrity.build(tree, PINS)
    (tree / "pkg" / "backdoor.py").write_text("import os\n")
    r = integrity.check(tree, m)
    assert r.unexpected == ["pkg/backdoor.py"] and r.pins == ["*.py: 3 files, pinned 2"] and not r.ok


def test_untracked_patterns_and_cache_dirs_are_ignored(tree):
    m = integrity.build(tree, PINS)
    (tree / "server.log").write_text("changed\n")
    (tree / "pkg" / "__pycache__" / "y.py").write_text("cache\n")
    assert integrity.check(tree, m).ok


def test_pins_file(tmp_path):
    (tmp_path / "ok.pins").write_text('[pins]\n"*.py" = 2\n')
    assert integrity.load_pins(tmp_path / "ok.pins") == {"*.py": 2}
    (tmp_path / "bad.pins").write_text('[pins]\n"*.py" = "two"\n')
    with pytest.raises(ValueError):
        integrity.load_pins(tmp_path / "bad.pins")


def test_manifest_round_trip(tree, tmp_path):
    m = integrity.build(tree, PINS)
    integrity.write_manifest(m, tmp_path / "MANIFEST.json")
    assert json.loads((tmp_path / "MANIFEST.json").read_text()) == m


def test_cli_exit_codes(tree, tmp_path, capsys):
    pins = tmp_path / "integrity.pins"
    pins.write_text('[pins]\n"*.py" = 2\n"static/*.html" = 1\n')
    out = tmp_path / "MANIFEST.json"
    assert main(["build", str(tree), "--pins", str(pins), "--out", str(out)]) == 0
    assert main(["check", str(tree), str(out)]) == 0
    (tree / "pkg" / "a.py").write_text("tampered\n")
    assert main(["check", str(tree), str(out)]) == 1
    (tree / "pkg" / "c.py").write_text("new\n")
    assert main(["build", str(tree), "--pins", str(pins), "--out", str(out)]) == 2
    assert "pinned 2" in capsys.readouterr().out
