"""
Live values for the connection bar: definitions, formatting per phase group,
the plugin watch list and the poll's `live` list.
"""

# pylint: disable=missing-class-docstring
# pylint: disable=missing-function-docstring

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from checklist import flight_phase, live_values
from checklist.models import FlightSession, SOP
from checklist.tests.testFactories import SOPFactory

FIXTURE = Path(__file__).resolve().parent.parent / "fixtures" / "checklist_content.json"
CONTENT = json.loads(FIXTURE.read_text(encoding="utf-8"))
_SOP = next(o["fields"] for o in CONTENT if o["model"] == "checklist.sop")
PHASE_DEFS = _SOP["phase_signals"]
LIVE_DEFS = _SOP["live_signals"]

HDG = "laminar/B738/nd/hdg_mag"
WIND_DIR = "sim/cockpit2/gauges/indicators/wind_heading_deg_mag"
WIND_KT = "sim/cockpit2/gauges/indicators/wind_speed_kts"
MACH = "laminar/B738/autopilot/airspeed_mach"
GS = "sim/flightmodel/position/groundspeed"
IAS = "sim/flightmodel/position/indicated_airspeed"
ALT = "sim/cockpit2/gauges/indicators/altitude_ft_pilot"


def by_key(items):
    return {i["key"]: i["value"] for i in items}


class TestDefinitions(SimpleTestCase):
    def test_the_fixture_definitions_are_valid(self):
        self.assertEqual(live_values.validate_live_definitions(LIVE_DEFS), [])

    def test_unknown_signal_is_refused(self):
        errors = live_values.validate_live_definitions({"flaps": {"dataref": "a/b"}})
        self.assertIn("not a known live signal", errors[0])

    def test_needs_a_dataref_and_a_combine_for_several(self):
        self.assertTrue(live_values.validate_live_definitions({"mach": {}}))
        self.assertTrue(
            live_values.validate_live_definitions({"mach": {"datarefs": ["a/b", "a/c"]}})
        )

    def test_a_rule_or_in_is_refused(self):
        self.assertTrue(live_values.validate_live_definitions({"mach": {"rule": {}}}))
        self.assertTrue(
            live_values.validate_live_definitions({"mach": {"dataref": "a/b", "in": [1]}})
        )

    def test_a_dynamic_index_is_refused(self):
        errors = live_values.validate_live_definitions({"mach": {"dataref": "a/b[c/d]"}})
        self.assertIn("fixed [index]", errors[0])

    def test_not_an_object(self):
        self.assertTrue(live_values.validate_live_definitions([]))

    def test_the_watch_list_has_the_paths(self):
        self.assertEqual(set(live_values.watched(LIVE_DEFS)), {HDG, MACH, WIND_DIR, WIND_KT,
                          "sim/weather/aircraft/wind_now_direction_degt",
                          "sim/weather/aircraft/wind_now_speed_msc",
                          "laminar/B738/fms/vnav_idx"})
        # With a snapshot the waypoint name's index dataref and entry join in.
        snap = {"laminar/B738/fms/vnav_idx": 3}
        self.assertIn("laminar/B738/fms/legs[3]", live_values.watched(LIVE_DEFS, snap))


class TestFormatting(SimpleTestCase):
    snap = {
        GS: 10 / flight_phase.MS_TO_KT, IAS: 251.4, ALT: 35012, HDG: 5.2,
        MACH: 0.782, WIND_DIR: 97.4, WIND_KT: 48.2,
    }

    def values(self, group, snap=None):
        return live_values.live_values(group, PHASE_DEFS, LIVE_DEFS, self.snap if snap is None else snap)

    def test_on_the_ground_shows_ground_speed_heading_and_wind(self):
        items = self.values(flight_phase.GROUND)
        self.assertEqual([i["key"] for i in items], ["gs", "hdg", "wind"])
        self.assertEqual(by_key(items), {"gs": "10", "hdg": "005", "wind": "097/48"})

    def test_the_runway_counts_as_ground(self):
        self.assertEqual([i["key"] for i in self.values(flight_phase.RUNWAY)], ["gs", "hdg", "wind"])

    def test_airborne_shows_altitude_ias_mach_and_wind(self):
        items = self.values(flight_phase.AIRBORNE)
        self.assertEqual([i["key"] for i in items], ["alt", "ias", "mach", "wind"])
        self.assertEqual(
            by_key(items), {"alt": "FL350", "ias": "251", "mach": ".78", "wind": "097/48"}
        )

    def test_altitude_reads_as_a_flight_level(self):
        items = self.values(flight_phase.AIRBORNE, {**self.snap, ALT: 9960})
        self.assertEqual(by_key(items)["alt"], "FL100")

    def test_low_mach_is_left_out(self):
        items = self.values(flight_phase.AIRBORNE, {**self.snap, MACH: 0.30})
        self.assertNotIn("mach", by_key(items))

    def test_a_missing_dataref_leaves_the_item_out(self):
        snap = {k: v for k, v in self.snap.items() if k != WIND_KT}
        self.assertNotIn("wind", by_key(self.values(flight_phase.AIRBORNE, snap)))

    def test_heading_wraps_to_three_digits(self):
        items = self.values(flight_phase.GROUND, {**self.snap, HDG: 359.6})
        self.assertEqual(by_key(items)["hdg"], "000")

    def test_nothing_known_gives_an_empty_list(self):
        self.assertEqual(self.values(flight_phase.AIRBORNE, {}), [])

    def test_unknown_group_falls_back_to_the_ground_set(self):
        self.assertEqual([i["key"] for i in self.values(None)], ["gs", "hdg", "wind"])

    def test_no_definitions_gives_an_empty_list(self):
        self.assertEqual(live_values.live_values(flight_phase.AIRBORNE, {}, {}, self.snap), [])


