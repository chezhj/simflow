"""
Custom context processors for the checklist app.
"""

from .flight_session import crew_state, get_active_flight_session, plan_values
from .models import SOP
from .temperature import temperature_info


def sop_context(request):
    """
    Injects the active SOP (first/only record) into every template context.

    Provides:
        sop          — SOP instance or None
        sop_icao     — icao_code string or ""
        sop_version  — content_version string or ""
        sop_notes    — release_notes string or ""
    """
    sop = SOP.objects.first()
    return {
        "sop": sop,
        "sop_icao": sop.icao_code if sop else "",
        "sop_version": sop.content_version if sop else "",
        "sop_notes": sop.release_notes if sop else "",
    }


def flight_context(request):
    """
    Everything the screens show about the current flight, read from the flight
    itself so that every device of the account shows the same thing:

    ``temp``         see ``checklist.temperature.temperature_info``: the connected
                     sim's outside air temperature, else the plan's, else ``""``.
    ``flight_route`` ``{"origin", "destination"}`` of the flight's plan; before a
                     flight exists (the setup page) the plan being prepared.
    ``crew``         ``{"dual", "pilot_role", "captain_role"}``, see ``crew_state``.

    A visitor without a flight session costs no query.
    """
    session = getattr(request, "session", None)
    flight_session = (
        get_active_flight_session(request, touch=False) if session is not None else None
    )
    plan = plan_values(flight_session)
    if flight_session is not None:
        route = {"origin": plan["origin"], "destination": plan["destination"]}
    else:
        # No flight yet: only the setup page's plan in preparation exists.
        route = {
            "origin": session.get("sb_origin", "") if session is not None else "",
            "destination": session.get("sb_destination", "") if session is not None else "",
        }
    setup_temp = "" if flight_session is not None or session is None else session.get("sb_temp", "")
    return {
        "temp": temperature_info(flight_session, plan["temp"] or setup_temp),
        "flight_route": route,
        "crew": crew_state(flight_session),
    }
