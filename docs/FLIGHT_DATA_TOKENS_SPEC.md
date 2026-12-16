# Flight data tokens in check items — implementation spec

**Status:** ready for Claude Code · 2026-12-12
**Design background:** `FLIGHT_DATA_IN_ITEMS_PLAN.md` (decisions D1–D6, performance analysis)
**Visual reference:** design canvas "SimFlow — flight data chips", with three artboards: phone states, the content-vs-code split, and the tablet landscape view. Where the mock and this spec differ, **this spec wins**. In particular, chip labels come from the catalogue (see §4.3).

---

## 1. Summary

Check items can show values from the flight plan (SimBrief OFP) next to their SOP text, for example "Flaps — As calculated" plus a chip **FLAPS 5**. The content (the fixture) only says *which* value to show, as a token like `{ofp.to_flaps}`. *How* that value is obtained lives only in code, in a token catalogue plus one provider per source.

This version covers the `ofp` source only. `sim` (live datarefs) and `atis` follow in later phases, use the same format, and need no change to the content model.

## 2. Hard rules

1. The content never contains an XML path, API, dataref path or precedence rule. It only contains tokens that exist in the catalogue.
2. Tokens are **display only**. They never check, gate, skip or compare items. The rule engine is untouched.
3. **Missing data falls back to today's text.** With no plan loaded, every item renders exactly as it does now.
4. Resolution happens **server-side, when the page renders**. In this version **nothing is added to the poll response**.
5. `CheckItem.setting` is not changed in meaning, and the xChecklist export (`export_view.py`) keeps using `setting` only. Tokens must never appear in the export.
6. Do not touch `dataref_expression` or `show_expression`; they are legacy and frozen.
7. Plain CSS and vanilla JS only. No build toolchain.

## 3. Current state (verified at `master`)

- `CheckItem` has `item` (50 characters) and `setting` (80 characters), rendered in `detail.html` inside `.ci-content`.
- `procedure_detail` (`views.py:873`) **requires an active `FlightSession`** and redirects to setup otherwise. So check items are only ever rendered with a session. Before *Start*, the setup page (`profile.html`) already shows the plan values from `request.session`.
- `SimBrief.parse_xml` (`simbrief.py`) extracts 11 values. `_fetch_and_cache_simbrief` (`views.py:328`) writes them to `request.session["sb_*"]` only.
- `FlightInfo` (one-to-one with `FlightSession`, `related_name="flight_info"`) is created **only** in `_create_flight_session` (`views.py:301`), and only when plan data exists. *Get plan* during an active session does **not** update it.
- The sidebar cards in `detail.html:26-43` read `request.session.sb_*` directly. Temperature goes through `temperature.temperature_info()`, which prefers the sim value over the plan value, and is updated by the poll through `data-temp-value`.
- The latest migration is `0041`.
- The content workflow (see CLAUDE.md): edit `checklist/fixtures/checklist_content.json`, bump `content_version` (`scripts/bump_content_version.py`), and deploy with `checklist_content import --prune`.

## 4. Design

### 4.1 Model changes (migration `0042`)

```python
class CheckItem(models.Model):
    ...
    info = models.TextField(
        blank=True,
        default="",
        help_text="Optional flight-data line shown under/next to the setting. "
                  "Literal text and catalogue tokens like {ofp.to_flaps}; "
                  "segments separated by ' · '. Display only. "
                  "Never exported to xChecklist.",
    )

class FlightInfo(models.Model):
    ...
    ofp = models.JSONField(
        default=dict,
        blank=True,
        help_text="Resolved OFP token values {token_key: raw string}, written by "
                  "flightdata.providers.ofp. Source for check-item chips.",
    )
```

The existing scalar fields on `FlightInfo` stay as they are and keep being filled. Nothing is removed in this work.

### 4.2 Package `checklist/flightdata/`

```
checklist/flightdata/
  __init__.py
  catalogue.py        # Token definitions; the only list of valid tokens
  providers/
    __init__.py
    ofp.py            # extract(root: Element) -> dict[str, str]
  resolve.py          # values_for(flight_session) -> dict[str, Value]
  render.py           # render_info(template, values) -> list[Segment]
```

**`catalogue.py`**

