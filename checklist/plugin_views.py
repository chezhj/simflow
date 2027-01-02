"""
Plugin-facing API endpoints (API-key auth).

All endpoints in this file are called by the xFlow X-Plane plugin,
not by the browser. Auth is via Bearer token, not Django session.
"""

import functools
import json
import logging
from collections import OrderedDict
from datetime import datetime, timezone
from pathlib import Path

from django.conf import settings
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt  # used inside require_api_key
from django.views.decorators.http import require_GET, require_POST

from . import flight_phase, live_values, procedure_report
from .flight_session import expire_if_idle
from .models import (
    api_key_digest,
    Attribute,
    CheckItem,
    FlightItemState,
    FlightSession,
    FlightSessionAttribute,
    IdleDataref,
    Procedure,
    RuleMissReport,
    SOP,
    UserProfile,
)
from .phase import (
    DONE_STATUSES,
    active_attribute_ids,
    done_item_ids,
    gate_item,
    is_optional,
    visible_items,
)
from .plugin_version import CURRENT_PLUGIN_VERSION
from .rules import collect_datarefs, collect_leaf_evaluations, evaluate_rule

logger = logging.getLogger(__name__)

_LOG_DIR = Path(settings.BASE_DIR) / "logs"


# ── Plugin version helpers ─────────────────────────────────────────────────── #


def _parse_version(version_str: str) -> tuple[int, ...]:
    """Parse '1.2.3' → (1, 2, 3). Returns (0, 0, 0) if unparseable."""
    try:
        return tuple(int(x) for x in version_str.strip().split("."))
    except (ValueError, AttributeError):
        return (0, 0, 0)


# First plugin release that reads "path[N]" on a text dataref (the FMC legs list).
# An older plugin has no branch for it and would log "unhandled XPLM type 32" every
# tick, so the server asks for such an entry only from this version on. Must match
# the version tagged for the release that carries the plugin change.
TEXT_LIST_MIN_PLUGIN_VERSION = (2, 1, 0)


def plugin_reads_text_lists(version_str: str) -> bool:
    """Whether this plugin version can read an entry of a text-list dataref."""
    return _parse_version(version_str) >= TEXT_LIST_MIN_PLUGIN_VERSION


def plugin_status_for_version(raw: str) -> str:
    """
    Classify a plugin version as 'ok', 'warn' or 'blocked', semantically.

    The rule is derived from CURRENT_PLUGIN_VERSION, not configured:

        major behind   -> blocked   (the wire protocol changed)
        minor behind   -> warn      (still works, but is missing fixes)
        patch behind   -> ok        (patch releases never move the window)
        equal or newer -> ok

    This replaced a hand-maintained PLUGIN_MIN_VERSION / PLUGIN_WARN_BELOW
    pair. The window had to be slid in lockstep with every plugin release,
    and sliding it in the wrong order shipped an app that warned about the
    plugin shipped beside it — which happened, and was caught by a test
    rather than by anyone remembering.

    Newer than us is deliberately 'ok' rather than blocked. A plugin release
    is tagged BEFORE the app release that accompanies it, so there is always
    a window where a keen pilot is running a plugin this app has not heard of.
    Blocking them would punish them for the project's own release order, and
    the app, not the plugin, is the one behind.

    A version we cannot read — absent, empty or unparseable — is 'warn', not
    'blocked'. Blocking is a hard stop: the server withholds session data and
    the checklist stops following the sim, which is the wrong answer to "this
    client did not tell me what it is". It also fails safe the other way: an
    unknown plugin is never silently treated as current.

    Shared with the browser poll, which asks the same question about the
    version stored on the FlightSession rather than a request header.
    """
    if not raw or not raw.strip():
        return "warn"
    version = _parse_version(raw)
    if version == (0, 0, 0):  # _parse_version's failure value
        return "warn"

    current = _parse_version(CURRENT_PLUGIN_VERSION)
    if current == (0, 0, 0):
        # The marker itself is unreadable. Nobody gets blocked or nagged over
        # a fact this app has lost track of.
        logger.error(
            "CURRENT_PLUGIN_VERSION is unparseable (%r); "
            "treating every plugin version as current",
            CURRENT_PLUGIN_VERSION,
        )
        return "ok"

    # Compare on (major, minor) only; a shorter tuple like (1, 2) pads with 0.
    def _pair(v):
        return (v + (0, 0))[:2]

    reported, mine = _pair(version), _pair(current)
    if reported >= mine:
        return "ok"
    if reported[0] < mine[0]:
        return "blocked"
    return "warn"


