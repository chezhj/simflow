"""
Which temperature the screens show.

Two sources exist: the SimBrief plan (a string like ``"-4°C"``, loaded once) and
the outside air temperature the connected sim reports. The profile shows both;
every other screen shows the best one available, which is the sim's while the
plugin is being heard from and the plan's otherwise. This module is the one
place that rule lives, so the profile, the header, the procedure column and the
poll cannot disagree.
"""

from datetime import datetime, timezone

# A plugin that has posted within this many seconds counts as connected (same
# threshold as the browser poll).
SIM_FRESH_SECONDS = 5
# Outside air temperature (°C) at the aircraft, not at sea level: at a field
# 1,500 ft up the two differ by about 3 °C, which is the difference between
# "icing procedures apply" and not. The fixture's temperature attributes must
# watch this same path (test_fixture_content.py guards that), or the plugin
# stops reporting the key read here and the temperature silently falls back to
# SimBrief. X-Plane 12.0 and later.
SIM_TEMP_DATAREF = "sim/weather/aircraft/temperature_ambient_deg_c"


def plugin_is_fresh(flight_session) -> bool:
    """True while the plugin has posted within ``SIM_FRESH_SECONDS``."""
    if flight_session is None or not flight_session.last_plugin_contact:
        return False
    age = (
        datetime.now(tz=timezone.utc) - flight_session.last_plugin_contact
    ).total_seconds()
    return age < SIM_FRESH_SECONDS


def sim_temperature(flight_session) -> float | None:
    """
    Outside air temperature (°C) at the aircraft, as reported by the connected sim, or None.

    None when there is no session, the plugin has not been heard from recently
    (no active connection) or it did not report a temperature. Callers then fall
    back to the SimBrief plan.
    """
    if not plugin_is_fresh(flight_session):
        return None
    value = (flight_session.last_datarefs or {}).get(SIM_TEMP_DATAREF)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def format_temperature(value: float) -> str:
    """``-2.4`` -> ``"-2°C"``, in the same shape as the SimBrief string."""
    rounded = round(value)
    return f"{rounded if rounded else 0}°C"


def temperature_info(flight_session, sb_temp: str = "") -> dict:
    """
    Both temperatures and the one to show.

    ``plan`` / ``sim`` are display strings or ``""``. ``best`` is the sim's when
    there is one, else the plan's, else ``""``; ``source`` says which
    (``"sim"``, ``"simbrief"`` or ``""``).
    """
    plan = sb_temp or ""
    sim_value = sim_temperature(flight_session)
    sim = format_temperature(sim_value) if sim_value is not None else ""
    if sim:
        best, source = sim, "sim"
    elif plan:
        best, source = plan, "simbrief"
    else:
        best, source = "", ""
    return {"plan": plan, "sim": sim, "best": best, "source": source}
