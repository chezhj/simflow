"""
The flight loop: reading the watched datarefs and handing the snapshot to the
HTTP worker.

X-Plane calls `_flight_loop` on its main thread every `poll_interval` seconds.
It reads each path on the watch list, then posts the snapshot, so the work done
here has to stay short and never touch the network (see net.py).

FlightLoopMixin is mixed into PythonInterface and expects it to provide `_log`,
`_lock`, `_submit` / `_submit_state`, `_fetch_session` and the session state of
SessionMixin (`_session_id`, `_blocked`, `_post_skip_ticks`). Its own state, the
watch list and the caches built from it, is created by `_init_flightloop()`.
"""

from __future__ import annotations

import re

from . import config
from .xpapi import xp

# "path[3]" — element 3 of an array dataref, or bit 3 of a scalar int, or the
# 3rd entry of a text dataref that holds a list (see _text_list_entry).
ARRAY_RE = re.compile(r"^(.+)\[(\d+)\]$")

# A text dataref that holds a list (the FMC legs, "LEMG RW13 MG813 ...") is read
# whole and only the wanted entry is sent. Entries are separated by whitespace or
# NUL; "[N]" counts from TEXT_LIST_BASE, as the FMC does for vnav_idx. Both were
# read off the sim, so they are the two places to change if the layout differs.
TEXT_LIST_BASE = 1
TEXT_LIST_BYTES = 2048


def _text_list_entry(text: str, number: int) -> str | None:
    """Entry ``number`` (counted from TEXT_LIST_BASE) of a text list, or None."""
    entries = text.replace("\x00", " ").split()
    position = number - TEXT_LIST_BASE
    if 0 <= position < len(entries):
        return entries[position]
    return None