def _plugin_status(request) -> str:
    """Status of the plugin making this request, from its X-Plugin-Version."""
    return plugin_status_for_version(request.headers.get("X-Plugin-Version", ""))

def get_datarefs(session) -> dict:
    """
    Latest dataref snapshot the plugin POSTed for this session.

    Persisted on FlightSession rather than cached in module memory: the app runs
    under Passenger with several worker processes, and a plugin state POST only
    ever reaches one of them. A process-local cache therefore left every other
    worker evaluating rules against a stale snapshot, so a poll's answer depended
    on which worker served it — visible as warn rows flickering on and off at the
    poll rate whenever a rule matched a value the stale snapshot still held.
    """
    return flight_phase.rule_state(
        session.last_datarefs or {}, session.flight_phase_state
    )

# Last gate item pk per session — used to detect gate changes for logging.
#
# Bounded, because the plain dict this replaced was keyed by flight-session id
# and never pruned: it grew for the life of the worker process, one entry per
# session that worker ever served. Small — two ints an entry — and cleared by
# a restart, so this is housekeeping rather than a leak that would ever bite,
# but unbounded growth in a long-lived process is not worth keeping.
#
# Eviction is least-recently-used and its only consequence is a duplicate
# "gate_changed" line if a long-dormant session comes back, because the
# evicted entry reads as the "never seen" sentinel again. Harmless: the log
# is an audit trail, not a state machine.
_GATE_CACHE_MAX = 256
_last_gate_item: "OrderedDict[int, int | None]" = OrderedDict()

# Sentinel for "this worker has not seen this session", distinct from None,
# which is a real value meaning "no gate item in this phase".
_GATE_UNSEEN = -1


def _remember_gate(session_pk: int, gate_pk: int | None) -> None:
    """Record the current gate for a session, evicting the oldest if full."""
    _last_gate_item[session_pk] = gate_pk
    _last_gate_item.move_to_end(session_pk)
    while len(_last_gate_item) > _GATE_CACHE_MAX:
        _last_gate_item.popitem(last=False)


def _previous_gate(session_pk: int):
    """The gate last recorded for this session, or _GATE_UNSEEN."""
    if session_pk not in _last_gate_item:
        return _GATE_UNSEEN
    _last_gate_item.move_to_end(session_pk)
    return _last_gate_item[session_pk]


