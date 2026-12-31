"""Unit tests for the weekly report digest renderer — pure Python."""
import importlib.util
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "report_digest", REPO_ROOT / "scripts" / "report_digest.py"
)
digest = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(digest)

EVIL = "@everyone `x` [click](http://evil)\n# heading"
COND = {"dataref": "alt", "op": "gt", "required": 9500, "actual": EVIL, "pass": False}


def proc(i, **kw):
    return {
        "id": i, "reported_hour": "2026-12-30T14:00:00+00:00", "source": "plugin",
        "page": EVIL, "suggested": "", "flight_phase": "climb", "last_popup": "p",
        "plugin_version": "2.2.0",
        "rules": [{"slug": "p", "passes": True},
                  {"slug": "cruise-entry", "passes": False, "items_done": 0,
                   "items_total": 5, "conditions": [{**COND, "dataref": "played"}]}],
        "popup_history": [{"slug": "p", "ts": "2026-12-30T14", "conditions": [COND]}],
        **kw,
    }


def miss(i):
    return {
        "id": i, "reported_hour": "h", "item_id": 5, "item": EVIL, "active_phase": "p",
        "plugin_version": "2.2.0", "conditions_total": 1, "conditions_failing": 1,
        "conditions": [COND],
    }


class TestDigest(unittest.TestCase):

    def test_text_is_inert(self):
        body, *_ = digest.build_digest(
            {"procedure_reports": [proc(1)], "miss_reports": [miss(2)]}, (0, 0)
        )
        # every "@" sits inside a code span, with no backtick or newline in it
        for line in body.splitlines():
            if "@everyone" in line:
                self.assertRegex(line, r"`[^`\n]*@everyone[^`\n]*`")
        self.assertNotIn("\n# heading", body)
        self.assertNotIn("[click](http://evil)\n", body)

    def test_failing_conditions_of_rules_that_did_not_pass_are_shown(self):
        body, *_ = digest.build_digest(
            {"procedure_reports": [proc(1)], "miss_reports": []}, (0, 0)
        )
        self.assertIn("rule `cruise-entry`: does not pass, items `0`/`5`", body)
        self.assertIn("failing: `played`", body)

    def test_marker_holds_last_ids_and_roundtrips(self):
        body, p, m, n = digest.build_digest(
            {"procedure_reports": [proc(3), proc(7)], "miss_reports": [miss(4)]}, (1, 1)
        )
        self.assertEqual((p, m, n), (7, 4, 3))
        self.assertEqual(digest.parse_marker(body), (7, 4))

    def test_nothing_new_keeps_ids_and_counts_zero(self):
        body, p, m, n = digest.build_digest({}, (5, 6))
        self.assertEqual((p, m, n), (5, 6, 0))

    def test_long_digest_is_cut_and_marker_stops_at_last_rendered(self):
        rows = [proc(i) for i in range(1, 400)]
        body, p, _, n = digest.build_digest(
            {"procedure_reports": rows, "miss_reports": []}, (0, 0)
        )
        self.assertLessEqual(len(body), digest.MAX_BODY)
        self.assertLess(n, 399)
        self.assertEqual(p, n)
        self.assertEqual(digest.parse_marker(body)[0], p)
        self.assertIn("Cut short", body)

    def test_clean_strips_control_and_backticks(self):
        self.assertEqual(digest.clean("a`b\nc\x00d" + "x" * 200, 10), "a b c dxxx")

    def test_missing_marker_starts_at_zero(self):
        self.assertEqual(digest.parse_marker("no marker"), (0, 0))
        self.assertEqual(digest.parse_marker(None), (0, 0))


if __name__ == "__main__":
    unittest.main()
