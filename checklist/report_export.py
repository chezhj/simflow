"""
Redacted, read-only export of problem reports.

A weekly GitHub Action fetches this and writes a digest issue in a PUBLIC
repository, so everything here is an allow-list: a field is exported only when
named below. A new model field or a new key in a rule evaluation stays out
until someone decides it is safe.

What is deliberately left out: the flight session, the user and anything that
identifies them, and the sim contact time. Timestamps are rounded down to the
hour. The aircraft position and the FMC text are not sensitive (simulated
flights): ``along_m`` / ``cross_m`` and CDU lines are exported. The exact
``ac_lat_val`` / ``ac_lon_val`` of "near" rules and the value of a
latitude/longitude dataref are dropped only because ``dist_m`` already says what
the rule needed.

Text a client can send (``page``, ``suggested``, ``plugin_version``, and string
values read from the sim) is checked or shortened before it is exported, since
the digest is written to a public issue where it could become a mention, a link
or broken markdown.
"""

import hmac
import re

from decouple import config
from django.http import Http404, HttpResponseNotAllowed, JsonResponse

from .models import Procedure, ProcedureReport, RuleMissReport

MAX_ROWS = 200

# Keys of one rule evaluation (see rules.collect_leaf_evaluations).
LEAF_KEYS = (
    "dataref", "op", "required", "actual", "pass",
    "ref_lat", "ref_lon", "threshold_m", "dist_m", "result",
    "crs", "ahead_m", "behind_m", "half_width_m", "course_deg",
    "along_m", "cross_m",
)
_POSITION_WORDS = ("latitude", "longitude")
MAX_TEXT = 80
_VERSION_RE = re.compile(r"\d{1,3}(\.\d{1,3}){1,3}")


def _version(value):
    return value if _VERSION_RE.fullmatch(value or "") else ""


def _slug(value, known):
    """A procedure slug or 'idle'; anything else was typed by a client."""
    return value if value in known or value == "idle" else ""


def _short(value):
    return value[:MAX_TEXT] if isinstance(value, str) else value


def _hour(dt):
    return dt.replace(minute=0, second=0, microsecond=0).isoformat() if dt else None


def _leaf(ev):
    if not isinstance(ev, dict):
        return None
    out = {k: _short(ev[k]) for k in LEAF_KEYS if k in ev}
    if any(w in str(out.get("dataref", "")).lower() for w in _POSITION_WORDS):
        out.pop("actual", None)
    return out


def _leaves(items):
    return [x for x in (_leaf(e) for e in (items or [])) if x is not None]


def _popup(entry):
    return {
        "slug": entry.get("slug", ""),
        "title": entry.get("title", ""),
        "ts": _hour_str(entry.get("ts")),
        "conditions": _leaves(entry.get("conditions")),
    }


def _hour_str(ts):
    # Stored as ISO text; keep the date and hour only.
    return str(ts)[:13] if ts else None


def _rule(entry):
    return {
        "slug": entry.get("slug", ""),
        "title": entry.get("title", ""),
        "passes": entry.get("passes"),
        "items_done": entry.get("items_done"),
        "items_total": entry.get("items_total"),
        "conditions": _leaves(entry.get("conditions")),
    }


def redact_procedure_report(r, known_slugs=frozenset()):
    return {
        "kind": "procedure",
        "id": r.pk,
        "reported_hour": _hour(r.reported_at),
        "source": r.source,
        "page": _slug(r.page, known_slugs),
        "suggested": _slug(r.suggested, known_slugs),
        "flight_phase": r.flight_phase,
        "last_popup": r.last_popup,
        "plugin_version": _version(r.plugin_version),
        "popup_history": [_popup(e) for e in (r.popup_history or [])],
        "rules": [_rule(e) for e in (r.rules or [])],
    }


def redact_miss_report(r):
    return {
        "kind": "miss",
        "id": r.pk,
        "reported_hour": _hour(r.reported_at),
        "item_id": r.reported_item_id,
        "item": r.reported_item_label,
        "active_phase": r.active_phase,
        "plugin_version": _version(r.plugin_version),
        "conditions_total": r.conditions_total,
        "conditions_failing": r.conditions_failing,
        "rule": r.rule,
        "conditions": _leaves(r.leaf_evaluations),
    }


def token_ok(header):
    """Constant-time check of 'Bearer <token>' against REPORT_EXPORT_TOKEN."""
    expected = config("REPORT_EXPORT_TOKEN", default="")
    if len(expected) < 32 or not header.startswith("Bearer "):
        return False
    return hmac.compare_digest(header[7:].encode(), expected.encode())


def _after(request, name):
    try:
        return max(int(request.GET.get(name, 0)), 0)
    except ValueError:
        return 0


def export_reports(request):
    """
    GET /api/ops/reports/?procedure_after=<id>&miss_after=<id>

    Up to MAX_ROWS new reports of each kind, oldest first. 404 when the token
    is unset, missing or wrong, whatever the method; 405 only for a valid
    token with a method other than GET.
    """
    if not token_ok(request.headers.get("Authorization", "")):
        raise Http404
    if request.method != "GET":
        return HttpResponseNotAllowed(["GET"])
    known = frozenset(Procedure.objects.values_list("slug", flat=True))
    procedures = ProcedureReport.objects.filter(
        pk__gt=_after(request, "procedure_after")
    ).order_by("pk")[:MAX_ROWS]
    misses = RuleMissReport.objects.filter(
        pk__gt=_after(request, "miss_after")
    ).order_by("pk")[:MAX_ROWS]
    response = JsonResponse({
        "procedure_reports": [redact_procedure_report(r, known) for r in procedures],
        "miss_reports": [redact_miss_report(r) for r in misses],
    })
    response["Cache-Control"] = "no-store"
    return response
