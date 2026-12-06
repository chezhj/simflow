# xFlow Plugin Changelog

## [2.0.0] — 2026-12-06

### Changed
- **The plugin is now a folder**, `PythonPlugins/PI_xFlow/`, instead of the single
  file `PI_xFlow.py` plus a hand-made `xFlow/` folder. It needs XPPython3 4.8.0 or
  newer.
- `config.ini` lives in the plugin folder and is created from `config.ini.example`
  the first time the plugin loads. It is never part of a release, so updating
  cannot overwrite your api_key.
- The version is read from `version.txt` in the plugin folder.

### Added
- Updates through the [SkunkCrafts Updater](https://updater.skunkcrafts.com): install
  once by hand, then update from the updater.
- A warning in `Log.txt` if the old single-file install is still present.

### Upgrading from 1.x
The updater cannot migrate a 1.x install. With X-Plane closed:
1. Copy `PythonPlugins/xFlow/config.ini` to `PythonPlugins/PI_xFlow/config.ini`
   (or start X-Plane once and enter your api_key again).
2. Delete `PythonPlugins/PI_xFlow.py`.
3. Delete the old `PythonPlugins/xFlow/` folder.

Leaving the old files can load two copies of the plugin.

## [1.2.0] — 2026-09-27

### Changed
- changed reuese of connection and threading model

## [1.1.2] — 2026-09-23

### Changed
- Merged

## [1.1.1] — 2026-09-23

### Changed
- Fixed bug in threading & logging

## [1.1.0] — 2026-09-22

### Changed
- Added better version checks
- changed threading model
- configurable refresh rate
- improved cache mechanism 

## [1.0.2] — 2026-07-31

### Changed
- Fixed config template to prod settings

## [1.0.1] — 2026-07-11

### Changed

- Minor renaming error

## [1.0.0] — 2026-07-08

### Changed

- Major release & rename
- added command to report mismatch

## [0.6.0] — 2026-05-10

### Changed

- Minor changes in logic & testing bump

---

## [0.5.0] — 2026-05-09

### Added

- `PLUGIN_VERSION` constant — plugin now identifies itself to the server via
  `X-Plugin-Version` request header on all API calls.
- Version compatibility handshake: server responds with `plugin_status`
  (`ok` | `warn` | `blocked`). Plugin logs a warning or stops polling
  accordingly.
- SOP metadata logging on connect: `[xFlow] connected — B738 SOP v1.0.0 | plugin v1.0.0`.
- `_blocked` flag — when server rejects the plugin version the flight loop
  halts cleanly without flooding the server with retries.

### Fixed

- Install instructions in the module docstring were incorrect (said to copy
  the `xFlow/` folder; `PI_xFlow.py` must be placed directly in `PythonPlugins/`).
