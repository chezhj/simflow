"""
Procedure popup history and "wrong procedure" reports.

A procedure with a show_rule pops up on the pages when its rule turns true.
When the pilot says that was wrong, or that a procedure should have popped up
and did not, the only useful evidence is what every rule saw. remember_popup()
keeps the recent popups on the flight session, create_report() freezes them
together with the current state of every show rule.
"""

from datetime import datetime, timezone

from . import flight_phase
from .models import FlightItemState, Procedure, ProcedureReport
from .phase import DONE_STATUSES, active_attribute_ids, visible_items
from .rules import collect_leaf_evaluations, evaluate_rule

POPUP_HISTORY_SIZE = 10


def popup_entry(procedure, datarefs, now):
    """One history entry: which procedure popped up, and why."""
    return {
        "slug": procedure.slug,
        "title": procedure.title,
        "ts": now.isoformat(),
        "conditions": collect_leaf_evaluations(procedure.show_rule, datarefs),
    }


def extend_history(history, entries):
    return (list(history or []) + entries)[-POPUP_HISTORY_SIZE:]


def rule_snapshot(session, datarefs):
    """
    Every show rule as it evaluates now, with its conditions and how far the
    procedure is checked off (a finished procedure stays quiet while its rule
    is true).
    """
    attr_ids = active_attribute_ids(session)
    done_ids = set(
        FlightItemState.objects.filter(
            flight_session=session, status__in=DONE_STATUSES
        ).values_list("checklist_item_id", flat=True)
    )
    rules = []
    for proc in Procedure.objects.exclude(show_rule=None).order_by("step"):
        items = visible_items(proc, attr_ids)
        rules.append({
            "slug": proc.slug,
            "title": proc.title,
            "passes": evaluate_rule(proc.show_rule, datarefs),
            "items_done": sum(1 for i in items if i.pk in done_ids),
            "items_total": len(items),
            "conditions": collect_leaf_evaluations(proc.show_rule, datarefs),
        })
    return rules


def create_report(session, source, page="", plugin_version="", suggested=""):
    """
    Persist a ProcedureReport. The caller has checked that session.last_datarefs
    is not None.
    """
    now = datetime.now(tz=timezone.utc)
    datarefs = flight_phase.rule_state(
        session.last_datarefs, session.flight_phase_state
    )
    history = session.popup_history or []
    last = history[-1] if history else {}
    return ProcedureReport.objects.create(
        flight_session=session,
        reported_at=now,
        source=source,
        page=page[:50],
        suggested=suggested[:50],
        flight_phase=(session.flight_phase_state or {}).get("phase") or "",
        last_popup=last.get("slug", ""),
        popup_history=history,
        rules=rule_snapshot(session, datarefs),
        sim_last_contact=session.last_plugin_contact,
        plugin_version=plugin_version[:20],
    )
