"""Turn network exceptions into one bounded line for the log."""

from __future__ import annotations


def short_error(exc: Exception) -> str:
    """
    One bounded line for a log: type plus message, truncated.

    requests wraps a refused connection in a urllib3 message several lines
    long. The useful part is the front, and an unbounded line in Log.txt is
    worse than a clipped one.
    """
    detail = f"{type(exc).__name__}: {exc}"
    return detail[:120] + ("…" if len(detail) > 120 else "")


def classify_error(exc: Exception) -> str:
    """
    Map a network exception to a human-readable log fragment.
    Works for both requests and urllib exceptions without importing
    requests-specific types when requests is unavailable.
    """
    exc_type = type(exc).__name__.lower()
    if "timeout" in exc_type or isinstance(exc, TimeoutError):
        return "request timed out"
    if isinstance(exc, OSError):
        return "could not reach backend"
    return f"request error: {exc}"
