"""
Context for the sidebar flight data panel (spec §4.6).

Values come from ``values_for``; the temperature cell keeps its own source
(``temperature_info``) so the poll can update it. Nothing here reads
``request.session.sb_*``.
"""

from checklist import flight_phase

from .catalogue import PANEL_FIELDS, TEMP
from .resolve import values_for

NONE = "—"
_FIRST_ARR_PHASE = flight_phase.Phase.CRUISE


def default_side(flight_session) -> str:
    """"arr" once the flight phase is cruise or later, otherwise "dep"."""
    try:
        state = flight_phase.PhaseState.from_dict(flight_session.flight_phase_state)
    except Exception:  # a bad stored state must not break a page
        return "dep"
    phase = state.phase
    if phase is None:
        return "dep"
    order = flight_phase.PHASE_ORDER
    return "arr" if order.index(phase) >= order.index(_FIRST_ARR_PHASE) else "dep"


def flight_panel(flight_session, temp) -> dict:
    """The ``panel`` template context: both sides, fully resolved."""
    values = values_for(flight_session)
    sides = []
    for side, fields in PANEL_FIELDS.items():
        cells = []
        for field in fields:
            if field.kind == TEMP:
                cells.append(
                    {"label": field.label, "temp": True, "text": temp.get("best") or NONE, "wide": False,
                     "sim": temp.get("source") == "sim", "token": ""}
                )
                continue
            texts = [values[k].text for k in field.tokens if k in values]
            if len(field.tokens) > 1:
                # one cell, so missing parts keep their place: 150 / — / 152
                texts = [values[k].text if k in values else NONE for k in field.tokens]
                text = field.sep.join(texts) if any(k in values for k in field.tokens) else NONE
            else:
                text = texts[0] if texts else NONE
            cells.append(
                {"label": field.label, "temp": False, "text": text, "wide": field.wide,
                 "token": " ".join(field.tokens)}
            )
        sides.append({"key": side, "label": side.upper(), "cells": cells})
    sources = {v.source for v in values.values()}
    return {
        "sides": sides,
        "default": default_side(flight_session),
        # Spec: a source tab bar appears only once a second source exists.
        "show_source_tabs": len(sources) > 1,
    }
