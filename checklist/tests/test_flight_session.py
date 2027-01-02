"""One flight per account across devices, the idle timeout and the end button."""

# pylint: disable=missing-class-docstring
# pylint: disable=missing-function-docstring

from datetime import timedelta

from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from checklist.models import FlightInfo, FlightSession, Procedure
from checklist.tests.testFactories import CheckItemFactory, SOPFactory

User = get_user_model()


def _poll_connected(client):
    """200 when the browser sees a flight, a redirect to setup when it does not."""
    return client.get(reverse("checklist:idle"))


class _Base(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="pilot", password="pw")
        self.profile = self.user.profile
        sop = SOPFactory()
        proc = Procedure.objects.create(title="P", step=1, slug="p1", sop=sop)
        Procedure.objects.create(title="Q", step=2, slug="p2", sop=sop)
        CheckItemFactory(procedure=proc)
        self.flight = FlightSession.objects.create(user_profile=self.profile)

    def _client(self):
        client = Client()
        client.force_login(self.user)
        return client


class TestSharedAcrossDevices(_Base):
    def test_second_device_sees_the_same_flight(self):
        laptop, phone = self._client(), self._client()
        laptop.session["flight_session_key"] = self.flight.session_key
        laptop.session.save()
        # The phone never started anything and has no key in its cookie.
        self.assertEqual(_poll_connected(phone).status_code, 200)

    def test_anonymous_without_key_has_no_flight(self):
        resp = _poll_connected(Client())
        self.assertEqual(resp.status_code, 302)

    def test_anonymous_flight_still_found_through_cookie(self):
        anon = FlightSession.objects.create()
        client = Client()
        session = client.session
        session["flight_session_key"] = anon.session_key
        session.save()
        self.assertEqual(_poll_connected(client).status_code, 200)

    def test_other_users_flight_is_not_visible(self):
        other = User.objects.create_user(username="other", password="pw")
        self.flight.user_profile = other.profile
        self.flight.save()
        self.assertEqual(_poll_connected(self._client()).status_code, 302)

    def test_starting_on_second_device_continues_instead_of_replacing(self):
        phone = self._client()
        phone.post(reverse("checklist:start"), {"action": "start_checklist"})
        self.assertEqual(FlightSession.objects.filter(user_profile=self.profile).count(), 1)
        self.assertTrue(FlightSession.objects.get(pk=self.flight.pk).is_active)


class TestIdleTimeout(_Base):
    def test_idle_flight_ends_on_next_visit(self):
        FlightSession.objects.filter(pk=self.flight.pk).update(
            last_activity=timezone.now() - timedelta(hours=12, minutes=1)
        )
        self.assertEqual(_poll_connected(self._client()).status_code, 302)
        self.assertFalse(FlightSession.objects.get(pk=self.flight.pk).is_active)

    def test_recent_flight_stays(self):
        FlightSession.objects.filter(pk=self.flight.pk).update(
            last_activity=timezone.now() - timedelta(hours=11)
        )
        self.assertEqual(_poll_connected(self._client()).status_code, 200)
        self.assertTrue(FlightSession.objects.get(pk=self.flight.pk).is_active)

    def test_browser_visit_refreshes_activity(self):
        old = timezone.now() - timedelta(hours=3)
        FlightSession.objects.filter(pk=self.flight.pk).update(last_activity=old)
        _poll_connected(self._client())
        self.assertGreater(FlightSession.objects.get(pk=self.flight.pk).last_activity, old)

    def test_touch_is_throttled(self):
        recent = timezone.now() - timedelta(seconds=10)
        FlightSession.objects.filter(pk=self.flight.pk).update(last_activity=recent)
        _poll_connected(self._client())
        self.assertEqual(FlightSession.objects.get(pk=self.flight.pk).last_activity, recent)


class TestPluginAndIdle(_Base):
    def test_plugin_start_does_not_revive_an_idle_flight(self):
        raw = self.profile.set_api_key()
        FlightSession.objects.filter(pk=self.flight.pk).update(
            last_activity=timezone.now() - timedelta(hours=13)
        )
        resp = self.client.get(
            reverse("checklist:api_plugin_session"), HTTP_AUTHORIZATION=f"Bearer {raw}"
        )
        self.assertEqual(resp.status_code, 404)
        self.assertFalse(FlightSession.objects.get(pk=self.flight.pk).is_active)

    def test_plugin_start_stamps_activity(self):
        raw = self.profile.set_api_key()
        old = timezone.now() - timedelta(hours=5)
        FlightSession.objects.filter(pk=self.flight.pk).update(last_activity=old)
        self.client.get(
            reverse("checklist:api_plugin_session"), HTTP_AUTHORIZATION=f"Bearer {raw}"
        )
        self.assertGreater(FlightSession.objects.get(pk=self.flight.pk).last_activity, old)


