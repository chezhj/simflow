"""
Tests for xflow.session: finding the session, posting dataref state, the manual
check-next and the rule-miss report.

These pin what the plugin does today for each server answer, so that moving the
code (and later changing it) cannot alter it unnoticed. The HTTP layer is
replaced: `_http_get` / `_http_post_json` return (status, body) or raise.
"""

import unittest
from unittest.mock import MagicMock, patch

from loader import load_plugin


class _SessionTestBase(unittest.TestCase):

    def setUp(self):
        self.xp = MagicMock()
        self.module = load_plugin(self.xp)
        self.config = self.module.config
        self.module.config.ensure_config = lambda *a, **k: False
        with patch("configparser.ConfigParser.read"):
            self.plugin = self.module.PythonInterface()
        p = self.plugin
        p._api_key = "test-key"
        p._backend_url = "https://example.test/"  # trailing slash must not double up
        p._log_level = 0  # DEBUG, so every line is emitted

    def logged(self):
        return "\n".join(c.args[0] for c in self.xp.log.call_args_list)

    def get(self, status=200, body=None):
        return patch.object(self.plugin, "_http_get", return_value=(status, body or {}))

    def post(self, status=200, body=None):
        return patch.object(self.plugin, "_http_post_json", return_value=(status, body or {}))


class TestFetchSession(_SessionTestBase):

    OK = {
        "session_id": 181, "aircraft_type": "B738", "content_version": "1.8.3",
        "active_phase": "start-sim", "plugin_status": "ok",
    }

    def test_without_an_api_key_it_does_not_call_the_server(self):
        for key in ("", self.module.config.PLACEHOLDER):
            with self.subTest(key=key), self.get() as http:
                self.plugin._api_key = key
                self.plugin._fetch_session()
                http.assert_not_called()
        self.assertIn("api_key not set", self.logged())

    def test_it_asks_the_session_endpoint_with_the_key_and_version(self):
        with self.get(200, self.OK) as http:
            self.plugin._fetch_session()
        url, headers = http.call_args.args
        self.assertEqual(url, "https://example.test/api/plugin/session/")
        self.assertEqual(headers["Authorization"], "Bearer test-key")
        self.assertEqual(headers["X-Plugin-Version"], self.config.PLUGIN_VERSION)

    def test_a_200_connects_and_says_so(self):
        with self.get(200, self.OK):
            self.plugin._fetch_session()
        self.assertEqual(self.plugin._session_id, 181)
        self.assertFalse(self.plugin._blocked)
        self.assertIn(
            f"connected — B738 SOP v1.8.3 | plugin v{self.config.PLUGIN_VERSION} | session 181 | phase: start-sim",
            self.logged(),
        )

    def test_a_new_session_resets_the_watch_state(self):
        p = self.plugin
        p._session_id, p._watch, p._drefs = 7, ["a/b"], {"a/b": (1, 2)}
        p._last_values, p._missing_drefs = {"a/b": 1.0}, {"c/d"}
        with self.get(200, self.OK):
            p._fetch_session()
        self.assertEqual((p._watch, p._drefs, p._last_values, p._missing_drefs), ([], {}, {}, set()))
        self.assertIn("session changed 7 → 181, resetting watch list", self.logged())

    def test_the_same_session_keeps_the_watch_state(self):
        p = self.plugin
        p._session_id, p._watch, p._drefs, p._last_values = 181, ["a/b"], {"a/b": (1, 2)}, {"a/b": 1.0}
        with self.get(200, self.OK):
            p._fetch_session()
        self.assertEqual((p._watch, p._drefs, p._last_values), (["a/b"], {"a/b": (1, 2)}, {"a/b": 1.0}))
        self.assertNotIn("resetting watch list", self.logged())

    def test_a_blocked_plugin_stops_and_does_not_take_the_session(self):
        body = dict(self.OK, plugin_status="blocked", update_url="https://u.test")
        with self.get(200, body):
            self.plugin._fetch_session()
        self.assertTrue(self.plugin._blocked)
        self.assertIsNone(self.plugin._session_id)
        self.assertIn("too old", self.logged())
        self.assertIn("https://u.test", self.logged())

    def test_an_outdated_plugin_is_warned_but_still_connects(self):
        body = dict(self.OK, plugin_status="warn", update_url="https://u.test")
        with self.get(200, body):
            self.plugin._fetch_session()
        self.assertEqual(self.plugin._session_id, 181)
        self.assertIn("outdated", self.logged())

    def test_a_later_ok_answer_lifts_an_earlier_block(self):
        self.plugin._blocked = True
        with self.get(200, self.OK):
            self.plugin._fetch_session()
        self.assertFalse(self.plugin._blocked)

    def test_other_statuses_are_reported_and_change_nothing(self):
        cases = {
            404: "no active session — waiting for pilot to start checklist",
            401: "authentication failed — check api_key in config.ini",
            500: "session lookup returned 500",
        }
        for status, text in cases.items():
            with self.subTest(status=status), self.get(status):
                self.plugin._fetch_session()
                self.assertIn(text, self.logged())
                self.assertIsNone(self.plugin._session_id)

    def test_a_network_error_is_logged_in_one_line_and_changes_nothing(self):
        with patch.object(self.plugin, "_http_get", side_effect=ConnectionError("refused")):
            self.plugin._fetch_session()
        self.assertIn("could not reach backend", self.logged())
        self.assertIsNone(self.plugin._session_id)


