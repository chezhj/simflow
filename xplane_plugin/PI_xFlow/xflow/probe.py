"""
The net probe: times DNS, TCP, TLS and HTTP to the backend from inside X-Plane.

A manual command (`xFlow/net_probe`), never run on its own: it holds the HTTP
worker for a second or two, during which state posts are coalesced away. It
separates the three explanations for a slow round trip that the plugin's own
"state response in N ms" line cannot tell apart: name resolution, connection
setup, and the server.

ProbeMixin is mixed into PythonInterface and expects it to provide `_log`,
`_backend_url`, `_api_key`, `_http_get` and `_http_session` (see net.py).
"""

from __future__ import annotations

import socket
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request

from . import config, errors, net

# Samples per stage in the net probe. Five is enough to separate a hard floor
# from a one-off stall without holding the worker thread for long: the whole
# probe is bounded by 5 x 4 stages x the 5 s socket timeout in the worst case,
# and takes about two seconds when the backend is healthy.
PROBE_SAMPLES = 5


class ProbeMixin:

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
        Run fn PROBE_SAMPLES times, log min/median, return the samples.

        Reports min as well as median because the two answer different
        questions: a high median with a low min is congestion, while a high
        min is a cost every call pays and is the thing worth fixing.
        """
        samples: list[float] = []
        first_error = ""
        for _ in range(PROBE_SAMPLES):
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
        note = f"  ({len(samples)}/{PROBE_SAMPLES} ok)" if first_error else ""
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
                          f"({PROBE_SAMPLES} samples per stage) ===")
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
