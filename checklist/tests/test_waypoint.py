# pylint: disable=missing-class-docstring
# pylint: disable=missing-function-docstring
"""The next FMC waypoint and its planned fuel: navlog extraction, lookup, poll."""

import json
import xml.etree.ElementTree as ET
from pathlib import Path

from django.test import SimpleTestCase

from checklist import waypoint
from checklist.flightdata.providers import ofp

HERE = Path(__file__).parent
LIVE = {"wp_name": {"dataref": "laminar/B738/fms/legs[laminar/B738/fms/vnav_idx]"}}


def _navlog(name):
    return json.loads(ofp.navlog(ET.parse(HERE / name).getroot()))


class NavlogExtractionTest(SimpleTestCase):
    def test_route_without_toc_and_tod(self):
        navlog = _navlog("cool_situation.xml")
        idents = [ident for ident, _ in navlog["fix"]]
        self.assertEqual(idents[:3], ["GIGUT", "BEBUL", "TOMGU"])
        self.assertEqual(idents[-2:], ["EEL", "EHAM"])
        self.assertNotIn("TOC", idents)
        self.assertNotIn("TOD", idents)
        self.assertEqual(navlog["unit"], "kg")

    def test_fuel_is_planned_on_board(self):
        fixes = dict(_navlog("cool_situation.xml")["fix"])
        self.assertEqual(fixes["BEBUL"], 3625)

    def test_no_navlog_gives_no_key(self):
        self.assertIsNone(ofp.navlog(ET.fromstring("<OFP></OFP>")))

    def test_simbrief_stores_it_beside_the_tokens(self):
        from checklist.simbrief import SimBrief

        sb = SimBrief("1")
        sb.parse_xml((HERE / "cool_situation.xml").read_text(encoding="utf-8"))
        self.assertIn("navlog", sb.ofp)
        self.assertNotIn("navlog", ofp.extract(ET.parse(HERE / "cool_situation.xml").getroot()))


class LookupTest(SimpleTestCase):
    OFP = {"navlog": json.dumps({"unit": "kg", "fix": [["AAA", 5000], ["BBB", 4000], ["AAA", 3000]]})}

    def test_fuel_with_unit(self):
        self.assertEqual(waypoint.planned_fuel(self.OFP, "BBB"), "4000 kg")

    def test_repeated_name_gives_first(self):
        self.assertEqual(waypoint.planned_fuel(self.OFP, "AAA"), "5000 kg")

    def test_unknown_name_or_bad_data(self):
        self.assertIsNone(waypoint.planned_fuel(self.OFP, "ZZZ"))
        self.assertIsNone(waypoint.planned_fuel({}, "AAA"))
        self.assertIsNone(waypoint.planned_fuel({"navlog": "{"}, "AAA"))

    def test_name_from_snapshot_entry_for_index(self):
        snap = {"laminar/B738/fms/vnav_idx": 3, "laminar/B738/fms/legs[3]": "MG813"}
        self.assertEqual(waypoint.waypoint_name(LIVE, snap), "MG813")

    def test_name_unknown_for_a_tick_after_index_change(self):
        snap = {"laminar/B738/fms/vnav_idx": 4, "laminar/B738/fms/legs[3]": "MG813"}
        self.assertIsNone(waypoint.waypoint_name(LIVE, snap))

    def test_no_definition_no_name(self):
        self.assertIsNone(waypoint.waypoint_name({}, {"laminar/B738/fms/vnav_idx": 3}))
