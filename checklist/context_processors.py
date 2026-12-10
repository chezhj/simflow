"""
Custom context processors for the checklist app.
"""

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


def temperature_context(request):
    """
    Injects the temperature to show on every screen except the profile.

    Provides ``temp`` (see ``checklist.temperature.temperature_info``): ``best``
    is the connected sim's outside air temperature when there is one, else the
    SimBrief plan's, else ``""``. A visitor without a flight session costs no query.
    """
    from .models import FlightSession

    session = getattr(request, "session", None)
    flight_session = None
    key = session.get("flight_session_key") if session is not None else None
    if key:
        flight_session = FlightSession.objects.filter(
            session_key=key, is_active=True
        ).first()
    sb_temp = session.get("sb_temp", "") if session is not None else ""
    return {"temp": temperature_info(flight_session, sb_temp)}