class TestSopAndImport(TestCase):
    def test_a_bad_definition_fails_model_validation(self):
        sop = SOPFactory.build(live_signals={"nope": {"dataref": "a/b"}})
        with self.assertRaises(ValidationError):
            sop.clean()

    def test_import_refuses_a_bad_definition(self):
        data = json.loads(json.dumps(CONTENT))
        next(o for o in data if o["model"] == "checklist.sop")["fields"]["live_signals"] = {
            "mach": {"dataref": "has space"}
        }
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "fixture.json"
            path.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaisesMessage(CommandError, "live_signals"):
                call_command(
                    "checklist_content", "import", f"--fixture={path}", "--noinput", "--dry-run"
                )


POLL_URL = reverse("checklist:api_poll")


class PollBase(TestCase):
    def setUp(self):
        self.sop = SOP.objects.order_by("pk").first() or SOPFactory()
        SOP.objects.filter(pk=self.sop.pk).update(phase_signals=PHASE_DEFS, live_signals=LIVE_DEFS)
        self.session = FlightSession.objects.create()
        session = self.client.session
        session["flight_session_key"] = self.session.session_key
        session.save()

    def seen(self, phase, snap, age=1):
        state = flight_phase.PhaseState(phase=phase, since=1, last_tick=2)
        FlightSession.objects.filter(pk=self.session.pk).update(
            flight_phase_state=state.to_dict(),
            last_datarefs=snap,
            last_plugin_contact=datetime.now(tz=timezone.utc) - timedelta(seconds=age),
        )

    def poll(self):
        return self.client.get(POLL_URL, {"since": 0}).json()

class TestPoll(PollBase):
    def test_empty_without_the_sim(self):
        self.assertEqual(self.poll()["live"], [])

    def test_airborne_values(self):
        self.seen(
            flight_phase.Phase.CRUISE,
            {ALT: 35000, IAS: 250, MACH: 0.78, WIND_DIR: 97, WIND_KT: 48},
        )
        self.assertEqual(
            by_key(self.poll()["live"]),
            {"alt": "FL350", "ias": "250", "mach": ".78", "wind": "097/48"},
        )

    def test_ground_values(self):
        self.seen(flight_phase.Phase.TAXI_OUT, {GS: 5 / flight_phase.MS_TO_KT, HDG: 90, WIND_DIR: 270, WIND_KT: 8})
        self.assertEqual(by_key(self.poll()["live"]), {"gs": "5", "hdg": "090", "wind": "270/8"})

    def test_empty_once_the_plugin_has_gone_quiet(self):
        self.seen(flight_phase.Phase.CRUISE, {ALT: 35000, IAS: 250}, age=3600)
        self.assertEqual(self.poll()["live"], [])


class TestPollPanelDefault(PollBase):
    def test_dep_before_cruise_and_arr_from_cruise(self):
        self.seen(flight_phase.Phase.CLIMB, {})
        self.assertEqual(self.poll()["flight_panel"], {"default": "dep"})
        self.seen(flight_phase.Phase.CRUISE, {})
        self.assertEqual(self.poll()["flight_panel"], {"default": "arr"})

    def test_dep_before_the_sim_is_seen(self):
        self.assertEqual(self.poll()["flight_panel"], {"default": "dep"})


class TestStandWind(SimpleTestCase):
    """On stand the wind comes from the weather at the aircraft (m/s, true)."""

    DIR = "sim/weather/aircraft/wind_now_direction_degt"
    SPEED = "sim/weather/aircraft/wind_now_speed_msc"

    def snap(self):
        return {WIND_DIR: 0, WIND_KT: 0, self.DIR: 290, self.SPEED: 20 / flight_phase.MS_TO_KT}

    def wind(self, phase, snap):
        group = flight_phase.PHASE_INFO[phase].group
        return by_key(live_values.live_values(group, PHASE_DEFS, LIVE_DEFS, snap, phase))["wind"]

    def test_definitions_valid_and_watched(self):
        self.assertEqual(live_values.validate_live_definitions(LIVE_DEFS), [])
        self.assertTrue({self.DIR, self.SPEED} <= set(live_values.watched(LIVE_DEFS)))

    def test_stand_uses_weather_wind(self):
        self.assertEqual(self.wind(flight_phase.Phase.STAND, self.snap()), "290/20")

    def test_other_phases_keep_the_cockpit_indicator(self):
        self.assertEqual(self.wind(flight_phase.Phase.TAXI_OUT, self.snap()), "000/0")

    def test_stand_falls_back_when_weather_wind_is_missing(self):
        snap = {k: v for k, v in self.snap().items() if k != self.SPEED}
        snap[WIND_DIR], snap[WIND_KT] = 97, 8
        self.assertEqual(self.wind(flight_phase.Phase.STAND, snap), "097/8")
