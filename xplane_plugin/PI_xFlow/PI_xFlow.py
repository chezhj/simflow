"""
xFlow — X-Plane plugin
Phase 3: flight loop dataref monitoring + manual check-next command.

Installation:
  Copy the whole PI_xFlow folder to:
       X-Plane 12/Resources/plugins/PythonPlugins/

  so that this file ends up at:
       X-Plane 12/Resources/plugins/PythonPlugins/PI_xFlow/PI_xFlow.py

  The first time the plugin loads it creates PI_xFlow/config.ini from
  config.ini.example. config.ini is yours: neither a release zip nor the
  SkunkCrafts Updater ever contains it, so an update cannot overwrite your
  settings.

  Coming from the single-file 1.x install (PythonPlugins/PI_xFlow.py plus
  PythonPlugins/xFlow/)? Copy your settings from xFlow/config.ini into
  PI_xFlow/config.ini, then delete PythonPlugins/PI_xFlow.py and
  PythonPlugins/xFlow/. The plugin warns if it finds them.

  Edit config.ini:
    api_key       — paste your key from the SimFlow profile page
    backend_url   — leave as-is for local dev; change for production
    log_level     — DEBUG / INFO / WARNING / ERROR (default: INFO)
                    DEBUG shows watch list contents, dataref values, raw responses
                    WARNING suppresses INFO but shows missing/broken datarefs
    poll_interval — seconds between dataref reads (default 0.5, range 0.1-4.0)

Commands registered:
  xFlow/check_next_item  — manually check the next checklist item
  xFlow/dump_watch       — log current watch list and dataref values (INFO)
  xFlow/report_miss      — report the first unchecked item as a rule miss
  xFlow/net_probe        — time DNS / TCP / TLS / HTTP to the backend (INFO)
  Bind via X-Plane Settings → Keyboard or Joystick.
"""

from __future__ import annotations

import queue
import re
import socket
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from .xflow import commands, config, errors, net, session
from .xflow.xpapi import xp

_ARRAY_RE = re.compile(r"^(.+)\[(\d+)\]$")

# ── Plugin identity ────────────────────────────────────────────────────────── #─────────────────────────────────────────────── #

plugin_name = "xFlow"
plugin_sig = "xppython3.xflow"
plugin_desc = "xFlow – X-Plane integration for SimFlow, the smart checklist"

# Samples per stage in the net probe. Five is enough to separate a hard floor
# from a one-off stall without holding the worker thread for long: the whole
# probe is bounded by 5 x 4 stages x the 5 s socket timeout in the worst case,
# and takes about two seconds when the backend is healthy.
_PROBE_SAMPLES = 5

# ── Plugin ─────────────────────────────────────────────────────────────────── #