```python
@dataclass(frozen=True)
class Token:
    key: str          # "ofp.to_flaps"
    source: str       # "ofp" (later "sim", "atis")
    label: str        # chip label, e.g. "FLAPS"
    unit: str = ""    # display suffix, may be filled at format time (kg/lb)

TOKENS: dict[str, Token]          # built once at import
SOURCES = ("ofp",)                # later: "sim", "atis"
```

The catalogue holds labels and units only. Extraction rules live in the provider, so the catalogue stays free of source details. Two invariants are checked by a test: every token the provider can emit is in `TOKENS`, and every `ofp.*` token in `TOKENS` is emitted by the provider for at least one of the two test XMLs, or is listed in an explicit `KNOWN_ABSENT_IN_FIXTURES` set with a reason.

**`providers/ofp.py`**: `extract(root) -> dict[str, str]`

- Input is the parsed XML root that `SimBrief.parse_xml` already has. It is called from there and stored on the instance as `self.ofp`.
- Output is a flat dict of **display-ready strings**. A token whose source is missing, empty, or fails to parse is **left out**, never stored as `""` or `None`.
- **Planned TLR runway:** the `tlr/takeoff/runway` element whose `identifier` equals `origin/plan_rwy`, the same rule `simbrief.py` uses today. If there is no match, all `to_*`, `v1`/`vr`/`v2`, `orig_rwy_hdg` and `orig_ils` tokens are left out.
- **Units:** `params/units` (`kgs` or `lbs`) selects the mass suffix (`kg` or `lb`, and `t` or `klb` for ZFW). If it is missing, assume `kgs`, and add a test for that case.
- **Minus sign:** use U+2212 `−` for negative values on display.

| Token | Label | Source (XML, relative to root) | Formatting → example (`cool_situation.xml`) |
|---|---|---|---|
| `ofp.orig` | ORIG | `origin/icao_code` | as is → `EKAH` |
| `ofp.dest` | DEST | `destination/icao_code` | `EHAM` |
| `ofp.altn` | ALTN | `alternate/icao_code` | `EHEH` |
| `ofp.callsign` | C/S | `atc/callsign` | `TRA4D` |
| `ofp.flight_no` | FLT | `general/icao_airline` + `general/flight_number` | concatenated; airline missing → number only → `TRA344` |
| `ofp.orig_rwy` | RWY | `origin/plan_rwy` | `10R` |
| `ofp.dest_rwy` | RWY | `destination/plan_rwy` | `06` |
| `ofp.orig_rwy_hdg` | HDG | planned TLR runway `magnetic_course` | int, zero-padded to 3 → `096` |
| `ofp.orig_ils` | ILS | planned TLR runway `ils_frequency` | as is → `111.90` |
| `ofp.orig_elev` | ELEV | `origin/elevation` | `82 ft` |
| `ofp.dest_elev` | ELEV | `destination/elevation` | `−11 ft` |
| `ofp.orig_trans_alt` | TA | `origin/trans_alt` | int → `3000` |
| `ofp.dest_trans_lvl` | TL | `destination/trans_level` | FL + int/100 zero-padded to 3 → `FL040` |
| `ofp.crz_alt` | CRZ | `general/initial_altitude` | FL + int/100 → `FL370` |
| `ofp.ci` | CI | `general/costindex` | int → `20` |
| `ofp.avg_wind` | WIND | `general/avg_wind_dir`, `general/avg_wind_spd` | `ddd/ss` with dir padded to 3 → `097/48` |
| `ofp.isa_dev` | ISA | `general/avg_temp_dev` | signed int (`+2`, `0`, `−3`) → `−3` |
| `ofp.zfw` | ZFW | `weights/est_zfw` | /1000, 1 decimal, `t` or `klb` → `44.1 t` |
| `ofp.payload` | PAYLOAD | `weights/payload` | int + unit → `1000 kg` |
| `ofp.block_fuel` | BLOCK | `fuel/plan_ramp` | int + unit → `4882 kg` |
| `ofp.reserve` | RES | `fuel/reserve` | int + unit → `847 kg` |
| `ofp.finres_altn` | FINRES | `fuel/reserve` + `fuel/alternate_burn` | sum, same rule as `simbrief.py` → `1862 kg` |
| `ofp.to_flaps` | FLAPS | planned TLR runway `flap_setting` | `5` |
| `ofp.to_bleed` | BLEED | planned TLR runway `bleed_setting` | `ON` |
| `ofp.to_flex` | SEL | planned TLR runway `flex_temperature` | int + ` °C` → `54 °C`; empty → absent |
| `ofp.v1` / `ofp.vr` / `ofp.v2` | V1 / VR / V2 | planned TLR runway `speeds_v1` / `speeds_vr` / `speeds_v2` | int → `119` / `119` / `130` |
| `ofp.orig_metar` | METAR | `origin/metar` | whitespace collapsed, stripped |
| `ofp.dest_metar` | METAR | `destination/metar` | same as above |
| `ofp.orig_wind` | WIND | wind group of `origin/metar` | `097/8`, `097/8G25`, `VRB/6`; KT winds only |
| `ofp.orig_qnh` | QNH | pressure group of `origin/metar` | `1030 hPa` (`Q`) or `29.92 inHg` (`A`) |

