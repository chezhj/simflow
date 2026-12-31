"""
Base views for checklist
"""

import json
from time import time

from django.conf import settings
from django.http import JsonResponse
from django.shortcuts import HttpResponseRedirect, get_object_or_404, redirect
from django.template.response import TemplateResponse
from django.urls import reverse
from django.views import generic
from django.views.decorators.http import require_POST

from checklist.maintenance import run_cleanup_if_due
from checklist.simbrief import KG_PER_LB, SimBrief

from . import flight_phase
from .flight_session import forget_flight_session, get_active_flight_session
from .flightdata.render import render_info
from .flightdata.panel import flight_panel
from .flightdata.catalogue import TOKENS
from .flightdata.resolve import Value, values_for
from .models import (
    Attribute,
    FlightInfo,
    FlightItemState,
    FlightSession,
    FlightSessionAttribute,
    IdleDataref,
    Procedure,
    UserAttributeDefault,
    UserProfile,
)
from .phase import DONE_STATUSES, is_optional
from .rules import evaluate_rule
from .temperature import (  # noqa: F401  (re-exported: tests and callers import these from here)
    SIM_FRESH_SECONDS as _SIM_FRESH_SECONDS,
    SIM_TEMP_DATAREF as _SIM_TEMP_DATAREF,
    sim_temperature as _sim_temperature,
    temperature_info,
)


# ── SimBrief helpers ──────────────────────────────────────────────────────────

# Maps SimBrief-derived conditions to Attribute titles.
# Order matters: more specific conditions first.
_OFP_TEMP_RULES = [
    (lambda t: t < 0, "Anti-Ice Normal"),
    (lambda t: 0 < t < 11, "ZeroToTen"),
]
_OFP_BLEED_OFF_TITLE = "Short Runway"

# Attributes that must never be set automatically from OFP data — always pilot-chosen.
_OFP_NEVER_DERIVE = {"VA", "ATC"}


def _temp_band_ids() -> set[int]:
    """IDs of the attributes that represent a temperature band."""
    titles = {title for _, title in _OFP_TEMP_RULES}
    return set(
        Attribute.objects.filter(title__in=titles).values_list("id", flat=True)
    )


def _derive_temp_attrib_ids(temp: float) -> set[int]:
    """Attribute IDs of the temperature band that applies to ``temp`` (°C)."""
    attr_by_title = {
        a.title: a.id
        for a in Attribute.objects.filter(
            title__in={title for _, title in _OFP_TEMP_RULES}
        )
    }
    # Judge the value the pilot sees: the screens show whole degrees, so 10.6 reads
    # "11°C" and must not switch on the 0-10 band.
    temp = round(temp)
    for condition, title in _OFP_TEMP_RULES:
        if condition(temp):
            return {attr_by_title[title]} if title in attr_by_title else set()
    return set()  # only one temperature band can apply


def _derive_ofp_attrib_ids(sb_temp: str, sb_bleed: str) -> set[int]:
    """
    Return the set of Attribute IDs that the SimBrief OFP implies should be active.
    Looks up by title so PKs can vary across deployments.
    """
    derived: set[int] = set()
    attr_by_title = {
        a.title: a.id
        for a in Attribute.objects.all()
        if a.title not in _OFP_NEVER_DERIVE
    }

    if sb_temp:
        try:
            temp = float(sb_temp.replace("°C", "").strip())
            derived |= _derive_temp_attrib_ids(temp)
        except ValueError:
            pass

    if sb_bleed == "OFF":
        title = _OFP_BLEED_OFF_TITLE
        if title in attr_by_title:
            derived.add(attr_by_title[title])

    return derived


# ── Flight session creation ───────────────────────────────────────────────────


# Behaviour-flag attribute (no CheckItem carries it — it never gates visibility).
# When active, its value is snapshotted onto FlightSession.require_all_visible.
_REQUIRE_ALL_VISIBLE_TITLE = "RequireAllVisible"


def _require_all_visible(active_attr_ids) -> bool:
    """True when the RequireAllVisible preference is in the active attribute set."""
    attr_id = (
        Attribute.objects.filter(title=_REQUIRE_ALL_VISIBLE_TITLE)
        .values_list("id", flat=True)
        .first()
    )
    return attr_id is not None and attr_id in set(active_attr_ids)


def _keep_screen_on(flight_session) -> bool:
    """True when the KeepScreenOn preference is active for the flight session.

    Drives the client-side screen wake lock on every in-flight page (procedure
    detail and idle), so the screen does not sleep between procedures.
    """
    attr_id = (
        Attribute.objects.filter(title="KeepScreenOn")
        .values_list("id", flat=True)
        .first()
    )
    return (
        attr_id is not None
        and FlightSessionAttribute.objects.filter(
            flight_session=flight_session, attribute_id=attr_id, is_active=True
        ).exists()
    )


def _get_user_default_ids(user_profile) -> set[int]:
    """Return the set of Attribute IDs saved as defaults for the given user profile."""
    if user_profile is None:
        return set()
    return set(
        UserAttributeDefault.objects.filter(user_profile=user_profile).values_list(
            "attribute_id", flat=True
        )
    )


# The wing tanks hold this much; any block fuel above it goes into the center tank.
# In kg. The plan's own unit is used for the comparison, so an lbs plan is not
# compared with a kg capacity.
WING_TANK_CAPACITY = 7800
_CENTER_TANKS_TITLE = "CenterTanks"
_FMC_UNITS_DATAREF = "laminar/B738/FMS/fmc_units"
_FMC_UNITS = {0: "kgs", 1: "lbs"}


