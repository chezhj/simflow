"""
Live values for the connection bar: what the aircraft is doing right now.

Where each value is read from is aircraft data, kept in the fixture. Ground speed,
IAS and altitude reuse the flight-phase signals (``SOP.phase_signals``), because the
server already streams them every tick. What the phase machine has no use for
(heading, Mach, wind) is defined in ``SOP.live_signals``, in the same format.

Which values show for which phase group, and how they read, is display policy and
lives here. The server sends ready-made text; the browser only draws it.
"""

import dataclasses
from typing import Optional

from .flight_phase import AIRBORNE, GROUND, RUNWAY, Phase, _path_problem, _value, watched_datarefs

# Signals only the bar uses; the rest come from phase_signals.
LIVE_SIGNAL_NAMES = (
    "heading_deg", "mach", "wind_dir_deg", "wind_kt",
    # The cockpit wind indicator reads 0 on the ground, so on stand the wind
    # comes from the weather at the aircraft instead.
    "stand_wind_dir_deg", "stand_wind_kt",
    # Name of the next FMC waypoint (a text, not shown in the bar): see waypoint.py.
    "wp_name",
)

# Signals whose path may be "array[index/dataref]", read as text.
DYNAMIC_SIGNALS = ("wp_name",)

# Below this the Mach number says little, so the bar keeps to IAS.
MACH_SHOWN_FROM = 0.4

# Header items per phase group, in order. Unknown phase counts as airborne only
# when the aircraft is clearly flying; with no phase we show the ground set.
GROUND_ITEMS = ("gs", "hdg", "wind")
AIRBORNE_ITEMS = ("alt", "ias", "mach", "wind")
ITEMS = {GROUND: GROUND_ITEMS, RUNWAY: GROUND_ITEMS, AIRBORNE: AIRBORNE_ITEMS}


@dataclasses.dataclass(frozen=True)
class Raw:
    gs: Optional[float] = None
    hdg: Optional[float] = None
    alt: Optional[float] = None
    ias: Optional[float] = None
    mach: Optional[float] = None
    wind_dir: Optional[float] = None
    wind_kt: Optional[float] = None


def validate_live_definitions(definitions) -> list[str]:
    """Problems with a live_signals object, as readable strings; empty when fine."""
    if not isinstance(definitions, dict):
        return ["live_signals must be an object"]
    errors = []
    for name, defn in definitions.items():
        if name not in LIVE_SIGNAL_NAMES:
            errors.append(f"{name}: not a known live signal ({', '.join(LIVE_SIGNAL_NAMES)})")
            continue
        if not isinstance(defn, dict):
            errors.append(f"{name}: definition must be an object")
            continue
        shapes = [k for k in ("dataref", "datarefs") if k in defn]
        if len(shapes) != 1 or "rule" in defn or "in" in defn:
            errors.append(f"{name}: needs exactly one of dataref or datarefs (no rule or `in`)")
            continue
        paths = [defn["dataref"]] if "dataref" in defn else list(defn.get("datarefs") or ())
        for path in paths:
            problem = _path_problem(path)
            if problem:
                errors.append(f"{name}: {path!r} {problem}")
            elif (
                name not in DYNAMIC_SIGNALS
                and "[" in path
                and not path.rstrip("]").rsplit("[", 1)[1].isdigit()
            ):
                errors.append(f"{name}: {path!r} may only use a fixed [index]")
        if "datarefs" in defn and (not paths or defn.get("combine") not in ("max", "min")):
            errors.append(f"{name}: datarefs needs a non-empty list and combine of max or min")
        scale = defn.get("scale", 1)
        if isinstance(scale, bool) or not isinstance(scale, (int, float)):
            errors.append(f"{name}: scale must be a number")
    return errors


def watched(live_definitions, snapshot=None) -> list[str]:
    """
    Dataref paths the live signals read, for the plugin's watch list. With the
    latest ``snapshot``, an "array[index]" signal also asks for its current entry.
    """
    return watched_datarefs(live_definitions or {}, snapshot)


def _read(defs, name, snapshot):
    defn = (defs or {}).get(name)
    if not isinstance(defn, dict):
        return None
    try:
        return _value(defn, snapshot)
    except (KeyError, TypeError, ValueError):
        return None


def read(phase_definitions, live_definitions, snapshot, on_stand=False) -> Raw:
    snapshot = snapshot or {}
    wind_dir = wind_kt = None
    if on_stand:
        wind_dir = _read(live_definitions, "stand_wind_dir_deg", snapshot)
        wind_kt = _read(live_definitions, "stand_wind_kt", snapshot)
    if wind_dir is None or wind_kt is None:
        wind_dir = _read(live_definitions, "wind_dir_deg", snapshot)
        wind_kt = _read(live_definitions, "wind_kt", snapshot)
    return Raw(
        gs=_read(phase_definitions, "ground_speed_kt", snapshot),
        hdg=_read(live_definitions, "heading_deg", snapshot),
        alt=_read(phase_definitions, "altitude_ft", snapshot),
        ias=_read(phase_definitions, "ias_kt", snapshot),
        mach=_read(live_definitions, "mach", snapshot),
        wind_dir=wind_dir,
        wind_kt=wind_kt,
    )


def _int(value):
    return f"{round(value):d}"


def _items(raw: Raw, key: str):
    """(label, text) for one item, or None when it has no value."""
    if key == "gs" and raw.gs is not None:
        return "GS kt", _int(raw.gs)
    if key == "hdg" and raw.hdg is not None:
        return "HDG", f"{round(raw.hdg) % 360:03d}"
    if key == "alt" and raw.alt is not None:
        # Always FL for now. Strictly it is a flight level only above the
        # transition level, and the indicated altitude is QNH-corrected below it.
        return "ALT", f"FL{max(round(raw.alt / 100), 0):03d}"
    if key == "ias" and raw.ias is not None:
        return "IAS kt", _int(raw.ias)
    if key == "mach" and raw.mach is not None and raw.mach >= MACH_SHOWN_FROM:
        return "Mach", f"{raw.mach:.2f}".lstrip("0")
    if key == "wind" and raw.wind_dir is not None and raw.wind_kt is not None:
        return "Wind sim", f"{round(raw.wind_dir) % 360:03d}/{_int(raw.wind_kt)}"
    return None


def live_values(group, phase_definitions, live_definitions, snapshot, phase=None) -> list[dict]:
    """
    The header items for a phase group: ``[{"key", "label", "value"}]``. Empty when
    nothing is known, so the bar then shows only the route and the phase.
    """
    keys = ITEMS.get(group, GROUND_ITEMS)
    raw = read(phase_definitions, live_definitions, snapshot, on_stand=phase == Phase.STAND)
    out = []
    for key in keys:
        item = _items(raw, key)
        if item:
            out.append({"key": key, "label": item[0], "value": item[1]})
    return out
