#!/usr/bin/env python
"""
Bump the xFlow plugin version — two-phase workflow.

Release notes are collected as plugin PRs merge: each PR adds its line under
`## [Unreleased]` in xplane_plugin/CHANGELOG.md (checked by the plugin-changelog
workflow). The bump turns that section into the new version's section.

The Plugin Release workflow (.github/workflows/plugin-bump.yml) does all of this
from GitHub, using --no-git. The two phases below are the manual fallback.

Phase 1 — prepare (run first):
    python scripts/bump_plugin.py 1.1.0

  1. Writes xplane_plugin/PI_xFlow/version.txt and
     CURRENT_PLUGIN_VERSION in checklist/plugin_version.py
  2. Regenerates the SkunkCrafts depot files in xplane_plugin/PI_xFlow/
     (scripts/make_plugin_depot.py)
  3. Turns the [Unreleased] section of xplane_plugin/CHANGELOG.md into the new
     version's section (a stub to fill in when [Unreleased] is empty)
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

  Does step 1-3 only: no commit, no tag, and it refuses an empty [Unreleased]
  section (there would be nothing to tell users).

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


UNRELEASED_HEADING = "## [Unreleased]"


def _unreleased_body(text: str) -> str:
    """The text under `## [Unreleased]`, up to the next `## ` heading."""
    lines = text.splitlines()
    try:
        start = lines.index(UNRELEASED_HEADING) + 1
    except ValueError:
        return ""
    body = []
    for line in lines[start:]:
        if line.startswith("## "):
            break
        body.append(line)
    return "\n".join(body).strip()


def _stamp_changelog(text: str, new_ver: str, today: str) -> str:
    """Return the changelog with [Unreleased] renamed to the new version.

    A fresh, empty [Unreleased] heading stays on top for the next PRs. Without an
    [Unreleased] section, or with an empty one, a stub is inserted instead.
    """
    body = _unreleased_body(text)
    version_heading = f"## [{new_ver}] — {today}"
    lines = text.splitlines(keepends=True)
    if body:
        i = next(i for i, line in enumerate(lines) if line.rstrip() == UNRELEASED_HEADING)
        lines[i] = f"{UNRELEASED_HEADING}\n\n{version_heading}\n"
        return "".join(lines)

    stub = f"\n{version_heading}\n\n### Changed\n- (fill in release notes)\n"
    insert_at = next(
        (i + 1 for i, line in enumerate(lines) if line.startswith("# ")),
        0,
    )
    # Keep an [Unreleased] heading, if there is one, above the stub.
    for i, line in enumerate(lines):
        if line.rstrip() == UNRELEASED_HEADING:
            insert_at = i + 1
            break
    lines.insert(insert_at, stub)
    return "".join(lines)


def _prepend_changelog(new_ver: str, require_notes: bool = False) -> None:
    text = PLUGIN_CHANGELOG.read_text(encoding="utf-8")
    has_notes = bool(_unreleased_body(text))
    if require_notes and not has_notes:
        sys.exit(
            f"ERROR: the [Unreleased] section of {PLUGIN_CHANGELOG.relative_to(REPO_ROOT)} "
            "is empty. Add the release notes (one line per change) and run again."
        )
    today = __import__("datetime").date.today().isoformat()
    PLUGIN_CHANGELOG.write_text(_stamp_changelog(text, new_ver, today), encoding="utf-8")
    if not has_notes:
        print(f"  → Remember to fill in the release notes in {PLUGIN_CHANGELOG.relative_to(REPO_ROOT)}")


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
    old_ver = _current_version()

    print(f"Bumping plugin version: {old_ver} → {new_ver}")

    # First, so an empty [Unreleased] section stops --no-git before anything is written.
    _prepend_changelog(new_ver, require_notes=no_git)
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

    print("Committing …")
    _run(["git", "commit", "-m", f"chore(plugin): bump version to {new_ver}"])

    tag = f"plugin-v{new_ver}"
    print(f"Tagging {tag} …")
    _run(["git", "tag", tag])

    print(f"\nPhase 1 done. Check the release notes in xplane_plugin/CHANGELOG.md,")
    print(f"then run:  python {Path(__file__).name} --push")


if __name__ == "__main__":
    main()
