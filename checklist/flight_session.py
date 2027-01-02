"""
Which flight session a browser request belongs to.

One account has at most one active flight. The browser used to find it through
a cookie (``flight_session_key``) while the X-Plane plugin finds it through the
account, so a second device (a phone) never saw the flight the first one was
flying and starting one there silently ended it. A signed-in user is therefore
resolved through the account; the cookie key remains only for anonymous use and
for a flight started anonymously before signing in.

When the flight a browser was on has ended, the browser's copy of it (key, crew
roles, cached SimBrief plan) is cleared on the next lookup, as "New flight" does.

A flight that nobody touched for ``FLIGHT_SESSION_IDLE_HOURS`` is over: it is
deactivated the next time anyone looks it up. "Touched" is ``last_activity``,
stamped here by browser requests and by the plugin's posts.
"""

from datetime import timedelta

from django.conf import settings
from django.db.models import Q
from django.utils import timezone

from .models import FlightSession
from .temperature import format_temperature

# A browser polls every 1.5 s; one write a minute is plenty against a 12 h limit.
TOUCH_INTERVAL = timedelta(seconds=60)

# Everything a browser remembers about a flight. Cleared when the flight ends,
# never on logout. ``sb_simbrief_id`` is deliberately not in the list: it is the
# pilot's own input, and the setup page needs it to fetch the next plan.
FLIGHT_SESSION_KEYS = [
    "flight_session_key",
    # Left over from earlier versions, which kept the crew in the browser.
    "dual_mode",
    "pilot_role",
    "captain_role",
    "sb_origin",
    "sb_destination",
    "sb_runway",
    "sb_temp",
    "sb_flaps",
    "sb_bleed",
    "sb_callsign",
    "sb_block_fuel",
    "sb_finres_altn",
    "sb_ofp",
    "sb_derived_attribs",
    "sb_derived_fresh",
    "sb_error",
]

_CACHE_ATTR = "_active_flight_session"
_TOUCHED_ATTR = "_active_flight_session_touched"


def idle_timeout() -> timedelta:
    return timedelta(hours=settings.FLIGHT_SESSION_IDLE_HOURS)


def expire_if_idle(flight_session, now=None) -> bool:
    """Deactivate the session when it has been idle too long. True when it was."""
    now = now or timezone.now()
    if now - flight_session.last_activity <= idle_timeout():
        return False
    FlightSession.objects.filter(pk=flight_session.pk).update(is_active=False)
    flight_session.is_active = False
    return True


def _touch(request, found):
    """Stamp last_activity, at most once a minute and once per request."""
    if found is None or getattr(request, _TOUCHED_ATTR, False):
        return
    setattr(request, _TOUCHED_ATTR, True)
    now = timezone.now()
    if now - found.last_activity > TOUCH_INTERVAL:
        FlightSession.objects.filter(pk=found.pk).update(last_activity=now)
        found.last_activity = now


def crew_state(flight_session) -> dict:
    """
    Crew mode and roles of a flight, for templates and views: ``dual`` (PF/PM and
    C/FO split active), ``pilot_role`` (PF or PM) and ``captain_role`` (C or FO).

    Read from the flight on every request, never from the browser, so every
    device shows the same crew. No flight means single-pilot.
    """
    if flight_session is None or flight_session.pilot_role == "SOLO":
        return {"dual": False, "pilot_role": "", "captain_role": ""}
    return {
        "dual": True,
        "pilot_role": flight_session.pilot_role,
        "captain_role": flight_session.pilot_function,
    }


def plan_values(flight_session) -> dict:
    """
    The flight plan a flight was started with, from its FlightInfo: ``origin``,
    ``destination``, ``runway``, ``flaps``, ``callsign``, ``block_fuel``,
    ``finres_altn`` and ``temp`` (display string, ``""`` when unknown).
    Empty strings / None for a flight without FlightInfo, and for no flight.
    """
    info = getattr(flight_session, "flight_info", None) if flight_session else None
    if info is None:
        return {"origin": "", "destination": "", "runway": "", "flaps": "",
                "callsign": "", "block_fuel": None, "finres_altn": None, "temp": ""}
    return {
        "origin": info.origin_icao,
        "destination": info.destination_icao,
        "runway": info.departure_runway,
        "flaps": info.flaps_setting,
        "callsign": info.callsign,
        "block_fuel": info.block_fuel_kg,
        "finres_altn": info.finres_altn_kg,
        "temp": format_temperature(info.oat) if info.oat is not None else "",
    }


def get_active_flight_session(request, touch=True):
    """
    The request's active FlightSession (with ``flight_info`` joined), or None.

    One query, cached on the request, so the view and the context processors
    share it. Call ``forget_flight_session`` after ending a flight.

    ``touch`` marks the request as use of the flight (``last_activity``). Pass
    False for the poll loop and for context processors: an open tab polling
    all night must not keep a landed flight alive.
    """
    if hasattr(request, _CACHE_ATTR):
        found = getattr(request, _CACHE_ATTR)
        if touch:
            _touch(request, found)
        return found

    session_key = request.session.get("flight_session_key")
    user = getattr(request, "user", None)
    match = Q()
    if user is not None and user.is_authenticated:
        match |= Q(user_profile__user_id=user.pk)
        if session_key:
            match |= Q(session_key=session_key, user_profile__isnull=True)
    elif session_key:
        match = Q(session_key=session_key)
    else:
        found = None
        setattr(request, _CACHE_ATTR, found)
        return found

    found = (
        FlightSession.objects.select_related("flight_info")
        .filter(match, is_active=True)
        .order_by("-created_at", "-pk")
        .first()
    )
    if found is not None and expire_if_idle(found):
        found = None
    if found is None and session_key:
        # The flight this browser was on is over (idle, or ended from another
        # device). Forget it and its plan, so the setup page fetches a fresh one
        # instead of building the next flight from yesterday's.
        clear_flight_state(request)
    setattr(request, _CACHE_ATTR, found)
    if touch:
        _touch(request, found)
    return found


def clear_flight_state(request):
    """Remove this browser's memory of a flight: key, crew roles, cached plan."""
    for key in FLIGHT_SESSION_KEYS:
        request.session.pop(key, None)


def forget_flight_session(request):
    """Drop the per-request cache after a flight was ended or replaced."""
    for attr in (_CACHE_ATTR, _TOUCHED_ATTR):
        if hasattr(request, attr):
            delattr(request, attr)
