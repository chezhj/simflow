"""
The next FMC waypoint and what the plan says about it.

The name comes from ``SOP.live_signals["wp_name"]`` (the plugin sends the one entry
of the FMC legs list that ``vnav_idx`` points at). The planned fuel remaining at
that waypoint comes from the SimBrief navlog kept in ``FlightInfo.ofp["navlog"]``
(see ``flightdata.providers.ofp``). Display only; never raises.
"""

import json
from typing import Optional

from .flight_phase import _resolve


def waypoint_name(live_definitions, snapshot) -> Optional[str]:
    """The waypoint name the plugin sent for the current index, or None."""
    defn = (live_definitions or {}).get("wp_name")
    if not isinstance(defn, dict) or "dataref" not in defn:
        return None
    key = _resolve(defn["dataref"], snapshot or {})
    raw = (snapshot or {}).get(key) if key is not None else None
    if not isinstance(raw, str) or not raw.strip():
        return None
    return raw.strip()


def planned_fuel(ofp, name) -> Optional[str]:
    """
    Planned fuel remaining at waypoint ``name`` as text ("3625 kg"), or None when
    the plan has no such waypoint or has it more than once (an out-and-back over
    the same VOR): which pass the aircraft is on is not known here, and the wrong
    pass would show a fuel deficit that is not there.
    """
    try:
        navlog = json.loads(ofp["navlog"])
        unit = navlog["unit"]
        found = [fuel for ident, fuel in navlog["fix"] if ident == name]
        if len(found) == 1:
            return f"{int(found[0])} {unit}"
    except (KeyError, TypeError, ValueError):
        pass
    return None


def waypoint_info(flight_session, live_definitions, snapshot) -> Optional[dict]:
    """``{"name", "fuel"}`` for the poll; None without a name. ``fuel`` may be ""."""
    name = waypoint_name(live_definitions, snapshot)
    if name is None:
        return None
    fuel = ""
    try:
        fuel = planned_fuel(flight_session.flight_info.ofp, name) or ""
    except Exception:  # no FlightInfo, no plan: the name alone still shows
        pass
    return {"name": name, "fuel": fuel}
