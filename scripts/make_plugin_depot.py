#!/usr/bin/env python
"""
Generate the SkunkCrafts Updater depot files for the xFlow plugin.

The depot is the plugin folder itself, xplane_plugin/PI_xFlow/, served by
raw.githubusercontent.com from the `plugin-release` branch:

    https://raw.githubusercontent.com/chezhj/simflow/plugin-release/xplane_plugin/PI_xFlow

That branch is moved to the tagged commit by .github/workflows/plugin-release.yml
and by nothing else, so users receive a plugin only when a `plugin-v*` tag is
pushed. It is deliberately not `master`: master carries plugin changes between
releases and runs ahead of the web app, which only deploys when the Release
workflow is run. A plugin served from master could call a server that cannot
answer it yet.

The only things to generate are the four files the updater reads, all inside the
folder, so they are committed with the code:

    skunkcrafts_updater.cfg                name, module URL, version
    skunkcrafts_updater_whitelist.txt      <path>|<CRC32>   the files it may write
    skunkcrafts_updater_sizeslist.txt      <path>|<bytes>
    skunkcrafts_updater_blacklist.txt      paths it should delete (none so far)

Published files are the files git tracks in that folder, so .gitignore decides
what is excluded. That is what keeps the user's config.ini out: the updater never
touches a file that is not listed. Because the list comes from `git ls-files`,
`git add` a new file before running this.

    python scripts/make_plugin_depot.py           # (re)write the files
    python scripts/make_plugin_depot.py --check   # exit 1 if they are out of date

Run from anywhere; paths are resolved from this file.
"""

import subprocess
import sys
import zlib
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
PRODUCT = REPO / "xplane_plugin" / "PI_xFlow"

NAME = "xFlow"
# The one channel. The cfg is copied to users' disks, so this URL is a promise:
# do not change it without a way for existing installs to follow.
MODULE = "https://raw.githubusercontent.com/chezhj/simflow/plugin-release/xplane_plugin/PI_xFlow"

CFG = PRODUCT / "skunkcrafts_updater.cfg"
WHITELIST = PRODUCT / "skunkcrafts_updater_whitelist.txt"
SIZES = PRODUCT / "skunkcrafts_updater_sizeslist.txt"
BLACKLIST = PRODUCT / "skunkcrafts_updater_blacklist.txt"
GENERATED = {CFG, WHITELIST, SIZES, BLACKLIST}


def published_files() -> list[Path]:
    out = subprocess.run(
        ["git", "ls-files", "-z", "--", str(PRODUCT)],
        cwd=REPO, check=True, capture_output=True, text=True,
    ).stdout
    files = [REPO / p for p in out.split("\0") if p]
    # Sorted by the posix text of the path, not by Path: on Windows Path compares
    # case-insensitively, which put config.ini.example before PI_xFlow.py there and
    # made the lists differ between a Windows run and CI.
    return sorted(
        (
            f for f in files
            if f not in GENERATED
            and f.exists()
            and not any(part.startswith(".") for part in f.relative_to(PRODUCT).parts)
        ),
        key=lambda f: f.relative_to(PRODUCT).as_posix(),
    )


def render() -> dict[Path, str]:
    version = (PRODUCT / "version.txt").read_text(encoding="utf-8").strip()
    white, sizes = [], []
    for f in published_files():
        rel = f.relative_to(PRODUCT).as_posix()
        data = f.read_bytes()
        white.append(f"{rel}|{zlib.crc32(data) & 0xFFFFFFFF}")
        sizes.append(f"{rel}|{len(data)}")
    cfg = (
        f"name|{NAME}\n"
        f"module|{MODULE}\n"
        f"version|{version}\n"
        "locked|false\n"
        "zone|custom\n"
    )
    lines = lambda items: "".join(f"{line}\n" for line in items)
    return {CFG: cfg, WHITELIST: lines(white), SIZES: lines(sizes), BLACKLIST: ""}


def main() -> int:
    wanted = render()
    stale = [
        p for p, text in wanted.items()
        if not p.exists() or p.read_bytes() != text.encode("utf-8")
    ]
    if "--check" in sys.argv:
        for p in stale:
            print(f"out of date: {p.relative_to(REPO)}")
        if stale:
            print("run: python scripts/make_plugin_depot.py")
        return 1 if stale else 0
    for p, text in wanted.items():
        p.write_bytes(text.encode("utf-8"))
    print(
        f"{len(published_files())} files, version {wanted[CFG].splitlines()[2].split('|')[1]}; "
        f"{len(stale)} of {len(wanted)} generated files changed"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
