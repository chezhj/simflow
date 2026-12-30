"""
Checks on the shipped checklist content (checklist/fixtures/checklist_content.json).

These read the fixture itself, so a content edit that breaks an intended
behaviour fails here instead of in the cockpit.
"""

# pylint: disable=missing-class-docstring
# pylint: disable=missing-function-docstring

import json
import re
from pathlib import Path

from django.test import SimpleTestCase

from checklist.flightdata.catalogue import TOKENS
from checklist.flightdata.render import render_info
from checklist.rules import evaluate_rule
from checklist.views import _SIM_TEMP_DATAREF
from checklist.tests.test_rules import _corridor_state

FIXTURE = Path(__file__).resolve().parent.parent / "fixtures" / "checklist_content.json"
CONTENT = json.loads(FIXTURE.read_text(encoding="utf-8"))

MOISTURE = "sim/weather/aircraft/precipitation_on_aircraft_ratio"
ENG1 = "laminar/B738/ice/eng1_heat_pos"
ENG2 = "laminar/B738/ice/eng2_heat_pos"
WING = "laminar/B738/ice/wing_heat_pos"

ANTI_ICE_NORMAL = 7
ZERO_TO_TEN = 9
OPTIONAL = 4

PATH_KEYS = {"dataref", "ref", "fmc_line", "crs", "ref_lat", "ref_lon"}
RULE_FIELDS = ("auto_check_rule", "show_rule", "live_rule", "live_rule_gate")


def _item(pk):
    return next(
        o["fields"] for o in CONTENT
        if o["model"] == "checklist.checkitem" and o["pk"] == pk
    )


def _paths(node, found):
    """Collect every (key, value) in a rule whose key names a dataref path."""
    if isinstance(node, dict):
        for key, value in node.items():
            if key in PATH_KEYS and isinstance(value, str):
                found.append(value)
            _paths(value, found)
    elif isinstance(node, list):
        for value in node:
            _paths(value, found)


class TestDatarefPaths(SimpleTestCase):
    def test_no_dataref_path_has_stray_whitespace(self):
        # A trailing space made item 385's cold-and-wet branch unmatchable: the
        # path never appears in the plugin's snapshot, so the branch was dead.
        bad = []
        for obj in CONTENT:
            for field in RULE_FIELDS:
                rule = obj["fields"].get(field)
                if not rule:
                    continue
                found = []
                _paths(rule, found)
                bad += [
                    f"{obj['model']} pk{obj['pk']}.{field}: {p!r}"
                    for p in found if p != p.strip()
                ]
        self.assertEqual(bad, [])

    def test_engine_start_switches_cold_and_wet_branch_reads_the_real_dataref(self):
        # Item 385 (takeoff): CONT when below 10 C with visible moisture.
        rule = _item(385)["auto_check_rule"]
        state = {
            "laminar/B738/engine/starter1_pos": 2,
            "laminar/B738/engine/starter2_pos": 2,
            "sim/cockpit2/temperature/outside_air_temp_degc": 5,
            MOISTURE: 0.4,
        }
        self.assertTrue(evaluate_rule(rule, state))