def _center_tanks_needed(block_fuel, plan_units="kgs") -> bool:
    """
    Whether the center tank is used. Decided by the SimBrief plan (block fuel above
    what the wings hold). With no plan, or no readable block fuel, it is assumed
    needed: showing a center pump item that is not needed costs a tap, hiding a
    needed one costs a missed step.
    """
    if not isinstance(block_fuel, (int, float)) or block_fuel <= 0:
        return True
    if plan_units == "lbs":
        return block_fuel > WING_TANK_CAPACITY / KG_PER_LB
    return block_fuel > WING_TANK_CAPACITY


def _plane_plan_units(flight_session):
    """The FMC weight-unit setting reported by the plugin, or None."""
    if flight_session is None:
        return None
    datarefs = flight_session.last_datarefs or {}
    value = datarefs.get(_FMC_UNITS_DATAREF)
    if isinstance(value, bool) or value is None:
        return None
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return _FMC_UNITS.get(int(round(value)))


def _resolve_active_ids(
    selected_attr_ids: list[int],
    ofp_attr_ids: set[int],
    block_fuel=None,
    plan_units="kgs",
) -> set[int]:
    """
    Compute the final set of active attribute IDs.

    Starts from the explicitly chosen set, then auto-activates invisible
    defaults (show=False) whose over_ruled_by attribute is not already active.

    ofp_attr_ids are only used by callers to label the source of a value. They are
    deliberately NOT added to the active set: the form pre-checks OFP-derived
    attributes, so a derived value the pilot kept is already in selected_attr_ids,
    and one the pilot unchecked must stay off (otherwise the SimBrief temperature
    band can never be overruled from the profile).

    user_default_ids are intentionally excluded here: they pre-seed the form
    checkboxes, so if the user kept a default it is already in selected_attr_ids.
    Including them here would re-activate defaults the user deliberately unchecked.

    Attributes with live_rule_mode set are plugin-driven and intentionally excluded
    from auto-activation — they start OFF and are turned on by the plugin.

    Example: AboveZero (show=False, over_ruled_by=Anti-Ice Normal) is activated
    automatically whenever Anti-Ice Normal is not selected.

    CenterTanks (show=False) follows the plan: it is on unless ``block_fuel``
    says the wing tanks are enough (see ``_center_tanks_needed``).
    """
    active = set(selected_attr_ids)
    center_needed = _center_tanks_needed(block_fuel, plan_units)
    for attr in Attribute.objects.filter(show=False):
        if attr.live_rule_mode:
            continue  # plugin-driven: starts OFF, activated by live_rule evaluation
        if attr.title == _CENTER_TANKS_TITLE and not center_needed:
            continue
        if attr.over_ruled_by_id is None or attr.over_ruled_by_id not in active:
            active.add(attr.id)
    return active


def sync_overruled_attributes(flight_session) -> None:
    """
    Re-derive the hidden (show=False) over-ruled attributes of a flight session
    from the current state of their over_ruled_by attribute.

    Needed whenever a visible attribute is flipped after the session was created
    (e.g. the live temperature prompt turns Anti-Ice off): its dependants
    (AboveZero, Above10, ...) would otherwise keep their old value and the
    checklist would not change. Plugin-driven attributes (live_rule_mode) are left
    alone.
    """
    states = dict(
        FlightSessionAttribute.objects.filter(flight_session=flight_session)
        .values_list("attribute_id", "is_active")
    )
    for attr in Attribute.objects.filter(show=False, over_ruled_by__isnull=False):
        if attr.live_rule_mode:
            continue
        should_be_active = not states.get(attr.over_ruled_by_id, False)
        if states.get(attr.id) == should_be_active:
            continue
        FlightSessionAttribute.objects.update_or_create(
            flight_session=flight_session,
            attribute=attr,
            defaults={"is_active": should_be_active},
        )


def _update_session_attributes(
    flight_session,
    selected_attr_ids: list[int],
    ofp_attr_ids: set[int],
    user_default_ids: set[int],
    block_fuel=None,
    plan_units="kgs",
) -> None:
    """Apply attribute form choices to an existing FlightSession in-place."""
    selected_set = set(selected_attr_ids)
    active_ids = _resolve_active_ids(
        selected_attr_ids, ofp_attr_ids, block_fuel=block_fuel, plan_units=plan_units
    )
    for attr in Attribute.objects.all():
        is_active = attr.id in active_ids
        if attr.id in ofp_attr_ids:
            source = "ofp_derived"
        elif attr.id in selected_set and attr.id not in user_default_ids:
            source = "pilot_override"
        else:
            source = "user_default"
        FlightSessionAttribute.objects.update_or_create(
            flight_session=flight_session,
            attribute=attr,
            defaults={"is_active": is_active, "source": source},
        )

    # Re-snapshot the flow-mode preference in case it changed on reconfigure.
    require_all = _require_all_visible(active_ids)
    if flight_session.require_all_visible != require_all:
        flight_session.require_all_visible = require_all
        flight_session.save(update_fields=["require_all_visible"])


def _flight_info_defaults(simbrief_data: dict) -> dict:
    """FlightInfo field values for a plan cached in the Django session."""
    try:
        oat = int(float(simbrief_data.get("temp", "").replace("°C", "").strip() or 0))
    except ValueError:
        oat = None
    plan_units = simbrief_data.get("plan_units")
    if plan_units not in ("kgs", "lbs"):
        plan_units = "kgs"

    def to_kg(value):
        """The legacy *_kg columns stay kg; the plan itself stays in plan_units."""
        if value is None:
            return None
        return round(value * KG_PER_LB) if plan_units == "lbs" else value

    return {
        "origin_icao": simbrief_data.get("origin", ""),
        "destination_icao": simbrief_data.get("destination", ""),
        "departure_runway": simbrief_data.get("runway", ""),
        "flaps_setting": simbrief_data.get("flaps", ""),
        "callsign": simbrief_data.get("callsign", ""),
        "block_fuel_kg": to_kg(simbrief_data.get("block_fuel")),
        "finres_altn_kg": to_kg(simbrief_data.get("finres_altn")),
        "plan_units": plan_units,
        "oat": oat,
        "ofp_loaded": True,
        "ofp": simbrief_data.get("ofp") or {},
    }


