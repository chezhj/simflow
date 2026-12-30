"""
How PythonInterface is assembled from its mixins: which mixin provides which
method, and which `_init_*` creates which state.

The mixins share state through `self`, so the risk in the split is not a moved
method body (those are covered by the behaviour tests) but state that nobody
creates, or two mixins that both think they own it. These tests pin the
ownership down.
"""

import unittest
from unittest.mock import MagicMock, patch

from loader import load_plugin


def _plugin():
    module = load_plugin(MagicMock())
    with patch("configparser.ConfigParser.read"):
        return module, module.PythonInterface()


class TestMethodsComeFromTheMixins(unittest.TestCase):

    def test_each_method_is_the_mixins_own(self):
        module = load_plugin(MagicMock())
        cls = module.PythonInterface
        expected = {
            module.net.NetMixin: ("_submit", "_submit_state", "_worker_loop", "_http_get",
                                  "_http_post_json", "_http_session"),
            module.session.SessionMixin: ("_fetch_session", "_post_state", "_post_check_next",
                                          "_post_report_miss",
                                          "_post_report_procedure"),
            module.flightloop.FlightLoopMixin: ("_resolve_dref", "_flight_loop"),
            module.probe.ProbeMixin: ("_timed", "_probe_stage", "_run_net_probe",
                                      "_probe_fresh_get"),
        }
        for mixin, names in expected.items():
            for name in names:
                self.assertIs(getattr(cls, name), getattr(mixin, name), f"{mixin.__name__}.{name}")

    def test_the_entry_file_keeps_only_lifecycle_and_command_handlers(self):
        module = load_plugin(MagicMock())
        own = {n for n, v in vars(module.PythonInterface).items() if callable(v)}
        self.assertEqual(
            own - {"__init__"},
            {"_log", "XPluginStart", "XPluginEnable", "XPluginDisable", "XPluginStop",
             "_on_check_next", "_on_dump_watch", "_on_report_miss",
             "_on_report_procedure", "_on_net_probe"},
        )


class TestEachInitCreatesItsOwnState(unittest.TestCase):

    def _bare(self):
        """A plugin object whose __init__ has not run, so only one _init_* is seen."""
        module = load_plugin(MagicMock())
        plugin = module.PythonInterface.__new__(module.PythonInterface)
        plugin._loop_interval = 0.5
        return plugin

    def test_init_session(self):
        plugin = self._bare()
        plugin._init_session()
        self.assertIsNone(plugin._session_id)
        self.assertFalse(plugin._blocked)
        self.assertEqual((plugin._post_error_count, plugin._post_skip_ticks), (0, 0))

    def test_init_flightloop(self):
        plugin = self._bare()
        plugin._init_flightloop()
        self.assertEqual(plugin._watch, [])
        self.assertEqual(plugin._drefs, {})
        self.assertEqual(plugin._missing_drefs, set())
        self.assertEqual(plugin._last_values, {})
        # 30 s and 300 s at the 0.5 s interval the bare plugin was given.
        self.assertEqual(plugin._SESSION_RETRY_TICKS, 60)
        self.assertEqual(plugin._SESSION_REVALIDATE_TICKS, 600)

    def test_init_flightloop_needs_nothing_from_the_other_mixins(self):
        plugin = self._bare()
        plugin._init_flightloop()
        for name in ("_session_id", "_lock", "_work"):
            self.assertFalse(hasattr(plugin, name), name)

    def test_the_full_init_leaves_nothing_unset(self):
        _, plugin = _plugin()
        for name in ("_session_id", "_blocked", "_post_error_count", "_post_skip_ticks",
                     "_watch", "_drefs", "_missing_drefs", "_last_values",
                     "_no_session_ticks", "_active_ticks", "_lock", "_work", "_http_pool"):
            self.assertTrue(hasattr(plugin, name), name)


class TestProbeConstants(unittest.TestCase):

    def test_the_sample_count_is_what_the_worst_case_comment_assumes(self):
        module = load_plugin(MagicMock())
        self.assertEqual(module.probe.PROBE_SAMPLES, 5)


if __name__ == "__main__":
    unittest.main()