class TestZeroToTenAntiIce(SimpleTestCase):
    """Before Taxi 274/275: anti-ice is an "as required" item.

    auto_check_rule confirms only when the switch(es) are actually ON;
    not_applicable_rule resolves the item as "not required" when there is no
    visible moisture. The two are deliberately separate, so a dry-air pass reads
    as "not required" rather than "confirmed / on".
    """

    def state(self, moisture=None, **switches):
        state = {ENG1: 0, ENG2: 0, WING: 0, **switches}
        if moisture is not None:
            state[MOISTURE] = moisture
        return state

    def test_setting_text_names_the_condition(self):
        for pk in (274, 275):
            self.assertEqual(_item(pk)["setting"], "ON with visible moisture")

    def test_still_zero_to_ten_items(self):
        for pk in (274, 275):
            self.assertEqual(_item(pk)["attributes"], [ZERO_TO_TEN])

    def test_dry_is_not_required_not_confirmed(self):
        # No moisture, switches off: the action rule does NOT fire (nothing was
        # done), but the not-applicable rule does — the item resolves as "not
        # required", never as "confirmed".
        for pk in (274, 275):
            check = _item(pk)["auto_check_rule"]
            na = _item(pk)["not_applicable_rule"]
            for moisture in (0.0, 0.03):
                self.assertFalse(evaluate_rule(check, self.state(moisture=moisture)))
                self.assertTrue(evaluate_rule(na, self.state(moisture=moisture)))

    def test_visible_moisture_waits_for_the_switches(self):
        # Moisture present, switches off: neither rule fires, so the item blocks.
        for pk in (274, 275):
            check = _item(pk)["auto_check_rule"]
            na = _item(pk)["not_applicable_rule"]
            self.assertFalse(evaluate_rule(check, self.state(moisture=0.4)))
            self.assertFalse(evaluate_rule(na, self.state(moisture=0.4)))

    def test_switches_on_confirm_regardless_of_moisture(self):
        engine = _item(274)["auto_check_rule"]
        wing = _item(275)["auto_check_rule"]
        self.assertTrue(evaluate_rule(engine, self.state(0.4, **{ENG1: 1, ENG2: 1})))
        self.assertTrue(evaluate_rule(wing, self.state(0.4, **{WING: 1})))
        # ON in dry air still reads as a genuine confirmation, not "not required".
        self.assertTrue(evaluate_rule(engine, self.state(0.0, **{ENG1: 1, ENG2: 1})))
        self.assertTrue(evaluate_rule(wing, self.state(0.0, **{WING: 1})))

    def test_one_engine_on_is_not_enough(self):
        check = _item(274)["auto_check_rule"]
        self.assertFalse(evaluate_rule(check, self.state(0.4, **{ENG1: 1})))
        self.assertFalse(evaluate_rule(check, self.state(0.0, **{ENG1: 1})))

    def test_missing_moisture_data_is_not_not_required(self):
        # not_applicable must not fire on absent data (a missing dataref evaluates
        # False), so the item is not silently resolved when the plan has no weather.
        for pk in (274, 275):
            na = _item(pk)["not_applicable_rule"]
            self.assertFalse(evaluate_rule(na, self.state(moisture=None)))


class TestAntiIceNormalAntiIce(SimpleTestCase):
    """Before Taxi 255/256: sub-zero anti-ice, no moisture restriction."""

    def test_only_anti_ice_normal_gates_them(self):
        # With [7, 9] they needed both attributes, which the temperature rules
        # make mutually exclusive, so they effectively never showed.
        for pk in (255, 256):
            self.assertEqual(_item(pk)["attributes"], [ANTI_ICE_NORMAL])

    def test_no_moisture_condition(self):
        for pk in (255, 256):
            found = []
            _paths(_item(pk)["auto_check_rule"], found)
            self.assertNotIn(MOISTURE, found)

    def test_wing_and_engine_switches_are_the_condition(self):
        self.assertTrue(evaluate_rule(_item(255)["auto_check_rule"], {WING: 1}))
        self.assertFalse(evaluate_rule(_item(255)["auto_check_rule"], {WING: 0}))
        self.assertTrue(evaluate_rule(_item(256)["auto_check_rule"], {ENG1: 1, ENG2: 1}))
        self.assertFalse(evaluate_rule(_item(256)["auto_check_rule"], {ENG1: 1, ENG2: 0}))


class TestAfterLandingShutdown(SimpleTestCase):
    """After Landing 394-396: flight directors and trim air go off (issue #56)."""

    AFTER_LANDING = 21
    WEATHER_RADAR = 344
    STAB_TRIM = 352

    def _after_landing(self):
        return sorted(
            (o["fields"]["step"], o["pk"]) for o in CONTENT
            if o["model"] == "checklist.checkitem"
            and o["fields"]["procedure"] == self.AFTER_LANDING
        )

    def test_flight_directors_come_before_weather_radar(self):
        steps = dict((pk, step) for step, pk in self._after_landing())
        self.assertLess(steps[394], steps[395])
        self.assertLess(steps[395], steps[self.WEATHER_RADAR])
        self.assertGreater(steps[394], steps[343])

    def test_trim_air_is_last_before_the_power_transfer(self):
        self.assertEqual(self._after_landing()[-1][1], 396)
        self.assertGreater(_item(396)["step"], _item(self.STAB_TRIM)["step"])

    def test_flight_directors_show_for_every_profile(self):
        for pk in (394, 395):
            self.assertEqual(_item(pk)["attributes"], [])

    def test_trim_air_is_optional(self):
        # Same Optional attribute (4) as the Preflight Trim Air Switch (35).
        self.assertEqual(_item(396)["attributes"], [OPTIONAL])
        self.assertEqual(_item(35)["attributes"], [OPTIONAL])

    def test_each_item_checks_its_switch_is_off(self):
        expected = {
            394: ("PF", "laminar/B738/autopilot/flight_director_pos"),
            395: ("PM", "laminar/B738/autopilot/flight_director_fo_pos"),
            396: ("PM", "laminar/B738/air/trim_air_pos"),
        }
        for pk, (role, dataref) in expected.items():
            item = _item(pk)
            self.assertEqual(item["role"], role)
            self.assertEqual(item["setting"], "Off")
            self.assertTrue(evaluate_rule(item["auto_check_rule"], {dataref: 0}))
            self.assertFalse(evaluate_rule(item["auto_check_rule"], {dataref: 1}))


