"""
Talking to the SimFlow server: finding the session, posting dataref state,
the manual check-next, and rule-miss and procedure reports.

SessionMixin is mixed into PythonInterface. It runs on the HTTP worker thread
(see net.py) and expects PythonInterface to provide `_log`, `_lock`,
`_http_get` / `_http_post_json` and the watch-list state of FlightLoopMixin.
Its own state (session id, blocked flag, error back-off) is created by
`_init_session()`.
"""

from __future__ import annotations

import time

from . import config, errors


class SessionMixin:

    def _init_session(self) -> None:
        # Session state — populated by _fetch_session()
        self._session_id: int | None = None
        # Set to True when the server rejects this plugin version as too old.
        # The flight loop stops all activity until the plugin is updated.
        self._blocked: bool = False

        # Exponential backoff for state POST network errors.
        # _post_error_count counts consecutive failures; _post_skip_ticks is the
        # number of flight-loop ticks to skip before spawning the next POST.
        # Schedule: 10s → 20s → 40s → 60s cap. Resets to 0 on first success.
        # Written by _post_state (background thread), read+decremented by
        # _flight_loop (XP main thread) — both under _lock.
        self._post_error_count: int = 0
        self._post_skip_ticks: int = 0

    def _post_report_miss(self) -> None:
        if not self._api_key or self._api_key == config.PLACEHOLDER:
            self._log("ERROR", "api_key not set — edit config.ini")
            return

        with self._lock:
            session_id = self._session_id
        if session_id is None:
            self._log("WARNING", "report_miss: no active session")
            return

        url = self._backend_url.rstrip("/") + "/api/plugin/report-miss/"
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
            "X-Plugin-Version": config.PLUGIN_VERSION,
        }

        self._log("DEBUG", f"POST {url}")
        try:
            status, data = self._http_post_json(url, headers, {"session_id": session_id})
        except Exception as exc:
            self._log("ERROR", errors.classify_error(exc))
            return

        self._log("DEBUG", f"report-miss response status {status}")

        if status == 200:
            self._log("INFO", f"rule miss reported (report_id={data.get('report_id')})")
        elif status == 204:
            self._log("INFO", "report_miss: procedure complete, nothing to report")
        elif status == 401:
            self._log("ERROR", "authentication failed — check api_key in config.ini")
        elif status == 404:
            self._log("INFO", "report_miss: no active session or phase")
        elif status == 422:
            self._log("WARNING", f"report_miss: {data.get('detail', 'no cached state')}")
        else:
            self._log("INFO", f"report_miss: unexpected status {status}")

    def _post_report_procedure(self) -> None:
        if not self._api_key or self._api_key == config.PLACEHOLDER:
            self._log("ERROR", "api_key not set — edit config.ini")
            return

        with self._lock:
            session_id = self._session_id
        if session_id is None:
            self._log("WARNING", "report_procedure: no active session")
            return

        url = self._backend_url.rstrip("/") + "/api/plugin/report-procedure/"
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
            "X-Plugin-Version": config.PLUGIN_VERSION,
        }

        self._log("DEBUG", f"POST {url}")
        try:
            status, data = self._http_post_json(url, headers, {"session_id": session_id})
        except Exception as exc:
            self._log("ERROR", errors.classify_error(exc))
            return

        self._log("DEBUG", f"report-procedure response status {status}")

        if status == 200:
            self._log("INFO", f"procedure reported (report_id={data.get('report_id')})")
        elif status == 401:
            self._log("ERROR", "authentication failed — check api_key in config.ini")
        elif status == 404:
            self._log("INFO", "report_procedure: no active session")
        elif status == 422:
            self._log("WARNING", f"report_procedure: {data.get('detail', 'no cached state')}")
        else:
            self._log("INFO", f"report_procedure: unexpected status {status}")

    def _fetch_session(self) -> None:
        """
        GET /api/plugin/session/ — discover active session id on startup.
        Retries silently; the flight loop simply does nothing until session_id
        is set. Called again automatically when state POST returns 404.
        """
        if not self._api_key or self._api_key == config.PLACEHOLDER:
            self._log("ERROR", "api_key not set — edit config.ini")
            return

        url = self._backend_url.rstrip("/") + "/api/plugin/session/"
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "X-Plugin-Version": config.PLUGIN_VERSION,
        }

        self._log("DEBUG", f"GET {url}")
        try:
            status, body = self._http_get(url, headers)
        except Exception as exc:
            self._log("ERROR", errors.classify_error(exc))
            return

        self._log("DEBUG", f"session response status {status}")

        if status == 200:
            plugin_status = body.get("plugin_status", "ok")

            if plugin_status == "blocked":
                self._log(
                    "ERROR",
                    f"plugin v{config.PLUGIN_VERSION} is too old — server has blocked it. "
                    f"Download the latest version: {body.get('update_url', '')}",
                )
                with self._lock:
                    self._blocked = True
                return

            if plugin_status == "warn":
                self._log(
                    "WARNING",
                    f"plugin v{config.PLUGIN_VERSION} is outdated — consider updating: "
                    f"{body.get('update_url', '')}",
                )

            new_id = body.get("session_id")
            with self._lock:
                self._blocked = False
                if new_id != self._session_id:
                    self._log(
                        "INFO",
                        f"session changed {self._session_id} → {new_id}, resetting watch list",
                    )
                    self._missing_drefs.clear()
                    self._session_id = new_id
                    self._watch = []
                    self._drefs = {}
                    self._last_values = {}
                else:
                    self._session_id = new_id

            aircraft = body.get("aircraft_type", "")
            content_ver = body.get("content_version", "")
            self._log(
                "INFO",
                f"connected — {aircraft} SOP v{content_ver} "
                f"| plugin v{config.PLUGIN_VERSION} | session {self._session_id} "
                f"| phase: {body.get('active_phase')}",
            )
        elif status == 404:
            self._log(
                "INFO", "no active session — waiting for pilot to start checklist"
            )
        elif status == 401:
            self._log("ERROR", "authentication failed — check api_key in config.ini")
        else:
            self._log("INFO", f"session lookup returned {status}")

    def _post_state(self, state: dict[str, float]) -> None:
        """
        POST /api/plugin/state/ with current dataref values.
        Updates the watch list from the server response.
        On 404, clears session_id so _fetch_session is retried next loop.
        """
        with self._lock:
            session_id = self._session_id

        if session_id is None:
            return

        url = self._backend_url.rstrip("/") + "/api/plugin/state/"
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
            "X-Plugin-Version": config.PLUGIN_VERSION,
        }
        body = {"session_id": session_id, "datarefs": state}

        self._log("DEBUG", f"POST {url}")
        started = time.monotonic()
        try:
            status, data = self._http_post_json(url, headers, body)
        except Exception as exc:
            with self._lock:
                self._post_error_count += 1
                n = self._post_error_count
                backoff = min(10 * (2 ** (n - 1)), 60)  # 10 → 20 → 40 → 60s cap
                self._post_skip_ticks = config.ticks_for(backoff, self._loop_interval)
            self._log(
                "ERROR", f"{errors.classify_error(exc)} — retry in {backoff}s (error #{n})"
            )
            return

        # The round trip, so a backlog can be diagnosed from the log instead
        # of inferred. At 2 Hz anything approaching 500 ms means the worker
        # cannot keep up and snapshots are being coalesced away.
        self._log(
            "DEBUG",
            f"state response status {status} in "
            f"{(time.monotonic() - started) * 1000:.0f} ms",
        )

        if status == 200:
            newly_checked = data.get("checked", [])
            new_watch = data.get("watch", [])
            if newly_checked:
                self._log("DEBUG", f"auto-checked items: {newly_checked}")
            with self._lock:
                if self._post_error_count > 0:
                    self._log("INFO", "connection restored after network errors")
                    self._post_error_count = 0
                    self._post_skip_ticks = 0
                if new_watch != self._watch:
                    self._watch = new_watch
                    # Clear stale dref handles for paths no longer watched
                    self._drefs = {
                        p: v for p, v in self._drefs.items() if p in new_watch
                    }
                    self._missing_drefs.clear()
        elif status == 401:
            self._log("ERROR", "authentication failed — check api_key in config.ini")
        elif status == 404:
            self._log("INFO", "session expired — re-fetching session")
            with self._lock:
                self._session_id = None
            self._submit(self._fetch_session)
        else:
            self._log("INFO", f"unexpected status {status}")

    def _post_check_next(self) -> None:
        if not self._api_key or self._api_key == config.PLACEHOLDER:
            self._log("ERROR", "api_key not set — edit config.ini")
            return

        url = self._backend_url.rstrip("/") + "/api/plugin/check-next/"
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "X-Plugin-Version": config.PLUGIN_VERSION,
        }

        self._log("DEBUG", f"POST {url}")

        try:
            status, _ = self._http_post_json(url, headers, None)
        except Exception as exc:
            self._log("ERROR", errors.classify_error(exc))
            return

        self._log("DEBUG", f"check-next response status {status}")

        if status == 200:
            pass  # success — visible at DEBUG via the line above
        elif status == 204:
            self._log("INFO", "phase complete — nothing left to check")
        elif status == 401:
            self._log("ERROR", "authentication failed — check api_key in config.ini")
        elif status == 404:
            self._log("INFO", "no active flight session")
        else:
            self._log("INFO", f"unexpected status {status}")