class PythonInterface(net.NetMixin, session.SessionMixin):
    """
    The plugin XPPython3 loads. Lifecycle, the flight loop, the commands and the
    net probe live here; HTTP and the server calls are in xflow.net / xflow.session.
    """

    def __init__(self):
        self._config_created = config.ensure_config()
        settings = config.read_settings()
        self._api_key = settings.api_key
        self._backend_url = settings.backend_url
        self._log_level = settings.log_level
        self._loop_interval = settings.loop_interval
        self._configured_interval = settings.configured_interval
        self._bad_interval = settings.bad_interval
        self._check_cmd = commands.CheckCommand(*commands.CHECK_NEXT, self._on_check_next)
        self._dump_cmd = commands.CheckCommand(*commands.DUMP_WATCH, self._on_dump_watch)
        self._miss_cmd = commands.CheckCommand(*commands.REPORT_MISS, self._on_report_miss)
        self._probe_cmd = commands.CheckCommand(*commands.NET_PROBE, self._on_net_probe)

        # Session state — populated by _fetch_session()
        self._session_id: int | None = None
        # Set to True when the server rejects this plugin version as too old.
        # The flight loop stops all activity until the plugin is updated.
        self._blocked: bool = False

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

        # Exponential backoff for state POST network errors.
        # _post_error_count counts consecutive failures; _post_skip_ticks is the
        # number of flight-loop ticks to skip before spawning the next POST.
        # Schedule: 10s → 20s → 40s → 60s cap. Resets to 0 on first success.
        # Written by _post_state (background thread), read+decremented by
        # _flight_loop (XP main thread) — both under _lock.
        self._post_error_count: int = 0
        self._post_skip_ticks: int = 0

        self._init_net()

    # ── Logging helper ─────────────────────────────────────────────────────── #

    def _log(self, level: str, msg: str) -> None:
        """Emit msg to X-Plane Log.txt only if level >= configured log_level."""
        if config.LEVELS.get(level, 0) >= self._log_level:
            xp.log(f"[xFlow] {msg}")

    # ── XPPython3 lifecycle ────────────────────────────────────────────────── #

    def XPluginStart(self):
        return plugin_name, plugin_sig, plugin_desc

    def XPluginEnable(self):
        self._log("INFO", f"ready — backend: {self._backend_url}")
        if self._config_created:
            self._log(
                "WARNING",
                f"created {config.CONFIG_PATH} from config.ini.example — "
                "set api_key in it, then restart X-Plane",
            )
        for leftover in config.legacy_install_paths():
            self._log(
                "WARNING",
                f"old 1.x install found at {leftover} — copy your settings to "
                f"{config.CONFIG_PATH.name} if you have not, then delete it: "
                "two copies of the plugin may load",
            )
        if self._bad_interval:
            self._log(
                "WARNING",
                f"poll_interval {self._bad_interval!r} is not a number — "
                f"using {self._loop_interval}s",
            )
        elif self._configured_interval != self._loop_interval:
            self._log(
                "WARNING",
                f"poll_interval {self._configured_interval}s is outside "
                f"{config.MIN_LOOP_INTERVAL}-{config.MAX_LOOP_INTERVAL}s — "
                f"using {self._loop_interval}s",
            )
        self._log("INFO", f"flight loop interval: {self._loop_interval}s")
        # Register the flight loop callback
        xp.registerFlightLoopCallback(self._flight_loop, self._loop_interval, 0)

        # A fresh queue and thread on every enable: threads cannot be
        # restarted, and work left over from a previous enable is stale. The
        # coalescing flags go with it — a _state_queued left True by a disable
        # would refer to a job in the discarded queue, and every state post
        # after re-enable would be skipped as already-queued.
        self._work = queue.Queue(maxsize=net.WORK_QUEUE_MAX)
        with self._lock:
            self._pending_state = None
            self._state_queued = False
        self._worker = threading.Thread(
            target=self._worker_loop, daemon=True, name="xFlow-http"
        )
        self._worker.start()

        # Kick off session discovery in the background so we don't block enable
        self._submit(self._fetch_session)
        return 1

    def XPluginDisable(self):
        xp.unregisterFlightLoopCallback(self._flight_loop, 0)
        worker, self._worker = self._worker, None
        if worker is not None:
            try:
                self._work.put_nowait(None)
            except queue.Full:
                # The thread is a daemon and will not outlive X-Plane, so a
                # full queue here is not worth draining to make room.
                pass
            worker.join(timeout=net.WORKER_JOIN_TIMEOUT)

        # After the worker has stopped, so nothing is mid-request. A new
        # session is built lazily on the next enable; keeping this one would
        # hold a connection open across a disable for no benefit.
        self._close_http_session()

    def XPluginStop(self):
        self._check_cmd.destroy()
        self._dump_cmd.destroy()
        self._miss_cmd.destroy()
        self._probe_cmd.destroy()

    # ── Flight loop ────────────────────────────────────────────────────────── #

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
                # dataref would otherwise fill Log.txt at two lines a second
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
            m = _ARRAY_RE.match(path)
            if m:
                base, idx = m.group(1), int(m.group(2))
                entry = self._resolve_dref(path, base)
                if entry is None:
                    continue
                dref, dtype = entry

                if dtype & 16:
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

    # ── Command handler ────────────────────────────────────────────────────── #

    def _on_check_next(self, phase: int):
        if phase != 0:  # 0=BEGIN (key down); ignore CONTINUE and END
            return
        self._submit(self._post_check_next)

    def _on_dump_watch(self, phase: int):
        if phase != 0:
            return
        with self._lock:
            watch = list(self._watch)
            values = dict(self._last_values)
            drefs = dict(self._drefs)
        _TYPE_LABELS = {
            1: "int",
            2: "float",
            3: "int+float",
            4: "double",
            8: "float[]",
            16: "int[]",
            32: "str",
        }
        self._log("INFO", f"=== watch dump: {len(watch)} dataref(s) ===")
        for path in watch:
            val = values.get(path, "<not yet read>")
            entry = drefs.get(path)
            if entry is not None:
                dtype = entry[1]
                type_label = _TYPE_LABELS.get(dtype, f"type={dtype}")
            else:
                type_label = "not found"
            self._log("INFO", f"  {path} = {val!r}  [{type_label}]")
        if not watch:
            self._log("INFO", "  (watch list is empty — no active session or no rules)")

    def _on_report_miss(self, phase: int):
        if phase != 0:
            return
        self._submit(self._post_report_miss)

    def _on_net_probe(self, phase: int):
        if phase != 0:
            return
        if not self._submit(self._run_net_probe):
            self._log("WARNING", "net probe not started — HTTP backlog full")

    # ── Network probe ──────────────────────────────────────────────────────── #

    @staticmethod
    def _timed(fn):
        """Run fn, returning (milliseconds, result_or_exception, ok)."""
        started = time.monotonic()
        try:
            result = fn()
        except Exception as exc:
            return (time.monotonic() - started) * 1000, exc, False
        return (time.monotonic() - started) * 1000, result, True

    def _probe_stage(self, label: str, fn) -> list[float]:
        """
        Run fn _PROBE_SAMPLES times, log min/median, return the samples.

        Reports min as well as median because the two answer different
        questions: a high median with a low min is congestion, while a high
        min is a cost every call pays and is the thing worth fixing.
        """
        samples: list[float] = []
        first_error = ""
        for _ in range(_PROBE_SAMPLES):
            ms, result, ok = self._timed(fn)
            if ok:
                samples.append(ms)
            elif not first_error:
                first_error = errors.short_error(result)
        if not samples:
            self._log("INFO", f"  {label:<26} FAILED  {first_error}")
            return samples
        ordered = sorted(samples)
        median = ordered[len(ordered) // 2]
        note = f"  ({len(samples)}/{_PROBE_SAMPLES} ok)" if first_error else ""
        self._log(
            "INFO",
            f"  {label:<26} min {min(ordered):6.0f} ms   median {median:6.0f} ms{note}",
        )
        return samples

    def _run_net_probe(self) -> None:
        """
        Decompose the round trip to the backend, from inside X-Plane's process.

        Runs on the HTTP worker thread, so it never touches a frame — but it
        does hold that thread for a second or two, during which state posts
        are coalesced away. That is why it is a manual command and not
        something the plugin does on its own.

        The point is to separate three explanations for a slow round trip that
        the plugin's own "state response in N ms" line cannot tell apart:
        name resolution, connection setup (TCP + TLS), and the server. The
        same endpoints timed from a desktop machine by scripts/probe_server.py
        give the number to compare against.
        """
        url = self._backend_url.rstrip("/")
        parts = urllib.parse.urlsplit(url)
        host = parts.hostname or ""
        secure = parts.scheme == "https"
        port = parts.port or (443 if secure else 80)

        if not host:
            self._log("ERROR", f"net probe: cannot parse backend_url {url!r}")
            return

        self._log("INFO", f"=== net probe: {host}:{port} "
                          f"({_PROBE_SAMPLES} samples per stage) ===")
        self._log("INFO", f"  transport: {'requests' if net.USE_REQUESTS else 'urllib'}")

        def resolve():
            return socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)

        self._probe_stage("DNS resolve", resolve)

        # Resolve once outside the connect timing so the TCP number is the
        # handshake alone — socket.create_connection would resolve again and
        # fold name lookup back into the figure we are trying to isolate.
        try:
            addr = resolve()[0]
        except Exception as exc:
            self._log("ERROR", f"  cannot resolve {host}: {errors.short_error(exc)}")
            return
        family, socktype, proto, _canon, sockaddr = addr

        def tcp_connect():
            sock = socket.socket(family, socktype, proto)
            sock.settimeout(5)
            try:
                sock.connect(sockaddr)
            finally:
                sock.close()

        if not self._probe_stage("TCP connect", tcp_connect):
            # Nothing below can succeed if the socket will not open, and each
            # remaining stage would spend five samples waiting out a timeout.
            self._log("INFO", "=== net probe abandoned: cannot open a socket ===")
            return

        if secure:
            # Timed on its own because it was the prime suspect for the
            # several hundred milliseconds requests spent per connection. It
            # is not: it measures ~31 ms on the sim PC. Kept because ruling a
            # cause out is worth the five samples.
            self._probe_stage("SSL context create (no net)",
                              ssl.create_default_context)

            context = ssl.create_default_context()

            def tls_handshake():
                sock = socket.socket(family, socktype, proto)
                sock.settimeout(5)
                try:
                    sock.connect(sockaddr)
                    with context.wrap_socket(sock, server_hostname=host):
                        pass
                finally:
                    sock.close()

            # Includes the TCP connect above; subtract that median to get the
            # handshake on its own. The context is built once, outside the
            # timing — which is exactly what a pooled session does and what
            # module-level requests.get() does not.
            if not self._probe_stage("TCP + TLS (shared ctx)", tls_handshake):
                self._log("INFO", "=== net probe abandoned: TLS handshake failed ===")
                return

        # The old path: a Session, pool and SSLContext per call. Kept as a
        # stage so the pooled figure below has something to be measured
        # against on the machine actually running it.
        self._probe_stage(
            "GET /  unpooled (old path)",
            lambda: self._probe_fresh_get(url + "/", {}),
        )

        try:
            pool = self._http_session()
            if pool is not None:
                pool.get(url + "/", timeout=5)  # warm the pool, not timed
            self._probe_stage(
                "GET /  pooled (current)",
                lambda: self._http_get(url + "/", {}),
            )
        except Exception as exc:
            self._log("INFO", f"  pooled probe failed: {errors.classify_error(exc)}")

        if self._api_key and self._api_key != config.PLACEHOLDER:
            headers = {
                "Authorization": f"Bearer {self._api_key}",
                "X-Plugin-Version": config.PLUGIN_VERSION,
            }
            self._probe_stage(
                "GET /api/plugin/session/ pooled",
                lambda: self._http_get(url + "/api/plugin/session/", headers),
            )
        else:
            self._log("INFO", "  (no api_key set — skipping the authenticated call)")

        self._log("INFO", "=== net probe done ===")

    @staticmethod
    def _probe_fresh_get(url: str, headers: dict):
        """
        A GET that deliberately opens its own connection, bypassing the pool.

        Only the probe uses this. It is what the plugin did before pooling, so
        keeping it is the only way to show, on the sim PC, what pooling bought.
        """
        if net.USE_REQUESTS:
            return net.requests.get(url, headers=headers, timeout=5)
        req = urllib.request.Request(url, method="GET", headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                resp.read()
                return resp.status
        except urllib.error.HTTPError as exc:
            return exc.code