class TestNoSmokingBeforeStartFlightLeg(SimpleTestCase):
    """Flight Deck Preparation 397: the Zibo only starts the leg with the no smoking sign on (#57)."""

    NO_SMOKING_SIGN = "laminar/B738/toggle_switch/no_smoking_pos"
    START_FLIGHT_LEG = 160

    def test_item_sits_directly_before_start_flight_leg(self):
        no_smoking, start = _item(397), _item(self.START_FLIGHT_LEG)
        self.assertEqual(no_smoking["procedure"], start["procedure"])
        self.assertEqual(no_smoking["step"] + 1, start["step"])

    def test_item_is_the_no_smoking_sign_and_says_why(self):
        item = _item(397)
        self.assertEqual(item["item"], "No Smoking Sign")
        self.assertIn("ground services", item["setting"])

    def test_item_is_optional_like_the_ground_services_it_supports(self):
        self.assertEqual(_item(397)["attributes"], [OPTIONAL])
        self.assertEqual(_item(159)["attributes"], [OPTIONAL])
        self.assertEqual(_item(self.START_FLIGHT_LEG)["attributes"], [OPTIONAL])

    def test_auto_and_on_count_as_done_off_does_not(self):
        rule = _item(397)["auto_check_rule"]
        self.assertFalse(evaluate_rule(rule, {self.NO_SMOKING_SIGN: 0}))
        self.assertTrue(evaluate_rule(rule, {self.NO_SMOKING_SIGN: 1}))
        self.assertTrue(evaluate_rule(rule, {self.NO_SMOKING_SIGN: 2}))


class TestSecuringRules(SimpleTestCase):
    """Securing 372/382: recirc fans and battery read the Zibo switches (#55)."""

    L_RECIRC = "laminar/B738/air/l_recirc_fan_pos"
    R_RECIRC = "laminar/B738/air/r_recirc_fan_pos"
    BATTERY = "laminar/B738/electric/battery_pos"

    def test_recirc_fans_tick_only_when_both_are_off(self):
        rule = _item(372)["auto_check_rule"]
        self.assertTrue(evaluate_rule(rule, {self.L_RECIRC: 0, self.R_RECIRC: 0}))
        self.assertFalse(evaluate_rule(rule, {self.L_RECIRC: 1, self.R_RECIRC: 0}))
        self.assertFalse(evaluate_rule(rule, {self.L_RECIRC: 0, self.R_RECIRC: 1}))

    def test_recirc_rule_uses_the_datarefs_of_the_preflight_item(self):
        found, preflight = [], []
        _paths(_item(372)["auto_check_rule"], found)
        _paths(_item(39)["auto_check_rule"], preflight)
        self.assertEqual(sorted(found), sorted(preflight))

    def test_battery_off_uses_the_same_dataref_as_battery_on(self):
        on, off = _item(145)["auto_check_rule"], _item(382)["auto_check_rule"]
        self.assertEqual(off["dataref"], on["dataref"])
        self.assertEqual(off["dataref"], self.BATTERY)

    def test_battery_off_ticks_only_when_switch_is_off(self):
        rule = _item(382)["auto_check_rule"]
        self.assertTrue(evaluate_rule(rule, {self.BATTERY: 0}))
        self.assertFalse(evaluate_rule(rule, {self.BATTERY: 1}))


