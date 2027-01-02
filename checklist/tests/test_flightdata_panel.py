# pylint: disable=missing-class-docstring
# pylint: disable=missing-function-docstring
"""Sidebar flight data panel (spec PR 4, §4.6)."""

from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from checklist import flight_phase
from checklist.flightdata.catalogue import PANEL_FIELDS, TOKENS
from checklist.flightdata.panel import default_side, flight_panel
from checklist.models import Attribute, FlightInfo, FlightSession, Procedure
from checklist.tests.testFactories import CheckItemFactory, SOPFactory

OFP = {
    "ofp.orig": "EHAM", "ofp.orig_rwy": "18R", "ofp.to_flaps": "5",
    "ofp.v1": "139", "ofp.vr": "141", "ofp.v2": "145",
    "ofp.orig_trans_alt": "5000", "ofp.crz_alt": "FL360",
    "ofp.dest": "EGLL", "ofp.dest_rwy": "27L", "ofp.dest_elev": "83 ft",
    "ofp.dest_trans_lvl": "FL070", "ofp.altn": "EGKK", "ofp.finres_altn": "3200",
}


def _temp(best="", source=""):
    return {"best": best, "source": source}


class TestCatalogue(TestCase):
    def test_panel_tokens_exist(self):
        for fields in PANEL_FIELDS.values():
            for field in fields:
                for token in field.tokens:
                    self.assertIn(token, TOKENS)


class TestPanelContext(TestCase):
    def _session(self, ofp=None, phase=None):
        session = FlightSession.objects.create(active_phase="p")
        if ofp is not None:
            FlightInfo.objects.create(flight_session=session, ofp=ofp)
        if phase:
            state = flight_phase.PhaseState(phase=phase, last_tick=1.0)
            session.flight_phase_state = state.to_dict()
            session.save()
        return FlightSession.objects.select_related("flight_info").get(pk=session.pk)

    def _cells(self, panel, side):
        return {c["label"]: c["text"] for s in panel["sides"] if s["key"] == side for c in s["cells"]}

    def test_values_and_vspeeds_in_one_cell(self):
        panel = flight_panel(self._session(OFP), _temp("12°C", "simbrief"))
        dep = self._cells(panel, "dep")
        self.assertEqual(dep["Origin"], "EHAM")
        self.assertEqual(dep["V1 / VR / V2"], "139 / 141 / 145")
        self.assertEqual(dep["Temp"], "12°C")
        self.assertEqual(self._cells(panel, "arr")["Dest"], "EGLL")

    def test_departure_leads_with_the_weather_for_setup(self):
        panel = flight_panel(
            self._session({"ofp.orig_elev": "13 ft", "ofp.orig_qnh": "1030 hPa", "ofp.orig_wind": "097/8"}),
            _temp("12°C", "sim"),
        )
        dep = self._cells(panel, "dep")
        self.assertEqual((dep["Elevation"], dep["QNH"], dep["Wind (METAR)"]), ("13 ft", "1030 hPa", "097/8"))
        self.assertNotIn("Final res", dep)
        self.assertIn("Final res", self._cells(panel, "arr"))

    def test_missing_values_show_dash_and_keep_place(self):
        panel = flight_panel(self._session(), _temp())
        for side in panel["sides"]:
            self.assertEqual(len(side["cells"]), len(PANEL_FIELDS[side["key"]]))
            self.assertTrue(all(c["text"] == "—" for c in side["cells"]))

    def test_partial_vspeeds(self):
        panel = flight_panel(self._session({"ofp.v1": "139"}), _temp())
        self.assertEqual(self._cells(panel, "dep")["V1 / VR / V2"], "139 / — / —")

    def test_default_side_follows_phase(self):
        self.assertEqual(default_side(self._session()), "dep")
        self.assertEqual(default_side(self._session(phase=flight_phase.Phase.CLIMB)), "dep")
        self.assertEqual(default_side(self._session(phase=flight_phase.Phase.CRUISE)), "arr")
        self.assertEqual(default_side(self._session(phase=flight_phase.Phase.TAXI_IN)), "arr")

    def test_no_source_tabs_with_one_source(self):
        self.assertFalse(flight_panel(self._session(OFP), _temp())["show_source_tabs"])


@override_settings(DEBUG=False)
class TestPanelPages(TestCase):
    def setUp(self):
        sop = SOPFactory()
        proc = Procedure.objects.create(title="P", step=1, slug="p", sop=sop)
        CheckItemFactory(procedure=proc, step=1)
        self.session = FlightSession.objects.create(active_phase="p")
        FlightInfo.objects.create(
            flight_session=self.session, origin_icao="EHAM", oat=-4, ofp=OFP
        )
        s = self.client.session
        s["flight_session_key"] = self.session.session_key
        s["sb_origin"] = "STALE"  # the browser's own plan must not be shown
        s["sb_temp"] = "+30°C"
        s.save()

    def _panel_html(self, name, *args):
        html = self.client.get(reverse(name, args=args)).content.decode()
        self.assertIn("data-flight-panel", html)
        return html

    def test_detail_and_idle_render_panel_from_resolver(self):
        for name, args in (("checklist:detail", ("p",)), ("checklist:idle", ())):
            html = self._panel_html(name, *args)
            self.assertIn("EHAM", html)
            self.assertIn("139 / 141 / 145", html)
            self.assertIn('data-token="ofp.v1 ofp.vr ofp.v2"', html)
            self.assertIn("data-temp-value", html)
            self.assertIn("-4°C", html)
            panel = html.split("data-flight-panel")[1].split("proc-sidebar-list")[0]
            self.assertNotIn("STALE", panel)

    def test_toggle_buttons_and_default_state(self):
        html = self._panel_html("checklist:detail", "p")
        self.assertIn('data-fdp-side="dep"', html)
        self.assertIn('aria-pressed="true"', html)
        self.assertEqual(html.count('class="fdp-grid js-hidden"'), 1)

    def test_query_count_independent_of_plan(self):
        def count(plan):
            session = FlightSession.objects.create(active_phase="p")
            if plan:
                FlightInfo.objects.create(flight_session=session, ofp=OFP)
            s = self.client.session
            s["flight_session_key"] = session.session_key
            s.save()
            with CaptureQueriesContext(connection) as ctx:
                self.client.get(reverse("checklist:idle"))
            return len(ctx.captured_queries)

        self.assertEqual(count(True), count(False))


class TestTemperatureBandFollowsDisplayedValue(TestCase):
    """The band is judged on the whole degrees the screens show."""

    def test_10_6_reads_11_and_gets_no_zero_to_ten_band(self):
        from checklist.views import _derive_temp_attrib_ids

        zero_to_ten = Attribute.objects.create(title="ZeroToTen", order=1)
        self.assertEqual(_derive_temp_attrib_ids(10.4), {zero_to_ten.id})
        self.assertEqual(_derive_temp_attrib_ids(10.6), set())
