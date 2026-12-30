"""
Tests for the stateless modules of the plugin package: xflow.config (settings),
xflow.errors and xflow.commands. None of them needs the plugin object.
"""

import importlib
import pathlib
import tempfile
import unittest
from unittest.mock import MagicMock

from loader import load_plugin


def _load():
    xp = MagicMock()
    module = load_plugin(xp)
    return module, xp


class TestReadSettings(unittest.TestCase):

    def setUp(self):
        self.module, _ = _load()
        self.config = self.module.config
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = pathlib.Path(self._tmp.name) / "config.ini"

    def _read(self, body):
        self.path.write_text("[xflow]\n" + body, encoding="utf-8")
        return self.config.read_settings(self.path)

    def test_a_missing_file_gives_the_defaults(self):
        s = self.config.read_settings(self.path)  # never written
        self.assertEqual(s.api_key, self.config.PLACEHOLDER)
        self.assertEqual(s.backend_url, "http://cortado:8300")
        self.assertEqual(s.log_level, self.config.LEVELS["INFO"])
        self.assertEqual(s.loop_interval, self.config.DEFAULT_LOOP_INTERVAL)
        self.assertEqual(s.bad_interval, "")

    def test_values_are_read(self):
        s = self._read(
            "api_key = fvw_abc\nbackend_url = https://x.test\nlog_level = debug\npoll_interval = 1.5\n"
        )
        self.assertEqual(s.api_key, "fvw_abc")
        self.assertEqual(s.backend_url, "https://x.test")
        self.assertEqual(s.log_level, self.config.LEVELS["DEBUG"])
        self.assertEqual(s.loop_interval, 1.5)
        self.assertEqual(s.configured_interval, 1.5)

    def test_an_unknown_log_level_falls_back_to_info(self):
        self.assertEqual(self._read("log_level = LOUD\n").log_level, self.config.LEVELS["INFO"])

    def test_the_interval_is_clamped_but_the_configured_value_is_kept(self):
        low = self._read("poll_interval = 0.001\n")
        self.assertEqual(low.loop_interval, self.config.MIN_LOOP_INTERVAL)
        self.assertEqual(low.configured_interval, 0.001)
        high = self._read("poll_interval = 99\n")
        self.assertEqual(high.loop_interval, self.config.MAX_LOOP_INTERVAL)

    def test_a_malformed_interval_does_not_raise_and_is_reported(self):
        s = self._read("poll_interval = fast\n")
        self.assertEqual(s.loop_interval, self.config.DEFAULT_LOOP_INTERVAL)
        self.assertEqual(s.bad_interval, "fast")

    def test_the_shipped_example_reads_back_as_unconfigured(self):
        s = self.config.read_settings(self.config.CONFIG_EXAMPLE_PATH)
        self.assertEqual(s.api_key, self.config.PLACEHOLDER)

    def test_limits_keep_the_server_from_seeing_the_sim_as_disconnected(self):
        # The server treats contact older than 5 s as disconnected.
        self.assertLess(self.config.MAX_LOOP_INTERVAL, 5.0)


class TestTicksFor(unittest.TestCase):

    def test_converts_seconds_at_any_interval_and_is_at_least_one(self):
        ticks_for = _load()[0].config.ticks_for
        self.assertEqual(ticks_for(30.0, 1.0), 30)
        self.assertEqual(ticks_for(30.0, 0.5), 60)
        self.assertEqual(ticks_for(0.01, 4.0), 1)


