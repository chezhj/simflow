## v2.23.0 (2027-01-02)

### Feat

- **rules**: expose flight phase to rules as a dataref (#143)

### Fix

- **rules**: show cruise entry near the fmc cruise altitude (#148)
- **session**: show route and crew from the flight, not the browser (#146)
- **session**: clear old plan and close open pages when flight ends (#142)
- **content**: fix ovht typo and tat test rule (#141)
- **content**: use takeoff_config_warn for take-off config tests (#140)
- **content**: make cruise entry appear, reject unknown operators (#138)

## v2.22.1 (2026-12-31)

### Fix

- **checklist**: lower take-off config tick threshold to 0.15 (#132)

## v2.22.0 (2026-12-31)

### Feat

- **reports**: add redacted report export endpoint (#133)

## v2.21.0 (2026-12-30)

### Feat

- **report**: report a wrong or missing procedure popup (#127)

### Fix

- **content**: show precruise procedure only while climbing (#128)
- **attributes**: follow the plan for center tank pump items (#123)

## v2.20.0 (2026-12-30)

### Feat

- **waypoint**: show next waypoint and planned fuel remaining (#121)

### Fix

- **plugin**: sort depot lists the same on every platform (#122)
- **flight-phase**: recover cruise phase; fix two content rules (#120)

## v2.19.2 (2026-12-29)

### Fix

- **header**: read wind from weather datarefs on stand (#118)

## v2.19.1 (2026-12-28)

### Fix

- **header**: label wind source, round temp band, space bar (#116)
- **content**: add vatsim radar to atc prep, fix simtoolkitpro typo (#115)

## v2.19.0 (2026-12-27)

### Feat

- **procedures**: tune approach, landing and securing start (#113)

## v2.18.1 (2026-12-27)

### Fix

- **fixture**: tick arrival transition when none on line 2 or 3 (#112)

## v2.18.0 (2026-12-26)

### Feat

- **content**: add auto-check rules to more items (#111)

## v2.17.0 (2026-12-17)

### Feat

- **flightdata**: show departure qnh and wind in the sidebar (#109)
- **panel**: switch sidebar flight data side with the flight phase (#108)
- **header**: show live sim values in the connection bar (#107)
- **session**: share one flight per account, end idle ones (#103)

### Fix

- **content**: make before-takeoff transponder item mandatory (#110)
- **plugin**: don't skip optionals when a hidden item auto-checks (#106)

## v2.16.0 (2026-12-13)

### Feat

- **sidebar**: replace flight info cards with flight data panel (#102)
- **content**: add ofp tokens to cdu and preflight items (#99)
- **detail**: show flight data chips on check items (#98)
- **flightdata**: add ofp token catalogue and resolver (#97)

### Fix

- **profile**: keep active flight data when a different plan is loaded (#100)

## v2.15.3 (2026-12-11)

### Fix

- **ui**: show best available temperature in header and procedures (#95)

## v2.15.2 (2026-12-09)

### Fix

- **content**: count moisture from 0.03 precipitation ratio (#91)

## v2.15.1 (2026-12-09)

### Fix

- **content**: read the temperature at the aircraft, not sea level (#87)

## v2.15.0 (2026-12-06)

### Feat

- **content**: auto-open approach, add x-plane start item (#77)

## v2.14.2 (2026-12-05)

### Fix

- **content**: use the no smoking sign before start flight leg (#76)

## v2.14.1 (2026-12-03)

### Fix

- **idle**: grey out finished procedures in the sidebar (#75)

## v2.14.0 (2026-11-30)

### Feat

- **checklist**: distinguish not-required anti-ice from confirmed (#72)

### Fix

- **picker**: situational detour no longer greys the whole flow (#73)
- **content**: descent ignores autobrake, before takeoff opens sooner (#70)

## v2.13.0 (2026-11-24)

### Feat

- **flight-phase**: start approach on an approach leg (#69)

## v2.12.0 (2026-11-22)

### Feat

- **flight-phase**: detect and show the phase of flight (#68)

## v2.11.2 (2026-11-15)

### Fix

- **idle**: ignore optional items when picking the next procedure (#67)

## v2.11.1 (2026-11-15)

### Refactor

- **content**: rename online attribute to with atc (#66)

## v2.11.0 (2026-11-14)

### Feat

- **attributes**: prefer x-plane over simbrief temperature (#64)

### Fix

- **idle**: count rule-triggered flow procedures as next (#62)

## v2.10.8 (2026-11-14)

### Fix

- **idle**: scroll sidebar to first open procedure (#61)
- **content**: shutdown, landing and ground-services checklist fixes (#60)

## v2.10.7 (2026-11-08)

### Fix

- **db**: use immediate transactions and longer sqlite timeout (#52)

## v2.10.6 (2026-11-07)

### Fix

- **content**: hold-short, wind and anti-ice content fixes (#51)

## v2.10.5 (2026-11-07)

### Fix

- **attributes**: skip temperature prompt in flight (#49)

## v2.10.4 (2026-10-22)

### Fix

- **content**: drop the circle, add a speed guard to before takeoff (#43)

## v2.10.3 (2026-10-12)

### Fix

- **idle**: keep screen on during the idle page too (#38)

## v2.10.2 (2026-10-03)

### Fix

- **rules**: string dataref against a number no longer 500s plugin state

## v2.10.1 (2026-09-30)

### Fix

- **maintenance**: the dry run under-reported the cascade by a whole table

## v2.10.0 (2026-09-28)

### Feat

- **plugin-window**: derive the compatibility window, and bound the gate cache
- **auth**: throttle failed sign-ins with django-axes
- **errors**: custom 404, 500 and CSRF-failure pages
- **maintenance**: retention for flight sessions, logs and expired sessions

### Fix

- **prune-dry-run**: the log-file count was about the wrong computer
- **prune-dry-run**: release the database handle before cleaning up

## v2.9.0 (2026-09-27)

### Feat

- **deploy**: keep logs across deploys, and plan out 5.1 and 5.7
- **plugin**: add xFlow/net_probe to decompose the round trip

### Fix

- **plugin**: correct the mechanism named for the per-connection cost
- **probe**: surface status codes, because a 404 times the wrong thing

### Perf

- **plugin**: pool the HTTP connection instead of rebuilding TLS per call

## v2.8.1 (2026-09-23)

### Fix

- **plugin**: send pilots to the plugin releases, not GitHub's "latest"
- **plugin**: coalesce state posts and rate-limit the backlog warning by time

## v2.8.0 (2026-09-22)

### Feat

- **plugin**: default the flight loop to 2 Hz and make the interval configurable
- **ui**: warn in the browser when the plugin is out of date, and set the window

### Fix

- **plugin-release**: ship config.ini.example so an upgrade cannot clobber settings

### Refactor

- **plugin**: cut over to SHA-256 API keys instead of bridging to them

### Perf

- **plugin**: serialise HTTP onto one worker instead of a thread per call
- **plugin**: cache each dataref's type with its handle
- **ui**: halve the browser poll interval to 750 ms
- **plugin**: store API keys as SHA-256 instead of a password KDF

## v2.7.2 (2026-09-20)

### Fix

- **settings**: point mail at the submission port and mail 500s to the admin

## v2.7.1 (2026-09-19)

### Fix

- **settings**: match Django's mail defaults so the existing .env keys suffice
- **auth**: configure outbound mail and require an email at registration
- **plugin**: resolve API keys by prefix instead of hashing every stored key

### Refactor

- **settings**: drop the FROM_EMAIL alias

## v2.7.0 (2026-09-17)

### Feat

- **content**: set flaps at the hold in 0-10 °C conditions
- **rules**: corridor geo-operator for intersection departures

### Fix

- **content**: fall back to calc_to_cg when the EFB leaves cg_pos at zero
- **content**: mark the APU low oil pressure light as informational
- **content**: correct the descent autobrake guard to lt 2
- **content**: pin each transition rule to its own FMC line
- **content**: auto-check DEP/ARR transitions on SEL or NONE
- **content**: upsert and prune on import instead of wiping the tables
- **content**: roll the content wipe back when the fixture load fails

## v2.6.0 (2026-09-12)

### Feat

- **phase**: make the server authoritative for phase completion

### Fix

- **csrf**: one token helper for both pages, and a config channel for static JS
- **checklist**: stop auto-advance abandoning unchecked warn items
- **plugin**: let the manual check button check blocking warn items
- **poll**: share the dataref snapshot across worker processes

### Refactor

- **js**: extract shared browser helpers and unit-test them

### Perf

- **poll**: stop the per-item queries in the poll and plugin state loops

## v2.5.1 (2026-09-04)

### Fix

- **content**: resolve DualPilot once at session start so solo flights hide dual-only items

## v2.5.0 (2026-08-23)

### Feat

- **content**: auto-check chocks and gate Precruise on level/climbing flight

### Fix

- **content**: tune auto-check and show rules for approach/landing items

## v2.4.0 (2026-08-22)

### Feat

- **flow**: optional "require all visible items" gate mode (no auto-skip)

### Fix

- **poll**: use server-clock cursor so between-poll checks aren't dropped

## v2.3.1 (2026-08-12)

### Fix

- **content**: tighten After Landing show_rule with airspeed band and speedbrake

## v2.3.0 (2026-08-11)

### Feat

- **checklist**: inspect item key/step via Ctrl+Shift+click

### Fix

- **checklist**: warn on safety items hidden only by Informational opt-out

## v2.2.1 (2026-07-31)

### Fix

- **content**: gate Descent Procedure show_rule on flightphase_cruise

## v2.2.0 (2026-07-26)

### Feat

- **content**: allow unattended checklist content import

### Fix

- **content**: resolve fixture path relative to the app, not cwd
- **content**: sync SOP content_version 1.0.1 into fixture and fix release note typo

### Refactor

- **sop**: make the fixture the source for SOP version bumps

## v2.1.0 (2026-07-19)

### Feat

- **checklist**: keep device screen awake during a procedure

### Fix

- **checklist**: keep scroll position steady when the suggestion banner appears
- **content**: correct "decend" typo in ATC descend checklist items
- **content**: repair mojibake and force ASCII on fixture export

## v2.0.1 (2026-07-11)

## v2.0.0 (2026-07-08)

### Feat

- **checklist**: add warn-mode rows for mandatory informational items
- **nav**: add always-visible grouped procedure picker with suggestion banner
- **plugin**: add simflow/report_miss diagnostic command
- **fixtures**: restructure descent into two linked procedures
- **fixtures**: add post-takeoff flight phase procedures and items
- **rules**: add `near` geo-operator for runway proximity
- **checklist**: persist check state across visits and add explicit Reset
- independent plugin/SOP versioning, compatibility handshake, GitHub release workflow
- **ui**: reveal all conditional procedures on idle when sim disconnected
- **ui**: route non-auto-continue procedures to idle and show next steps
- **procedures**: add conditional procedures, idle page, and universal reset
- **debug**: add live rule evaluator panel to the info panel
- **rules**: add ref_index array indexing and abs_diff_lte tolerance op
- **ui**: scroll to next unchecked item on check and page load
- **fixtures**: add live_rule data to attributes and CenterTanks attribute
- **attributes**: add live_rule evaluation and pilot transition prompt
- **logging**: replace 1Hz debug table with per-session audit log
- rebrand project to SimFlow
- **fixture**: add VA attribute and expand auto-check rules
- **rules**: add head: N modifier to fmc_line rule
- **ui**: show skipped items with a distinct dimmed style
- **ui**: add X-Plane initializing connection state
- **fixture**: refine CDU auto-check rules for preflight procedure
- **rules**: add tail and count_gte modifiers to fmc_line rule
- **fixture**: fill auto_check_rules for CDU preflight procedure
- **rules**: add fmc_line op for CDU screen-buffer datarefs
- **plugin**: add gate logic and auto-skip for optional items
- **fixture**: fill auto_check_rule for all items with a dataref_expression
- **rules**: add `ref` and `delta` support to rule evaluator
- **plugin**: implement phase 3 — flight loop, state POST, and session endpoint
- **api**: add Phase 2 rule engine — /api/plugin/state and Zibo datarefs
- **plugin**: phase 3-alpha — xFlow plugin bootstrap and check-next API
- **api**: add JS polling loop and /api/poll endpoint
- **ui**: redesign setup and account pages for large-screen layout
- **simbrief**: parse callsign, block fuel and FINRES+ALTN; harden error handling
- **data**: add Attribute.label and extend FlightInfo with OFP fields
- **checklist**: persist checked state and resume flight at active procedure
- **profile**: save attribute preferences per user account
- **api**: add /api/check and /api/uncheck endpoints
- **session**: add FlightSession models and redesign checklist flow
- **auth**: add UserProfile model and account management pages
- **auth**: add registration, login, logout, and password reset
- **ui**: implement Phase 1 Step 0 frontend redesign

### Fix

- **content**: update speedbrake dataref and add Before Takeoff warn items
- **content**: correct and extend auto_check_rule definitions
- **content**: move Verify LEGS page above Activate in CDU Preflight
- **ui**: show lat/lon coordinates in near-rule debug and fix auto-advance
- **poll**: prevent conditional procedures re-triggering after completion
- **fixtures**: update checklist content
- **debug**: render `near` conditions correctly in debug panel
- **fixtures**: correct vnav_td_dist dataref and stand/gate description
- **plugin**: auto-check optionals whose rule fires instead of always skipping
- **fixtures**: add descent prep show_rule and simplify heading bug rule
- **ui**: correct conditional procedure auto-nav and add idle debug panel
- **fixtures**: restore fmodpack dataref paths to lowercase b738
- **fixtures**: correct go-around rule, fueltruck threshold, waypoint step
- **ui**: prevent manual fallback from blocking auto-nav on reconnect
- **checklist**: enforce DualPilot attribute gate in solo mode
- **plugin**: read double-type datarefs via getDatad
- **ui**: scroll to show one "just completed" item above next unchecked
- **fixtures**: correct dataref casing and push_button typo
- **profile**: don't re-activate user defaults the pilot unchecked
- **fixtures**: require APU_starter_switch=1 for pk=29 auto-check
- **plugin**: trigger and auto-navigate conditional procedures correctly
- **fixtures**: correct auto-check rules and add DualPilot attribute
- **plugin**: detect XPLM type for array datarefs; treat scalar int as bitmask
- **checklist**: Go Around auto-check rules, guard OFP from overriding VA/Online, fix JSON escaping
- **plugin**: correct XPLM type detection, add dump_watch command and WARNING level
- **fixtures**: set cdu-preflight-procedure auto_continue to true
- **fixtures**: add and correct auto_check_rules for multiple items
- **attributes**: prevent plugin-driven attributes from auto-activating
- **fixtures**: add rule and Optional attribute to item 31 (Fuel Pump)
- **fixtures**: gate items 6 and 31 on CenterTanks attribute
- **plugin**: back off exponentially when server is unreachable
- **session**: auto-activate invisible default attributes
- **fixture**: correct auto-check rules for preflight and ground items
- **plugin**: recover automatically when session is replaced
- **plugin**: restore watch list for done items; allow manual promotion of skipped
- **plugin**: read CDU string datarefs via getDatas return value
- **fixture**: resolve duplicate step numbers in CDU procedure
- **setup**: auto-derive OFP conditions and fix session flow
- **ui**: fix role toggle switch styling in info panel
- **tests**: resolve hardcoded absolute path in SimBrief fixture

### Refactor

- **brand**: rebrand simFlow to xFlow across web app and plugin
- **plugin**: extract @require_api_key decorator and add session view

## v0.14.0 (2025-05-21)

### Refactor

- Upgrade Django and Poetry

## v0.13.1 (2025-05-10)

### Fix

- **settings**: Fix bug in static root path

## v0.13.0 (2025-04-23)

### Feat

- Added dual pilot mode
- **checklist**: Added PF/PM/CP/FO
- **simbrief**: Added wire mock & security

## v0.12.1 (2025-03-23)

### Fix

- **modules**: Anyio module dependecy upgrade

## v0.12.0 (2025-03-22)

### Feat

- Added error message to user
- **Profile**: Added simbrief load to set profile

## v0.11.2 (2025-03-01)

### Fix

- Skip empty procedure & data_ref changes

## v0.11.1 (2025-02-20)

### Fix

- **Database**: Fixed multiple references

## v0.11.0 (2025-02-05)

### Feat

- Fixed typos

## v0.10.1 (2025-01-24)

### Fix

- **data**: Fixed attribute of de-icing location

## v0.10.0 (2025-01-21)

### Feat

- File checkils and Icing procedure

### Fix

- **buld**: Added quotes to be sure

## v0.9.2 (2024-01-21)

### Fix

- **database**: Changed conditions below 10

## v0.9.1 (2023-11-21)

### Fix

- **procedures**: Fixed typo and improved testcode

## v0.9.0 (2023-11-11)

### Feat

- **database**: Improved Pushpack checks

### Fix

- Going back with empty checklist

## v0.8.0 (2023-10-20)

### Feat

- **ChecklistsData**: Added recommended safety checks

## v0.7.1 (2023-10-13)

### Fix

- **Profile-Template**: added title and pylint warnings
- **index-template**: Cleaned code & layout

### Refactor

- **Attributes**: Moved color of attributes button to database

## v0.7.0 (2023-10-03)

## v0.6.0alpha (2023-09-22)

## 0.1.0 (2023-09-09)