class TestPostState(_SessionTestBase):

    def setUp(self):
        super().setUp()
        self.plugin._session_id = 181

    def test_without_a_session_nothing_is_sent(self):
        self.plugin._session_id = None
        with self.post() as http:
            self.plugin._post_state({"a/b": 1.0})
            http.assert_not_called()

    def test_it_posts_the_session_and_values(self):
        with self.post(200, {"watch": []}) as http:
            self.plugin._post_state({"a/b": 1.0})
        url, headers, body = http.call_args.args
        self.assertEqual(url, "https://example.test/api/plugin/state/")
        self.assertEqual(headers["Authorization"], "Bearer test-key")
        self.assertEqual(headers["Content-Type"], "application/json")
        self.assertEqual(body, {"session_id": 181, "datarefs": {"a/b": 1.0}})

    def test_a_new_watch_list_is_adopted_and_stale_handles_are_dropped(self):
        p = self.plugin
        p._watch, p._drefs, p._missing_drefs = ["old/x", "keep/y"], {"old/x": (1, 1), "keep/y": (2, 2)}, {"gone/z"}
        with self.post(200, {"watch": ["keep/y", "new/w"]}):
            p._post_state({})
        self.assertEqual(p._watch, ["keep/y", "new/w"])
        self.assertEqual(p._drefs, {"keep/y": (2, 2)})
        self.assertEqual(p._missing_drefs, set())

    def test_an_unchanged_watch_list_keeps_the_missing_set(self):
        p = self.plugin
        p._watch, p._missing_drefs = ["a/b"], {"c/d"}
        with self.post(200, {"watch": ["a/b"]}):
            p._post_state({})
        self.assertEqual(p._missing_drefs, {"c/d"})

    def test_network_errors_back_off_10_20_40_then_60_seconds(self):
        p = self.plugin  # default interval 0.5 s: 10 s is 20 ticks
        expected = {1: 10, 2: 20, 3: 40, 4: 60, 5: 60}
        with patch.object(p, "_http_post_json", side_effect=OSError("down")):
            for n, seconds in expected.items():
                p._post_state({})
                self.assertEqual(p._post_error_count, n)
                self.assertEqual(p._post_skip_ticks, self.config.ticks_for(seconds, p._loop_interval))
        self.assertIn(f"retry in 60s (error #5)", self.logged())

    def test_success_after_errors_restores_the_connection(self):
        p = self.plugin
        p._post_error_count, p._post_skip_ticks = 3, 80
        with self.post(200, {"watch": []}):
            p._post_state({})
        self.assertEqual((p._post_error_count, p._post_skip_ticks), (0, 0))
        self.assertIn("connection restored after network errors", self.logged())

    def test_a_404_forgets_the_session_and_looks_for_a_new_one(self):
        with self.post(404), patch.object(self.plugin, "_submit") as submit:
            self.plugin._post_state({})
        self.assertIsNone(self.plugin._session_id)
        submit.assert_called_once_with(self.plugin._fetch_session)
        self.assertIn("session expired — re-fetching session", self.logged())

    def test_401_and_other_statuses_are_reported_and_keep_the_session(self):
        for status, text in {401: "authentication failed", 500: "unexpected status 500"}.items():
            with self.subTest(status=status), self.post(status):
                self.plugin._post_state({})
                self.assertIn(text, self.logged())
                self.assertEqual(self.plugin._session_id, 181)