class TestErrors(unittest.TestCase):

    def setUp(self):
        module, _ = _load()
        # Not an attribute of the entry module: it does not use errors itself.
        self.errors = importlib.import_module(module.__package__ + ".xflow.errors")

    def test_short_error_is_one_bounded_line(self):
        out = self.errors.short_error(ValueError("x" * 500))
        self.assertTrue(out.startswith("ValueError: "))
        self.assertLessEqual(len(out), 121)
        self.assertTrue(out.endswith("…"))

    def test_short_error_keeps_a_short_message_whole(self):
        self.assertEqual(self.errors.short_error(KeyError("k")), "KeyError: 'k'")

    def test_classify_error(self):
        self.assertEqual(
            self.errors.classify_error(TimeoutError()), "request timed out (TimeoutError)"
        )

        class ReadTimeout(Exception):
            pass

        self.assertEqual(
            self.errors.classify_error(ReadTimeout()), "request timed out (ReadTimeout)"
        )
        self.assertEqual(
            self.errors.classify_error(ConnectionRefusedError()),
            "could not reach backend (ConnectionRefusedError)",
        )
        self.assertEqual(self.errors.classify_error(ValueError("odd")), "request error: odd")

    def test_the_headline_is_kept_so_the_log_can_still_be_searched(self):
        out = self.errors.classify_error(ConnectionRefusedError(111, "Connection refused"))
        self.assertTrue(out.startswith("could not reach backend ("), out)
        self.assertIn("[Errno 111] Connection refused", out)

    def test_root_cause_follows_the_chain_to_the_innermost_exception(self):
        inner = ConnectionRefusedError(111, "Connection refused")
        middle = RuntimeError("Failed to establish a new connection")
        middle.__cause__ = inner
        outer = ConnectionError("Max retries exceeded")
        outer.__context__ = middle
        self.assertIs(self.errors.root_cause(outer), inner)

    def test_root_cause_follows_reason_and_exception_arguments(self):
        # urllib3's MaxRetryError and urllib.error.URLError keep it in .reason;
        # requests keeps the urllib3 error as its first argument.
        class Retry(Exception):
            def __init__(self, reason):
                super().__init__("Max retries exceeded")
                self.reason = reason

        gai = OSError(-2, "Name or service not known")
        self.assertIs(self.errors.root_cause(Retry(gai)), gai)
        self.assertIs(self.errors.root_cause(ConnectionError(Retry(gai))), gai)
        # A message string before the exception, as in ProxyError("...", OSError(...)).
        self.assertIs(self.errors.root_cause(ConnectionError("Unable to connect to proxy", gai)), gai)

    def test_root_cause_of_a_plain_exception_is_itself_and_a_cycle_ends(self):
        plain = ValueError("x")
        self.assertIs(self.errors.root_cause(plain), plain)
        a, b = RuntimeError("a"), RuntimeError("b")
        a.__cause__, b.__cause__ = b, a
        self.assertIn(self.errors.root_cause(a), (a, b))

    def test_the_object_repr_urllib3_puts_in_front_is_removed(self):
        exc = OSError(
            "<urllib3.connection.HTTPConnection object at 0x7f04f7a57380>: "
            "Failed to establish a new connection: [Errno 111] Connection refused"
        )
        out = self.errors.describe_cause(exc)
        self.assertNotIn("0x7f04", out)
        self.assertEqual(out, "OSError: Failed to establish a new connection: [Errno 111] Connection refused")

    def test_the_cause_is_bounded(self):
        out = self.errors.describe_cause(OSError("x" * 500))
        self.assertLessEqual(len(out), 121)
        self.assertTrue(out.endswith("…"))

    def test_a_real_refused_connection_through_requests_names_the_refusal(self):
        """
        The case this exists for: requests wraps a refused connection three
        layers deep, and the first 120 characters are all pool-and-retry text.
        A port that was just closed on loopback refuses without any network.
        """
        try:
            import requests
        except ImportError:
            self.skipTest("requests not installed")
        import socket

        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        with self.assertRaises(requests.exceptions.ConnectionError) as ctx:
            requests.get(f"http://127.0.0.1:{port}/", timeout=3, proxies={"http": None, "https": None})

        out = self.errors.classify_error(ctx.exception)
        self.assertTrue(out.startswith("could not reach backend ("), out)
        self.assertIn("Connection refused", out)
        self.assertNotIn("HTTPConnectionPool", out)


class TestCommands(unittest.TestCase):

    def setUp(self):
        self.module, self.xp = _load()
        self.commands = self.module.commands

    def test_the_command_names_are_what_users_bind(self):
        names = [c[0] for c in (
            self.commands.CHECK_NEXT, self.commands.DUMP_WATCH,
            self.commands.REPORT_MISS, self.commands.REPORT_PROCEDURE,
            self.commands.NET_PROBE,
        )]
        self.assertEqual(
            names,
            ["xFlow/check_next_item", "xFlow/dump_watch", "xFlow/report_miss",
             "xFlow/report_procedure", "xFlow/net_probe"],
        )

    def test_a_command_registers_and_passes_the_phase_through(self):
        seen = []
        cmd = self.commands.CheckCommand("xFlow/x", "desc", seen.append)
        self.xp.createCommand.assert_called_once_with("xFlow/x", "desc")
        handler = self.xp.registerCommandHandler.call_args.args[1]
        self.assertEqual(handler(None, 1, None), 1)  # always pass through
        self.assertEqual(seen, [1])
        cmd.destroy()
        self.xp.unregisterCommandHandler.assert_called_once()


if __name__ == "__main__":
    unittest.main()
