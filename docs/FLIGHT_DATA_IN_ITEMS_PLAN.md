# Flight data in checklist items — plan (draft for discussion)

Status: **decisions D1–D6 taken (2026-12-12) · implementation spec: `FLIGHT_DATA_TOKENS_SPEC.md`** · 2026-12-11 · repo checked at `master` (shallow clone)

## 1. Goal

Some check items need a value from the flight plan (SimBrief OFP) or, later, from weather/ATIS or the sim:
"FLT ALT → set cruise ALT" should show **FL370**, "Flaps → as calculated" should show **5**,
"Enter V1, VR, V2" should show **119 / 119 / 130**.

Rules from the owner:

- The value is defined **in the content** (fixture).
- **How** a value is obtained (SimBrief XML path, METAR API, dataref) is **not** in the content.

## 2. What exists today (verified in the repo)

| Area | Finding | Where |
|---|---|---|
| Item text | `CheckItem.item` (50) + `setting` (80), plain text, rendered as-is | `models.py`, `detail.html:135-137` |
| Export | `setting` goes verbatim into the xChecklist export | `export_view.py:55,59` |
| SimBrief parse | `SimBrief.parse_xml` reads 11 fields (origin, dest, elevation, rwy, rwy length, temp, altimeter, flaps, bleed, callsign, block fuel, finres+altn) | `simbrief.py` |
| OFP storage | Stored **twice**: `request.session["sb_*"]` and `FlightInfo` (per `FlightSession`). The sidebar reads `request.session` | `views.py:328-343, 301-317`, `detail.html:26-43` |
| Source precedence | Temperature already chooses sim-over-plan in one place | `temperature.py` |
| Placeholders | Attribute prompts already use `str.format_map` placeholders for live values | `api_views.py:451` `_render_prompt_message` |
| Live values | ADR-005 (live monitors, e.g. N2) parked; idle page has a working live-value pipe | `design-decisions/20261130-live-dataref-monitors.md` |
| Weather spec (June) | Plan/Real/Network + `info_str` was agreed in chat but is **not in the repo**; nothing built | — |
| Content | Items already contain informal placeholders/hardcoded values: 165/166 `<station>, <callsign>`, 220 `As calculated (5)`, 207 `from OFP`, 61 `Based on METAR`, 188–190 `ATIS/METAR` | `checklist_content.json` |
| OFP XML | Carries far more than we parse: trans alt/level, initial altitude, cost index, avg wind, ISA dev, ZFW, payload, V1/VR/V2, flex temp, magnetic course, ILS freq, origin/dest METAR, `params/units` | `tests/dummy.xml`, `tests/cool_situation.xml` |

## 3. Design principles

1. **The content says *what*, the code says *how*.** The content holds a token such as `{ofp.crz_alt}`. The token names the *source family* (`ofp`, `sim`, `atis`; more can be added later) because the pilot has to see whether a value is planned or observed. It never names an XML path, an API or a dataref.
2. **Display only.** A token never checks, gates or compares anything (the mismatch idea stays rejected).
3. **Missing data degrades to the SOP text.** With no OFP the item reads exactly as it does today.
4. **Server-side resolution.** The browser gets finished values and never calls an external API.
5. **One catalogue in code, with the fixture validated against it.** An unknown token fails a test, not a flight.

## 4. Content model

### D1 (recommended): a new field `CheckItem.info`

The field holds a short template of literal text and tokens, with segments separated by ` · `.

```
setting: "As calculated"
info:    "{ofp.to_flaps}"

setting: "Set on cruise ALT"
info:    "{ofp.crz_alt}"

setting: "LSK 1R,2R,3R to copy calculated"
info:    "V1 {ofp.v1} · VR {ofp.vr} · V2 {ofp.v2}"

setting: "Based on METAR"
info:    "{atis.dep_qnh} · {sim.baro}"   ← later phases; hidden until those providers exist
```

Rendering rules:

- Each token becomes a **chip** coloured by its source (OFP / SIM / ATIS). Literal text stays plain.
- If a segment has an unresolved token, **that segment is dropped**. If nothing is left, the info row is not rendered at all.
- Values are escaped. Rendering goes through the template with no `mark_safe` on content.

Why not put tokens inside `setting`:

- `setting` is exported verbatim to xChecklist, so the raw `{ofp.v1}` would leak into the export.
- With no OFP, a sentence with a hole in it reads worse than the plain SOP text.
- `setting` stays SOP-true and readable in admin and the fixture diff.

