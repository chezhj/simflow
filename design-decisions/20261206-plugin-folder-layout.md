# ADR-006: The xFlow plugin is a folder, updated through SkunkCrafts

**Date**: 2026-12-06
**Status**: Accepted (phase 1 and phase 2, the module split, are built)
**Deciders**: h (project owner)

## Context

xFlow shipped as `PI_xFlow.py` in `PythonPlugins/` plus a hand-made `xFlow/`
folder for `config.ini`, assembled by the release workflow. XPPython3 4.8.0 loads
a plugin that is a whole folder (`PythonPlugins/PI_xFlow/PI_xFlow.py`, so it can
use relative imports), and the free SkunkCrafts Updater can keep such a folder
current from a plain HTTP depot. SimBrief2Zibo (`biuti/SimBrief2Zibo`, `dev`
branch) already ships this way, and its layout is the template.

## Decision

1. **The repository folder is the product.** `xplane_plugin/PI_xFlow/` is
   exactly what users install. The release zip is that folder; nothing is
   restructured in CI any more.
2. **`version.txt` is the only place the version is written.** The plugin reads
   it at runtime (`unknown` if missing: the server answers `warn`, never
   `blocked`), `bump_plugin.py` writes it, the depot cfg is generated from it,
   and `checklist/plugin_version.py` is kept equal by the same script and a test.
3. **`config.ini` is the user's and is not tracked.** The folder ships
   `config.ini.example`; the plugin creates `config.ini` from it on the first
   run. The updater only writes files it lists, so an update cannot reset an
   api_key. This also replaces the old `.example` trick in the zip.
4. **One updater channel, served from a `plugin-release` branch.**
   `scripts/make_plugin_depot.py` generates the cfg and the CRC/size lists from
   `git ls-files`; CI runs it with `--check`. The workflow moves
   `plugin-release` to the tagged commit as its last step.
   - Why not `master`: the web app deploys only when the Release workflow is run,
     so `master` can hold plugin code that calls a server feature that is not
     live yet, or a half-finished refactor. With the branch, a user gets a plugin
     only when a `plugin-v*` tag is pushed, which is the step that was already
     deliberate.
   - No beta channel: nobody needs one.
5. **No backward compatibility with the 1.x install.** The updater cannot move a
   user from the single file. The release notes and README say: install once by
   hand, copy `xFlow/config.ini` to `PI_xFlow/`, delete `PythonPlugins/PI_xFlow.py`
   and `PythonPlugins/xFlow/`. The plugin does not read the old path. It logs a
   warning if the old files are still there, because both would be module
   `PI_xFlow`.
6. **Same repository.** A separate plugin repo would make `plugin-release` as
   simple as `main`, but the plugin and the server API change together (one PR,
   one contract test), and `plugin_version.py` has to move with the plugin
   version. Revisit if the plugin gets its own contributors or cadence.
7. **First release in this layout is 2.0.0** (the install layout breaks).

## Consequences

- Releasing 2.0.0 puts `CURRENT_PLUGIN_VERSION = "2.0.0"` in the app, and
  `plugin_status_for_version` calls a plugin a major behind `blocked`. So once
  the app that carries that marker is deployed, every 1.x plugin is blocked
  until its user migrates. The wire protocol has not changed; this is the
  classifier doing its job on a packaging change. Decide before releasing
  whether that is wanted, or hold the app release back.
- Any edit to a file in `xplane_plugin/PI_xFlow/` needs the lists regenerated in
  the same PR, or CI fails.
- The `plugin-release` URL in `skunkcrafts_updater.cfg` is copied to users'
  disks and is a long-term promise.
- The updater's own format (names, CRC32 in decimal) is taken from the
  reference repo, not from published documentation, which was not reachable from this session.

## Phase 2: splitting `PI_xFlow.py` (done)

Decided with the owner: **mixins per concern** (methods stay `self._x`, so the
tests keep reading `plugin._work` and friends and the threaded code moves
unchanged), delivered as **three staged PRs**, package named **`xflow`** (PEP 8
lowercase; `xFlow` would be confusing next to the 1.x `PythonPlugins/xFlow/`).

1. Done: package skeleton and the stateless helpers (`xpapi`, `config`,
   `errors`, `commands`); tests import the plugin as a package through one
   loader.
2. HTTP and server calls: `net.NetMixin` (worker queue, pooled HTTP) and
   `session.SessionMixin`. The module is `net`, not `http`, so it does not
   share a name with the standard library's `http`.
3. Done: `flightloop.FlightLoopMixin` (dataref reading and the tick) and
   `probe.ProbeMixin` (the net probe). The entry file keeps only the lifecycle
   and the command handlers (213 lines, from 1,218). Each mixin creates the
   state it owns in its own `_init_*` (`_init_net`, `_init_session`,
   `_init_flightloop`), so the tests in `test_composition.py` can show which
   mixin owns what. The moved bodies are identical to the originals apart from
   two renamed module constants (`ARRAY_RE`, `PROBE_SAMPLES`), checked with an
   AST comparison.

Components with explicit dependencies were considered and rejected for now: the
shared lock and state in threaded code cannot be run without X-Plane here.

Observed after step 1 (not part of the split, each its own change): the
"could not reach backend" log line does not say why; the fixture still watches
`sim/weather/temperature_sealevel_c`, which X-Plane reports as replaced; the
leftover-install warning says "two copies of the plugin may load" even for the
old settings folder.