Notes:
- `dummy.xml` has an empty `general/*` block (initial altitude, CI, wind, ISA, flight number). This is the natural test for "absent".
- Do **not** guess more XML paths. If a needed value is not in the two fixtures, leave the token out of v1 and note it in the PR.

**`resolve.py`**

```python
@dataclass(frozen=True)
class Value:
    text: str
    source: str      # "ofp"
    label: str       # from catalogue

def values_for(flight_session) -> dict[str, Value]:
    """All resolvable token values for this session. Empty dict when there is
    no FlightInfo or no OFP loaded. One query at most (FlightInfo by session)."""
```

- Read `FlightInfo.ofp` through `flight_session.flight_info`, catching `FlightInfo.DoesNotExist` and returning `{}`.
- Drop keys that are not in the catalogue. This protects against stale stored data after a token rename.
- This function is the single entry point. Later sources (`sim`, `atis`) and precedence tokens plug in here, so callers never know where values come from.

**`render.py`**

```python
@dataclass(frozen=True)
class Part:
    text: str = ""          # literal text, when not a chip
    chip: Value | None = None
    token: str = ""         # token key, for data-token attribute

def render_info(template: str, values: dict[str, Value]) -> list[list[Part]]:
    """Segments that can be shown, each a list of parts. [] = render nothing."""
```

Rules:
- Split the template on `" · "` (space, U+00B7, space). Strip each segment, and ignore empty segments.
- Token regex: `\{([a-z]+\.[a-z0-9_]+)\}`, compiled once at module level.
- A segment is **dropped** if any of its tokens is unknown or has no value.
- Text outside tokens becomes a literal `Part`. Chips always show the catalogue label, so authors **should not** repeat the label as literal text: write `{ofp.v1} · {ofp.vr} · {ofp.v2}`, not `V1 {ofp.v1} …`.
- The function never raises on bad input. A malformed brace counts as literal text, and the fixture test (§6) catches it.
- No HTML is built in Python. The template renders the parts, so Django autoescaping applies. No `mark_safe`.

### 4.3 Chip appearance

- The chip shows `[LABEL] value`. The label is small, uppercase and bold; the value is monospace and semibold.
- The **colour is set by the source.** `ofp` uses teal: background `#DDF2EA`, text `#0B5442`, border `#A9DCC9`. Add these as custom properties in `tokens.css` (`--color-src-ofp-bg`, `-fg`, `-border`). Reserve the names for `sim` (dark ink) and `atis` (blue), but don't define them yet.
- The source name is never shown as a visible word in v1. Give the chip a `title` and an accessible name such as `OFP: FLAPS 5`.
- Markup: `<span class="info-chip info-chip--ofp" data-token="ofp.to_flaps" title="OFP: FLAPS 5"><span class="info-chip-label">FLAPS</span>5</span>`. Separate segments with a gap only, with no separator glyph.

### 4.4 Layout (decision D6)

The same markup is used in every layout. One `.ci-info` element is placed in `.ci-inner`, **after `.ci-content` and before `.ci-badges`**.