def _create_flight_session(
    user_profile,
    selected_attr_ids: list[int],
    ofp_attr_ids: set[int],
    user_default_ids: set[int],
    simbrief_data: dict | None,
    pilot_role: str,
    pilot_function: str,
    active_phase: str = "",
    block_fuel=None,
    plan_units="kgs",
) -> FlightSession:
    """
    Create a FlightSession with FlightSessionAttribute rows (one per Attribute)
    and optionally a FlightInfo record.

    Seeding priority (highest wins for is_active):
      OFP-derived  >  pilot selected on form  >  user saved default
    Source field reflects the origin of the value.
    """
    # Determine initial active_phase from first procedure if not supplied
    if not active_phase:
        first_proc = Procedure.objects.order_by("step").first()
        active_phase = first_proc.slug if first_proc else ""

    # Resolve the active attribute set up front so the flow-mode preference can be
    # snapshotted onto the session at creation (stable for the whole flight).
    active_ids = _resolve_active_ids(
        selected_attr_ids, ofp_attr_ids, block_fuel=block_fuel, plan_units=plan_units
    )

    session = FlightSession.objects.create(
        user_profile=user_profile,
        pilot_role=pilot_role,
        pilot_function=pilot_function,
        active_phase=active_phase,
        require_all_visible=_require_all_visible(active_ids),
    )

    # Create one row per Attribute (eager seeding)
    selected_set = set(selected_attr_ids)
    session_attrs = []
    for attr in Attribute.objects.all():
        is_active = attr.id in active_ids
        if attr.id in ofp_attr_ids:
            source = "ofp_derived"
        elif attr.id in selected_set and attr.id not in user_default_ids:
            source = "pilot_override"
        else:
            source = "user_default"
        session_attrs.append(
            FlightSessionAttribute(
                flight_session=session,
                attribute=attr,
                is_active=is_active,
                source=source,
            )
        )
    FlightSessionAttribute.objects.bulk_create(session_attrs)

    # Create FlightInfo if SimBrief data is available
    if simbrief_data and simbrief_data.get("origin"):
        FlightInfo.objects.create(
            flight_session=session, **_flight_info_defaults(simbrief_data)
        )

    return session


# ── Profile / flight setup view ───────────────────────────────────────────────


def _fetch_and_cache_simbrief(request, simbrief_id: str) -> None:
    """Fetch a SimBrief plan and write all OFP session keys including derived conditions."""
    sb = SimBrief(simbrief_id)
    sb.fetch_data()
    request.session["sb_origin"] = getattr(sb, "origin", "") or ""
    request.session["sb_destination"] = getattr(sb, "destination", "") or ""
    request.session["sb_runway"] = getattr(sb, "runway", "") or ""
    request.session["sb_temp"] = getattr(sb, "temperature", "") or ""
    request.session["sb_flaps"] = getattr(sb, "flap_setting", "") or ""
    request.session["sb_bleed"] = getattr(sb, "bleed_setting", "") or ""
    request.session["sb_callsign"] = getattr(sb, "callsign", "") or ""
    request.session["sb_block_fuel"] = getattr(sb, "block_fuel", None)
    request.session["sb_finres_altn"] = getattr(sb, "finres_altn", None)
    units = getattr(sb, "plan_units", None)
    request.session["sb_plan_units"] = units if units in ("kgs", "lbs") else "kgs"
    ofp = getattr(sb, "ofp", None)
    request.session["sb_ofp"] = ofp if isinstance(ofp, dict) else {}
    request.session["sb_simbrief_id"] = simbrief_id
    derived = _derive_ofp_attrib_ids(
        request.session["sb_temp"], request.session["sb_bleed"]
    )
    request.session["sb_derived_attribs"] = list(derived)
    # A new plan re-seeds the profile toggles once; afterwards the pilot's choice wins.
    request.session["sb_derived_fresh"] = True
    request.session["sb_error"] = getattr(sb, "error_message", "") or ""