def _session_log(session_id: int, entry: dict) -> None:
    """
    Append one JSON line to logs/session_<id>.jsonl.
    Called only when an item is actually auto-checked or auto-skipped,
    so the file is a compact post-session audit trail.
    """
    _LOG_DIR.mkdir(exist_ok=True)
    log_file = _LOG_DIR / f"session_{session_id}.jsonl"
    with open(log_file, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")


def _live_definitions():
    """Live-value definitions of the active SOP ({} when there are none)."""
    return (
        SOP.objects.order_by("pk").values_list("live_signals", flat=True).first()
        or {}
    )


def _phase_definitions():
    """
    Signal definitions of the active SOP ({} when there are none), the same SOP
    the templates show (see context_processors.sop_context).
    """
    return (
        SOP.objects.order_by("pk").values_list("phase_signals", flat=True).first()
        or {}
    )


def _advance_flight_phase(session, definitions, datarefs, now):
    """
    One tick of the flight phase machine. Returns the state to persist, or None
    when nothing should be written (no definitions for this aircraft, or the
    machine failed).

    Never raises: flight phase is informational, and a bug in it must not cost
    the pilot the auto-checks the same request is about to perform.
    """
    if not definitions:
        return None
    try:
        state = flight_phase.PhaseState.from_dict(session.flight_phase_state)
        signals = flight_phase.build_signals(definitions, datarefs)
        new_state, change = flight_phase.step(state, signals, now.timestamp())
        if change is not None:
            _session_log(
                session.pk, {"ts": now.isoformat(), **change.to_log()}
            )
        return new_state.to_dict()
    except Exception:  # noqa: BLE001 - see docstring
        logger.exception("flight phase step failed for session %s", session.pk)
        return None


def require_api_key(view_func):
    """
    Decorator for plugin endpoints. Resolves the UserProfile from an
    Authorization: Bearer <raw_key> header and attaches it to
    request.plugin_profile. Returns 401 if the key is missing or invalid.

    One indexed lookup on a SHA-256 digest. Keys are 256 bits of CSPRNG output
    from generate_api_key, so there is nothing for a slow KDF to protect — see
    api_key_digest. The previous PBKDF2 scheme cost ~265 ms per call on the
    production host, paid on every request at 1-2 Hz per flying pilot, which
    capped the server at a couple of concurrent pilots per CPU core.

    There is deliberately no fallback to the old scheme: keys predating the
    cutover were invalidated and regenerated by hand. Re-adding one would put
    the KDF back on the hot path, so test_a_pbkdf2_hash_does_not_authenticate
    fails if anyone tries.

    Also applies @csrf_exempt — plugin requests have no CSRF token.
    """
    @functools.wraps(view_func)
    @csrf_exempt
    def wrapper(request, *args, **kwargs):
        auth = request.headers.get("Authorization", "")
        if auth.startswith("Bearer "):
            profile = UserProfile.objects.filter(
                api_key_sha256=api_key_digest(auth[7:])
            ).first()
            if profile is not None:
                request.plugin_profile = profile
                return view_func(request, *args, **kwargs)
        return JsonResponse({}, status=401)
    return wrapper


@require_api_key
@require_POST
def plugin_check_next(request):
    """
    POST /api/plugin/check-next/

    Marks the next unchecked visible item in the session's active phase as
    manually checked. Called by the xFlow plugin on joystick/keyboard press.

    Responses:
        200  item was checked  {"checked": "<action_label>"}
        204  phase complete — nothing left to check
        401  bad or missing API key
        404  no active session, or no active phase, or procedure not found
    """
    profile = request.plugin_profile

    session = FlightSession.objects.filter(
        user_profile=profile, is_active=True
    ).first()
    if session is None:
        logger.info("check_next: no active session for user %s", profile.user.username)
        return JsonResponse({}, status=404)

    if not session.active_phase:
        logger.info("check_next: no active phase for user %s", profile.user.username)
        return JsonResponse({}, status=404)

    # Update last_plugin_contact — proof-of-life for the connection badge
    now = datetime.now(tz=timezone.utc)
    FlightSession.objects.filter(pk=session.pk).update(
        last_plugin_contact=now, last_activity=now
    )

    try:
        procedure = Procedure.objects.get(slug=session.active_phase)
    except Procedure.DoesNotExist:
        logger.warning(
            "check_next: active_phase slug %r not found (user %s)",
            session.active_phase,
            profile.user.username,
        )
        return JsonResponse({}, status=404)

    active_attr_ids = list(
        FlightSessionAttribute.objects.filter(
            flight_session=session, is_active=True
        ).values_list("attribute_id", flat=True)
    )

    done_ids = set(
        FlightItemState.objects.filter(
            flight_session=session, status__in=DONE_STATUSES
        ).values_list("checklist_item_id", flat=True)
    )

    next_item = None
    for item in (
        CheckItem.objects.filter(procedure=procedure)
        .prefetch_related("attributes")
        .order_by("step")
    ):
        if item.pk in done_ids:
            continue
        # Same visibility test the gate uses in plugin_state/poll_view. Warn items
        # are hidden by the Informational opt-out but still block the sequence, so
        # the button has to be able to check them. Matching on shouldshow() alone
        # skipped straight past a blocking warn item and checked a later row
        # instead, so the gate never moved and the press looked like a no-op.
        if item.shouldshow(active_attr_ids) or item.should_warn(active_attr_ids):
            next_item = item
            break

    if next_item is None:
        return JsonResponse({}, status=204)

    FlightItemState.objects.update_or_create(
        flight_session=session,
        checklist_item=next_item,
        defaults={
            "status": "checked",
            "source": "manual",
            "checked_at": now,
        },
    )

    last_state = get_datarefs(session)
    rule = next_item.auto_check_rule
    log_entry = {
        "ts": now.isoformat(),
        "event": "manual_checked",
        "item_id": next_item.pk,
        "item": next_item.item,
        "action": next_item.action_label,
        "rule": rule,
    }
    if rule is not None:
        watched_paths = collect_datarefs(rule)
        log_entry["datarefs"] = {p: last_state.get(p, "<missing>") for p in watched_paths}
    _session_log(session.pk, log_entry)

    return JsonResponse({"checked": next_item.action_label}, status=200)


@require_api_key
@require_GET
def plugin_session(request):
    """
    GET /api/plugin/session/

    Returns the active FlightSession id and current active_phase for the
    authenticated user. The plugin calls this on startup to obtain the
    session_id it must include in every /api/plugin/state/ POST.

    Also checks X-Plugin-Version against the configured compatibility window
    and returns plugin_status ('ok' | 'warn' | 'blocked') plus SOP metadata.

    Responses:
        200  {"session_id": <int>, "active_phase": "<slug>",
              "plugin_status": "ok"|"warn"|"blocked",
              "update_url": "<url>",
              "aircraft_type": "<icao>",
              "content_version": "<semver>"}
        200  {"plugin_status": "blocked", "update_url": "<url>"}
              — when plugin is too old; no session data returned
        401  bad or missing API key
        404  no active session found
    """
    profile = request.plugin_profile

    status = _plugin_status(request)
    update_url = getattr(settings, "PLUGIN_DOWNLOAD_URL", "")

    # Resolve SOP metadata (first/only SOP for now; extend when multi-aircraft)
    sop = SOP.objects.first()
    aircraft_type = sop.icao_code if sop else ""
    content_version = sop.content_version if sop else ""

    # Blocked plugins get a minimal response — no session data.
    if status == "blocked":
        logger.warning(
            "plugin_session: blocked plugin version from user %s (header: %r)",
            profile.user.username,
            request.headers.get("X-Plugin-Version", "<missing>"),
        )
        return JsonResponse(
            {"plugin_status": "blocked", "update_url": update_url},
            status=200,
        )

    session = FlightSession.objects.filter(
        user_profile=profile, is_active=True
    ).first()
    # A plugin starting up after the flight was left for too long does not
    # revive it: the pilot sets up a new one.
    if session is not None and expire_if_idle(session):
        session = None
    if session is None:
        return JsonResponse({}, status=404)

    # Stamp last_plugin_contact so the browser badge shows "Initializing"
    # even before the first state POST arrives, and record the version so the
    # browser can warn about an outdated plugin.
    now = datetime.now(tz=timezone.utc)
    FlightSession.objects.filter(pk=session.pk).update(
        last_plugin_contact=now,
        last_activity=now,
        plugin_version=request.headers.get("X-Plugin-Version", ""),
    )

    if status == "warn":
        logger.info(
            "plugin_session: outdated plugin version from user %s (header: %r)",
            profile.user.username,
            request.headers.get("X-Plugin-Version", "<missing>"),
        )

    return JsonResponse({
        "session_id": session.pk,
        "active_phase": session.active_phase,
        "plugin_status": status,
        "update_url": update_url,
        "aircraft_type": aircraft_type,
        "content_version": content_version,
    })


def _parse_body(request):
    """
    Parse JSON request body. Returns (data, error_response).
    On success: (dict, None). On failure: (None, JsonResponse 400).
    """
    try:
        return json.loads(request.body), None
    except (json.JSONDecodeError, ValueError):
        return None, JsonResponse({"detail": "Invalid JSON."}, status=400)


@require_api_key
@require_POST
def plugin_state(request):
    """
    POST /api/plugin/state/

    Called by the xFlow plugin at ~1 Hz with current dataref values.
    Evaluates auto_check_rule on visible items in the active phase and
    creates FlightItemState(source='auto') for any that fire.

    Responses:
        200  {"status": "ok", "checked": [<id>, ...], "watch": [<path>, ...]}
        400  missing/malformed body
        401  bad or missing API key
        404  session not found or doesn't belong to this user
    """
    profile = request.plugin_profile

    data, err = _parse_body(request)
    if err:
        return err

    session_id = data.get("session_id")
    datarefs = data.get("datarefs")

    if not isinstance(session_id, int):
        return JsonResponse({"detail": "session_id must be an integer."}, status=400)
    if not isinstance(datarefs, dict):
        return JsonResponse({"detail": "datarefs must be an object."}, status=400)


    try:
        session = FlightSession.objects.get(
            pk=session_id, user_profile=profile, is_active=True
        )
    except FlightSession.DoesNotExist:
        return JsonResponse({}, status=404)

    now = datetime.now(tz=timezone.utc)
    phase_definitions = _phase_definitions()
    flight_state = _advance_flight_phase(session, phase_definitions, datarefs, now)

    # Persist the snapshot alongside the contact stamp — one UPDATE, and every
    # worker process then reads the same state (see get_datarefs). The flight
    # phase state rides in the same UPDATE, so it costs no extra write.
    updates = {
        "last_plugin_contact": now,
        "last_activity": now,
        "last_datarefs": datarefs,
        "plugin_version": request.headers.get("X-Plugin-Version", ""),
    }
    if flight_state is not None:
        updates["flight_phase_state"] = flight_state
    FlightSession.objects.filter(pk=session.pk).update(**updates)
    session.last_datarefs = datarefs
    # Rules see the phase of this very tick. The stored snapshot stays as posted.
    datarefs = flight_phase.rule_state(
        datarefs, flight_state if flight_state is not None else session.flight_phase_state
    )

    newly_checked = []
    newly_skipped = []
    newly_not_required = []
    watch = []
    gate_item_ = None  # set inside the procedure block; used below for idle watch logic

    if session.active_phase:
        try:
            procedure = Procedure.objects.get(slug=session.active_phase)
        except Procedure.DoesNotExist:
            procedure = None

        if procedure:
            # Same helpers the browser poll uses, so the plugin and the screen
            # can never disagree about what is visible or what is blocking.
            active_attr_ids = active_attribute_ids(session)
            done_ids = done_item_ids(session)
            sequence = visible_items(procedure, active_attr_ids)

            # RequireAllVisible mode: the gate covers every visible item (optional
            # included) and nothing is auto-skipped — each visible row must be
            # checked. Default mode: optionals are non-blocking and may be skipped.
            require_all = session.require_all_visible

            gate = gate_item(sequence, done_ids, require_all)
            gate_step = None if gate is None else gate.step

            # Active zone: not-done items up to and including the gate
            active_items = [
                i for i in sequence
                if i.pk not in done_ids and (gate_step is None or i.step <= gate_step)
            ]

            gate_item_ = gate
            prev_gate = _previous_gate(session.pk)
            new_gate_pk = gate_item_.pk if gate_item_ else None
            if new_gate_pk != prev_gate:
                _remember_gate(session.pk, new_gate_pk)
                if gate_item_ is not None:
                    rule = gate_item_.auto_check_rule
                    na_rule = gate_item_.not_applicable_rule
                    entry = {
                        "ts": now.isoformat(),
                        "event": "gate_changed",
                        "item_id": gate_item_.pk,
                        "item": gate_item_.item,
                        "rule": rule,
                    }
                    if rule is not None:
                        entry["conditions"] = collect_leaf_evaluations(rule, datarefs)
                    if na_rule is not None:
                        entry["not_applicable_rule"] = na_rule
                        entry["not_applicable_conditions"] = collect_leaf_evaluations(na_rule, datarefs)
                    _session_log(session.pk, entry)
                else:
                    _session_log(session.pk, {
                        "ts": now.isoformat(),
                        "event": "gate_cleared",
                        "last_gate_item_id": prev_gate,
                    })

            # Collect watch datarefs from all visible items with rules (not just
            # active ones) so the plugin keeps streaming them even when already done.
            # Both the auto-check rule and the not-applicable companion are watched,
            # so an "as required" item can resolve either way.
            for item in sequence:
                if item.auto_check_rule is not None:
                    watch.extend(collect_datarefs(item.auto_check_rule))
                if item.not_applicable_rule is not None:
                    watch.extend(collect_datarefs(item.not_applicable_rule))

            for item in active_items:
                # An "as required" item resolves one of two ways: its auto_check_rule
                # fires (the action was performed → "checked"), or — only when that
                # did not fire — its not_applicable_rule fires (conditions don't call
                # for it → "not_required"). Both satisfy the gate; they differ only in
                # how the row reads. auto_check always wins, so a switch left ON in dry
                # air still shows as a genuine confirmation, not "not required".
                checked_fires = (
                    item.auto_check_rule is not None
                    and evaluate_rule(item.auto_check_rule, datarefs)
                )
                na_fires = (
                    not checked_fires
                    and item.not_applicable_rule is not None
                    and evaluate_rule(item.not_applicable_rule, datarefs)
                )

                if checked_fires or na_fires:
                    status = "checked" if checked_fires else "not_required"
                    fired_rule = item.auto_check_rule if checked_fires else item.not_applicable_rule
                    watched_paths = collect_datarefs(fired_rule)
                    watched_values = {p: datarefs.get(p, "<missing>") for p in watched_paths}

                    # For each unchecked optional before this item: check its own
                    # rule first — if it fires, auto-check it; otherwise skip it.
                    # RequireAllVisible mode never skips: the gate already stops at
                    # the first not-done item, so there is nothing to resolve here.
                    # A hidden item (warn-only, Informational off) auto-checks itself
                    # but must not skip earlier optionals: only an item the pilot
                    # can see justifies passing over the ones before it.
                    can_skip = not require_all and item.shouldshow(active_attr_ids)
                    for candidate in sequence:
                        if not can_skip:
                            break
                        if candidate.step >= item.step:
                            break
                        if candidate.pk in done_ids:
                            continue
                        if not is_optional(candidate):
                            continue
                        if candidate.auto_check_rule and evaluate_rule(candidate.auto_check_rule, datarefs):
                            FlightItemState.objects.update_or_create(
                                flight_session=session,
                                checklist_item=candidate,
                                defaults={
                                    "status": "checked",
                                    "source": "auto",
                                    "checked_at": now,
                                },
                            )
                            newly_checked.append(candidate.pk)
                            done_ids.add(candidate.pk)
                            _session_log(session.pk, {
                                "ts": now.isoformat(),
                                "event": "auto_checked",
                                "item_id": candidate.pk,
                                "item": candidate.item,
                                "action": candidate.action_label,
                                "rule": candidate.auto_check_rule,
                            })
                        else:
                            FlightItemState.objects.update_or_create(
                                flight_session=session,
                                checklist_item=candidate,
                                defaults={
                                    "status": "skipped",
                                    "source": "auto",
                                    "checked_at": now,
                                },
                            )
                            newly_skipped.append(candidate.pk)
                            done_ids.add(candidate.pk)
                            _session_log(session.pk, {
                                "ts": now.isoformat(),
                                "event": "auto_skipped",
                                "item_id": candidate.pk,
                                "item": candidate.item,
                                "action": candidate.action_label,
                                "triggered_by_item_id": item.pk,
                                "triggered_by_item": item.item,
                            })

                    FlightItemState.objects.update_or_create(
                        flight_session=session,
                        checklist_item=item,
                        defaults={
                            "status": status,
                            "source": "auto",
                            "checked_at": now,
                        },
                    )
                    if checked_fires:
                        newly_checked.append(item.pk)
                    else:
                        newly_not_required.append(item.pk)
                    done_ids.add(item.pk)
                    _session_log(session.pk, {
                        "ts": now.isoformat(),
                        "event": "auto_checked" if checked_fires else "auto_not_required",
                        "item_id": item.pk,
                        "item": item.item,
                        "action": item.action_label,
                        "rule": fired_rule,
                        "datarefs": watched_values,
                    })

    # Include live_rule datarefs from all attributes — always streamed so
    # attribute_transition can evaluate rules even before a phase is active.
    for attr in Attribute.objects.exclude(live_rule=None):
        watch.extend(collect_datarefs(attr.live_rule))
        if attr.live_rule_gate:
            watch.extend(collect_datarefs(attr.live_rule_gate))

    # Always stream idle-page display datarefs (altitude, IAS, heading, VS).
    for dr in IdleDataref.objects.values_list("dataref_path", flat=True):
        watch.append(dr)

    # Always stream the flight phase signals: the machine runs on every tick,
    # whatever procedure is open.
    watch.extend(flight_phase.watched_datarefs(phase_definitions, datarefs))

    # Always stream the connection bar's live values (heading, Mach, wind).
    # The waypoint entry of the FMC legs is only asked for from a plugin that can read it.
    plugin_version = request.headers.get("X-Plugin-Version", "")
    watch.extend(
        live_values.watched(
            _live_definitions(),
            datarefs if plugin_reads_text_lists(plugin_version) else None,
        )
    )

    # Always stream show_rule datarefs so conditional procedures can unlock
    # at any point during flight, not only when the current gate is clear.
    for proc in Procedure.objects.exclude(show_rule=None):
        watch.extend(collect_datarefs(proc.show_rule))

    # Deduplicate watch list while preserving order
    seen = set()
    unique_watch = []
    for path in watch:
        if path not in seen:
            seen.add(path)
            unique_watch.append(path)

    return JsonResponse({
        "status": "ok",
        "checked": newly_checked,
        "skipped": newly_skipped,
        "not_required": newly_not_required,
        "watch": unique_watch,
    })


@require_api_key
@require_POST
def plugin_report_miss(request):
    """
    POST /api/plugin/report-miss/

    Pilot triggers this when the first unchecked item hasn't auto-checked.
    Server finds the first unchecked visible item (required or optional),
    evaluates its rule against the cached dataref snapshot, and persists
    a RuleMissReport. Items with a null auto_check_rule are reported with
    leaf_evaluations=[] so the pilot knows the item has no automation.

    Body:   {"session_id": <int>}
    200:    {"status": "ok", "report_id": <int>}
    204:    procedure complete — nothing to report
    400:    bad body
    401:    bad API key
    404:    no active session or no active phase
    422:    no cached dataref state (plugin state POST never received)
    """
    profile = request.plugin_profile

    data, err = _parse_body(request)
    if err:
        return err

    session_id = data.get("session_id")
    if not isinstance(session_id, int):
        return JsonResponse({"detail": "session_id must be an integer."}, status=400)

    try:
        session = FlightSession.objects.get(
            pk=session_id, user_profile=profile, is_active=True
        )
    except FlightSession.DoesNotExist:
        return JsonResponse({}, status=404)

    if not session.active_phase:
        return JsonResponse({}, status=404)

    try:
        procedure = Procedure.objects.get(slug=session.active_phase)
    except Procedure.DoesNotExist:
        return JsonResponse({}, status=404)

    active_attr_ids = list(
        FlightSessionAttribute.objects.filter(
            flight_session=session, is_active=True
        ).values_list("attribute_id", flat=True)
    )
    done_ids = set(
        FlightItemState.objects.filter(
            flight_session=session, status__in=DONE_STATUSES
        ).values_list("checklist_item_id", flat=True)
    )

    target_item = None
    for item in (
        CheckItem.objects.filter(procedure=procedure)
        .prefetch_related("attributes")
        .order_by("step")
    ):
        if item.pk in done_ids:
            continue
        # Must match the gate (see plugin_check_next): a blocking warn item is the
        # item the pilot is stuck on, so it is the one worth diagnosing.
        if item.shouldshow(active_attr_ids) or item.should_warn(active_attr_ids):
            target_item = item
            break

    if target_item is None:
        return JsonResponse({}, status=204)

    # None means the plugin has never POSTed state for this session; an empty
    # dict means it has, but reported nothing to watch.
    if session.last_datarefs is None:
        return JsonResponse(
            {"detail": "No dataref state cached for this session."},
            status=422,
        )
    datarefs = get_datarefs(session)

    rule = target_item.auto_check_rule
    leaf_evals = collect_leaf_evaluations(rule, datarefs) if rule else []

    now = datetime.now(tz=timezone.utc)
    report = RuleMissReport.objects.create(
        flight_session=session,
        reported_at=now,
        reported_item=target_item,
        reported_item_label=target_item.item,
        active_phase=session.active_phase,
        rule=rule,
        leaf_evaluations=leaf_evals,
        conditions_total=len(leaf_evals),
        conditions_failing=sum(1 for e in leaf_evals if not e.get("pass", True)),
        plugin_version=request.headers.get("X-Plugin-Version", ""),
    )

    _session_log(session.pk, {
        "ts": now.isoformat(),
        "event": "rule_miss_reported",
        "report_id": report.pk,
        "item_id": target_item.pk,
        "item": target_item.item,
        "active_phase": session.active_phase,
        "rule": rule,
        "leaf_evaluations": leaf_evals,
    })

    return JsonResponse({"status": "ok", "report_id": report.pk})


@require_api_key
@require_POST
def plugin_report_procedure(request):
    """
    POST /api/plugin/report-procedure/

    Pilot triggers this when a procedure popped up wrongly, or did not pop up.
    Stores the recent popups and every show rule as it stands.

    Body:   {"session_id": <int>}
    200:    {"status": "ok", "report_id": <int>}
    400 bad body, 401 bad API key, 404 no active session,
    422 no cached dataref state.
    """
    data, err = _parse_body(request)
    if err:
        return err

    session_id = data.get("session_id")
    if not isinstance(session_id, int):
        return JsonResponse({"detail": "session_id must be an integer."}, status=400)

    try:
        session = FlightSession.objects.get(
            pk=session_id, user_profile=request.plugin_profile, is_active=True
        )
    except FlightSession.DoesNotExist:
        return JsonResponse({}, status=404)

    if session.last_datarefs is None:
        return JsonResponse(
            {"detail": "No dataref state cached for this session."}, status=422
        )

    report = procedure_report.create_report(
        session,
        "plugin",
        page=session.active_phase or "idle",
        plugin_version=request.headers.get("X-Plugin-Version", ""),
    )
    _session_log(session.pk, {
        "ts": report.reported_at.isoformat(),
        "event": "procedure_reported",
        "report_id": report.pk,
        "page": report.page,
        "rules": report.rules,
    })
    return JsonResponse({"status": "ok", "report_id": report.pk})