- **Narrow** (phone, and tablet in portrait): `.ci-info` wraps onto its own line under the name and setting, indented to line up with the text. Use `flex-wrap: wrap` on `.ci-inner`, `flex-basis: 100%` and `order` on `.ci-info` so it comes after the badges, and `margin-left` equal to the checkbox width plus the gap.
- **Wide** (tablet in landscape, full screen): `.ci-info` becomes a fixed column of about 300 px, with chips aligned right and wrapping inside the column, sitting before the badges. `.ci-inner` does not wrap.
- **Switching rule:** a CSS container query, **not** a viewport media query. Give `.checklist-scroll` `container-type: inline-size`, and use `@container (min-width: 700px) { … wide rules … }`. The reason is that the sidebar takes 270–300 px, so the viewport says little about the room an item row has. For example, a large iPad in portrait is 1024 px wide but leaves the list only about 680 px.
- When `render_info` returns `[]`, the template outputs **no** `.ci-info` element at all, so today's layout is unchanged.
- Check that `.ci-name` and `.ci-setting` (`white-space: nowrap` plus ellipsis) still truncate sensibly in the wide layout with the 300 px column. If the text column drops below about 220 px at exactly 700 px, raise the threshold. Don't shrink the font to fit.

### 4.5 SimBrief and session flow

1. `SimBrief.parse_xml` sets `self.ofp = ofp.extract(root)` in addition to the current attributes. It must not raise: if the extraction fails, `self.ofp = {}` and the error is logged, so the existing fields still work.
2. `_fetch_and_cache_simbrief` also stores `request.session["sb_ofp"] = sb.ofp`. Add `"sb_ofp"` to `_FLIGHT_SESSION_KEYS`.
3. `_create_flight_session` copies `simbrief_data["ofp"]` into `FlightInfo.ofp` (extend `_get_simbrief_session_data` with `"ofp": request.session.get("sb_ofp", {})`).
4. **New:** *Get plan* while a session is active (the `get_plan` branch in `profile_view`) **upserts** the session's `FlightInfo` with `update_or_create(flight_session=…, defaults={all current scalar fields + ofp})`. This covers both "started without a plan, loaded one later" and "reloaded the plan". The existing `sb_ofp_mismatch` logic is unchanged.
5. `procedure_detail`: compute `values = values_for(flight_session)` once, then for each item in `check_items` set `item.info_segments = render_info(item.info, values)` (only when `item.info` is non-empty). Template:

```django
{% if item.info_segments %}
  <div class="ci-info">
    {% for segment in item.info_segments %}
      <span class="ci-info-seg">
        {% for part in segment %}
          {% if part.chip %}
            <span class="info-chip info-chip--{{ part.chip.source }}"
                  data-token="{{ part.token }}"
                  title="{{ part.chip.source|upper }}: {{ part.chip.label }} {{ part.chip.text }}">
              <span class="info-chip-label">{{ part.chip.label }}</span>{{ part.chip.text }}
            </span>
          {% else %}{{ part.text }}{% endif %}
        {% endfor %}
      </span>
    {% endfor %}
  </div>
{% endif %}
```

### 4.6 Sidebar: Flight data panel (PR 4)

The four static cards in `detail.html:26-43` become one **Flight data panel**:

- A DEP/ARR toggle (two buttons, at least 44 px tall) and a two-column grid of fields. In this version there is **no source tab bar**; it appears automatically once a second source exists (render it only when `len(available_sources) > 1`).
- The fields are defined in code (`catalogue.PANEL_FIELDS = {"dep": [...], "arr": [...]}`), not in content:
  - DEP: `ofp.orig`, `ofp.orig_rwy`, `ofp.orig_elev`, `ofp.orig_qnh`, **Temp** (keep `temperature_info()` and the `data-temp-value` / `data-temp-source` hooks exactly as they are; the poll updates them), `ofp.orig_wind`, `ofp.to_flaps`, `ofp.v1`/`vr`/`v2` (one cell), `ofp.orig_trans_alt`, `ofp.crz_alt`
  - ARR: `ofp.dest`, `ofp.dest_rwy`, `ofp.dest_elev`, `ofp.dest_trans_lvl`, `ofp.altn`, `ofp.finres_altn`