class TestLandingSpeedBrakesArmed(SimpleTestCase):
    """Landing Checklist 398: the speed brakes are checked armed before landing (#54)."""

    LANDING_CHECKLIST = 20
    ENGINE_START, LANDING_GEAR, APPROACH_SPEED_BRAKES = 336, 337, 330
    SPEEDBRAKE = "sim/cockpit2/controls/speedbrake_ratio"

    def test_item_sits_between_engine_start_and_landing_gear(self):
        item = _item(398)
        self.assertEqual(item["procedure"], self.LANDING_CHECKLIST)
        self.assertGreater(item["step"], _item(self.ENGINE_START)["step"])
        self.assertLess(item["step"], _item(self.LANDING_GEAR)["step"])

    def test_item_mirrors_the_approach_speed_brakes_item(self):
        item, model = _item(398), _item(self.APPROACH_SPEED_BRAKES)
        for field in ("item", "setting", "action_label", "role", "attributes",
                      "dataref_expression", "auto_check_rule"):
            self.assertEqual(item[field], model[field], field)

    def test_ticks_only_when_armed(self):
        rule = _item(398)["auto_check_rule"]
        self.assertTrue(evaluate_rule(rule, {self.SPEEDBRAKE: -0.5}))
        self.assertFalse(evaluate_rule(rule, {self.SPEEDBRAKE: 0}))


def _procedure(pk):
    return next(
        o["fields"] for o in CONTENT
        if o["model"] == "checklist.procedure" and o["pk"] == pk
    )


class TestDescentProcedureRule(SimpleTestCase):
    """The Descent Procedure opens once, at the first top of descent.

    The one-shot guard is the flightphase_cruise gate. The autobrake used to be a
    second guard, but it hid the procedure whenever the crew armed the autobrake
    before top of descent, so it must not come back."""

    CRUISE = "laminar/b738/fmodpack/flightphase_cruise"
    TD_DIST = "laminar/B738/fms/vnav_td_dist"
    AGL = "sim/flightmodel/position/y_agl"
    LANDED = "laminar/b738/fmodpack/flightphase_landed"
    AUTOBRAKE = "laminar/B738/autobrake/autobrake_pos"

    def setUp(self):
        self.rule = _procedure(11)["show_rule"]
        # Cruise snapshot 42 nm from TOD.
        self.cruise = {
            self.CRUISE: 1, self.TD_DIST: 42, self.AGL: 11000, self.LANDED: 0,
        }

    def test_fires_in_cruise_before_tod(self):
        self.assertTrue(evaluate_rule(self.rule, self.cruise))

    def test_fires_whatever_the_autobrake_selector_says(self):
        # 0 RTO, 1 OFF, 2-5 armed (1 / 2 / 3 / MAX).
        for pos in (0, 1, 2, 3, 4, 5):
            with self.subTest(autobrake_pos=pos):
                state = {**self.cruise, self.AUTOBRAKE: pos}
                self.assertTrue(evaluate_rule(self.rule, state))

    def test_does_not_read_the_autobrake(self):
        found = []
        _paths(self.rule, found)
        self.assertNotIn(self.AUTOBRAKE, found)

    def test_out_of_cruise_does_not_fire(self):
        # Stepped descent: the phase has left cruise.
        state = {**self.cruise, self.CRUISE: 0}
        self.assertFalse(evaluate_rule(self.rule, state))

    def test_tod_too_far_does_not_fire(self):
        state = {**self.cruise, self.TD_DIST: 75}
        self.assertFalse(evaluate_rule(self.rule, state))

    def test_landed_does_not_fire(self):
        state = {**self.cruise, self.LANDED: 1}
        self.assertFalse(evaluate_rule(self.rule, state))


class TestBeforeTakeoffRule(SimpleTestCase):
    """Before Takeoff opens at hold short or while lining up, slowly and on the
    ground. The numbers are content decisions (docs/CORRIDOR_OPERATOR_SPEC.md
    section 4.1); these pin what ships."""

    AGL = "sim/flightmodel/position/y_agl"
    GS = "sim/flightmodel/position/groundspeed"

    def setUp(self):
        self.rule = _procedure(5)["show_rule"]

    def _state(self, along_m, cross_m=0, gs=0.0, agl=0.0):
        # _corridor_state takes north/east and the course is 087 magnetic, true 090,
        # so the runway runs east: east is along, north is across.
        return _corridor_state(cross_m, along_m, **{self.GS: gs, self.AGL: agl})

    def test_fires_lined_up_and_stopped(self):
        self.assertTrue(evaluate_rule(self.rule, self._state(500)))

    def test_opens_300_m_before_the_runway_start(self):
        self.assertTrue(evaluate_rule(self.rule, self._state(-280)))
        self.assertFalse(evaluate_rule(self.rule, self._state(-320)))

    def test_speed_limit_is_7_m_s(self):
        self.assertTrue(evaluate_rule(self.rule, self._state(500, gs=6.9)))
        self.assertFalse(evaluate_rule(self.rule, self._state(500, gs=7.1)))

    def test_does_not_refire_in_the_air(self):
        self.assertFalse(evaluate_rule(self.rule, self._state(500, agl=30)))

    def test_parallel_taxiway_stays_outside(self):
        self.assertFalse(evaluate_rule(self.rule, self._state(500, cross_m=180)))