Alternative (not recommended): tokens inside `setting`, with a fallback syntax such as `{ofp.to_flaps|as calculated}`. That means one field, but the export and the missing-data handling both get more complicated.

## 5. Token catalogue v1 (OFP only)

Code: `checklist/flightdata/catalogue.py`. Each entry has the key, label, unit, formatter and source. Example values are from `cool_situation.xml`.

| Token | Chip label | Example | Notes |
|---|---|---|---|
| `ofp.orig` / `ofp.dest` / `ofp.altn` | ORIG / DEST / ALTN | EKAH / EHAM / EHEH | |
| `ofp.callsign` | C/S | TRA4D | |
| `ofp.flight_no` | FLT | TRA344 | airline + number |
| `ofp.orig_rwy` / `ofp.dest_rwy` | RWY | 10R / 06 | |
| `ofp.orig_rwy_hdg` | HDG | 096 | TLR magnetic course of the planned runway |
| `ofp.orig_elev` / `ofp.dest_elev` | ELEV | 82 ft / −11 ft | Landing ALT (item 46) |
| `ofp.orig_trans_alt` / `ofp.dest_trans_lvl` | TA / TL | 3000 / FL040 | |
| `ofp.crz_alt` | CRZ | FL370 | |
| `ofp.ci` | CI | 20 | |
| `ofp.avg_wind` | WIND | 097/048 | |
| `ofp.isa_dev` | ISA | −3 | |
| `ofp.zfw` | ZFW | 44.1 t | unit from `params/units` |
| `ofp.block_fuel` / `ofp.reserve` / `ofp.finres_altn` | BLOCK / RES / FINRES | 4882 / 847 / 1862 kg | |
| `ofp.payload` | PAYLOAD | 1000 kg | |
| `ofp.to_flaps` / `ofp.to_bleed` | FLAPS / BLEED | 5 / ON | |
| `ofp.to_flex` | SEL | 54 °C | empty means no assumed temp, so the segment is dropped |
| `ofp.v1` / `ofp.vr` / `ofp.v2` | V1 / VR / V2 | 119 / 119 / 130 | |
| `ofp.orig_ils` | ILS | 111.90 | |

Sources (agreed 2026-12-11): **`ofp`** (SimBrief), **`sim`** (live dataref from the plugin snapshot), **`atis`** (network ATIS, METAR as fallback). The list is open: a new source is a new provider plus catalogue entries, with no change to the content format. This replaces the June `real`/`netw` split.