- A missing value shows as `—`. The field stays in place, so the grid does not jump.
- **Default DEP or ARR:** ARR once the flight phase (`flight_phase.describe(...)`, the same value the poll sends) is at cruise or later, otherwise DEP. The pilot's toggle is not persisted in this version. If the phase names are not clearly ordered in `flight_phase.py`, default to DEP and note it in the PR.
- Every field carries `data-token`. **Optional (PR 4b, only if cheap):** highlight the panel fields whose tokens match the chips of the first open item, the frontier. Only do this if the frontier is already known client-side, from what the poll or gate logic sends today. Tapping a row must keep its current meaning (check/uncheck). The tap-to-highlight in the mock is only for the demo.
- On the phone, the panel sits at the top of the off-canvas sidebar.
- Remove the sidebar's direct `request.session.sb_*` reads. Values come from `values_for()`.

## 5. Content changes (PR 3)

Edit the fixture, then bump `content_version` (minor) using the normal workflow. Only the items below get an `info` value. **Item 220's `setting` changes** (the hardcoded `(5)` is removed). No other `setting` changes.

| pk | Item | `setting` | `info` |
|---|---|---|---|
| 45 | FLT ALT | unchanged | `{ofp.crz_alt}` |
| 46 | Landing ALT | unchanged | `{ofp.dest_elev}` |
| 53 | Heading | unchanged | `{ofp.orig_rwy} · {ofp.orig_rwy_hdg}` |
| 165 | Radio Check | unchanged | `{ofp.callsign}` |
| 166 | IFR Clearence | unchanged | `{ofp.callsign} · {ofp.dest}` |
| 170 | ROUTE PAGE — Origin | unchanged | `{ofp.orig}` |
| 171 | ROUTE PAGE — Destination | unchanged | `{ofp.dest}` |
| 172 | ROUTE PAGE — Flight Number | unchanged | `{ofp.flight_no}` |
| 174 | DEP PAGE — Select RWY | unchanged | `{ofp.orig_rwy}` |
| 177 | ARR PAGE — Select RWY | unchanged | `{ofp.dest_rwy}` |
| 206 | ZFW | unchanged | `{ofp.zfw}` |
| 207 | Reserves | unchanged | `{ofp.finres_altn}` |
| 208 | Cost Index | unchanged | `{ofp.ci}` |
| 209 | Crz Wnd | unchanged | `{ofp.avg_wind}` |
| 210 | Isa Dev | unchanged | `{ofp.isa_dev}` |
| 211 | Crz Alt | unchanged | `{ofp.crz_alt}` |
| 212 | Trans Alt | unchanged | `{ofp.orig_trans_alt}` |
| 220 | Flaps | `As calculated` (was `As calculated (5)`) | `{ofp.to_flaps}` |
| 225 | Enter V1,Vr,V2 | unchanged | `{ofp.v1} · {ofp.vr} · {ofp.v2}` |
| 226 | SEL | unchanged | `{ofp.to_flex}` |
| 136 | Fuel & Weight Balance | unchanged | `{ofp.block_fuel} · {ofp.payload}` |
| 188 | Transition Flight Level (FMC) | unchanged | `{ofp.dest_trans_lvl}` |
| 189 | ISA/QNH (FMC) | unchanged | `{ofp.dest_metar}` |

- Confirm each pk and item name against the fixture before editing. If something doesn't match, stop and report it; don't guess.
- Confirm that `checklist_content import` handles a fixture where items **without** an `info` key keep the default `""`, or else add `"info": ""` to all check items. Choose whichever the import code supports cleanly, and add a test for it.

## 6. Tests

**Provider (`test_flightdata_ofp.py`)**
- Both fixture XMLs: assert the exact display string for every token listed in §4.2 that is present in each file. Use the examples from `cool_situation.xml` above, and read `dummy.xml` values from the file itself; don't hardcode guesses.
- `dummy.xml`: the empty `general/*` tokens are absent, not `""`.
- No matching TLR runway: all `to_*`, V-speed, `orig_rwy_hdg` and `orig_ils` tokens are absent.
- `flex_temperature` empty: `ofp.to_flex` is absent.
- `params/units` = `lbs`: mass tokens use `lb` and `klb`. `params/units` missing: `kg` is assumed.
- Negative elevation uses U+2212.
- Malformed numeric input: that token is absent and the rest is still extracted, with no exception.

