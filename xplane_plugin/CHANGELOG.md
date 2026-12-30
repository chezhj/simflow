# xFlow Plugin Changelog

## [2.2.0] — 2026-12-30

### Changed
- New command `xFlow/report_procedure`: press it when a procedure pops up that you did not expect, or one you expected does not. It saves what the checklist saw at that moment.

## [2.1.0] — 2026-12-30

### Changed
- Added ability to read legs dataref (long string of all waypoints) 
  and return a specific one

## [2.0.1] — 2026-12-08

### Changed
- Every log line now shows its severity, e.g. `[xFlow] [ERROR] …` or
  `[xFlow] [WARNING] …`. X-Plane's own log call has none, so it is part of the text.
- A failed request now says why, e.g. `could not reach backend (ConnectionRefusedError:
  [Errno 111] Connection refused)`, instead of only that it failed.
- The warning about a leftover 1.x install says only what applies to what it found:
  the old `PI_xFlow.py` has the same name as the new folder and should be deleted; the
  old `xFlow/` folder only holds your old settings, so copy the `api_key` from its
  `config.ini` if you have not, then delete it. It is still one warning.
- The plugin writes to `XPPython3Log.txt`, not `Log.txt`; the README and the
  messages now say so.

### Internal
- The code is split into modules in a new `xflow/` folder inside `PI_xFlow/`
  (HTTP, server calls, the flight loop, the net probe). Behaviour is unchanged.
  The SkunkCrafts Updater downloads the new folder by itself; a manual update is a
  plain copy of the whole `PI_xFlow/` folder over the old one.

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
