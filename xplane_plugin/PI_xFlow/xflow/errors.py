"""Turn network exceptions into one bounded line for the log."""

from __future__ import annotations

import re

MAX_DETAIL = 120
# urllib3 puts the repr of its connection object in front of the real message:
# "<urllib3.connection.HTTPConnection object at 0x7f04…>: Failed to establish…".
_OBJECT_REPR = re.compile(r"<[^<>]*object at 0x[0-9a-fA-F]+>:?\s*")


def short_error(exc: Exception) -> str:
    """
    One bounded line for a log: type plus message, truncated.

    requests wraps a refused connection in a urllib3 message several lines
    long. An unbounded line in XPPython3Log.txt is worse than a clipped one.
    Keeps the front, so it suits messages that lead with the cause; for
    requests and urllib3 errors, whose cause comes last, use root_cause().
    """
    return _bounded(f"{type(exc).__name__}: {exc}")


def _bounded(text: str) -> str:
    return text[:MAX_DETAIL] + ("…" if len(text) > MAX_DETAIL else "")


def root_cause(exc: BaseException) -> BaseException:
    """
    The innermost exception behind exc.

    requests wraps urllib3, which wraps the socket error: a refused connection
    arrives as ConnectionError(MaxRetryError(NewConnectionError(...))) and the
    only part that says why is the last. Follows __cause__, __context__, a
    `.reason` that is an exception (urllib3, urllib.error.URLError) and any
    exception passed as an argument, and stops at a cycle.
    """
    seen: set[int] = set()
    current = exc
    while id(current) not in seen:
        seen.add(id(current))
        nxt = current.__cause__ or current.__context__
        if nxt is None:
            reason = getattr(current, "reason", None)
            if isinstance(reason, BaseException):
                nxt = reason
        if nxt is None:
            nxt = next((a for a in current.args if isinstance(a, BaseException)), None)
        if nxt is None:
            break
        current = nxt
    return current


def describe_cause(exc: BaseException) -> str:
    """The root cause of exc as `Type: message`, without urllib3's object reprs."""
    cause = root_cause(exc)
    message = _OBJECT_REPR.sub("", str(cause)).strip()
    name = type(cause).__name__
    return _bounded(f"{name}: {message}" if message else name)


def classify_error(exc: Exception) -> str:
    """
    Map a network exception to a human-readable log fragment: a short headline
    and, in brackets, what actually went wrong underneath, e.g.
    "could not reach backend (ConnectionRefusedError: [Errno 111] Connection refused)".
    Works for both requests and urllib exceptions without importing
    requests-specific types when requests is unavailable.
    """
    exc_type = type(exc).__name__.lower()
    if "timeout" in exc_type or isinstance(exc, TimeoutError):
        return f"request timed out ({describe_cause(exc)})"
    if isinstance(exc, OSError):
        return f"could not reach backend ({describe_cause(exc)})"
    return f"request error: {exc}"
