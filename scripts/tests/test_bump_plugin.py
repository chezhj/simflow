"""Unit tests for the changelog handling of bump_plugin.py and check_plugin_changelog.py."""
import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))


def _load(name):
    spec = importlib.util.spec_from_file_location(name, REPO_ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


bump = _load("bump_plugin")
check = _load("check_plugin_changelog")

WITH_NOTES = """# xFlow Plugin Changelog

intro

## [Unreleased]

### Changed
- Reads the legs dataref.

## [2.1.0] — 2026-12-30

### Changed
- Old.
"""

EMPTY = WITH_NOTES.replace("### Changed\n- Reads the legs dataref.\n\n", "")


def test_stamp_renames_unreleased_and_leaves_a_fresh_one():
    out = bump._stamp_changelog(WITH_NOTES, "2.2.0", "2027-01-05")
    assert "## [Unreleased]\n\n## [2.2.0] — 2027-01-05\n\n### Changed\n- Reads the legs dataref." in out
    assert out.index("[2.2.0]") < out.index("[2.1.0]")
    assert bump._unreleased_body(out) == ""


def test_stamp_without_notes_inserts_a_stub_below_unreleased():
    out = bump._stamp_changelog(EMPTY, "2.2.0", "2027-01-05")
    assert "(fill in release notes)" in out
    assert out.index("[Unreleased]") < out.index("[2.2.0]") < out.index("[2.1.0]")


def test_stamp_without_an_unreleased_heading_keeps_the_old_behaviour():
    text = "# xFlow Plugin Changelog\n\n## [2.1.0] — 2026-12-30\n\n- Old.\n"
    out = bump._stamp_changelog(text, "2.2.0", "2027-01-05")
    assert out.index("[2.2.0]") < out.index("[2.1.0]")
    assert "(fill in release notes)" in out


def test_unreleased_body_stops_at_the_next_heading():
    assert bump._unreleased_body(WITH_NOTES) == "### Changed\n- Reads the legs dataref."
    assert bump._unreleased_body(EMPTY) == ""


def test_the_real_changelog_has_an_unreleased_section():
    text = (REPO_ROOT / "xplane_plugin" / "CHANGELOG.md").read_text(encoding="utf-8")
    assert bump.UNRELEASED_HEADING in text.splitlines()


def test_changed_plugin_files_ignore_generated_files_and_version():
    paths = [
        "xplane_plugin/PI_xFlow/xflow/net.py",
        "xplane_plugin/PI_xFlow/version.txt",
        "xplane_plugin/PI_xFlow/skunkcrafts_updater.cfg",
        "xplane_plugin/PI_xFlow/skunkcrafts_updater_whitelist.txt",
        "checklist/views.py",
        "xplane_plugin/tests/test_x.py",
    ]
    assert check.plugin_files_changed(paths) == ["xplane_plugin/PI_xFlow/xflow/net.py"]


def _git(repo, *args):
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    _git(tmp_path, "init", "-q", "-b", "main")
    _git(tmp_path, "config", "user.email", "t@example.com")
    _git(tmp_path, "config", "user.name", "t")
    (tmp_path / "xplane_plugin" / "PI_xFlow").mkdir(parents=True)
    (tmp_path / "xplane_plugin" / "CHANGELOG.md").write_text(EMPTY, encoding="utf-8")
    (tmp_path / "xplane_plugin" / "PI_xFlow" / "a.py").write_text("x = 1\n")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-qm", "base")
    _git(tmp_path, "checkout", "-qb", "feature")
    monkeypatch.setattr(check, "REPO_ROOT", tmp_path)
    return tmp_path


def _commit(repo):
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "change")


def _run(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["check", "main"])
    return check.main()


def test_check_passes_when_no_plugin_file_changed(repo, monkeypatch):
    (repo / "other.txt").write_text("hi")
    _commit(repo)
    assert _run(monkeypatch) == 0


def test_check_fails_when_the_plugin_changed_without_a_note(repo, monkeypatch):
    (repo / "xplane_plugin" / "PI_xFlow" / "a.py").write_text("x = 2\n")
    _commit(repo)
    assert _run(monkeypatch) == 1


def test_check_passes_with_a_note(repo, monkeypatch):
    (repo / "xplane_plugin" / "PI_xFlow" / "a.py").write_text("x = 2\n")
    (repo / "xplane_plugin" / "CHANGELOG.md").write_text(WITH_NOTES, encoding="utf-8")
    _commit(repo)
    assert _run(monkeypatch) == 0


def test_check_passes_on_a_version_bump(repo, monkeypatch):
    (repo / "xplane_plugin" / "PI_xFlow" / "a.py").write_text("x = 2\n")
    (repo / "xplane_plugin" / "PI_xFlow" / "version.txt").write_text("2.2.0\n")
    _commit(repo)
    assert _run(monkeypatch) == 0