def profile_view(request):
    """
    Flight setup page. Handles POST actions:
      get_plan        — fetch SimBrief OFP, cache in session, re-render
      start_checklist — create FlightSession + redirect to checklist
      clear           — deactivate session, re-fetch SimBrief from profile, return to setup
      new_flight      — deactivate session, return to setup for reconfiguration
    """
    # ── POST: clear ──────────────────────────────────────────────────────────
    if request.method == "POST" and request.POST.get("action") == "clear":
        _deactivate_current_session(request)
        _clear_flight_session_keys(request)
        simbrief_id = ""
        if request.user.is_authenticated:
            try:
                simbrief_id = request.user.profile.simbrief_id or ""
            except UserProfile.DoesNotExist:
                pass
        if simbrief_id:
            _fetch_and_cache_simbrief(request, simbrief_id)
        return redirect("checklist:start")

    # ── POST: get_plan ───────────────────────────────────────────────────────
    if request.method == "POST" and request.POST.get("action") == "get_plan":
        simbrief_id = request.POST.get("simbrief_id", "").strip()
        if simbrief_id:
            old_origin = request.session.get("sb_origin", "")
            _fetch_and_cache_simbrief(request, simbrief_id)
            new_origin = request.session.get("sb_origin", "")
            # Detect a flight-plan change while a session is active
            if (
                old_origin
                and old_origin != new_origin
                and get_active_flight_session(request) is not None
            ):
                request.session["sb_ofp_mismatch"] = True
            _refresh_active_flight_info(request)
        return redirect("checklist:start")

    # ── POST: new_flight — deactivate current session, return to setup ───────
    if request.method == "POST" and request.POST.get("action") == "new_flight":
        _deactivate_current_session(request)
        _clear_flight_session_keys(request)
        simbrief_id = ""
        if request.user.is_authenticated:
            try:
                simbrief_id = request.user.profile.simbrief_id or ""
            except UserProfile.DoesNotExist:
                pass
        if simbrief_id:
            _fetch_and_cache_simbrief(request, simbrief_id)
        return redirect("checklist:start")

    # ── POST: start_checklist ─────────────────────────────────────────────────
    if request.method == "POST" and request.POST.get("action") == "start_checklist":
        selected_ids = [int(x) for x in request.POST.getlist("attributes")]
        ofp_ids = set(request.session.get("sb_derived_attribs", []))
        block_fuel = request.session.get("sb_block_fuel")
        plan_units = request.session.get("sb_plan_units", "kgs")

        dual_mode = "dual_mode" in request.POST
        if dual_mode:
            pilot_role = "PF"
            pilot_function = "C"
        else:
            pilot_role = "SOLO"
            pilot_function = "BOTH"
            # Single-pilot: activate SoloPilot so _resolve_active_ids suppresses
            # DualPilot (over_ruled_by) and PF/PM-only items stay hidden. This is
            # the one place crew mode is translated into attribute state — every
            # reader (browser + plugin) then trusts the stored FlightSessionAttribute
            # set with no per-site DualPilot special-casing.
            solo_id = (
                Attribute.objects.filter(title="SoloPilot")
                .values_list("id", flat=True)
                .first()
            )
            if solo_id is not None and solo_id not in selected_ids:
                selected_ids.append(solo_id)

        user_profile = None
        if request.user.is_authenticated:
            try:
                user_profile = request.user.profile
            except UserProfile.DoesNotExist:
                pass

        user_default_ids = _get_user_default_ids(user_profile)

        # Continue existing session in-place when one is already active
        existing_session = get_active_flight_session(request)
        if existing_session is not None:
            try:
                sim_temp = _sim_temperature(existing_session)
                if sim_temp is not None:
                    # Sim is connected: its reported temperature, not SimBrief's,
                    # is the reference. A band the pilot sets differently is a
                    # deliberate override and silences the live prompt for it.
                    ofp_ids = _derive_temp_attrib_ids(sim_temp) | (
                        ofp_ids - _temp_band_ids()
                    )
                    overrides = dict(existing_session.pilot_overrides or {})
                    for band_id in _temp_band_ids():
                        chosen = band_id in selected_ids
                        if chosen != (band_id in ofp_ids):
                            overrides[str(band_id)] = chosen
                        else:
                            overrides.pop(str(band_id), None)
                    existing_session.pilot_overrides = overrides
                    existing_session.save(update_fields=["pilot_overrides"])
                _update_session_attributes(
                    existing_session,
                    selected_ids,
                    ofp_ids,
                    user_default_ids,
                    block_fuel=block_fuel,
                    plan_units=plan_units,
                )
                if (
                    existing_session.pilot_role != pilot_role
                    or existing_session.pilot_function != pilot_function
                ):
                    existing_session.pilot_role = pilot_role
                    existing_session.pilot_function = pilot_function
                    existing_session.save(
                        update_fields=["pilot_role", "pilot_function"]
                    )
                request.session["dual_mode"] = dual_mode
                if dual_mode:
                    request.session["pilot_role"] = pilot_role
                    request.session["captain_role"] = "C"
                active_slug = existing_session.active_phase
                if active_slug:
                    return redirect("checklist:detail", slug=active_slug)
                first_proc = Procedure.objects.order_by("step").first()
                if first_proc:
                    return redirect("checklist:detail", slug=first_proc.slug)
                return redirect("checklist:index")
            except FlightSession.DoesNotExist:  # pragma: no cover - ended mid-request
                pass  # fall through to create new

        # Create a new session (no active session found)
        simbrief_data = _get_simbrief_session_data(request)
        _deactivate_current_session(request)
        # Also deactivate any other active sessions for this user_profile —
        # e.g. from a different browser or a stale session key. Ensures the
        # plugin's state POST with the old session_id gets a 404 and re-fetches.
        if user_profile:
            FlightSession.objects.filter(
                user_profile=user_profile, is_active=True
            ).update(is_active=False)

        session = _create_flight_session(
            user_profile=user_profile,
            selected_attr_ids=selected_ids,
            ofp_attr_ids=ofp_ids,
            user_default_ids=user_default_ids,
            simbrief_data=simbrief_data,
            pilot_role=pilot_role,
            pilot_function=pilot_function,
            block_fuel=block_fuel,
            plan_units=plan_units,
        )

        # Housekeeping, at most once a day across all workers and never able
        # to fail this request — see checklist/maintenance.py. Placed after the
        # session exists so a pilot is never kept waiting on cleanup before
        # their flight is created, and so the new session is already safe from
        # the retention query.
        run_cleanup_if_due()

        # Store session key — this is now the only flight-state key in Django session
        request.session["flight_session_key"] = session.session_key

        # Write role state so the existing toggle_switches.js / update_session_role
        # endpoint continue to work until they are migrated in a later step.
        request.session["dual_mode"] = dual_mode
        if dual_mode:
            request.session["pilot_role"] = "PF"
            request.session["captain_role"] = "C"

        first_proc = Procedure.objects.order_by("step").first()
        if first_proc:
            return redirect("checklist:detail", slug=first_proc.slug)
        return redirect("checklist:index")

    # ── GET (and unrecognised POSTs) ─────────────────────────────────────────
    simbrief_id = ""
    if request.user.is_authenticated:
        try:
            simbrief_id = request.user.profile.simbrief_id or ""
        except UserProfile.DoesNotExist:
            pass
    # Session-cached SimBrief ID overrides profile (user typed a different one)
    simbrief_id = request.session.get("sb_simbrief_id", simbrief_id)

    # Auto-fetch OFP on first visit when none is cached yet
    if simbrief_id and not request.session.get("sb_origin"):
        _fetch_and_cache_simbrief(request, simbrief_id)

    # Consume mismatch flag set by get_plan
    ofp_mismatch = request.session.pop("sb_ofp_mismatch", False)

    ofp_derived_ids = set(request.session.get("sb_derived_attribs", []))
    ofp_derived_fresh = request.session.pop("sb_derived_fresh", False)
    # Conditions: flight-specific (not user preference); General: user preference defaults
    # SoloPilot is show=True only so it acts as a DualPilot overruler (like the
    # other overrulers); it is crew-derived, never a picker option, so hide it.
    conditions_attrs = Attribute.objects.filter(
        show=True, is_user_preference=False
    ).exclude(title="SoloPilot").order_by("order")
    general_attrs = Attribute.objects.filter(
        show=True, is_user_preference=True
    ).order_by("order")

    user_profile = None
    if request.user.is_authenticated:
        try:
            user_profile = request.user.profile
        except UserProfile.DoesNotExist:
            pass
    user_default_ids = _get_user_default_ids(user_profile)

    # Check for an active flight session
    active_flight_session = get_active_flight_session(request)

    # Where the temperature band comes from: "sim" while connected, else the plan.
    # The page itself shows both values (temp_info), so the pilot can compare.
    temp_info = temperature_info(active_flight_session, request.session.get("sb_temp", ""))
    temp_source = "simbrief" if request.session.get("sb_temp") else ""
    temp_value = None

    plan_units = request.session.get("sb_plan_units")
    if plan_units not in ("kgs", "lbs"):
        plan_units = "kgs"
    plane_units = _plane_plan_units(active_flight_session)
    plane_units_mismatch = bool(
        request.session.get("sb_origin")
        and plane_units
        and plane_units != plan_units
    )
    unit_labels = {"kgs": "KGS", "lbs": "LBS"}

    # Pre-checked attribute IDs.
    # OFP-derived IDs are applied when a plan was just loaded; after that the
    # session's own state wins so a pilot's override is not undone on every visit.
    if active_flight_session:
        session_active_ids = set(
            FlightSessionAttribute.objects.filter(
                flight_session=active_flight_session, is_active=True
            ).values_list("attribute_id", flat=True)
        )
        prechecked_ids = session_active_ids
        sim_temp = _sim_temperature(active_flight_session)
        if sim_temp is not None:
            # Connected: the temperature the sim reports decides the band, unless
            # the pilot already chose one by hand this flight.
            temp_source = "sim"
            temp_value = sim_temp
            live_ids = _derive_temp_attrib_ids(sim_temp)
            overrides = active_flight_session.pilot_overrides or {}
            band_ids = _temp_band_ids()
            prechecked_ids = prechecked_ids - band_ids
            for band_id in band_ids:
                if overrides.get(str(band_id), band_id in live_ids):
                    prechecked_ids = prechecked_ids | {band_id}
        elif ofp_derived_fresh:
            prechecked_ids = prechecked_ids | ofp_derived_ids
        dual_mode_active = active_flight_session.pilot_role != "SOLO"
    else:
        prechecked_ids = ofp_derived_ids | user_default_ids
        dual_mode_active = request.session.get("dual_mode", False)

    context = {
        "conditions_attrs": conditions_attrs,
        "general_attrs": general_attrs,
        "simbrief_id": simbrief_id,
        "sb_origin": request.session.get("sb_origin", ""),
        "sb_destination": request.session.get("sb_destination", ""),
        "sb_runway": request.session.get("sb_runway", ""),
        "sb_temp": request.session.get("sb_temp", ""),
        "sb_flaps": request.session.get("sb_flaps", ""),
        "sb_callsign": request.session.get("sb_callsign", ""),
        "sb_block_fuel": request.session.get("sb_block_fuel"),
        "sb_finres_altn": request.session.get("sb_finres_altn"),
        "sb_fuel_unit": "lb" if plan_units == "lbs" else "kg",
        "plane_units_mismatch": plane_units_mismatch,
        "plane_units_label": unit_labels.get(plane_units, ""),
        "plan_units_label": unit_labels[plan_units],
        "sb_error": request.session.get("sb_error", ""),
        "ofp_derived_ids": ofp_derived_ids,
        "user_default_ids": user_default_ids,
        "active_flight_session": active_flight_session,
        "prechecked_ids": prechecked_ids,
        "dual_mode_active": dual_mode_active,
        "ofp_mismatch": ofp_mismatch,
        "temp_source": temp_source,
        "sim_temp": temp_value,
        "temp_info": temp_info,
    }
    return TemplateResponse(request, "checklist/profile.html", context)


