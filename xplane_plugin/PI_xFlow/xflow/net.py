"""
HTTP transport, and the worker thread that serialises it.

Every request the plugin makes runs on one daemon thread, so X-Plane's main
thread never waits on the network. Work reaches the thread through a bounded
queue (`_submit`); state posts are coalesced (`_submit_state`) so a slow server
cannot make the plugin post stale snapshots.

NetMixin is mixed into PythonInterface and expects it to provide `_log` and the
settings read from config.ini (`_api_key`, `_backend_url`). Its own state is
created by `_init_net()`, which PythonInterface.__init__ calls.
"""

from __future__ import annotations

import json
import queue
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

try:
    import requests

    USE_REQUESTS = True
except ImportError:
    USE_REQUESTS = False

# Bounded so a stalled network cannot grow the backlog without limit. Every
# request carries timeout=5, so the worker can be blocked for at most that long
# and the queue drains again; 8 slots is several ticks of headroom without
# letting minutes of stale work accumulate.
WORK_QUEUE_MAX = 8
# Slightly over the HTTP timeout, so a disable during an in-flight request
# waits for it rather than abandoning it.
WORKER_JOIN_TIMEOUT = 6.0
# Seconds between repeats of the backlog warning. Rate-limited by time rather
# than by a flag: a queue oscillating between full and not-full resets a flag
# on every successful put, which logged at the tick rate instead of once.
FULL_LOG_INTERVAL = 60.0


