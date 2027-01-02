"""The flight phase as a pseudo-dataref in rules (issue 117)."""

# pylint: disable=missing-class-docstring
# pylint: disable=missing-function-docstring

import json

from django.test import SimpleTestCase

from checklist import flight_phase
from checklist.flight_phase import Phase
from checklist.plugin_views import get_datarefs
from checklist.rules import (
    PHASE_DATAREF,
    PHASE_ORDER_DATAREF,
    collect_datarefs,
    collect_leaf_evaluations,
    evaluate_rule,
    rule_problems,
)
from checklist.tests.test_flight_phase_wiring import STATE_URL, _Base, snapshot


def phase_rule(op, value, ref=PHASE_DATAREF):
    return {"dataref": ref, "op": op, "value": value}


class TestInOperators(SimpleTestCase):
    def test_in_matches_a_member(self):
        state = {PHASE_DATAREF: "cruise"}
        self.assertTrue(evaluate_rule(phase_rule("in", ["climb", "cruise"]), state))
        self.assertFalse(evaluate_rule(phase_rule("in", ["climb"]), state))

    def test_not_in(self):
        state = {PHASE_DATAREF: "cruise"}
        self.assertTrue(evaluate_rule(phase_rule("not_in", ["climb"]), state))
        self.assertFalse(evaluate_rule(phase_rule("not_in", ["cruise"]), state))

    def test_no_phase_never_matches_even_not_in_and_neq(self):
        for rule in (phase_rule("in", ["cruise"]), phase_rule("not_in", ["cruise"]),
                     phase_rule("neq", "cruise")):
            self.assertFalse(evaluate_rule(rule, {}))

    def test_in_works_for_any_dataref(self):
        self.assertTrue(evaluate_rule({"dataref": "a/b", "op": "in", "value": [1, 2]}, {"a/b": 2}))

    def test_a_non_list_value_does_not_crash(self):
        self.assertFalse(evaluate_rule(phase_rule("in", None), {PHASE_DATAREF: "cruise"}))

    def test_leaf_evaluation_reports_the_list(self):
        (leaf,) = collect_leaf_evaluations(phase_rule("in", ["climb", "cruise"]), {PHASE_DATAREF: "cruise"})
        self.assertEqual((leaf["actual"], leaf["required"], leaf["pass"]), ("cruise", ["climb", "cruise"], True))

    def test_order_number_allows_gte(self):
        rule = phase_rule("gte", flight_phase.PHASE_ORDER.index(Phase.CRUISE), PHASE_ORDER_DATAREF)
        self.assertTrue(evaluate_rule(rule, {PHASE_ORDER_DATAREF: flight_phase.PHASE_ORDER.index(Phase.DESCENT)}))
        self.assertFalse(evaluate_rule(rule, {PHASE_ORDER_DATAREF: flight_phase.PHASE_ORDER.index(Phase.CLIMB)}))


class TestPseudoDatarefs(SimpleTestCase):
    def test_the_plugin_is_never_asked_to_read_them(self):
        rule = {"all": [phase_rule("in", ["cruise"]), phase_rule("gte", 5, PHASE_ORDER_DATAREF),
                        {"dataref": "a/b", "op": "gt", "value": 1}]}
        self.assertEqual(collect_datarefs(rule), ["a/b"])

    def test_order_follows_the_flight(self):
        self.assertEqual(flight_phase.PHASE_ORDER.index(Phase.STAND), 0)
        self.assertEqual(flight_phase.PHASE_ORDER.index(Phase.ON_BLOCK), len(Phase) - 1)
        self.assertLess(flight_phase.PHASE_ORDER.index(Phase.CRUISE), flight_phase.PHASE_ORDER.index(Phase.DESCENT))

    def test_rule_state_adds_both_and_keeps_the_snapshot(self):
        snap = {"a/b": 1}
        out = flight_phase.rule_state(snap, {"phase": "cruise"})
        self.assertEqual(out[PHASE_DATAREF], "cruise")
        self.assertEqual(out[PHASE_ORDER_DATAREF], flight_phase.PHASE_ORDER.index(Phase.CRUISE))
        self.assertEqual(out["a/b"], 1)
        self.assertNotIn(PHASE_DATAREF, snap)

    def test_rule_state_without_a_phase_adds_nothing(self):
        for state in (None, {}, {"phase": None}, "junk"):
            self.assertEqual(flight_phase.rule_state({"a/b": 1}, state), {"a/b": 1})


class TestValidation(SimpleTestCase):
    def test_good_rules(self):
        self.assertEqual(rule_problems(phase_rule("in", ["climb", "cruise"])), [])
        self.assertEqual(rule_problems(phase_rule("eq", "taxi_out")), [])
        self.assertEqual(rule_problems(phase_rule("gte", 5, PHASE_ORDER_DATAREF)), [])

    def test_unknown_phase_name(self):
        self.assertTrue(rule_problems(phase_rule("in", ["climb", "taxiout"])))
        self.assertTrue(rule_problems(phase_rule("eq", "Cruise")))

    def test_in_needs_a_list(self):
        self.assertTrue(rule_problems({"dataref": "a/b", "op": "in", "value": 3}))
        self.assertTrue(rule_problems({"dataref": "a/b", "op": "not_in", "ref": "c/d"}))

    def test_phase_name_cannot_be_ordered_by_letters(self):
        self.assertTrue(rule_problems(phase_rule("gte", "cruise")))

    def test_order_needs_a_valid_number(self):
        self.assertTrue(rule_problems(phase_rule("gte", 99, PHASE_ORDER_DATAREF)))
        self.assertTrue(rule_problems(phase_rule("gte", "cruise", PHASE_ORDER_DATAREF)))


class TestWiring(_Base):
    def test_get_datarefs_carries_the_phase(self):
        self.tick(0)
        self.session.refresh_from_db()
        state = get_datarefs(self.session)
        self.assertEqual(state[PHASE_DATAREF], "stand")
        self.assertEqual(state[PHASE_ORDER_DATAREF], 0)

    def test_the_stored_snapshot_stays_as_posted(self):
        self.tick(0)
        self.session.refresh_from_db()
        self.assertNotIn(PHASE_DATAREF, self.session.last_datarefs)

    def test_a_rule_on_the_phase_does_not_reach_the_plugin_watch_list(self):
        from checklist.models import Procedure

        Procedure.objects.create(
            title="Cruise", step=2, slug="cruise", sop=self.sop,
            show_rule=phase_rule("in", ["cruise"]),
        )
        body = json.loads(self.tick(0).content)
        self.assertNotIn(PHASE_DATAREF, body.get("watch", []))
        self.assertNotIn(PHASE_ORDER_DATAREF, body.get("watch", []))