def _refresh_active_flight_info(request) -> None:
    """
    Get plan during an active flight: upsert the session's FlightInfo from the
    plan just cached, so a plan loaded (or reloaded) after Start reaches the
    check items. Does nothing without an active session or a plan.

    A plan for a different flight (other origin or destination) never replaces
    the FlightInfo of a session that already has one: the pilot is shown the
    mismatch banner and must choose "Start new flight" or "Keep current", and
    keeping the flight must keep its own data.
    """
    simbrief_data = _get_simbrief_session_data(request)
    if not simbrief_data:
        return
    flight_session = get_active_flight_session(request)
    if flight_session is None:
        return
    defaults = _flight_info_defaults(simbrief_data)
    current = FlightInfo.objects.filter(flight_session=flight_session).first()
    if current is not None and (
        current.origin_icao != defaults["origin_icao"]
        or current.destination_icao != defaults["destination_icao"]
    ):
        return
    FlightInfo.objects.update_or_create(
        flight_session=flight_session, defaults=defaults
    )


def _get_simbrief_session_data(request) -> dict | None:
    if request.session.get("sb_origin"):
        return {
            "origin": request.session.get("sb_origin", ""),
            "destination": request.session.get("sb_destination", ""),
            "runway": request.session.get("sb_runway", ""),
            "temp": request.session.get("sb_temp", ""),
            "flaps": request.session.get("sb_flaps", ""),
            "callsign": request.session.get("sb_callsign", ""),
            "block_fuel": request.session.get("sb_block_fuel"),
            "finres_altn": request.session.get("sb_finres_altn"),
            "plan_units": request.session.get("sb_plan_units", ""),
            "ofp": request.session.get("sb_ofp", {}),
        }
    return None


