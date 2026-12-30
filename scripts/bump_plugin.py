#!/usr/bin/env python
"""
Bump the xFlow plugin version — two-phase workflow.

Release notes are collected as plugin PRs merge: each PR adds one small file
under xplane_plugin/changes/ (see its README.md; checked by the plugin-changelog
workflow). One file per PR cannot conflict or land in an already released section.
The bump collects the files into a new section of xplane_plugin/CHANGELOG.md and
deletes them.

The Plugin Release workflow (.github/workflows/plugin-bump.yml) does all of this
from GitHub, using --no-git. The two phases below are the manual fallback.

Phase 1 — prepare (run first):
    python scripts/bump_plugin.py 1.1.0

  1. Writes xplane_plugin/PI_xFlow/version.txt and
     CURRENT_PLUGIN_VERSION in checklist/plugin_version.py
  2. Regenerates the SkunkCrafts depot files in xplane_plugin/PI_xFlow/
     (scripts/make_plugin_depot.py)
  3. Collects xplane_plugin/changes/*.md into the new version's section of
     xplane_plugin/CHANGELOG.md and deletes them (a stub to fill in when there
     are none)
  4. Commits: "chore(plugin): bump version to X.Y.Z"
  5. Tags: plugin-vX.Y.Z

  → Edit xplane_plugin/CHANGELOG.md to fill in the release notes.

Phase 2 — commit & push (run after editing the CHANGELOG):
    python scripts/bump_plugin.py --push

  1. Stages xplane_plugin/CHANGELOG.md
  2. Amends the bump commit (preserves message)
  3. Moves the tag to the amended commit
  4. Pushes branch + tag

The tag push runs .github/workflows/plugin-release.yml, which builds the zip and
moves the `plugin-release` branch (what the SkunkCrafts Updater reads) to the tag.

Workflow mode:
    python scripts/bump_plugin.py 1.1.0 --no-git

  Does step 1-3 only: no commit, no tag, and it refuses to run without note
  files (there would be nothing to tell users).

Run from the repo root.
"""

import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
PLUGIN_DIR = REPO_ROOT / "xplane_plugin" / "PI_xFlow"
# The single source of truth for the plugin version: the plugin reads it at
# runtime and the depot lists are generated from it.
VERSION_FILE = PLUGIN_DIR / "version.txt"
DEPOT_SCRIPT = REPO_ROOT / "scripts" / "make_plugin_depot.py"
PLUGIN_CHANGELOG = REPO_ROOT / "xplane_plugin" / "CHANGELOG.md"

# The app's copy of the plugin version. It has to move in the same commit:
# release-deploy.yaml excludes xplane_plugin from the rsync, so the server
# cannot read version.txt and this file is the only thing it has to compare a
# client's reported version against.
VERSION_MARKER = REPO_ROOT / "checklist" / "plugin_version.py"


def _run(cmd: list[str], check: bool = True) -> subprocess.CompletedProcess:
    print(f"  $ {' '.join(cmd)}")
    return subprocess.run(cmd, check=check, cwd=REPO_ROOT)


def _current_version() -> str:
    version = VERSION_FILE.read_text(encoding="utf-8").strip()
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        sys.exit(f"ERROR: {VERSION_FILE} does not hold a X.Y.Z version: {version!r}")
    return version


def _set_version(new_ver: str) -> None:
    if not re.fullmatch(r"\d+\.\d+\.\d+", new_ver):
        sys.exit(f"ERROR: {new_ver!r} is not a X.Y.Z version")
    # bytes, not write_text: the CRC in the depot lists is of the bytes on disk,
    # so a platform newline translation must not get a say.
    VERSION_FILE.write_bytes(f"{new_ver}\n".encode("utf-8"))


def _regenerate_depot() -> list[Path]:
    """Rewrite the updater's cfg and lists; return the generated files."""
    _run([sys.executable, str(DEPOT_SCRIPT)])
    return sorted(PLUGIN_DIR.glob("skunkcrafts_updater*"))


def _set_marker_version(new_ver: str) -> None:
    """Keep checklist/plugin_version.py in step with version.txt."""
    text = VERSION_MARKER.read_text(encoding="utf-8")
    new_text = re.sub(
        r'^(CURRENT_PLUGIN_VERSION\s*=\s*")[^"]+(")',
        rf"\g<1>{new_ver}\g<2>",
        text,
        flags=re.MULTILINE,
    )
    if new_text == text:
        sys.exit(
            f"ERROR: CURRENT_PLUGIN_VERSION replacement had no effect in "
            f"{VERSION_MARKER.relative_to(REPO_ROOT)} — check the file."
        )
    VERSION_MARKER.write_text(new_text, encoding="utf-8")


CHANGES_DIR = REPO_ROOT / "xplane_plugin" / "changes"
VERSION_RE = re.compile(r"\d+\.\d+\.\d+")


