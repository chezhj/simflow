"""Which temperature each screen shows: the sim's while connected, else the plan's."""

from datetime import datetime, timedelta, timezone

from django.test import SimpleTestCase, TestCase

from checklist.models import FlightInfo, FlightSession
from checklist.temperature import (
    SIM_TEMP_DATAREF,
    format_temperature,
    temperature_info,
)


def _session(temp=5, age=0, key=SIM_TEMP_DATAREF):
    return FlightSession.objects.create(
        last_plugin_contact=datetime.now(tz=timezone.utc) - timedelta(seconds=age),
        last_datarefs={key: temp} if temp is not None else {},
    )


class TestFormatTemperature(SimpleTestCase):
    def test_rounds_like_the_plan_string(self):
        self.assertEqual(format_temperature(-2.4), "-2°C")
        self.assertEqual(format_temperature(5.0), "5°C")

    def test_small_negative_is_not_minus_zero(self):
        self.assertEqual(format_temperature(-0.2), "0°C")


class TestTemperatureInfo(TestCase):
    def test_sim_wins_when_connected(self):
        info = temperature_info(_session(5), "-4°C")
        self.assertEqual(
            info, {"plan": "-4°C", "sim": "5°C", "best": "5°C", "source": "sim"}
        )

    def test_plan_used_when_sim_is_stale(self):
        info = temperature_info(_session(5, age=30), "-4°C")
        self.assertEqual(info["sim"], "")
        self.assertEqual((info["best"], info["source"]), ("-4°C", "simbrief"))

    def test_plan_used_when_sim_reports_no_temperature(self):
        info = temperature_info(_session(None), "-4°C")
        self.assertEqual((info["best"], info["source"]), ("-4°C", "simbrief"))

    def test_bool_is_not_a_temperature(self):
        info = temperature_info(_session(True), "")
        self.assertEqual(info["sim"], "")

    def test_sim_only(self):
        info = temperature_info(_session(-1), "")
        self.assertEqual((info["best"], info["source"]), ("-1°C", "sim"))
        self.assertEqual(info["plan"], "")

    def test_nothing_known(self):
        info = temperature_info(None, "")
        self.assertEqual(info, {"plan": "", "sim": "", "best": "", "source": ""})


class TestScreensShowBestTemperature(TestCase):
    def _connect(self, temp=5, with_plan=True, age=0):
        fs = _session(temp, age)
        session = self.client.session
        session["flight_session_key"] = fs.session_key
        session.save()
        if with_plan:
            # The plan belongs to the flight, not to the browser.
            FlightInfo.objects.create(
                flight_session=fs, origin_icao="EHAM", destination_icao="LOWI", oat=-4
            )
        return fs

    def test_profile_shows_plan_and_sim(self):
        self._connect()
        response = self.client.get("/")
        self.assertContains(response, "-4°C")
        self.assertContains(response, "(plan)")
        self.assertContains(response, "5°C")
        self.assertContains(response, "(sim)")

    def test_profile_shows_only_plan_when_sim_is_gone(self):
        self._connect(age=60)
        response = self.client.get("/")
        self.assertContains(response, "-4°C")
        self.assertNotContains(response, "(sim)")

    def test_header_carries_live_values_not_plan_values(self):
        # The bar shows live sim values (live-values.js); plan values such as
        # temperature, runway and flaps live in the profile and the sidebar.
        self._connect()
        response = self.client.get("/")
        self.assertContains(response, 'data-live-values="meta"')
        self.assertNotContains(response, 'class="conn-meta-lbl"')
        self.assertNotContains(response, "conn-meta-val")

    def test_poll_carries_the_best_temperature(self):
        self._connect()
        data = self.client.get("/api/poll/").json()
        self.assertEqual(data["temperature"], {"best": "5°C", "source": "sim"})

    def test_poll_falls_back_to_plan(self):
        self._connect(age=60)
        data = self.client.get("/api/poll/").json()
        self.assertEqual(data["temperature"], {"best": "-4°C", "source": "simbrief"})