- `sim.*` values change every poll, so they are the only tokens the poll must carry (a `flight_data` field with the values for the visible items' `sim.*` tokens). A `sim` token names a catalogue entry such as `sim.oat`. The content never contains the dataref path. The catalogue entry is also what puts the dataref on the plugin watch list.
- `atis.*` uses `dep_`/`arr_` keys (`atis.dep_qnh`, `atis.arr_rwy`), fetched server-side and cached.

## 6. Architecture

```
checklist/flightdata/
  catalogue.py      Token(key, source, label, unit, fmt) — the only list of valid tokens
  providers/ofp.py  OFP XML → {key: raw value}; uses the catalogue's XML mapping
  resolve.py        values_for(flight_session) → {key: Value(text, source)}
  render.py         render_info(template, values) → [Segment(literal | chip)]
```

- **Parsing:** `SimBrief.parse_xml` keeps its current attributes for compatibility and additionally returns the `ofp` dict.
- **Storage (D2, recommended):** a new `FlightInfo.ofp` JSONField holds the whole dict. That is one migration now, and new tokens never need another one. `FlightInfo` becomes the single store, and the sidebar moves to the resolver too.
- **Render:** `procedure_detail` attaches `item.info_segments`. `detail.html` adds a `.ci-info` row below `.ci-setting`.
- **Poll:** not needed for OFP, which is static per flight. Phase 2/3 (METAR/ATIS refresh) and `sim.*` will add a poll field later.
- **Units:** read `params/units` (kgs/lbs) and format accordingly. Never assume kg.

## 7. Validation and tests

- `test_fixture_content`: every token in every `info` exists in the catalogue.
- Parser tests against `dummy.xml` and `cool_situation.xml`, including an empty `flex_temperature` and a non-planned runway.
- Renderer tests: all resolved, partly resolved (segment dropped), nothing resolved (no row), an unknown token, and HTML in a value (escaped).
- Content changes go through the fixture plus a `content_version` bump. The new field also shows up in the fixture as `"info": ""`.

## 8. Rollout (Claude Code steps, each a separate PR)

1. `feat(flightdata)`: catalogue, OFP provider, `FlightInfo.ofp`, renderer and tests. No UI and no content change.
2. `feat(detail)`: `CheckItem.info` field (migration), `.ci-info` chips in `detail.html` and the CSS.
3. `feat(content)`: retrofit the items in §9 and bump `content_version`.
4. `refactor(sidebar)`: sidebar cards read from the resolver, and the duplicate `request.session["sb_*"]` reads are removed.
5. Later: the `sim` provider (poll field; overlaps ADR-005), then `atis`.

## 9. Content retrofit candidates (from the current fixture)

| pk | Procedure · item | setting (new) | info |
|---|---|---|---|
| 45 | Preflight · FLT ALT | Set on cruise ALT | `{ofp.crz_alt}` |
| 46 | Preflight · Landing ALT | Set on arr airport ALT | `{ofp.dest_elev}` |
| 53 | Preflight · Heading | Set to RWY heading | `{ofp.orig_rwy} · HDG {ofp.orig_rwy_hdg}` |
| 165 | Connect to ATC · Radio check | `<station>, <callsign>, radio check, <freq>` | `{ofp.callsign}` |
| 166 | Connect to ATC · IFR clearance | (unchanged) | `{ofp.callsign} · {ofp.dest}` |
| 170–172 | CDU · ROUTE page | Origin / Destination / Flight number | `{ofp.orig}` / `{ofp.dest}` / `{ofp.flight_no}` |
| 174 | CDU · DEP page · RWY | Select RWY | `{ofp.orig_rwy}` |
| 177 | CDU · ARR page · RWY | Select RWY | `{ofp.dest_rwy}` |
| 206 | CDU · ZFW | Enter ZFW | `{ofp.zfw}` |
| 207 | CDU · Reserves | Enter reserve fuel | `{ofp.finres_altn}` |
| 208 | CDU · Cost Index | Enter cost index | `{ofp.ci}` |
| 209 | CDU · Crz Wnd | Enter TOC / avg wind | `{ofp.avg_wind}` |
| 210 | CDU · ISA Dev | Enter ISA DEV | `{ofp.isa_dev}` |
| 211 | CDU · Crz Alt | Enter CRZ ALT | `{ofp.crz_alt}` |
| 212 | CDU · Trans Alt | Verify with departure airport | `{ofp.orig_trans_alt}` |
| 220 | CDU · Flaps | As calculated *(was "As calculated (5)")* | `{ofp.to_flaps}` |
| 225 | CDU · V1, VR, V2 | LSK 1R,2R,3R to copy calculated | `V1 {ofp.v1} · VR {ofp.vr} · V2 {ofp.v2}` |
| 226 | CDU · SEL | Enter assumed temperature | `{ofp.to_flex}` |
| 136 | EFB · Fuel & W&B | Set req. fuel and CG% | `{ofp.block_fuel} · {ofp.payload}` |
| 61 | Preflight · QNH | Based on ATIS | `{atis.dep_qnh} · {sim.baro}` *(later)* |
| 216 | CDU · OAT | Enter outside air temperature | `{sim.oat}` |
| 188–190 | Descent · TL / QNH / wind | ATIS/METAR | `{ofp.dest_trans_lvl}` now, `{atis.arr_*}` later |

## 10. Decisions (2026-12-12)

- **D1 — separate `info` field: yes.** Note for later: with more sources the same quantity can come from several places (e.g. QNH: plan < ATIS < live dataref). A later phase adds **precedence tokens** (working name `best.dep_qnh`): the catalogue lists the candidate tokens in order, the resolver picks the first available one, and the chip shows the source of the value that won. This is the same pattern `temperature.py` already uses for OAT (sim over plan). The content still only names the token and never contains the rule.
- **D2 — `FlightInfo.ofp` is the single store: yes. Plan values show as soon as a plan is loaded.** Check items can only be opened with an active flight session (`procedure_detail` redirects to setup otherwise), and before *Start* the setup page already shows the plan values. So items always read `FlightInfo.ofp`. The gap to close: *Get plan* during an active session must upsert `FlightInfo` (today it writes only `request.session`). See the spec, §4.5.
- **D3 — labels come from the catalogue only: yes, for now.** It may be revisited together with the precedence tokens.
- **D4 — `sim.*` tokens: later phase.** They must update with the poll (like N1/N2 in ADR-005), so they belong with that work.
- **D5 — `ofp.orig_metar` / `ofp.dest_metar`: add them.** They are a fallback when no live ATIS/METAR is available. The chip label says OFP, so it is clear this is weather at planning time.

## 10a. SimBrief JSON vs XML

SimBrief returns the same OFP as JSON when `&json=v2` is added (v2 is recommended; `json=1` has known formatting problems). **Decision: stay on XML for this feature.**

- The content is the same in both formats, so switching gains no new data.
- Parsing cost is negligible either way (one ~145 KB document, once per *Get plan*).
- The catalogue's source mapping keeps the format inside the OFP provider. A later switch touches only `providers/ofp.py`, its test fixtures (`dummy.xml`, `cool_situation.xml`) and the WireMock mapping. It does not touch content, the resolver or the templates.
- A possible later reason to switch: with JSON v2, the parsed dict could be stored raw and new tokens would become pure path lookups. That is not needed now.

## 10b. Expected performance effects

| Area | Effect in v1 (OFP only) | Why |
|---|---|---|
| *Get plan* | none noticeable | Same single HTTP call. Reading ~30 fields instead of 11 from a tree that is already parsed costs microseconds. The network call (10 s timeout) is still the only real cost. |
| Storage | ~1–2 KB JSON per flight session | Only the extracted values are stored, never the raw OFP (~145 KB). `checklist_prune` already cleans up old sessions. |
| Procedure page render | +0–1 small query, plus a few µs per item | `info` comes with the items that are already loaded. `FlightInfo` is one indexed lookup by `flight_session` (or `select_related`). Rendering a template is one precompiled regex over a short string (~40 items). `test_query_counts` must stay within its ceiling, and a check for this goes into PR 1. |
| Poll (every ~750 ms) | **zero** | OFP chips are rendered server-side when the page loads and are not in the poll. This is the main reason v1 is effectively free. |
| Plugin / watch list | zero | OFP tokens do not touch datarefs. |
| Browser | negligible | A few extra spans per row. One CSS container query, no JS. |
| Content import | negligible | One more text field per item in the fixture and the content hash. |

Watch-outs for later phases, not for v1:

- **`sim.*`** adds values to the poll response, but only the tokens of the items that are visible. The values are already in `last_datarefs`, so there is no extra query. Each new `sim.*` token adds one dataref to the plugin watch list.
- **`atis.*`** must never fetch an external API inside a request or the poll. On Passenger there are no background workers, so the pattern is: cache per ICAO with a TTL, fetch at most once per TTL with a short timeout, and show the cached value (or nothing) while a fetch is pending or has failed. This is the only place in the whole feature with a real performance risk, so it gets its own spec.

## 11. Placement per screen size (proposal)

| Situation | Item row | Sidebar |
|---|---|---|
| Phone, and tablet in portrait | Chips on a line under the SOP text | Phone: off-canvas, with the Flight data panel at its top. Portrait tablet (≥600): the sidebar is already visible, and the panel sits at its top |
| Tablet in landscape, full screen | **Value column**: a fixed ~300 px column, right-aligned before the role badge, so values line up vertically down the procedure | **Flight data panel** replaces the 4 cards: tabs OFP / SIM / ATIS, a DEP/ARR toggle and a 2-column field grid |

**Switching rule:** use a CSS container query on the item list, not a viewport media query. The value column appears when the list itself is at least ~700 px wide (`container-type: inline-size` on the list, `@container (min-width: 700px)`). Reason: the sidebar takes 270–300 px, so viewport width says little about the room an item row has. A large tablet in portrait (1024 px wide) still leaves a list of only ~680 px. The rule follows the real space, with no device sniffing and no orientation media query. This is plain CSS and needs no toolchain.

Same markup for both layouts: one `.ci-info` element, placed after `.ci-content`. Below the threshold it wraps to its own line under the text (flex-wrap, `flex-basis: 100%`, indented to the text). Above it, it becomes the fixed column. No duplicate DOM, and no JS.

Linking the two: the active (next unchecked) item highlights its tokens in the Flight data panel. Tapping a row does the same. The row answers "what do I enter now"; the panel answers "what do all sources say".

Mock: see the "SimFlow — flight data chips" design artifact (phone with three states, content-vs-code diagram, tablet landscape with value column and Flight data panel).
