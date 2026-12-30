# Plugin release notes

A PR that changes the plugin (`xplane_plugin/PI_xFlow/`) adds **one file here**, for
example `legs-dataref.md`, with the lines for the changelog, written for users
("what changes for me"):

```
- The plugin can now read the legs dataref and send one waypoint.
```

Why a file per PR and not a line in `CHANGELOG.md`: files cannot conflict, and a PR that
is still open during a release cannot land its line in a section that is already
released. Its file simply waits here for the next release.

The Plugin Release workflow (or `scripts/bump_plugin.py`) collects all files except this
one into a new section of `../CHANGELOG.md` and deletes them. The `plugin-changelog` check
(`scripts/check_plugin_changelog.py`) asks for such a file on every PR that changes the
plugin; it does not block the merge.