class NetMixin:

    def _init_net(self) -> None:
        # Pooled HTTP connection, built on first use by _http_session() and
        # dropped on disable. Touched only by the HTTP worker thread.
        self._http_pool = None

        # Serialise all HTTP work onto one daemon thread. Previously every
        # caller spawned its own, including the flight loop, which meant a
        # thread object allocated on X-Plane's main thread once per tick — and
        # twice as often once the loop runs at 2 Hz.
        self._lock = threading.Lock()
        self._work: queue.Queue = queue.Queue(maxsize=WORK_QUEUE_MAX)
        self._worker: threading.Thread | None = None
        self._last_full_log = 0.0

        # State posts do not queue. The newest snapshot replaces whatever was
        # waiting, and at most one state job sits in _work at a time. Queuing
        # them FIFO meant a server slower than the tick rate put the plugin
        # permanently behind, POSTing snapshots seconds out of date — worse
        # than not posting at all, since the server acts on what it is sent.
        self._pending_state: dict | None = None
        self._state_queued = False

    def _submit(self, fn, *args) -> bool:
        """
        Hand work to the HTTP thread. Never blocks: this is called from the
        flight loop, where blocking would stall a frame.

        Returns False if the backlog is full and the work was dropped.

        State posts do not come through here directly — see _submit_state,
        which coalesces them so a slow server cannot build a backlog of stale
        snapshots.
        """
        try:
            self._work.put_nowait((fn, args))
        except queue.Full:
            now = time.monotonic()
            if now - self._last_full_log >= FULL_LOG_INTERVAL:
                self._last_full_log = now
                self._log(
                    "WARNING",
                    "HTTP backlog full — dropping work until it drains "
                    f"(further reports suppressed for {int(FULL_LOG_INTERVAL)}s)",
                )
            return False
        return True

    def _submit_state(self, snapshot: dict) -> None:
        """
        Offer the latest dataref snapshot to the HTTP thread.

        Replaces any snapshot not yet sent rather than queueing behind it, and
        keeps at most one state job in the queue. If the server is slower than
        the tick rate the effect is that intermediate samples are skipped and
        the one actually sent is always the newest — where a FIFO queue would
        have sent every sample, each progressively more out of date.
        """
        with self._lock:
            self._pending_state = snapshot
            if self._state_queued:
                return          # a job is already queued or running; it will
                                # pick up this snapshot instead of the old one
            self._state_queued = True

        if not self._submit(self._run_pending_state):
            with self._lock:
                self._state_queued = False

    def _run_pending_state(self) -> None:
        """Post whatever the newest snapshot is at the moment this runs."""
        with self._lock:
            snapshot, self._pending_state = self._pending_state, None
            self._state_queued = False
        if snapshot is not None:
            self._post_state(snapshot)

    def _worker_loop(self) -> None:
        """
        Run submitted work in order until the sentinel arrives.

        Every task is wrapped: an exception escaping here would end the thread
        and silently stop all plugin HTTP for the rest of the session, with the
        checklist simply never updating again and nothing to say why.
        """
        while True:
            item = self._work.get()
            if item is None:
                return
            fn, args = item
            try:
                fn(*args)
            except Exception as exc:  # pylint: disable=broad-except
                name = getattr(fn, "__name__", repr(fn))
                self._log("ERROR", f"background task {name} failed: {exc!r}")

    def _http_session(self):
        """
        The shared requests.Session, created on first use.

        Measured on the sim PC with xFlow/net_probe. requests.get() at module
        level builds a new Session, pool and connection for every call, and
        that setup cost 438-454 ms while DNS, TCP, the TLS handshake and
        SSLContext creation together accounted for only 109-126 ms of it. The
        remaining ~340 ms moves no packets and is unidentified; the likeliest
        candidate is urllib3 loading certifi's CA bundle — a ~290 KB PEM
        parsed per connection, which the probe's SSLContext stage does not
        cover because ssl.create_default_context() reads the OS trust store
        instead. Pooling makes the question moot: whatever it is, it is paid
        once per session rather than twice a second.

        Effect on the sim PC, same probe: 563-594 ms unpooled against
        125-140 ms pooled.

        Only the HTTP worker thread calls this, so it needs no lock.
        """
        if not USE_REQUESTS:
            return None
        if self._http_pool is None:
            self._http_pool = requests.Session()
            # requests defaults to max_retries=0. The plugin polls every half
            # second, so the connection is normally too busy to go stale — but
            # it does idle out during an error backoff or between flights, and
            # without a retry the first call afterwards fails and triggers a
            # 10 s backoff of its own. One connect retry absorbs that.
            try:
                adapter = requests.adapters.HTTPAdapter(
                    pool_connections=1,
                    pool_maxsize=2,
                    max_retries=requests.adapters.Retry(
                        total=None, connect=1, read=0, status=0,
                        redirect=0, other=0,
                    ),
                )
            except Exception:
                # An older requests without Retry re-exported: pooling is the
                # part worth having, so keep it and go without the retry.
                adapter = requests.adapters.HTTPAdapter(
                    pool_connections=1, pool_maxsize=2
                )
            self._http_pool.mount("https://", adapter)
            self._http_pool.mount("http://", adapter)
        return self._http_pool

    def _close_http_session(self) -> None:
        """Drop the pooled connection. Safe to call when none was opened."""
        session, self._http_pool = self._http_pool, None
        if session is not None:
            try:
                session.close()
            except Exception:
                pass

    def _http_get(self, url: str, headers: dict) -> tuple[int, dict]:
        """GET url. Returns (status_code, parsed_json_body)."""
        session = self._http_session()
        if session is not None:
            resp = session.get(url, headers=headers, timeout=5)
            try:
                body = resp.json()
            except Exception:
                body = {}
            return resp.status_code, body

        req = urllib.request.Request(url, method="GET", headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                raw = resp.read()
                try:
                    body = json.loads(raw)
                except Exception:
                    body = {}
                return resp.status, body
        except urllib.error.HTTPError as exc:
            return exc.code, {}

    def _http_post_json(self, url: str, headers: dict, body) -> tuple[int, dict]:
        """
        POST url with optional JSON body.
        Returns (status_code, parsed_json_body).
        Raises on network/timeout errors.
        """
        session = self._http_session()
        if session is not None:
            resp = session.post(url, headers=headers, json=body, timeout=5)
            try:
                data = resp.json()
            except Exception:
                data = {}
            return resp.status_code, data

        payload = json.dumps(body).encode() if body is not None else b""
        h = dict(headers)
        h.setdefault("Content-Type", "application/json")
        req = urllib.request.Request(url, method="POST", headers=h, data=payload)
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                raw = resp.read()
                try:
                    data = json.loads(raw)
                except Exception:
                    data = {}
                return resp.status, data
        except urllib.error.HTTPError as exc:
            return exc.code, {}