def _note_files() -> list[Path]:
    """The release-note files of the PRs merged since the last release."""
    if not CHANGES_DIR.is_dir():
        return []
    return sorted(
        f
        for f in CHANGES_DIR.glob("*.md")
        if f.name.lower() != "readme.md" and f.read_text(encoding="utf-8").strip()
    )


def _notes_text(files: list[Path]) -> str:
    """The bullets of all note files, one list, in file name order."""
    lines = []
    for f in files:
        for line in f.read_text(encoding="utf-8").strip().splitlines():
            lines.append(line.rstrip())
    return "\n".join(lines)


def _stamp_changelog(text: str, new_ver: str, today: str, notes: str) -> str:
    """Return the changelog with a section for the new version above the newest one.

    Without notes a stub to fill in is written instead.
    """
    body = notes or "- (fill in release notes)"
    section = f"## [{new_ver}] — {today}\n\n### Changed\n{body}\n\n"
    lines = text.splitlines(keepends=True)
    insert_at = next(
        (i for i, line in enumerate(lines) if line.startswith("## [")),
        len(lines),
    )
    if insert_at == len(lines) and lines and not lines[-1].endswith("\n"):
        lines[-1] += "\n"
    lines.insert(insert_at, section)
    return "".join(lines)


def _prepend_changelog(new_ver: str, require_notes: bool = False) -> list[Path]:
    """Write the new section; return the note files it used (to be deleted)."""
    files = _note_files()
    if require_notes and not files:
        sys.exit(
            f"ERROR: no release-note files in {CHANGES_DIR.relative_to(REPO_ROOT)}. "
            "Add one (see its README.md) and run again."
        )
    text = PLUGIN_CHANGELOG.read_text(encoding="utf-8")
    today = __import__("datetime").date.today().isoformat()
    PLUGIN_CHANGELOG.write_text(
        _stamp_changelog(text, new_ver, today, _notes_text(files)), encoding="utf-8"
    )
    for f in files:
        f.unlink()
    if not files:
        print(f"  → Remember to fill in the release notes in {PLUGIN_CHANGELOG.relative_to(REPO_ROOT)}")
    return files


def _push_phase() -> None:
    new_ver = _current_version()
    tag = f"plugin-v{new_ver}"
    changelog_rel = str(PLUGIN_CHANGELOG.relative_to(REPO_ROOT))

    print(f"Phase 2: amend + push for plugin-v{new_ver}")

    print("Staging CHANGELOG …")
    _run(["git", "add", changelog_rel])

    print("Amending commit …")
    _run(["git", "commit", "--amend", "--no-edit"])

    print(f"Moving tag {tag} …")
    _run(["git", "tag", "-f", tag])

    print("Pushing branch …")
    _run(["git", "push"])

    print(f"Pushing tag {tag} …")
    _run(["git", "push", "origin", tag])

    print(f"\nDone! plugin-v{new_ver} pushed.")


def main() -> None:
    if "--push" in sys.argv:
        _push_phase()
        return

    args = [a for a in sys.argv[1:] if a != "--no-git"]
    no_git = len(args) != len(sys.argv) - 1
    if len(args) != 1:
        sys.exit(
            f"Usage: python {Path(__file__).name} <new-version> [--no-git]  (e.g. 1.1.0)\n"
            f"       python {Path(__file__).name} --push          (after editing CHANGELOG)"
        )

    new_ver = args[0].lstrip("v")
    # Validate before anything is written.
    if not VERSION_RE.fullmatch(new_ver):
        sys.exit(f"ERROR: {new_ver!r} is not a X.Y.Z version")
    old_ver = _current_version()
    if new_ver == old_ver:
        sys.exit(f"ERROR: the version is already {old_ver}")

    print(f"Bumping plugin version: {old_ver} → {new_ver}")

    # First, so missing note files stop --no-git before anything is written.
    removed_notes = _prepend_changelog(new_ver, require_notes=no_git)
    _set_version(new_ver)
    _set_marker_version(new_ver)
    depot_files = _regenerate_depot()

    if no_git:
        print("\nFiles updated; nothing committed or tagged (--no-git).")
        return

    print("Staging files …")
    _run(["git", "add",
          str(VERSION_FILE.relative_to(REPO_ROOT)),
          str(VERSION_MARKER.relative_to(REPO_ROOT)),
          str(PLUGIN_CHANGELOG.relative_to(REPO_ROOT)),
          *(str(f.relative_to(REPO_ROOT)) for f in depot_files)])
    for note in removed_notes:  # the files are gone from disk: stage the deletion
        _run(["git", "rm", "--cached", "-q", "--", str(note.relative_to(REPO_ROOT))])

    print("Committing …")
    _run(["git", "commit", "-m", f"chore(plugin): bump version to {new_ver}"])

    tag = f"plugin-v{new_ver}"
    print(f"Tagging {tag} …")
    _run(["git", "tag", tag])

    print(f"\nPhase 1 done. Check the release notes in xplane_plugin/CHANGELOG.md,")
    print(f"then run:  python {Path(__file__).name} --push")


if __name__ == "__main__":
    main()