# All session keys that belong to a flight — cleared on reset, never on logout.
_FLIGHT_SESSION_KEYS = [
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
    "sb_plan_units",
    "sb_ofp",
    "sb_derived_attribs",
    "sb_derived_fresh",
    "sb_simbrief_id",
    "sb_error",
]


def _deactivate_current_session(request):
    """End the request's flight, and any other active one of the same account."""
    key = request.session.get("flight_session_key")
    if key:
        FlightSession.objects.filter(session_key=key).update(is_active=False)
    if request.user.is_authenticated:
        FlightSession.objects.filter(
            user_profile__user_id=request.user.pk, is_active=True
        ).update(is_active=False)
    forget_flight_session(request)


def _clear_flight_session_keys(request):
    """Remove all flight-state keys from the Django session, preserving auth state."""
    for k in _FLIGHT_SESSION_KEYS:
        request.session.pop(k, None)


# ── Checklist views ───────────────────────────────────────────────────────────


def _apply_attribute_overrides(request):
    """
    Handle POST to procedure_detail. Receives pilot decisions from the
    attribute-transition modal and persists them to the flight session.

    Body: {"decisions": [{"attr_id": <int>, "accepted": <bool>}, ...]}
    - accepted=True  → re-evaluate live_rule and apply result to FlightSessionAttribute
    - accepted=False → record rejection in pilot_overrides, leave attribute state unchanged

    All decisions are merged into FlightSession.pilot_overrides for the duration
    of the session so the same attribute is never prompted again.
    """
    from .api_views import _live_rule_applicable
    from .plugin_views import get_datarefs

    flight_session = get_active_flight_session(request)
    if flight_session is None:
        return JsonResponse({"status": "error", "detail": "Session not found."}, status=403)

    try:
        data = json.loads(request.body)
    except (json.JSONDecodeError, ValueError):
        return JsonResponse({"status": "error", "detail": "Invalid JSON."}, status=400)

    decisions = data.get("decisions", [])
    if not isinstance(decisions, list):
        return JsonResponse({"status": "error", "detail": "decisions must be a list."}, status=400)

    datarefs = get_datarefs(flight_session)
    overrides = dict(flight_session.pilot_overrides)

    for decision in decisions:
        attr_id = decision.get("attr_id")
        accepted = decision.get("accepted")
        if not isinstance(attr_id, int) or not isinstance(accepted, bool):
            continue

        overrides[str(attr_id)] = accepted

        if accepted:
            try:
                attr = Attribute.objects.get(pk=attr_id)
            except Attribute.DoesNotExist:
                continue
            if attr.live_rule and _live_rule_applicable(attr, datarefs):
                new_active = evaluate_rule(attr.live_rule, datarefs)
                FlightSessionAttribute.objects.update_or_create(
                    flight_session=flight_session,
                    attribute=attr,
                    defaults={"is_active": new_active, "source": "live_rule"},
                )

    sync_overruled_attributes(flight_session)
    flight_session.pilot_overrides = overrides
    flight_session.save(update_fields=["pilot_overrides"])
    return JsonResponse({"status": "ok"})


def _build_procedure_groups(all_procedures, current_step=None):
    """Group procedures by category in CATEGORY_ORDER for the picker.

    Empty groups are dropped. Unknown/blank categories fall into a trailing
    "Other" group so nothing is ever unreachable.

    When ``current_step`` is given, each group is annotated with done/total
    counts (a procedure counts as done when its step is below the current one),
    and ``collapsed`` marks fully-done non-emergency groups so the picker can
    fold them away by default.
    """
    labels = dict(Procedure.CATEGORY_CHOICES)

    def _make_group(key, procs):
        done = sum(
            1 for p in procs if current_step is not None and p.step < current_step
        )
        total = len(procs)
        all_done = bool(procs) and done == total
        is_emergency = key == Procedure.EMERGENCY
        return {
            "key": key,
            "label": labels.get(key, key.title()),
            "is_emergency": is_emergency,
            "procedures": procs,
            "done": done,
            "total": total,
            "all_done": all_done,
            "collapsed": all_done and not is_emergency,
        }

    groups = []
    for key in Procedure.CATEGORY_ORDER:
        procs = [p for p in all_procedures if p.category == key]
        if procs:
            groups.append(_make_group(key, procs))
    known = set(Procedure.CATEGORY_ORDER)
    other = [p for p in all_procedures if p.category not in known]
    if other:
        groups.append(_make_group("other", other))
    return groups


def _visible_items(items, active_attr_ids):
    """Items the pilot sees for the active attributes, flagged with ``warn_mode``.

    ``warn_mode`` items are hidden by the Informational Items opt-out but can
    still fail their auto-check rule, so they surface as inline warnings.
    """
    shown = []
    for item in items:
        if item.shouldshow(active_attr_ids):
            item.warn_mode = False
            shown.append(item)
        elif item.should_warn(active_attr_ids):
            item.warn_mode = True
            shown.append(item)
    return shown


