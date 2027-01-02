# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

---

## Commands

**Dependencies are managed with Poetry** (`pyproject.toml` / `poetry.lock`; `poetry.toml` creates the venv in-project at `.venv/`). Poetry is available in the cloud container. If `django` or another import is missing, run `poetry install` and use `poetry run …` — do not build an ad-hoc virtualenv or `pip install` from a requirements file (`requirements*.txt` are untracked and generated from `poetry.lock` at release time). CI does the same (`poetry install` then `poetry run pytest`).

**Known cloud-container problem: `poetry install` fails to resolve.** It stops with
"Because poetry-project-instance depends on backports-zstd (1.7.0.post1) which doesn't match any versions, version solving failed", after "Installing Poetry plugins only for the current project…". The cause is the container's own Poetry, not this repo: it is installed with `uv tool` and its environment holds `backports-zstd 1.7.0.post1`, a version PyPI does not have (only `1.7.0`, then `1.8.x`). To install the plugin that `[tool.poetry.requires-plugins]` in `pyproject.toml` demands, Poetry pins the packages already in its own environment, so it asks PyPI for exactly that version. A fresh `uv tool install poetry` (checked with Poetry 2.5.2, `backports-zstd 1.8.1`) does not have the problem; `uv tool install --reinstall poetry` fixes a container. It has happened in more than one session. The owner's personal "Default Cloud Environment" now has a setup script that runs `uv tool install --reinstall poetry` (added 2026-12-06; it takes effect in containers built fresh after that and was not yet proven in a fresh session, so check `poetry --version` and, if the plain install still fails, use the workaround). Where it has not run, skip the plugin step; the install is still the locked one from `poetry.lock`:

```bash
poetry install --no-interaction --no-plugins
poetry run --no-plugins pytest
```

Do not fall back to an ad-hoc virtualenv or `pip install`, and do not edit `pyproject.toml` to get around it. CI runs a plain `poetry install` (see `ci.yaml`).

```bash
# Install dependencies (incl. dev group)
poetry install

# Run dev server
poetry run python manage.py runserver

# Run all tests (with coverage)
poetry run pytest

# Run a single test file
pytest checklist/tests/test_views.py

# Run a single test
pytest checklist/tests/test_views.py::TestProfileView::test_called_with_template

# Django migrations
python manage.py makemigrations
python manage.py migrate

# Coverage (manual flow from README)
py -m coverage erase
py -m coverage run manage.py test
py -m coverage lcov

# Lint Django templates
djlint checklist/templates/

# Releases come from the Release workflow on GitHub, not from a local `cz bump` (see "Releasing")
# Check a commit message / PR title the way the pr-title check does
cz check --message "feat(scope): subject"
```

## Settings

Settings are split into `smart_training_checklist/settings/`:
- `base.py` — shared config (SQLite DB, installed apps, auth)
- `dev.py` — `DEBUG=True`, uses a WireMock URL for SimBrief instead of the real API
- `prod.py` — production overrides

`pytest.ini` points at `settings.dev` automatically. **`settings/dev.py` points `SIMBRIEF_URL` at the live SimBrief API** — a WireMock alternative is present but commented out. Tests are safe because they mock `requests.get`, not because the URL is fake. The root `conftest.py` backs that up: an autouse fixture makes any real outbound HTTP request (anything but loopback) raise, naming the test, and another points `SIMBRIEF_URL` at an unresolvable `.invalid` host. A test that forgets to mock now fails instead of silently passing.

`MOCK_TOKEN` is read from a `.env` file via `python-decouple` and sent as `X-Auth-Token` header to the mock API.

---

## Deployment

Deploys are automated via GitHub Actions. The **Release workflow** (see "Releasing") bumps the version, tags `v<version>` and calls the deploy pipeline for that tag; pushing a `v*` tag by hand also deploys (manual fallback). The pipeline runs tests, creates a GitHub release, ships the built tree to the cPanel/CloudLinux server (`simflow.vdwaal.net` on `/home/vdwanet`), then activates it with an automatic smoke test and rollback.

