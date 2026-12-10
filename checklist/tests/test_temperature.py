"""Which temperature each screen shows: the sim's while connected, else the plan's."""

from datetime import datetime, timedelta, timezone

from django.test import SimpleTestCase, TestCase

from checklist.models import FlightSession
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
        if with_plan:
            session["sb_origin"] = "EHAM"
            session["sb_temp"] = "-4°C"
        session.save()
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

    def test_profile_shows_only_sim_without_plan(self):
        self._connect(with_plan=False)
        response = self.client.get("/")
        self.assertContains(response, "5°C")
        self.assertNotContains(response, "(plan)")

    def test_header_shows_sim_with_plan(self):
        self._connect()
        response = self.client.get("/")
        self.assertContains(response, 'data-temp-value>5°C<')
        self.assertContains(response, "Temp<span data-temp-source> (sim)</span>")

    def test_header_falls_back_to_plan(self):
        self._connect(age=60)
        response = self.client.get("/")
        self.assertContains(response, 'data-temp-value>-4°C<')

    def test_header_without_plan_shows_actual(self):
        self._connect(with_plan=False)
        response = self.client.get("/")
        self.assertContains(response, 'data-temp-value>5°C<')
        self.assertNotContains(response, ">Rwy<")

    def test_header_without_plan_or_sim_shows_dash(self):
        response = self.client.get("/")
        self.assertContains(response, 'data-temp-value>—<')

    def test_poll_carries_the_best_temperature(self):
        self._connect()
        data = self.client.get("/api/poll/").json()
        self.assertEqual(data["temperature"], {"best": "5°C", "source": "sim"})

    def test_poll_falls_back_to_plan(self):
        self._connect(age=60)
        data = self.client.get("/api/poll/").json()
        self.assertEqual(data["temperature"], {"best": "-4°C", "source": "simbrief"})
