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

CHANGELOG = """# xFlow Plugin Changelog

## [2.1.0] — 2026-12-30

### Changed
- Old.
"""


def test_stamp_adds_a_section_above_the_newest_version():
    out = bump._stamp_changelog(CHANGELOG, "2.2.0", "2027-01-05", "- Reads the legs dataref.")
    assert "## [2.2.0] — 2027-01-05\n\n### Changed\n- Reads the legs dataref.\n\n## [2.1.0]" in out
    assert out.startswith("# xFlow Plugin Changelog\n\n## [2.2.0]")


def test_stamp_without_notes_writes_a_stub():
    out = bump._stamp_changelog(CHANGELOG, "2.2.0", "2027-01-05", "")
    assert "(fill in release notes)" in out
    assert out.index("[2.2.0]") < out.index("[2.1.0]")


def test_stamp_in_a_changelog_without_versions():
    out = bump._stamp_changelog("# xFlow Plugin Changelog\n", "1.0.0", "2027-01-05", "- A.")
    assert out.endswith("- A.\n\n")


@pytest.fixture
def notes_dir(tmp_path, monkeypatch):
    folder = tmp_path / "changes"
    folder.mkdir()
    monkeypatch.setattr(bump, "CHANGES_DIR", folder)
    return folder


def test_note_files_skip_the_readme_and_empty_files(notes_dir):
    (notes_dir / "README.md").write_text("how to", encoding="utf-8")
    (notes_dir / "empty.md").write_text("  \n", encoding="utf-8")
    (notes_dir / "b-second.md").write_text("- Two.\n", encoding="utf-8")
    (notes_dir / "a-first.md").write_text("- One.\n", encoding="utf-8")
    files = bump._note_files()
    assert [f.name for f in files] == ["a-first.md", "b-second.md"]
    assert bump._notes_text(files) == "- One.\n- Two."


def test_note_files_without_the_folder(tmp_path, monkeypatch):
    monkeypatch.setattr(bump, "CHANGES_DIR", tmp_path / "nope")
    assert bump._note_files() == []


def test_prepend_deletes_the_files_it_used(notes_dir, tmp_path, monkeypatch):
    log = tmp_path / "CHANGELOG.md"
    log.write_text(CHANGELOG, encoding="utf-8")
    monkeypatch.setattr(bump, "PLUGIN_CHANGELOG", log)
    monkeypatch.setattr(bump, "REPO_ROOT", tmp_path)
    (notes_dir / "x.md").write_text("- Ünïcode note.\n", encoding="utf-8")
    used = bump._prepend_changelog("2.2.0", require_notes=True)
    assert [f.name for f in used] == ["x.md"]
    assert not (notes_dir / "x.md").exists()
    assert "- Ünïcode note." in log.read_text(encoding="utf-8")


def test_no_git_without_notes_stops_before_writing(notes_dir, tmp_path, monkeypatch):
    log = tmp_path / "CHANGELOG.md"
    log.write_text(CHANGELOG, encoding="utf-8")
    monkeypatch.setattr(bump, "PLUGIN_CHANGELOG", log)
    monkeypatch.setattr(bump, "REPO_ROOT", tmp_path)
    with pytest.raises(SystemExit):
        bump._prepend_changelog("2.2.0", require_notes=True)
    assert log.read_text(encoding="utf-8") == CHANGELOG


@pytest.mark.parametrize("bad", ["2.2", "abc", "2.2.0.1"])
def test_a_bad_version_stops_before_anything_is_written(bad, monkeypatch):
    called = []
    monkeypatch.setattr(bump, "_prepend_changelog", lambda *a, **k: called.append(1))
    monkeypatch.setattr(sys, "argv", ["bump_plugin.py", bad, "--no-git"])
    with pytest.raises(SystemExit):
        bump.main()
    assert called == []


def test_the_notes_folder_has_a_readme():
    assert (REPO_ROOT / "xplane_plugin" / "changes" / "README.md").is_file()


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


def _read_from(files):
    return lambda path: files[path]


def test_note_files_count_when_added_or_edited_and_not_empty():
    files = {
        "xplane_plugin/changes/a.md": "- One.",
        "xplane_plugin/changes/b.md": "  \n",
        "xplane_plugin/changes/README.md": "text",
        "xplane_plugin/changes/sub/c.md": "- C.",
        "xplane_plugin/changes/d.txt": "- D.",
    }
    statuses = [f"A\t{p}" for p in files] + ["D\txplane_plugin/changes/gone.md"]
    assert check.note_files_added(statuses, _read_from(files)) == ["xplane_plugin/changes/a.md"]


def test_a_deleted_note_is_not_a_note():
    assert check.note_files_added(["D\txplane_plugin/changes/a.md"], _read_from({})) == []


def _git(repo, *args):
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    _git(tmp_path, "init", "-q", "-b", "main")
    _git(tmp_path, "config", "user.email", "t@example.com")
    _git(tmp_path, "config", "user.name", "t")
    (tmp_path / "xplane_plugin" / "PI_xFlow").mkdir(parents=True)
    (tmp_path / "xplane_plugin" / "changes").mkdir()
    (tmp_path / "xplane_plugin" / "changes" / "README.md").write_text("how", encoding="utf-8")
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


def test_check_fails_when_only_the_readme_changed(repo, monkeypatch):
    (repo / "xplane_plugin" / "PI_xFlow" / "a.py").write_text("x = 2\n")
    (repo / "xplane_plugin" / "changes" / "README.md").write_text("how, changed", encoding="utf-8")
    _commit(repo)
    assert _run(monkeypatch) == 1


def test_check_passes_with_a_note_file(repo, monkeypatch):
    (repo / "xplane_plugin" / "PI_xFlow" / "a.py").write_text("x = 2\n")
    (repo / "xplane_plugin" / "changes" / "legs.md").write_text("- Reads legs. Ünï\n", encoding="utf-8")
    _commit(repo)
    assert _run(monkeypatch) == 0


def test_check_passes_on_a_version_bump(repo, monkeypatch):
    (repo / "xplane_plugin" / "PI_xFlow" / "a.py").write_text("x = 2\n")
    (repo / "xplane_plugin" / "PI_xFlow" / "version.txt").write_text("2.2.0\n")
    _commit(repo)
    assert _run(monkeypatch) == 0
