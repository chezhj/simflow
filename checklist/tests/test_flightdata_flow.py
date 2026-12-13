# pylint: disable=missing-class-docstring
# pylint: disable=missing-function-docstring
"""Plan -> session -> FlightInfo.ofp flow through profile_view."""

from pathlib import Path
from unittest.mock import Mock, patch

from checklist.models import Attribute, FlightInfo, FlightSession
from checklist.simbrief import SimBrief
from checklist.tests.ViewTestCase import ViewTestCase
from checklist.views import profile_view

XML = (Path(__file__).parent / "cool_situation.xml").read_bytes()


def _plan_response():
    response = Mock(content=XML)
    response.raise_for_status.return_value = None
    return response


class TestOfpFlow(ViewTestCase):
    def _post(self, action, session_data=None, **extra):
        data = {"action": action, **extra}
        request = self.create_request_with_session(
            "/", session_data=session_data, request_data=data
        )
        request.user = Mock(is_authenticated=False)
        with patch("checklist.simbrief.requests.get", return_value=_plan_response()):
            response = profile_view(request)
        self.assertEqual(response.status_code, 302)
        return request

    def _get_plan(self, session_data=None):
        return self._post("get_plan", session_data, simbrief_id="12345")

    def _start(self, session_data):
        attr = Attribute.objects.create(title="Optional", order=1)
        return self._post("start_checklist", session_data, attributes=str(attr.id))

    def test_parse_xml_sets_ofp(self):
        sb = SimBrief("1")
        sb.parse_xml(XML)
        self.assertEqual(sb.ofp["ofp.to_flaps"], "5")

    def test_parse_xml_survives_a_failing_extractor(self):
        sb = SimBrief("1")
        with patch("checklist.simbrief.ofp_provider.extract", side_effect=RuntimeError):
            with self.assertLogs("checklist.simbrief", level="ERROR"):
                sb.parse_xml(XML)
        self.assertEqual(sb.ofp, {})
        self.assertEqual(sb.origin, "EKAH")

    def test_get_plan_stores_ofp_in_session(self):
        request = self._get_plan()
        self.assertEqual(request.session["sb_ofp"]["ofp.dest"], "EHAM")

    def test_start_with_a_plan_fills_flight_info(self):
        plan = self._get_plan()
        start = self._start(dict(plan.session.items()))
        session = FlightSession.objects.get(session_key=start.session["flight_session_key"])
        self.assertEqual(session.flight_info.ofp["ofp.v2"], "130")

    def test_start_without_a_plan_creates_no_flight_info(self):
        start = self._start({})
        session = FlightSession.objects.get(session_key=start.session["flight_session_key"])
        self.assertFalse(FlightInfo.objects.filter(flight_session=session).exists())

    def test_get_plan_during_a_session_creates_missing_flight_info(self):
        start = self._start({})
        key = start.session["flight_session_key"]
        self._get_plan({"flight_session_key": key})
        info = FlightInfo.objects.get(flight_session__session_key=key)
        self.assertEqual(info.ofp["ofp.flight_no"], "TRA344")
        self.assertEqual(info.origin_icao, "EKAH")

    def test_get_plan_during_a_session_updates_existing_flight_info(self):
        plan = self._get_plan()
        start = self._start(dict(plan.session.items()))
        key = start.session["flight_session_key"]
        FlightInfo.objects.filter(flight_session__session_key=key).update(ofp={"ofp.ci": "99"})
        self._get_plan({"flight_session_key": key})
        self.assertEqual(FlightInfo.objects.filter(flight_session__session_key=key).count(), 1)
        info = FlightInfo.objects.get(flight_session__session_key=key)
        self.assertEqual(info.ofp["ofp.ci"], "20")

    def test_get_plan_for_another_flight_keeps_the_active_flight_info(self):
        plan = self._get_plan()
        start = self._start(dict(plan.session.items()))
        key = start.session["flight_session_key"]
        FlightInfo.objects.filter(flight_session__session_key=key).update(
            origin_icao="EGLL", destination_icao="LFPG", ofp={"ofp.ci": "99"}
        )
        request = self._get_plan({"flight_session_key": key, "sb_origin": "EGLL"})
        info = FlightInfo.objects.get(flight_session__session_key=key)
        self.assertEqual((info.origin_icao, info.destination_icao), ("EGLL", "LFPG"))
        self.assertEqual(info.ofp, {"ofp.ci": "99"})
        self.assertTrue(request.session["sb_ofp_mismatch"])

    def test_get_plan_with_changed_destination_keeps_the_active_flight_info(self):
        plan = self._get_plan()
        start = self._start(dict(plan.session.items()))
        key = start.session["flight_session_key"]
        FlightInfo.objects.filter(flight_session__session_key=key).update(
            destination_icao="LFPG", ofp={"ofp.ci": "99"}
        )
        self._get_plan({"flight_session_key": key})
        info = FlightInfo.objects.get(flight_session__session_key=key)
        self.assertEqual(info.destination_icao, "LFPG")
        self.assertEqual(info.ofp, {"ofp.ci": "99"})

    def test_profile_auto_fetch_fills_flight_info_of_a_running_flight(self):
        start = self._start({})
        key = start.session["flight_session_key"]
        request = self.create_request_with_session(
            "/",
            session_data={"flight_session_key": key, "sb_simbrief_id": "12345"},
        )
        request.user = Mock(is_authenticated=False)
        with patch("checklist.simbrief.requests.get", return_value=_plan_response()):
            profile_view(request)
        info = FlightInfo.objects.get(flight_session__session_key=key)
        self.assertEqual(info.ofp["ofp.v2"], "130")

    def test_get_plan_without_a_session_touches_no_flight_info(self):
        self._get_plan()
        self.assertEqual(FlightInfo.objects.count(), 0)