class FlightLoopMixin:

    def _init_flightloop(self) -> None:
        # Watch list: dataref path → cached XP DataRef handle
        # Populated from server responses; starts empty.
        self._watch: list[str] = []
        # path → (xp.findDataRef() result, XPLM type bitmask). The type is
        # cached with the handle rather than read per tick: a dataref's type is
        # fixed when it is registered, so getDataRefTypes was being called once
        # per watched path per tick to be told the same thing every time. The
        # two share a lifetime, so caching them together makes them impossible
        # to invalidate separately.
        self._drefs: dict[str, tuple] = {}
        # Paths already reported as unresolvable, so the warning is logged once
        # rather than every tick. Cleared whenever the watch list or session
        # changes, so a reloaded aircraft reports afresh.
        self._missing_drefs: set[str] = set()
        # Text-list datarefs whose raw text was logged once (to see the layout).
        self._logged_text_lists: set[str] = set()

        # Last sent values — used to detect changes before POSTing
        self._last_values: dict[str, float | str] = {}

        # Ticks since last session-fetch attempt (used to retry when no session)
        self._no_session_ticks: int = 0
        self._SESSION_RETRY_TICKS: int = config.ticks_for(
            config.SESSION_RETRY_SECONDS, self._loop_interval
        )

        # Ticks since last session re-validation (catches server-side session replacement)
        self._active_ticks: int = 0
        self._SESSION_REVALIDATE_TICKS: int = config.ticks_for(
            config.SESSION_REVALIDATE_SECONDS, self._loop_interval
        )

    def _resolve_dref(self, path: str, lookup_name: str):
        """
        Return the cached (handle, type) for path, resolving it on first use.
        Returns None — having logged once, on the miss — if X-Plane does not
        know the dataref.
        """
        entry = self._drefs.get(path)
        if entry is None:
            dref = xp.findDataRef(lookup_name)
            if dref is None:
                # Retried on the next tick rather than cached: an aircraft that
                # loads after the plugin registers its datarefs late, and a
                # negative cache would mean never picking them up. But the
                # warning is emitted once per path — at 2 Hz an unresolvable
                # dataref would otherwise fill XPPython3Log.txt at two lines a second
                # for the whole flight.
                if lookup_name not in self._missing_drefs:
                    self._missing_drefs.add(lookup_name)
                    self._log("WARNING", f"dataref not found: {lookup_name}")
                return None
            self._missing_drefs.discard(lookup_name)
            entry = (dref, xp.getDataRefTypes(dref))
            self._drefs[path] = entry
        return entry

    def _flight_loop(
        self, since_last: float, elapsed: float, counter: int, ref
    ) -> float:
        """
        Called by X-Plane at ~1 Hz. Reads the current watch list datarefs
        and POSTs to /api/plugin/state/. If the watch list is empty the POST
        still fires (with datarefs: {}) so the server can return the initial
        watch list and record last_plugin_contact (keeps the connection badge alive).
        """
        # Hard stop — server has rejected this plugin version.
        with self._lock:
            blocked = self._blocked
        if blocked:
            return self._loop_interval

        if self._session_id is None:
            self._no_session_ticks += 1
            if self._no_session_ticks >= self._SESSION_RETRY_TICKS:
                self._no_session_ticks = 0
                self._log("INFO", "no session — retrying session lookup")
                self._submit(self._fetch_session)
            return self._loop_interval

        self._no_session_ticks = 0
        self._active_ticks += 1
        if self._active_ticks >= self._SESSION_REVALIDATE_TICKS:
            self._active_ticks = 0
            self._log("INFO", "re-validating session with server")
            self._submit(self._fetch_session)

        state: dict[str, float | str] = {}
        changed = False

        for path in self._watch:
            m = ARRAY_RE.match(path)
            if m:
                base, idx = m.group(1), int(m.group(2))
                entry = self._resolve_dref(path, base)
                if entry is None:
                    continue
                dref, dtype = entry

                if dtype & 32:
                    raw = xp.getDatas(dref, 0, TEXT_LIST_BYTES)
                    if base not in self._logged_text_lists:
                        self._logged_text_lists.add(base)
                        self._log("INFO", f"{base} text starts: {raw[:200]!r}")
                    val = _text_list_entry(raw, idx)
                    if val is None:
                        continue
                elif dtype & 16:
                    ibuf = [0] * (idx + 1)
                    n_read = xp.getDatavi(dref, ibuf, 0, idx + 1)
                    if idx >= n_read:
                        continue
                    val = ibuf[idx]
                elif dtype & 8:
                    buf = [0.0] * (idx + 1)
                    n_read = xp.getDatavf(dref, buf, 0, idx + 1)
                    if idx >= n_read:
                        continue
                    val = buf[idx]
                elif dtype & 1:
                    # Scalar int with [idx] notation — treat as bitmask bit.
                    scalar = xp.getDatai(dref)
                    val = int(bool(scalar & (1 << idx)))
                else:
                    self._log(
                        "WARNING", f"unhandled XPLM type {dtype} for {path} — skipping"
                    )
                    continue
            else:
                entry = self._resolve_dref(path, path)
                if entry is None:
                    continue
                dref, dtype = entry
                # XPLM type bits: Int=1, Float=2, Double=4, FloatArray=8,
                #                 IntArray=16, Data/string=32.
                # Priority: Double > Float > Int-only, so that datarefs typed as
                # both Int+Float (e.g. FMS lat/lon) use getDataf and keep precision.
                # getDataf returns 0.0 for purely-int datarefs, so Int is last.
                if dtype & 32:
                    val = xp.getDatas(dref, 0, 64).rstrip("\x00").strip()
                elif dtype & 4:
                    val = xp.getDatad(dref)
                elif dtype & 2:
                    val = xp.getDataf(dref)
                elif dtype & 1:
                    val = xp.getDatai(dref)
                else:
                    val = xp.getDataf(dref)

            state[path] = val
            if self._last_values.get(path) != val:
                changed = True

        self._last_values = state

        # Backoff: skip POST if a previous network error set a cooldown.
        with self._lock:
            if self._post_skip_ticks > 0:
                self._post_skip_ticks -= 1
                return self._loop_interval

        # Always POST — keeps last_plugin_contact fresh (heartbeat) and
        # bootstraps the watch list on first tick. Dataref data is small enough
        # that 1 POST/s to a local server is negligible.
        self._log("DEBUG", f"POSTing {len(state)} datarefs (changed={changed})")
        snapshot = dict(state)
        self._submit_state(snapshot)

        return self._loop_interval