def _first_open_procedure(flight_session):
    """The procedure the pilot should continue with.

    Walks the NORMAL procedures by step and returns the first one that still has
    a visible item neither checked nor skipped. When everything is complete the
    last NORMAL procedure is returned, and ``None`` when there are none.

    Rule-triggered (``show_rule``) procedures count too, because several of them
    are ordinary steps of the flow that merely fire on a condition (cruise entry,
    descent, ...). They only count at or beyond the furthest procedure the pilot
    has made progress in, so one that never fired (before takeoff, once takeoff
    is under way) does not hold the pointer back for the rest of the flight.
    Out-of-flow procedures (go-around, waypoint reached) are SITUATIONAL and
    never count.

    Unlike ``FlightSession.active_phase`` this ignores detours: opening an
    out-of-flow procedure does not move it.
    """
    flow = list(
        Procedure.objects.filter(category=Procedure.NORMAL)
        .order_by("step")
        .prefetch_related("checkitem_set__attributes")
    )
    if not flow:
        return None

    active_attr_ids = list(
        FlightSessionAttribute.objects.filter(
            flight_session=flight_session, is_active=True
        ).values_list("attribute_id", flat=True)
    )
    done_item_ids = set(
        FlightItemState.objects.filter(
            flight_session=flight_session, status__in=DONE_STATUSES
        ).values_list("checklist_item_id", flat=True)
    )

    progress_step = 0
    for proc in flow:
        if any(item.id in done_item_ids for item in proc.checkitem_set.all()):
            progress_step = max(progress_step, proc.step)

    for proc in flow:
        if proc.show_rule is not None and proc.step < progress_step:
            continue
        items = _visible_items(proc.checkitem_set.all(), active_attr_ids)
        # Same rule as the sequence gate (phase.gate_item): Optional rows never
        # hold a procedure open unless the session requires every visible row.
        if not flight_session.require_all_visible:
            items = [item for item in items if not is_optional(item)]
        if any(item.id not in done_item_ids for item in items):
            return proc
    return flow[-1]


def procedure_detail(request, slug=None, pk=None):
    """Show all check items for the given procedure slug."""
    if request.method == "POST":
        return _apply_attribute_overrides(request)

    time_start = time()

    if slug:
        procedure2view = get_object_or_404(Procedure, slug=slug)
    else:
        procedure2view = get_object_or_404(Procedure, pk=pk)

    # Conditional procedures (show_rule set) are not part of linear nav.
    nextproc = (
        Procedure.objects.filter(step__gt=procedure2view.step, show_rule__isnull=True)
        .order_by("step")
        .first()
    )
    prevproc = (
        Procedure.objects.filter(step__lt=procedure2view.step, show_rule__isnull=True)
        .order_by("step")
        .last()
    )

    # Require an active flight session
    flight_session = get_active_flight_session(request)
    if flight_session is None:
        return HttpResponseRedirect(reverse("checklist:start"))

    # Track currently open procedure (not forward-only — follows pilot navigation)
    if flight_session.active_phase != procedure2view.slug:
        flight_session.active_phase = procedure2view.slug
        flight_session.save(update_fields=["active_phase"])

    # DualPilot state is resolved at session-creation time (SoloPilot overruler),
    # so the stored FlightSessionAttribute set is authoritative here — no crew-mode
    # adjustment. The plugin endpoints read the same stored set, keeping the gate
    # the pilot's screen agree.
    active_attr_ids = list(
        FlightSessionAttribute.objects.filter(
            flight_session=flight_session, is_active=True
        ).values_list("attribute_id", flat=True)
    )

    allitems = procedure2view.checkitem_set.prefetch_related("attributes")

    # Two buckets: normally visible items and warn-mode items (hidden by attr 3 only,
    # but have an auto_check_rule that can fail and needs to gate the pilot).
    shown_items = _visible_items(allitems, active_attr_ids)

    # Kept in the session for the templates; get_active_flight_session has just
    # synced them from the flight, so a second device sees the same crew roles.
    pilot_role = request.session.get("pilot_role", None)
    captain_role = request.session.get("captain_role", None)
    dual_mode = request.session.get("dual_mode", False)

    # Flight data chips: resolved once per page (flight_info is select_related,
    # so no extra query). Display only; items without info or without a plan
    # get no segments and render exactly as before.
    flight_values = values_for(flight_session)
    # Live tokens start as "—"; the poll fills them (see live-values.js).
    for key in ("sim.wp_name", "sim.wp_fuel"):
        flight_values[key] = Value(text="—", source="sim", label=TOKENS[key].label)

    check_items = []
    for item in shown_items:
        item.info_segments = (
            render_info(item.info, flight_values) if item.info else []
        )
        item.lowlight = (
            dual_mode
            and item.role != "BOTH"
            and item.role not in [pilot_role, captain_role]
        )
        check_items.append(item)

    # Annotate items with server-side checked state (one query)
    state_map = {
        s.checklist_item_id: s
        for s in FlightItemState.objects.filter(
            flight_session=flight_session,
            checklist_item_id__in=[item.id for item in check_items],
        )
    }
    for item in check_items:
        state = state_map.get(item.id)
        if state and state.status == "checked":
            item.checked_css = f"ci-{state.source}"  # "ci-manual" or "ci-auto"
        elif state and state.status == "skipped":
            item.checked_css = "ci-skipped"
        elif state and state.status == "not_required":
            item.checked_css = "ci-not-required"
        else:
            item.checked_css = ""  # pending/absent → unchecked

    time_finished = time()
    query_time = round(time_finished - time_start, 3)

    if len(check_items) == 0:
        if not procedure2view.auto_continue:
            return HttpResponseRedirect(reverse("checklist:idle"))
        if nextproc and (nextproc.slug in request.META.get("HTTP_REFERER", "")):
            if prevproc:
                return HttpResponseRedirect(
                    reverse("checklist:detail", args=[prevproc.slug])
                )
        else:
            if nextproc:
                return HttpResponseRedirect(
                    reverse("checklist:detail", args=[nextproc.slug])
                )
            return HttpResponseRedirect(reverse("checklist:idle"))

    all_procedures = list(Procedure.objects.order_by("step"))
    conditional_proc_slugs = [p.slug for p in all_procedures if p.show_rule is not None]

    # Sidebar "done" fade and group counts track real flow progress, not the
    # viewed page. A detour into an out-of-flow (non-NORMAL) procedure sits at a
    # high step (go-around 30, waypoint reached 50); using its step as the
    # watermark greys the entire flow at once. Fall back to the detour-proof
    # open procedure — the same value idle's sidebar uses.
    if procedure2view.category == Procedure.NORMAL:
        picker_step = procedure2view.step
    else:
        open_proc = _first_open_procedure(flight_session)
        picker_step = open_proc.step if open_proc else procedure2view.step

    context = {
        "procedure": procedure2view,
        "picker_step": picker_step,
        "keep_screen_on": _keep_screen_on(flight_session),
        "check_items": check_items,
        "nextproc": nextproc,
        "prevproc": prevproc,
        "proctime": query_time,
        "all_procedures": all_procedures,
        "procedure_groups": _build_procedure_groups(
            all_procedures, current_step=picker_step
        ),
        "conditional_proc_slugs_json": json.dumps(conditional_proc_slugs),
        "flight_session": flight_session,
        "flight_panel": flight_panel(
            flight_session,
            temperature_info(flight_session, request.session.get("sb_temp", "")),
        ),
        "poll_interval_ms": settings.POLL_INTERVAL_MS,
    }
    return TemplateResponse(request, "checklist/detail.html", context)


