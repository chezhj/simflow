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

# A browser polls every 1.5 s; one write a minute is plenty against a 12 h limit.
TOUCH_INTERVAL = timedelta(seconds=60)

# Everything a browser remembers about a flight. Cleared when the flight ends,
# never on logout. ``sb_simbrief_id`` is deliberately not in the list: it is the
# pilot's own input, and the setup page needs it to fetch the next plan.
FLIGHT_SESSION_KEYS = [
    "flight_session_key",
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


def sync_crew_state(request, flight_session):
    """
    Make this browser's crew keys (dual_mode, pilot_role, captain_role) match
    the flight, which is where they are stored for every device.

    Only writes when something differs, so it costs nothing on a request that
    already agrees. A single-pilot flight clears the role keys.
    """
    store = request.session
    if flight_session.pilot_role == "SOLO":
        if store.get("dual_mode") or store.get("flight_session_key") != flight_session.session_key:
            store["dual_mode"] = False
            store.pop("pilot_role", None)
            store.pop("captain_role", None)
    else:
        want = (True, flight_session.pilot_role, flight_session.pilot_function)
        have = (store.get("dual_mode"), store.get("pilot_role"), store.get("captain_role"))
        if want != have:
            store["dual_mode"], store["pilot_role"], store["captain_role"] = want
    if store.get("flight_session_key") != flight_session.session_key:
        store["flight_session_key"] = flight_session.session_key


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
    if found is not None:
        sync_crew_state(request, found)
    elif session_key:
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