**Catalogue / fixture (extend `test_fixture_content.py`)**
- Every token in every `CheckItem.info` in the fixture exists in `TOKENS`.
- No unbalanced or malformed `{…}` in any `info`.
- No `{` appears in any `setting`. This guards the xChecklist export.
- `render_info(item.info, {})` returns `[]` for every fixture item.

**Renderer (`test_flightdata_render.py`)**
- All tokens resolved, one segment missing (that segment dropped), nothing resolved (`[]`), an unknown token (segment dropped), an empty template, literal-only text, and a value containing `<script>`, which must be escaped in the rendered template (do this one as a view test).

**Flow / views**
- *Get plan* → `request.session["sb_ofp"]` is set.
- *Start* with a plan → `FlightInfo.ofp` is filled.
- *Get plan* during an active session updates `FlightInfo.ofp`, including when `FlightInfo` did not exist yet.
- `procedure_detail` renders chips for an item with `info` when there is a plan, and **no `.ci-info` element** without one.
- The xChecklist export output is byte-identical before and after PR 3. Snapshot it in a test.
- `test_query_counts`: the procedure page stays within its current ceiling. At most **+1** query is allowed (`FlightInfo`), and `select_related` is preferred.

**Sidebar (PR 4)**
- The DEP and ARR fields render. A missing value shows `—`. The temperature hooks (`data-temp-value`, `data-temp-source`) are still present, and the existing JS tests pass.

## 7. Performance acceptance

- No new data is added to the poll response (`api_views.py` poll), so `test_api` / poll tests stay unchanged.
- No external HTTP call is added anywhere. SimBrief is still called only on explicit *Get plan*, *Clear* or *New flight*.
- Procedure page: at most +1 query (see above). The renderer's regex is compiled once at module level.
- `FlightInfo.ofp` holds only extracted values (about 1–2 KB). It never stores raw XML.

## 8. PR breakdown (each one a squash-merge PR, title checked with `cz check`)

| PR | Title | Contents |
|---|---|---|
| 1 | `feat(flightdata): add ofp token catalogue and resolver` | §4.2 package, `FlightInfo.ofp` field (migration 0042, together with `CheckItem.info` so there is one migration), §4.5 steps 1–4, provider, resolver and renderer tests. No UI. |
| 2 | `feat(detail): show flight data chips on check items` | §4.3/§4.4 template and CSS, §4.5 step 5, view tests, query-count check. No content change; nothing is visible until items get `info`. |
| 3 | `feat(content): add ofp tokens to cdu and preflight items` | §5 fixture edits and the `content_version` bump, fixture tests, export snapshot test. |
| 4 | `feat(sidebar): replace flight info cards with flight data panel` | §4.6, plus optional 4b highlight. |

Migration note: the two model fields go into **one** migration in PR 1 so that PR 2 needs none. PR 1 adds the fields; PR 2 starts rendering.

## 9. Manual acceptance

1. Open the setup page, *Get plan* with a plan that has TLR enabled, then *Start*. In CDU Preflight, the items in §5 show chips with values matching the SimBrief OFP.
2. *Clear* or *New flight*, then *Start* without a plan. Every item reads exactly as before, with no empty rows and no layout shift.
3. Start without a plan, then *Get plan* during the session and reopen the procedure. The chips appear.
4. Phone, and tablet in portrait: chips sit under the setting text. Tablet in landscape: chips sit in the right-hand column, aligned down the list. Rotate the device: the layout switches without a reload.
5. The xChecklist export contains no `{` characters.
6. Sidebar (after PR 4): DEP/ARR toggle; temperature still switches to `(sim)` when the plugin is connected.

## 10. Out of scope (later phases, do not build)

- The `sim.*` source (live dataref values in the poll; overlaps with ADR-005 live monitors).
- The `atis.*` source (server-side fetch with a per-ICAO cache, TTL and short timeout; needs its own spec).
- Precedence tokens (e.g. `best.dep_qnh`: sim > atis > ofp), the same pattern as `temperature.py`.
- Content-level label overrides (`{ofp.v1:Decision}`).
- Switching SimBrief to JSON (`&json=v2`). The provider boundary keeps that change local to `providers/ofp.py`.
- Any comparison or mismatch highlighting between sources (rejected design).
