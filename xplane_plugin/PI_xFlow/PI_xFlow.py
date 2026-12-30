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
  xFlow/report_procedure — report a wrong or missing procedure popup
  xFlow/net_probe        — time DNS / TCP / TLS / HTTP to the backend (INFO)
  Bind via X-Plane Settings → Keyboard or Joystick.
"""

from __future__ import annotations

import queue
import threading

from .xflow import commands, config, flightloop, net, probe, session
from .xflow.xpapi import xp

# ── Plugin identity ────────────────────────────────────────────────────────── #

plugin_name = "xFlow"
plugin_sig = "xppython3.xflow"
plugin_desc = "xFlow – X-Plane integration for SimFlow, the smart checklist"

# ── Plugin ─────────────────────────────────────────────────────────────────── #


class PythonInterface(
    net.NetMixin, session.SessionMixin, flightloop.FlightLoopMixin, probe.ProbeMixin
):
    """
    The plugin XPPython3 loads. Lifecycle and the command handlers live here;
    the rest is in the mixins: HTTP in xflow.net, the server calls in
    xflow.session, the per-tick dataref reading in xflow.flightloop and the
    network probe in xflow.probe.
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
        self._report_cmd = commands.CheckCommand(
            *commands.REPORT_PROCEDURE, self._on_report_procedure
        )
        self._probe_cmd = commands.CheckCommand(*commands.NET_PROBE, self._on_net_probe)

        self._init_net()
        self._init_session()
        self._init_flightloop()

    # ── Logging helper ─────────────────────────────────────────────────────── #

    def _log(self, level: str, msg: str) -> None:
        """
        Emit msg to XPPython3Log.txt only if level >= configured log_level.

        xp.log carries no severity of its own, so the level is part of the text:
        "[xFlow] [ERROR] msg".
        """
        if config.LEVELS.get(level, 0) >= self._log_level:
            xp.log(f"[xFlow] [{level}] {msg}")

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
        legacy = config.legacy_install_warning()
        if legacy:
            self._log("WARNING", legacy)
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
        self._report_cmd.destroy()
        self._probe_cmd.destroy()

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

    def _on_report_procedure(self, phase: int):
        if phase != 0:
            return
        self._submit(self._post_report_procedure)

    def _on_net_probe(self, phase: int):
        if phase != 0:
            return
        if not self._submit(self._run_net_probe):
            self._log("WARNING", "net probe not started — HTTP backlog full")