class TestEndFlight(_Base):
    def test_idle_page_has_end_session_hidden_until_landed(self):
        resp = self._client().get(reverse("checklist:idle"))
        self.assertContains(resp, 'id="end-flight-btn"')
        self.assertContains(resp, "End session")
        # Revealed by flight-phase.js only in taxi in / on block.
        self.assertContains(resp, 'class="idle-end js-hidden"')
        self.assertContains(resp, "data-end-session")

    def test_ending_on_one_device_ends_it_for_all(self):
        laptop, phone = self._client(), self._client()
        laptop.post(reverse("checklist:start"), {"action": "new_flight"})
        self.assertFalse(FlightSession.objects.get(pk=self.flight.pk).is_active)
        self.assertEqual(_poll_connected(phone).status_code, 302)


class TestCrewRolesAcrossDevices(_Base):
    """Crew roles live on the flight; the browser keeps no copy of them."""

    def setUp(self):
        super().setUp()
        self.flight.pilot_role = "PF"
        self.flight.pilot_function = "C"
        self.flight.save()

    def test_second_device_shows_the_crew_roles(self):
        phone = self._client()
        resp = phone.get(reverse("checklist:detail", args=["p1"]))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'id="pilot_role"')
        for key in ("dual_mode", "pilot_role", "captain_role"):
            self.assertNotIn(key, phone.session)

    def test_single_pilot_flight_is_single_pilot_on_the_second_device(self):
        FlightSession.objects.filter(pk=self.flight.pk).update(
            pilot_role="SOLO", pilot_function="BOTH"
        )
        resp = self._client().get(reverse("checklist:detail", args=["p1"]))
        self.assertNotContains(resp, 'id="pilot_role"')

    def test_toggle_is_stored_on_the_flight_and_shown_on_the_other_device(self):
        laptop, phone = self._client(), self._client()
        laptop.post(
            reverse("checklist:update_session_role"),
            {"pilot_role": "PM", "captain_role": "FO"},
        )
        flight = FlightSession.objects.get(pk=self.flight.pk)
        self.assertEqual((flight.pilot_role, flight.pilot_function), ("PM", "FO"))
        self.assertNotIn("pilot_role", laptop.session)
        html = phone.get(reverse("checklist:detail", args=["p1"])).content.decode()
        pilot = html.split('id="pilot_role"')[0].rsplit("<input", 1)[1]
        self.assertIn("checked", pilot + html.split('id="pilot_role"')[1][:40])


class TestPlanComesFromTheFlight(_Base):
    """Route and temperature are read from the flight, not from the browser."""

    def setUp(self):
        super().setUp()
        FlightInfo.objects.create(
            flight_session=self.flight,
            origin_icao="EHAM",
            destination_icao="LOWI",
            oat=-4,
        )

    def test_header_route_on_a_device_that_never_opened_setup(self):
        resp = self._client().get(reverse("checklist:detail", args=["p1"]))
        self.assertContains(resp, "EHAM → LOWI")
        self.assertNotContains(resp, "ORIG → DEST")

    def test_the_browsers_own_plan_is_ignored_during_a_flight(self):
        client = self._client()
        session = client.session
        session["sb_origin"], session["sb_destination"] = "EGLL", "KJFK"
        session.save()
        resp = client.get(reverse("checklist:detail", args=["p1"]))
        self.assertContains(resp, "EHAM → LOWI")
        self.assertNotContains(resp, "EGLL")

    def test_poll_temperature_falls_back_to_the_flights_plan(self):
        data = self._client().get("/api/poll/").json()
        self.assertEqual(data["temperature"], {"best": "-4°C", "source": "simbrief"})

    def test_setup_page_during_a_flight_shows_the_flights_plan(self):
        client = self._client()
        session = client.session
        session["sb_origin"] = "EGLL"
        session.save()
        resp = client.get(reverse("checklist:start"))
        self.assertEqual(resp.context["sb_origin"], "EHAM")
        self.assertEqual(resp.context["sb_destination"], "LOWI")

    def test_no_flight_shows_placeholders(self):
        FlightSession.objects.all().delete()
        resp = self._client().get(reverse("checklist:start"))
        self.assertContains(resp, "ORIG → DEST")