Three moving parts:

| Part | Where | Role |
|---|---|---|
| `.github/workflows/release-deploy.yaml` | this repo | Self-contained pipeline (display name "Build & Deploy"): test → release → rsync ship → activate/smoke/rollback. Triggers: `workflow_call` from `release.yml` with a `version` input, and pushed `v*` tags as a manual fallback (`plugin-v*` / `sop*` do **not** match). `TAG` (`inputs.version || github.ref_name`) is the one source for which release is built; every checkout uses `ref: ${{ env.TAG }}`. |
| `deploy/simflow_config.sh` | this repo | Secret-free per-app config, rsynced to `~/domains/simflow_config.sh` each deploy. Sets `DOMAIN`, `PYTHON_ENV`, `DJANGO_SETTINGS_MODULE=…settings.prod`, `DATABASE_SOURCE=production`, `POST_MIGRATE_COMMANDS`, `SMOKE_URL`. |
| `~/deploy-tools/scripts/{activate,rollback}.sh` | server (from [`www_installer`](https://github.com/chezhj/www_installer)) | Bring a shipped release live: symlink shared `db.sqlite3`/`.env`, back up DB, `migrate`, run post-migrate commands, `collectstatic`, restart. Clone-bootstrapped by the workflow if missing. |

**Persistent state** (`db.sqlite3`, `.env`) lives in `~/domains/shared/simflow/` and is symlinked into each release, so it survives deploys. Because `DATABASE_SOURCE=production`, the live DB is backed up before every `migrate`.

**Checklist content ships with the app**: after `migrate`, `POST_MIGRATE_COMMANDS` runs `checklist_content import --prune --noinput`, which upserts the content tables from `checklist/fixtures/checklist_content.json` in that release and then deletes the rows that fixture no longer carries. Edit content via the fixture (see the content workflow), not the destructive export. A fixture edit requires a `content_version` bump: the bump (`cz bump`, which the Release workflow runs) first runs `scripts/check_content_bump.py` and refuses the release when the content hash moved but the version did not. The Release workflow has no `SIMFLOW_SKIP_CONTENT_CHECK` override; bump `content_version` and run it again.

The import is deliberately not a wipe-and-reload. `Attribute`, `Procedure` and `CheckItem` are referenced with CASCADE by `UserAttributeDefault`, `FlightSessionAttribute` and `FlightItemState`, so deleting a row that is about to be re-created destroys saved preferences and in-flight progress — which is exactly what happened on every deploy before the import was rewritten. Rows that survive keep their pk and are updated in place; a delete now means the content is genuinely gone, and the cascade that follows is intended. Two rules the fixture must honour, both enforced by pre-flight validation that aborts before writing: never recycle a pk, and every reference must resolve to a row that survives the import. `checklist_content import --prune --dry-run` reports the add/update/delete plan without writing.

**Requires** the `SSH_HOST` / `SSH_USER` / `SSH_PRIVATE_KEY` / `SSH_KNOWN_HOSTS` (and optional `SSH_PORT`) repo secrets. `passenger_wsgi.py` defaults `DJANGO_SETTINGS_MODULE` to prod so the live app runs prod settings.

**Rollback** is automatic on a failed activate/smoke. Before it runs, a failed smoke test writes a private report to `~/domains/releases/smoke_failure_<tag>_<time>.txt` on the server (the public Actions log gets only status, size and page title); read that first when a deploy fails. A rolled-back release is parked as `~/domains/releases/simflow_failed_<tag>_<time>/`. Manual rollback on the server:

```bash
cd ~/domains && ~/deploy-tools/scripts/rollback.sh simflow
# add --restore-db to also revert data if a migration ran
```

---

## Commits, PR titles and releasing

### Commit and PR-title style (commitizen)

`CHANGELOG.md` and the version are generated from conventional commits (`cz_conventional_commits`, tag `v$version`). PRs are squash-merged, so the **PR title becomes the one commit on `master`** and is the only thing `cz bump` reads:

    <type>(<scope>): <subject>

- Subject: lowercase (or a digit) first, imperative, no trailing period; the whole title at most 72 characters (the squash adds ` (#N)`). Scope is optional but preferred.
- `feat` → minor bump. `fix`, `refactor`, `perf` → patch bump. `docs`, `chore`, `test`, `build`, `ci`, `style` → no bump. `!` / `BREAKING CHANGE` only for genuinely breaking changes.
- The `pr-title` workflow runs `cz check --message` on every PR (and again when the title is edited) and also rejects titles starting with `Merge`, `Revert`, `Pull request`, `fixup!` or `squash!` (commitizen accepts them, `cz bump` ignores them) plus the style rules above. It cannot judge whether the *type* is right: `fix` on a PR that adds a feature costs the minor bump, so pick it deliberately.
- Check a title before opening the PR: `cz check --message "feat(menu): add a thing"`.
- Always squash-merge, and keep Settings → General → Pull requests → default squash commit message on "Pull request title".

### The checks

`test` (CI: `manage.py check` + `pytest`, plus the `js` job) and `pr-title` run on every PR, but **nothing enforces them**: no ruleset requires them, so a red check does not disable the merge button. Look at the checks before squash-merging and do not merge on red.

Why no required-status-checks rule: the Release workflow pushes its bump commit with `GITHUB_TOKEN`, and `github-actions[bot]` cannot be added to a ruleset's bypass list. A brand-new, untested commit would therefore be rejected by an enforced `required_status_checks` rule (GitHub's branch-protection docs say commits must pass the checks before they reach the branch; not verified for rulesets), and the Release would then fail at the push. Enforcing the checks would need the bump to be pushed with a token of a bypass user (e.g. a fine-grained PAT of the repo owner); because a token-pushed tag *does* trigger the `v*` deploy, the chained `deploy` job in `release.yml` would then have to go, or every release would deploy twice. If you ever enable it, the context names are `test` and `pr-title` (not `Tests`).

### Releasing

- Web-app releases are made by the **Release workflow** (GitHub: Actions → Release → Run workflow, on `master`). It runs `ci.yaml`, then `commitizen-action` (bump, `CHANGELOG.md`, commit, `v*` tag, push), then `release-deploy.yaml` for that tag. Do not run `cz bump` or create tags locally for a normal release.
- `increment`: leave it on `auto` so the version comes from the conventional commits since the last tag. Choose `PATCH` or `MINOR` only to force a release when nothing bumpable has landed. With nothing to bump the run ends with "Nothing to release" and pushes and deploys nothing.
- A warning step lists commits since the last tag that `cz bump` cannot read (a bad title that slipped through, a direct push, a `tools:`-style type). It only warns; those commits are missing from the bump and the changelog.
- A local `cz bump` still works (it bumps, commits and tags, and runs the content-version check) but pushes nothing; `post_bump_hooks` is only an echo. To ship such a bump by hand: `git push && git push --tags`; the pushed `v*` tag deploys.
- Take a database dump *before* a release that contains migrations: the automatic rollback restores code, not the database.
- Do not hand-write changelog text under a version header: the workflow generates it. Fix-ups go through a `docs(changelog): ...` PR.
- Plugin (`plugin-v*`) releases are separate, see `docs/RELEASE.md`. Checklist content is versioned by `content_version` in the fixture (`scripts/bump_content_version.py`) and is not tagged; the old `sop-*` tags are historical.
- Never push to `master` directly for a web-app change; work on a branch and open a PR.

---

## Architecture

Single Django app: **`checklist`**, mounted at `/` in `smart_training_checklist/urls.py`.

### Data model (`checklist/models.py`)

```
Procedure  ──< CheckItem >── Attribute (M2M)
```

- **Procedure**: a named phase (e.g. "Before Start"). Has `step` (order), `slug` (URL key), `show_expression` (future use), `auto_continue`.
- **CheckItem**: one row in the checklist. Has `dataref_expression` (legacy xChecklist syntax — do **not** touch), `role` (PF/PM/C/FO/BOTH), `attributes` (M2M filter — item only shows when all its attributes are in the session's `attrib` list).
- **Attribute**: user-selectable profile option. `show=False` attributes are non-visible defaults. `over_ruled_by` creates mutual-exclusion pairs. `btn_color` (hex) is data-driven and the only place inline `background-color` is acceptable.

`CheckItem.shouldshow(profile_list)` — returns `True` if all of the item's attributes are in the supplied list (mandatory items have no attributes and always show).

### Session state

The Django session stores the user's profile state instead of a DB record (for anonymous mode):

| Key | Content |
|---|---|
| `attrib` | `list[int]` — active attribute IDs |
| `flight_session_key` | handle of the running flight (anonymous users; signed-in users are found through the account) |
| `sb_origin`, `sb_destination`, `sb_runway`, `sb_temp`, `sb_flaps`, … | The SimBrief plan being prepared on the setup page, copied into the flight at Start. Not read by in-flight screens; see below |

Crew roles are not in the session any more: they are `FlightSession.pilot_role` / `pilot_function`.

### SimBrief integration (`checklist/simbrief.py`)

`SimBrief(pilot_id).fetch_data()` fetches an XML plan and parses origin, destination, runway, temperature, altimeter, flap/bleed settings. `update_profile_with_simbrief()` in `views.py` translates temperature and bleed state into attribute IDs added to the session.

**Temperature shown on screen** (`checklist/temperature.py`): `temperature_info(flight_session, sb_temp)` is the one place that decides it. The profile shows both the plan's and the sim's value (`temp_info`); everywhere else shows `temp.best` — the sim's outside air temperature while the plugin is fresh (`SIM_FRESH_SECONDS`), else the plan's, else "—". `flight_context` (context processor) supplies `temp` to every template, `poll_view` returns `temperature`, and `temperature.js` (`SimFlowTemp.apply`, from both poll loops) keeps the `[data-temp-value]` / `[data-temp-source]` elements live. Do not read `session.sb_temp` in a template.

**Flight state lives on the server, not in the browser** (`checklist/flight_session.py`). During a flight everything is read from the `FlightSession`: the crew (`crew_state`: `pilot_role` / `pilot_function`, toggled through `update_session_role`), the plan (`plan_values`, from `FlightInfo`) and the route in the header bar. `flight_context` hands `crew`, `flight_route` and `temp` to every template; templates never read `request.session.dual_mode`, `pilot_role`, `captain_role` or `sb_*`. The browser session keeps only `flight_session_key` (the handle for anonymous users; signed-in users are found through the account) and the plan *being prepared* on the setup page (`sb_*`, read only by `profile_view` and at Start). A flight that ended clears those keys on the next lookup.

### Views (`checklist/views.py`)

- `profile_view` — GET shows profile form; POST with `Clean` flushes session; POSTing a `simbrief_id` fetches SimBrief data and caches it in session. Sets a 31-day `simbrief_pilot_id` cookie when "remember me" is checked.
- `update_profile` — POSTed from profile form; rebuilds `session['attrib']` from selected checkboxes + non-visual defaults + over-rule logic; redirects to index.
- `procedure_detail` — loads `Procedure` by slug, filters `CheckItem`s via `shouldshow()`, annotates each with a `lowlight` flag (dual mode items not in current role), redirects away from empty procedures.
- `update_session_role` — JSON endpoint for the role toggle switches in the info panel.

### Frontend (`checklist/static/checklist/css/`)

CSS is split into four files, loaded in order:

| File | Contents |
|---|---|
| `tokens.css` | `:root` custom properties (colors, fonts, radii, transitions) |
| `layout.css` | Page shell, conn-bar, info-panel, proc-layout, sidebar, nav-bar (mobile-first, media queries at 600px and 900px) |
| `components.css` | All UI components: CI rows, check-box, badges, progress ring, flight-info cards, info panel internals |
| `states.css` | Visual states: `.ci-manual`, `.ci-auto`, `.ci.lowlight`, sim-dot animations, `.js-hidden` |

**No inline styles** except `background-color` on attribute badge buttons (data-driven from `Attribute.btn_color`).

### Templates

- `base.html` — full page shell: conn-bar, info panel (with role toggles and legend), `{% block content %}` inside `.page`
- `detail.html` — extends base; `{% block page_class %}page-checklist{% endblock %}` adds overflow-hidden to `.page`; sidebar, checklist scroll area, nav bar; progress ring and counters driven by inline JS IIFE
- `toggle_switches.html` / `toggle_switches.js` — PF/PM and C/FO role toggles; JS calls `update_session_role` endpoint then reloads
- `attrib_detail.html` — renders a single attribute badge (`<span class="badge">`)

`{% load environment_tags %}` provides `{{ 'KEY'|setting }}` and `{{ 'KEY'|env }}` template filters.

### JS in `detail.html` and `idle.html`

The inline IIFE in `detail.html` tracks `checkedCount`, `autoCount`, `manualCount` and exposes:
- `window.markItem(id, source)` — marks a row as `ci-manual` or `ci-auto`, updates counters
- `window.updateConnectionBadge(simConnected, aircraft, reconnecting)` — updates conn-bar dot and status text

Both templates poll `/api/poll/` on `POLL_INTERVAL_MS`. The response drives two behaviours:

**Conditional procedure reveal / auto-navigation** (`applyShowProcedures`):

`show_procedures` — slugs whose `Procedure.show_rule` currently evaluates to true against the latest plugin dataref snapshot. When `sim_connected=true` these are auto-navigated; when false, a manual fallback reveals all conditional procedures so the pilot can tap them.

Two sets track state to avoid conflicts:
- `revealedSlugs` — which procedures are currently visible in the nav (display tracking). The manual fallback (autoNav=false) adds to this set so buttons stay visible.
- `navigatedSlugs` — which procedures we have already auto-navigated to this page load. **Never populated by the manual fallback.** This ensures that once the sim reconnects and a rule fires, auto-navigation always runs even if the slug was already in `revealedSlugs` from a prior disconnected-state fallback. When a procedure's rule stops firing and it is hidden, its slug is deleted from both sets so it can re-trigger later.

Without the two-set split, a sim reconnect after a disconnect would silently fail to navigate because `revealedSlugs.has(slug)` short-circuits the entire block.

### Flight phase (`checklist/flight_phase.py`)

Detects which of 11 phases the aircraft is in (stand … on block). Display only so far; see `design-decisions/20261122-flight-phase-detection.md`.

**Naming:** "phase" elsewhere in this codebase (`phase.py`, `phase_state`, `FlightSession.active_phase`) means *checklist procedure* completion. Flight phase is always `flight_phase`: the module, `FlightSession.flight_phase_state`, and the `flight_phase` key in the poll response. Do not call anything new `phase_state`.

- `step(state, signals, now)` is a pure machine, run from `plugin_state` on the 1 Hz plugin tick (never from the poll). Transitions carry a hold time (debounce). Missing data never fires one.
- `build_signals(SOP.phase_signals, snapshot)` normalises datarefs to knots and feet. The per-aircraft dataref paths live in the fixture on `SOP.phase_signals`, validated by `validate_definitions` on import; thresholds live in code.
- State is persisted on `FlightSession.flight_phase_state` (several workers). Every change is logged to `logs/session_<id>.jsonl` as `flight_phase_change`, with the rule and the values behind it.
- An exception in the machine is logged and swallowed; it must never fail a plugin POST.
- A signal definition may take an array index from another dataref: `"dataref": "a/array[b/index]"`, with `"in": [7]` for a true/false signal. The plugin only reads fixed positions, so `build_signals` looks up the entry for the index in the *same* snapshot, and `watched_datarefs(definitions, snapshot)` asks for the entry of the latest snapshot's index (one tick of unknown after each index change). Descent to Approach uses this on the FMS leg type (`approach_leg`), with `near_destination` (10 nm) as fallback.
- **Screens:** `flight-phase.js` (`SimFlowPhase.view` is pure and unit-tested; `.apply` is the DOM part) is called from both poll loops, `detail.html` and `idle.html`, right after the stale-response guard. Markup: `[data-phase-indicator]` in `base.html` is a row under the bar below 900px and a pill inside it from 900px (two elements, because `.conn-bar` re-asserts its layout at both breakpoints; same reason as `.conn-update`), and the hub card `#phase-card` is in `idle.html`. Everything is hidden (`js-hidden`) until the poll returns a `flight_phase`. No time in phase is shown.

### Live values in the connection bar (`checklist/live_values.py`)

The bar shows what the sim reports now, never plan values (those are in the profile and the sidebar panel). `live_values(group, phase_defs, live_defs, snapshot)` returns ready-made `{key, label, value}` items for the phase group: ground speed, heading and wind on the ground and runway, flight level (always `FLnnn` for now, not yet limited to above the transition level), IAS, Mach and wind (`097/48`) in the air. The poll returns them as `live` (empty without the sim) and `live-values.js` (`SimFlowLive.apply`, from both poll loops) draws them into the `[data-live-values]` containers: `.conn-meta` from 900px, a `.live-row` inside `.phase-row` below.
- Ground speed, IAS and altitude reuse `SOP.phase_signals`. Heading, Mach and wind come from `SOP.live_signals` in the fixture (same entry format, no rules, fixed array indexes only), validated on import and in `SOP.clean`. They join the plugin's `watch` list on every tick, so no plugin change is needed to add one.

**Phase in rules:** every rule (show, auto-check, not-applicable, live, gate) can use the flight phase as a pseudo-dataref, added to the rule state by `flight_phase.rule_state` (from `get_datarefs` and from the plugin state POST, so a rule sees the phase of the same tick): `simflow/flight_phase` (`"cruise"`; use `eq`, `neq`, `in`, `not_in` with a list) and `simflow/flight_phase_order` (0 = stand … 10 = on block, follows `PHASE_ORDER`; use it for `gte`/`lt`, e.g. "cruise or later"; not monotonic in a go-around). With no phase yet, neither exists and the rule does not match. `collect_datarefs` leaves them out so the plugin is never asked to read them, and `rule_problems` rejects unknown phase names on import.

**Sidebar side follows the phase:** `flightdata.panel.default_side` picks DEP before cruise and ARR from cruise. The page renders it as `data-default`, the poll repeats it as `flight_panel.default`, and `flight-data-panel.js` (`SimFlowPanel.apply`, from both poll loops) switches when the pick changes. A pilot's own tap stays until the pick changes again.

### Report export (`checklist/report_export.py`)

`GET /api/ops/reports/` returns `ProcedureReport` and `RuleMissReport` rows as redacted JSON for the weekly digest (a GitHub Action writes it to a public issue). Auth is `Authorization: Bearer $REPORT_EXPORT_TOKEN` (env / `.env`, at least 32 characters; unset, wrong or missing gives 404). Everything is an allow-list: a new model field or rule-evaluation key is not exported until added to `LEAF_KEYS` or the `redact_*` functions, and the session, user and exact time must never be. The aircraft position and FMC text are not sensitive (simulated flights). Client-typed text (`page`, `suggested`, `plugin_version`, string values) is validated or shortened before export. Paginate with `procedure_after` / `miss_after` (last id seen).

The weekly **Report digest** workflow (`.github/workflows/report-digest.yml`, `scripts/report_digest.py`) fetches that export and opens one issue labelled `report-digest`. Repo secrets: `REPORT_EXPORT_URL` (the full `/api/ops/reports/` URL) and `REPORT_EXPORT_TOKEN`. Where it left off is the `<!-- report-digest procedure=N miss=M -->` marker at the end of the newest digest issue. The repo is public: the log gets counts only, and all report text is rendered inside code spans. Run it by hand with `dry_run` ticked first.

### Export (`checklist/export_view.py`)

`ExportChecklistView` generates xChecklist-format `.txt` output from the DB — legacy feature, not part of the v2.0 redesign.

### X-Plane plugin (`xplane_plugin/PI_xFlow/`)

The plugin is a folder that users copy to `PythonPlugins/` (or that the SkunkCrafts Updater keeps current), shipped exactly as tracked. See `docs/RELEASE.md` §2 and `design-decisions/20261206-plugin-folder-layout.md`.

- `PI_xFlow.py` is the entry point XPPython3 loads; it uses relative imports (`from .xflow import config`), so it must load as the package `PythonPlugins.PI_xFlow.PI_xFlow`. `xflow/` holds the modules. Take `xp` from `xflow.xpapi`, never import `XPPython3` anywhere else. `PythonInterface` is assembled from mixins, one per concern: `xflow.net.NetMixin` (HTTP worker), `session.SessionMixin` (server calls), `flightloop.FlightLoopMixin` (dataref reading, the tick) and `probe.ProbeMixin` (the `net_probe` command). The entry file keeps the lifecycle and the command handlers. Methods stay `self._x`, they share state through `self`, and each mixin's docstring lists what it expects from the class. State owned by a mixin is created in its `_init_*` method (`_init_net`, `_init_session`, `_init_flightloop`), called from `__init__`; new state goes in the `_init_*` of the mixin that owns it, not in the entry file. `xplane_plugin/tests/test_composition.py` pins which mixin provides what.
- `version.txt` is the only place the plugin version is written (`scripts/bump_plugin.py` does it, run by the Plugin Release workflow).
- **A PR that changes the plugin adds one release-note file in `xplane_plugin/changes/`** (see its README; the `plugin-changelog` check, not enforced). The Plugin Release workflow (Actions → Plugin Release) collects the files into `CHANGELOG.md` as the next version, tags, and publishes; see `docs/RELEASE.md` §2.
- **Any change to a file in the folder needs `python scripts/make_plugin_depot.py` in the same PR** (`git add` new files first); CI runs it with `--check`. Merging publishes nothing: only a `plugin-v*` tag moves the `plugin-release` branch the updater reads.
- `config.ini` is the user's file: gitignored, created from `config.ini.example` on first run, never in the depot.
- Tests (`xplane_plugin/tests/`) import the plugin through `loader.load_plugin()` as `xplane_plugin.PI_xFlow.PI_xFlow` (`pytest.ini` sets `pythonpath = .`). It re-imports every module each time, so patch names where they are used, e.g. `module.config.ensure_config`. There is no X-Plane in the container: relative-import loading by XPPython3 is only proven on a real install.

---

## v2.0 Roadmap (SPEC.md)

The `docs/SPEC.md` file is the canonical implementation plan. Steps 1–7 follow Phase 1 Step 0 (frontend redesign, already done):

1. Django auth (registration/login/logout)
2. UserProfile model — saves/loads attribute selections per user account
3. `SimSession` and `CheckedItem` models + migrations
4. `/api/check` and `/api/uncheck` JSON endpoints
5. `procedure_detail` annotates items with server-side checked state
6. `data-item-id` on CI rows (already in place)
7. JS polling loop (`/api/poll`, 2–3s interval)

**Important SPEC constraint**: the existing `CheckItem.dataref_expression` field stores legacy xChecklist syntax and must not be altered. A new `auto_check_rule` JSONField will be added separately for v2.0 automation.
