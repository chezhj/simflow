"""Single entry point for the values a flight session can show."""

from dataclasses import dataclass

from .catalogue import TOKENS


@dataclass(frozen=True)
class Value:
    text: str
    source: str  # "ofp"
    label: str  # from the catalogue


def values_for(flight_session) -> dict[str, "Value"]:
    """
    All resolvable token values for this session. Empty when there is no
    FlightInfo or no OFP loaded. At most one query (FlightInfo by session), none
    when ``flight_info`` is already cached on the instance.

    Later sources (sim, atis) and precedence tokens plug in here.
    """
    from checklist.models import FlightInfo  # local: models import at app load

    try:
        stored = flight_session.flight_info.ofp
    except FlightInfo.DoesNotExist:
        return {}
    if not isinstance(stored, dict):
        return {}

    values = {}
    for key, text in stored.items():
        token = TOKENS.get(key)  # stale keys after a rename are dropped
        if token is None or not isinstance(text, str) or not text:
            continue
        values[key] = Value(text=text, source=token.source, label=token.label)
    return values
