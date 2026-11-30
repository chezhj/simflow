# ADR-005: Live dataref monitors (e.g. show N2)

**Date**: 2026-11-30
**Status**: Parked — exploring, not decided. No code written.
**Deciders**: h (project owner)

## Context

Idea: surface live dataref *values* on screen — the first example being **N2**
(engine RPM) during the engine start procedure, so the pilot can watch the spool
climb (25 % = fuel intro, stable idle ~60 %). This came up right after the
anti-ice "not required" work (ADR pending / `not_applicable_rule`), and the
question was whether it is the same kind of feature.

It is **not** the same as the rules work. They sit on the same pipe but do
opposite things:

- **Rules** (`auto_check_rule` / `not_applicable_rule`): dataref → **boolean** →
  item **state** (checked / not required / skipped).
- **Monitors** (show N2): dataref → **formatted value** → **display**, with **no
  state change**.

What they share is only the plumbing: the plugin streams a 1 Hz snapshot of
every dataref on the `watch` list, and the poll hands the browser the latest
values. A monitor must ride that same stream but must **not** go through the
rules engine (that would overload a boolean to carry a number).

Mental model for the whole system now:
**the plugin streams a snapshot; rules turn it into item state; monitors turn it
into displayed values.** One source, two consumers.

## Key finding: the monitor pipeline already exists (idle only)

There is already a complete, tested live-value path, currently scoped to the
**idle page**:

- `IdleDataref` model (`checklist/models.py:134`): `label`, `dataref_path`,
  `unit`, `value_map` (numeric→label), `order`.
- `poll_view` builds `show_live_values` = `[{label, value, unit}, …]` from the
  latest snapshot, applying `value_map`, floats rounded to int
  (`checklist/api_views.py:168`). Returned in the poll response as
  `show_live_values` (`api_views.py:237`).
- The plugin always streams those paths (`plugin_views.py:684`).
- Rendered only in `idle.html`. `detail.html` has a sidebar with **static**
  SimBrief cards (origin / runway / temp / flaps) — no live gauges.

So the idle-page generic live monitor is **~80 % already built**. The gaps to
"show N2 during a procedure" are narrow:

1. **Scope** — `IdleDataref` is global and idle-only. Nothing associates a gauge
   with a procedure (or an item).
2. **Rendering** — `detail.html` does not consume `show_live_values`.

Useful constraint: `IdleDataref` is **not** in `checklist_content.json`, so
extending/scoping it does **not** pull in the `content_version` bump + hash check
that content (procedures/items/attributes) requires. (Confirm before building.)

## Options considered

### A. Generic, context-scoped monitor (generalise IdleDataref)
Add an optional scope to the monitor model (e.g. a `procedure` FK, null = global/
idle as today; perhaps a `context` enum). On a procedure poll, emit that
procedure's gauges alongside the idle ones. Render a compact **gauge strip** in
the detail sidebar (reuse the flight-info-card styling). Likely add a `precision`
field (N2 reads ~61.4; current formatter rounds to int).
- **Pro**: reuses the whole pipeline (model, server formatting, streaming, poll
  payload); matches how a start is monitored (a *cluster* — N1/N2/EGT/oil, per
  engine — not one number); keeps display cleanly separate from item state.
- **Con**: model + migration; detail-page rendering + layout work (conn-bar
  breakpoints at 600/900 px).

### B. Per-item monitor
A `monitor_dataref` (+ label/unit) on `CheckItem`, so the value renders on the
specific row (e.g. "Start levers — IDLE at 25 % N2"). Ready-made tool for the
text form: `_render_prompt_message` already fills live dataref values into
strings via `{last_path_segment:.0f}` placeholders (`api_views.py:435`), used
today for attribute prompts ("Temperature is {…} °C").
- **Pro**: tight coupling — the number sits next to the instruction that needs it.
- **Con**: `_render_prompt_message` is one-shot/server-side today; making a row's
  value tick live each poll is fiddlier; couples telemetry into the item model.
- Best only when the value is meaningless except next to one specific item.

### C. Dedicated engine-instruments panel
A mini-EICAS cluster on the detail page, config-driven per procedure. Closest to
real monitoring, most UI work. Arguably a richer rendering of Option A.

## Current leaning (owner)

- Definitely wants the **generic live monitor** in **idle** context.
- **Undecided** on whether to also do per-item, and whether procedure-scoped
  monitors are wanted at all (vs idle-only).
- No decision yet — parked for more thought.

## Open questions to resolve before building

1. **Scope**: idle-only generic (smallest, mostly built) vs per-procedure gauge
   strip vs per-item inline value. (Owner leans generic/idle; rest open.)
2. **Which gauges, per engine?** N2×2 alone, or the start cluster (N1/N2/EGT, oil)?
3. **Pure display, or a soft threshold cue?** e.g. highlight N2 at 25 % and at
   stable idle — still display, not a check.
4. **Config source**: admin-managed rows (like `IdleDataref` today) vs fixture.
   Note the content_version implication only bites if it moves into the content
   fixture.

## Relationship to auto-check (noted, not decided)

A monitor *complements* an auto-check rather than competing: "Start levers — IDLE"
can auto-check off the lever dataref while N2 shows live so the pilot sees the
25 % threshold. Rule does the check; monitor does the watching. Keep them separate.

## Next step

Owner to decide scope (Q1). Then a concrete design sketch (model shape + poll
field + sidebar/idle rendering) before any code.