class TestProcedureCategories(SimpleTestCase):
    """The fixture carries category explicitly: loaddata resets a missing field to
    its default, which would undo the picker grouping (and the idle page's idea of
    which procedures belong to the flow) on every deploy."""

    OUT_OF_FLOW = {"go-around", "cruise-procedure-waypoint-reached"}
    RULE_TRIGGERED_FLOW = {
        "before-takeoff-procedure", "precruise-procedure", "cruise-entry",
        "descent-procedure", "descent-10k", "approach-procedure",
        "after-landing-procedure",
    }

    def _procedures(self):
        return {
            o["fields"]["slug"]: o["fields"]
            for o in CONTENT if o["model"] == "checklist.procedure"
        }

    def test_every_procedure_declares_a_category(self):
        for slug, fields in self._procedures().items():
            self.assertIn("category", fields, slug)

    def test_out_of_flow_procedures_are_situational(self):
        procs = self._procedures()
        for slug in self.OUT_OF_FLOW:
            self.assertEqual(procs[slug]["category"], "situational", slug)

    def test_rule_triggered_flow_procedures_are_normal(self):
        procs = self._procedures()
        for slug in self.RULE_TRIGGERED_FLOW:
            self.assertIsNotNone(procs[slug]["show_rule"], slug)
            self.assertEqual(procs[slug]["category"], "normal", slug)


class TestPrecruiseProcedureTrigger(SimpleTestCase):
    """Precruise belongs to the climb: a descent to a lower altitude must not open it."""

    def _fires(self, vs_fpm, mcp_ft):
        rule = next(
            o["fields"]["show_rule"] for o in CONTENT
            if o["model"] == "checklist.procedure"
            and o["fields"]["slug"] == "precruise-procedure"
        )
        return evaluate_rule(rule, {
            "sim/cockpit2/gauges/indicators/altitude_ft_pilot": 10000,
            "sim/flightmodel/position/vh_ind_fpm": vs_fpm,
            "laminar/B738/autopilot/altitude": mcp_ft,
            "laminar/B738/switch/land_lights_left_pos": 1,
        })

    def test_fires_climbing_and_levelled_off_in_the_climb(self):
        self.assertTrue(self._fires(1500, 36000))
        self.assertTrue(self._fires(0, 10000))

    def test_stays_quiet_in_a_descent_to_a_lower_altitude(self):
        self.assertFalse(self._fires(0, 9000))
        self.assertFalse(self._fires(-800, 9000))


class TestApproachProcedureTrigger(SimpleTestCase):
    """Approach opens on FMC route distance, so an arc counts down like any leg."""

    DIST = "laminar/B738/fms/dist_to_dest"

    def _rule(self):
        return next(
            o["fields"]["show_rule"] for o in CONTENT
            if o["model"] == "checklist.procedure"
            and o["fields"]["slug"] == "approach-procedure"
        )

    def _state(self, **over):
        state = {
            self.DIST: 24.0,
            "sim/flightmodel/position/y_agl": 3000,
            "laminar/b738/fmodpack/flightphase_landed": 0,
        }
        state.update(over)
        return state

    def test_continues_to_the_landing_checklist(self):
        procs = {
            o["fields"]["slug"]: o["fields"]
            for o in CONTENT if o["model"] == "checklist.procedure"
        }
        self.assertTrue(procs["approach-procedure"]["auto_continue"])
        later = [f for f in procs.values()
                 if f["category"] == "normal" and f["step"] > procs["approach-procedure"]["step"]]
        self.assertEqual(min(later, key=lambda f: f["step"])["slug"], "landing-checklist")

    def test_fires_inside_25_nm_while_airborne(self):
        self.assertTrue(evaluate_rule(self._rule(), self._state()))

    def test_waits_outside_25_nm(self):
        self.assertFalse(evaluate_rule(self._rule(), self._state(**{self.DIST: 26.0})))

    def test_zero_distance_means_no_route_not_arrived(self):
        self.assertFalse(evaluate_rule(self._rule(), self._state(**{self.DIST: 0})))

    def test_does_not_fire_on_the_ground(self):
        self.assertFalse(evaluate_rule(
            self._rule(), self._state(**{"sim/flightmodel/position/y_agl": 0})))

    def test_does_not_fire_once_landed(self):
        self.assertFalse(evaluate_rule(
            self._rule(),
            self._state(**{"laminar/b738/fmodpack/flightphase_landed": 1})))

    def test_missing_distance_does_not_fire(self):
        state = self._state()
        del state[self.DIST]
        self.assertFalse(evaluate_rule(self._rule(), state))