@require_POST
def procedure_reset_view(request, slug):
    """Reset a procedure: delete its checked state and refocus active_phase on it."""
    flight_session = get_active_flight_session(request)
    if flight_session is None:
        return HttpResponseRedirect(reverse("checklist:start"))

    procedure = get_object_or_404(Procedure, slug=slug)
    FlightItemState.objects.filter(
        flight_session=flight_session,
        checklist_item__procedure=procedure,
    ).delete()
    flight_session.active_phase = slug
    flight_session.save(update_fields=["active_phase"])
    return HttpResponseRedirect(reverse("checklist:detail", args=[slug]))


def idle_view(request):
    """
    /checklist/idle/ — shown between procedures (no active checklist).
    Displays live flight data (altitude, IAS, heading, VS) from the plugin's
    last dataref snapshot and keeps the poll loop running so conditional
    procedures can unlock into the nav bar.

    POST carries the conditions-changed dialog's decision, as for a procedure
    page: navigating to idle also goes through that dialog.
    """
    if request.method == "POST":
        return _apply_attribute_overrides(request)

    flight_session = get_active_flight_session(request)
    if flight_session is None:
        return HttpResponseRedirect(reverse("checklist:start"))

    from .plugin_views import get_datarefs
    last_state = get_datarefs(flight_session)

    idle_datarefs = IdleDataref.objects.all()
    live_values = []
    for dr in idle_datarefs:
        raw = last_state.get(dr.dataref_path)
        if raw is not None:
            if dr.value_map and isinstance(raw, (int, float)):
                display = dr.value_map.get(str(int(raw)), str(int(raw)))
            else:
                display = str(round(raw)) if isinstance(raw, float) else str(raw)
        else:
            display = "—"
        live_values.append({"label": dr.label, "value": display, "unit": dr.unit})

    all_procedures = list(Procedure.objects.order_by("step"))
    conditional_proc_slugs = [p.slug for p in all_procedures if p.show_rule is not None]

    # Derived from checked state, not active_phase: a detour into an out-of-flow
    # procedure must not move "What's next" or the sidebar position.
    next_linear_proc = _first_open_procedure(flight_session)
    next_step = next_linear_proc.step if next_linear_proc else 0

    context = {
        "live_values": live_values,
        "all_procedures": all_procedures,
        # Same "done" watermark as the procedure page: sidebar items below the
        # first open procedure fade out.
        "picker_step": next_step,
        "procedure_groups": _build_procedure_groups(
            all_procedures, current_step=next_step
        ),
        "conditional_proc_slugs_json": json.dumps(conditional_proc_slugs),
        "has_conditional_procs": bool(conditional_proc_slugs),
        "next_linear_proc": next_linear_proc,
        "scroll_target_slug": next_linear_proc.slug if next_linear_proc else "",
        "flight_session": flight_session,
        "flight_panel": flight_panel(
            flight_session,
            temperature_info(flight_session, request.session.get("sb_temp", "")),
        ),
        "keep_screen_on": _keep_screen_on(flight_session),
        "poll_interval_ms": settings.POLL_INTERVAL_MS,
        # The hub card's stepper; the live phase itself arrives with each poll.
        "phase_steps": flight_phase.steps(),
        "phase_groups": flight_phase.step_groups(),
    }
    return TemplateResponse(request, "checklist/idle.html", context)


class IndexView(generic.ListView):
    """List all procedures."""

    template_name = "checklist/index.html"
    context_object_name = "procedure_list"

    def dispatch(self, request, *args, **kwargs):
        if get_active_flight_session(request) is None:
            return HttpResponseRedirect(reverse("checklist:start"))
        return super().dispatch(request, *args, **kwargs)

    def get_queryset(self):
        return Procedure.objects.order_by("step")


def update_session_role(request):
    """Updates the session with the selected roles (Pilot Role and Captain Role)."""
    if request.method == "POST":
        pilot_role = request.POST.get("pilot_role", "PM")
        captain_role = request.POST.get("captain_role", "FO")
        request.session["pilot_role"] = pilot_role
        request.session["captain_role"] = captain_role
        # Stored on the flight too, so every device of the account sees the toggle.
        flight_session = get_active_flight_session(request)
        if (
            flight_session is not None
            and flight_session.pilot_role != "SOLO"
            and pilot_role in ("PF", "PM")
            and captain_role in ("C", "FO")
        ):
            flight_session.pilot_role = pilot_role
            flight_session.pilot_function = captain_role
            flight_session.save(update_fields=["pilot_role", "pilot_function"])
        return JsonResponse(
            {"success": True, "pilot_role": pilot_role, "captain_role": captain_role}
        )
    return JsonResponse({"success": False}, status=400)