class TestPostCheckNext(_SessionTestBase):

    def test_without_an_api_key_it_does_not_call_the_server(self):
        self.plugin._api_key = self.module.config.PLACEHOLDER
        with self.post() as http:
            self.plugin._post_check_next()
            http.assert_not_called()
        self.assertIn("api_key not set", self.logged())

    def test_it_posts_to_check_next_without_a_body(self):
        with self.post(200) as http:
            self.plugin._post_check_next()
        url, headers, body = http.call_args.args
        self.assertEqual(url, "https://example.test/api/plugin/check-next/")
        self.assertEqual(headers["X-Plugin-Version"], self.config.PLUGIN_VERSION)
        self.assertIsNone(body)

    def test_success_is_quiet_above_debug(self):
        self.plugin._log_level = 1  # INFO
        with self.post(200):
            self.plugin._post_check_next()
        self.assertEqual(self.logged(), "")

    def test_each_status_has_its_own_message(self):
        cases = {
            204: "phase complete — nothing left to check",
            401: "authentication failed — check api_key in config.ini",
            404: "no active flight session",
            500: "unexpected status 500",
        }
        for status, text in cases.items():
            with self.subTest(status=status), self.post(status):
                self.plugin._post_check_next()
                self.assertIn(text, self.logged())

    def test_a_network_error_is_logged(self):
        with patch.object(self.plugin, "_http_post_json", side_effect=TimeoutError()):
            self.plugin._post_check_next()
        self.assertIn("request timed out", self.logged())


class TestPostReportMiss(_SessionTestBase):

    def test_without_an_api_key_it_does_not_call_the_server(self):
        self.plugin._api_key = ""
        with self.post() as http:
            self.plugin._post_report_miss()
            http.assert_not_called()
        self.assertIn("api_key not set", self.logged())

    def test_without_a_session_it_warns_and_sends_nothing(self):
        with self.post() as http:
            self.plugin._post_report_miss()
            http.assert_not_called()
        self.assertIn("report_miss: no active session", self.logged())

    def test_it_posts_the_session_id(self):
        self.plugin._session_id = 181
        with self.post(200, {"report_id": 7}) as http:
            self.plugin._post_report_miss()
        url, headers, body = http.call_args.args
        self.assertEqual(url, "https://example.test/api/plugin/report-miss/")
        self.assertEqual(body, {"session_id": 181})
        self.assertIn("rule miss reported (report_id=7)", self.logged())

    def test_each_status_has_its_own_message(self):
        self.plugin._session_id = 181
        cases = {
            204: ("report_miss: procedure complete, nothing to report", {}),
            401: ("authentication failed — check api_key in config.ini", {}),
            404: ("report_miss: no active session or phase", {}),
            422: ("report_miss: stale cache", {"detail": "stale cache"}),
            500: ("report_miss: unexpected status 500", {}),
        }
        for status, (text, body) in cases.items():
            with self.subTest(status=status), self.post(status, body):
                self.plugin._post_report_miss()
                self.assertIn(text, self.logged())

    def test_a_422_without_detail_says_there_is_no_cached_state(self):
        self.plugin._session_id = 181
        with self.post(422):
            self.plugin._post_report_miss()
        self.assertIn("report_miss: no cached state", self.logged())

    def test_a_network_error_is_logged(self):
        self.plugin._session_id = 181
        with patch.object(self.plugin, "_http_post_json", side_effect=ConnectionError()):
            self.plugin._post_report_miss()
        self.assertIn("could not reach backend", self.logged())


class TestLogLines(_SessionTestBase):
    """xp.log has no severity of its own, so the level is in the text."""

    def test_every_line_carries_its_level(self):
        self.plugin._log_level = 0
        for level in ("DEBUG", "INFO", "WARNING", "ERROR"):
            self.plugin._log(level, "hello")
        self.assertEqual(
            [c.args[0] for c in self.xp.log.call_args_list],
            [f"[xFlow] [{lvl}] hello" for lvl in ("DEBUG", "INFO", "WARNING", "ERROR")],
        )

    def test_a_failed_request_says_what_failed_underneath(self):
        self.plugin._session_id = 5
        exc = ConnectionError("Max retries exceeded")
        exc.__context__ = ConnectionRefusedError(111, "Connection refused")
        with patch.object(self.plugin, "_http_get", side_effect=exc):
            self.plugin._fetch_session()
        line = self.xp.log.call_args_list[-1].args[0]
        self.assertTrue(line.startswith("[xFlow] [ERROR] could not reach backend ("), line)
        self.assertIn("[Errno 111] Connection refused", line)


class TestMixinsAreWiredIntoThePlugin(unittest.TestCase):

    def test_the_plugin_class_gets_its_methods_from_the_mixins(self):
        module = load_plugin(MagicMock())
        cls = module.PythonInterface
        for name in ("_submit", "_submit_state", "_worker_loop", "_http_get", "_http_post_json", "_http_session"):
            self.assertIs(getattr(cls, name), getattr(module.net.NetMixin, name), name)
        for name in ("_fetch_session", "_post_state", "_post_check_next", "_post_report_miss"):
            self.assertIs(getattr(cls, name), getattr(module.session.SessionMixin, name), name)


if __name__ == "__main__":
    unittest.main()
