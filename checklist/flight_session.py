"""
Which flight session a browser request belongs to.

One account has at most one active flight. The browser used to find it through
a cookie (``flight_session_key``) while the X-Plane plugin finds it through the
account, so a second device (a phone) never saw the flight the first one was
flying and starting one there silently ended it. A signed-in user is therefore
resolved through the account; the cookie key remains only for anonymous use and
for a flight started anonymously before signing in.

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

_CACHE_ATTR = "_active_flight_session"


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


def get_active_flight_session(request):
    """
    The request's active FlightSession (with ``flight_info`` joined), or None.

    One query, cached on the request, so the view and the context processors
    share it. Call ``forget_flight_session`` after ending a flight.
    """
    if hasattr(request, _CACHE_ATTR):
        return getattr(request, _CACHE_ATTR)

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
    if found is not None:
        now = timezone.now()
        if expire_if_idle(found, now):
            found = None
        elif now - found.last_activity > TOUCH_INTERVAL:
            FlightSession.objects.filter(pk=found.pk).update(last_activity=now)
            found.last_activity = now
    setattr(request, _CACHE_ATTR, found)
    return found


def forget_flight_session(request):
    """Drop the per-request cache after a flight was ended or replaced."""
    if hasattr(request, _CACHE_ATTR):
        delattr(request, _CACHE_ATTR)