def _attribute(pk):
    return next(
        o["fields"] for o in CONTENT
        if o["model"] == "checklist.attribute" and o["pk"] == pk
    )


class TestSimTemperatureDataref(SimpleTestCase):
    """
    The temperature bands and the profile page must read the same dataref.

    The plugin only reports what the server's rules ask for, so if the fixture
    watched one path and views._SIM_TEMP_DATAREF read another, the profile would
    never find the sim temperature and silently fall back to the SimBrief plan.
    """

    def test_the_bands_watch_the_dataref_the_profile_reads(self):
        for pk in (ANTI_ICE_NORMAL, ZERO_TO_TEN):
            paths = []
            _paths(_attribute(pk)["live_rule"], paths)
            self.assertTrue(paths, pk)
            self.assertEqual(set(paths), {_SIM_TEMP_DATAREF}, pk)

    def test_it_is_the_temperature_at_the_aircraft_not_at_sea_level(self):
        # At a field 1,500 ft up the two differ by about 3 degC, the difference
        # between "icing procedures apply" and not.
        self.assertEqual(
            _SIM_TEMP_DATAREF, "sim/weather/aircraft/temperature_ambient_deg_c"
        )

    def test_the_old_sea_level_name_is_gone_from_the_content(self):
        # X-Plane 12.4 logs "has been replaced" for it, and it was the wrong
        # quantity anyway.
        self.assertNotIn("temperature_sealevel_c", FIXTURE.read_text(encoding="utf-8"))

    def test_the_dialog_placeholder_is_named_after_the_dataref(self):
        # Placeholders are the last path segment of a dataref the rule reads.
        name = _SIM_TEMP_DATAREF.rsplit("/", 1)[-1]
        for pk in (ANTI_ICE_NORMAL, ZERO_TO_TEN):
            self.assertIn("{" + name + ":", _attribute(pk)["prompt_message"], pk)


class TestXChecklistExportStaysTokenFree(SimpleTestCase):
    """Tokens live in CheckItem.info only; `setting` is what the export prints."""

    def test_no_setting_contains_a_brace(self):
        offenders = [
            obj["pk"]
            for obj in CONTENT
            if obj["model"] == "checklist.checkitem" and "{" in obj["fields"].get("setting", "")
        ]
        self.assertEqual(offenders, [])


INFO_PKS = {
    45, 46, 53, 136, 165, 166, 170, 171, 172, 174, 177, 188, 189,
    206, 207, 208, 209, 210, 211, 212, 220, 225, 226, 277,
}  # fmt: skip
_BRACES = re.compile(r"\{([^{}]*)\}")


def _check_items():
    return [o for o in CONTENT if o["model"] == "checklist.checkitem"]


class TestFlightDataInfo(SimpleTestCase):
    """Spec PR 3: which items carry flight-plan tokens, and that they are valid."""

    def test_exactly_the_specified_items_have_info(self):
        with_info = {o["pk"] for o in _check_items() if o["fields"].get("info")}
        self.assertEqual(with_info, INFO_PKS)

    def test_every_token_is_in_the_catalogue(self):
        for obj in _check_items():
            for key in _BRACES.findall(obj["fields"].get("info", "")):
                self.assertIn(key, TOKENS, f"pk {obj['pk']}")

    def test_no_unbalanced_braces_in_info(self):
        for obj in _check_items():
            info = obj["fields"].get("info", "")
            self.assertEqual(_BRACES.sub("", info).count("{"), 0, obj["pk"])
            self.assertEqual(_BRACES.sub("", info).count("}"), 0, obj["pk"])

    def test_without_a_plan_every_item_renders_nothing(self):
        for obj in _check_items():
            self.assertEqual(render_info(obj["fields"].get("info", ""), {}), [])

    def test_flaps_no_longer_hardcodes_the_flap_setting(self):
        flaps = _item(220)
        self.assertEqual(flaps["setting"], "As calculated")
        self.assertEqual(flaps["info"], "{ofp.to_flaps}")