class TestOnlyUseCountsAsActivity(_Base):
    def setUp(self):
        super().setUp()
        self.stale = timezone.now() - timedelta(hours=3)
        FlightSession.objects.filter(pk=self.flight.pk).update(last_activity=self.stale)

    def _activity(self):
        return FlightSession.objects.get(pk=self.flight.pk).last_activity

    def test_poll_does_not_keep_the_flight_alive(self):
        self._client().get("/api/poll/")
        self.assertEqual(self._activity(), self.stale)

    def test_page_view_does(self):
        self._client().get(reverse("checklist:detail", args=["p1"]))
        self.assertGreater(self._activity(), self.stale)

    def test_poll_still_sees_an_expired_flight_as_ended(self):
        FlightSession.objects.filter(pk=self.flight.pk).update(
            last_activity=timezone.now() - timedelta(hours=13)
        )
        data = self._client().get("/api/poll/").json()
        self.assertFalse(data["sim_connected"])
        self.assertFalse(FlightSession.objects.get(pk=self.flight.pk).is_active)


class TestEndedFlightLeavesNoStaleState(_Base):
    """After a flight ended on its own, the browser must not carry its plan."""

    def _seed_browser(self, client):
        session = client.session
        session["flight_session_key"] = self.flight.session_key
        session["sb_origin"] = "EHAM"
        session["sb_destination"] = "LOWI"
        session["sb_derived_attribs"] = [1, 2]
        session["sb_simbrief_id"] = "12345"
        session["dual_mode"] = True
        session["pilot_role"] = "PF"
        session["captain_role"] = "C"
        session.save()

    def _expire(self):
        FlightSession.objects.filter(pk=self.flight.pk).update(
            last_activity=timezone.now() - timedelta(hours=13)
        )

    def test_idle_timeout_clears_the_cached_plan_and_crew_keys(self):
        client = self._client()
        self._seed_browser(client)
        self._expire()
        client.get(reverse("checklist:idle"))
        for key in ("flight_session_key", "sb_origin", "sb_destination",
                    "sb_derived_attribs", "dual_mode", "pilot_role", "captain_role"):
            self.assertNotIn(key, client.session, key)

    def test_the_simbrief_id_is_kept_so_the_plan_can_be_fetched_again(self):
        client = self._client()
        self._seed_browser(client)
        self._expire()
        client.get(reverse("checklist:idle"))
        self.assertEqual(client.session["sb_simbrief_id"], "12345")

    def test_flight_ended_on_another_device_clears_this_device_too(self):
        phone = self._client()
        self._seed_browser(phone)
        laptop = self._client()
        laptop.post(reverse("checklist:start"), {"action": "new_flight"})
        phone.get(reverse("checklist:idle"))
        self.assertNotIn("sb_origin", phone.session)
        self.assertNotIn("flight_session_key", phone.session)

    def test_a_plan_cached_before_any_flight_is_left_alone(self):
        client = self._client()
        FlightSession.objects.all().delete()
        session = client.session
        session["sb_origin"] = "EHAM"
        session.save()
        client.get(reverse("checklist:idle"))
        self.assertEqual(client.session["sb_origin"], "EHAM")

    @patch("checklist.views.SimBrief")
    def test_setup_page_after_expiry_fetches_a_fresh_plan(self, sb_cls):
        sb = sb_cls.return_value
        sb.fetch_data.return_value = True
        sb.origin, sb.destination = "LOWI", "EHAM"
        sb.runway = sb.temperature = sb.flap_setting = sb.bleed_setting = ""
        sb.callsign, sb.block_fuel, sb.finres_altn = "", None, None
        sb.error_message = None
        client = self._client()
        self._seed_browser(client)
        self._expire()
        resp = client.get(reverse("checklist:start"))
        self.assertEqual(resp.status_code, 200)
        sb_cls.assert_called_once_with("12345")
        self.assertEqual(client.session["sb_origin"], "LOWI")


class TestPollReportsAnEndedFlight(_Base):
    def test_poll_says_the_flight_is_active(self):
        data = self._client().get("/api/poll/").json()
        self.assertTrue(data["flight_active"])

    def test_poll_says_the_flight_ended_after_the_timeout(self):
        FlightSession.objects.filter(pk=self.flight.pk).update(
            last_activity=timezone.now() - timedelta(hours=13)
        )
        data = self._client().get("/api/poll/").json()
        self.assertFalse(data["flight_active"])

    def test_poll_says_the_flight_ended_after_end_session(self):
        tab, other = self._client(), self._client()
        other.post(reverse("checklist:start"), {"action": "new_flight"})
        self.assertFalse(tab.get("/api/poll/").json()["flight_active"])
