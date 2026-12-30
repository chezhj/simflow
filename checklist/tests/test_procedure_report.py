"""Tests for procedure popup history and wrong/missing procedure reports."""

# pylint: disable=missing-class-docstring
# pylint: disable=missing-function-docstring

import json

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from checklist import procedure_report
from checklist.models import FlightSession, Procedure, ProcedureReport
from checklist.tests.testFactories import CheckItemFactory, SOPFactory

User = get_user_model()

RULE = {"all": [{"dataref": "alt", "op": "gt", "value": 9500}]}


class _Base(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="pilot", password="pw")
        self.key = self.user.profile.set_api_key()
        self.procedure = Procedure.objects.create(
            title="Pre-cruise", step=1, slug="precruise", sop=SOPFactory(), show_rule=RULE
        )
        CheckItemFactory(procedure=self.procedure, step=1)
        self.session = FlightSession.objects.create(
            user_profile=self.user.profile, is_active=True
        )
        self.client.force_login(self.user)

    def seed(self, datarefs):
        FlightSession.objects.filter(pk=self.session.pk).update(last_datarefs=datarefs)

    def post(self, name, body, **headers):
        return self.client.post(
            reverse(f"checklist:{name}"), data=json.dumps(body),
            content_type="application/json", **headers
        )


class TestPopupHistory(_Base):

    def test_rising_edge_is_remembered_once_with_values(self):
        self.seed({"alt": 9800})
        self.client.get(reverse("checklist:api_poll"))
        self.client.get(reverse("checklist:api_poll"))

        self.session.refresh_from_db()
        self.assertEqual(len(self.session.popup_history), 1)
        entry = self.session.popup_history[0]
        self.assertEqual(entry["slug"], "precruise")
        self.assertEqual(entry["conditions"][0]["actual"], 9800)

    def test_history_is_capped(self):
        history = procedure_report.extend_history(
            list(range(procedure_report.POPUP_HISTORY_SIZE)), ["new"]
        )
        self.assertEqual(len(history), procedure_report.POPUP_HISTORY_SIZE)
        self.assertEqual(history[-1], "new")


class TestReport(_Base):

    def test_web_report_keeps_popup_and_current_rules(self):
        self.seed({"alt": 9800})
        self.client.get(reverse("checklist:api_poll"))
        self.seed({"alt": 9000})

        resp = self.post("api_report_procedure", {"page": "idle"})

        self.assertEqual(resp.status_code, 200)
        report = ProcedureReport.objects.get()
        self.assertEqual((report.source, report.page), ("web", "idle"))
        self.assertEqual(report.last_popup, "precruise")
        rule = report.rules[0]
        self.assertFalse(rule["passes"])
        self.assertEqual((rule["items_done"], rule["items_total"]), (0, 1))
        self.assertEqual(rule["conditions"][0]["actual"], 9000)

    def test_banner_report_stores_the_suggested_procedure(self):
        self.seed({"alt": 9800})
        self.post("api_report_procedure", {"page": "other", "suggested": "precruise"})
        report = ProcedureReport.objects.get()
        self.assertEqual((report.page, report.suggested), ("other", "precruise"))

    def test_missing_dataref_is_marked(self):
        self.seed({})
        self.post("api_report_procedure", {"page": "idle"})
        condition = ProcedureReport.objects.get().rules[0]["conditions"][0]
        self.assertEqual(condition["actual"], "<missing>")

    def test_without_sim_data_is_422(self):
        self.assertEqual(self.post("api_report_procedure", {}).status_code, 422)

    def test_plugin_report(self):
        self.seed({"alt": 9800})
        resp = self.post(
            "api_plugin_report_procedure", {"session_id": self.session.pk},
            HTTP_AUTHORIZATION=f"Bearer {self.key}", HTTP_X_PLUGIN_VERSION="2.2.0",
        )
        self.assertEqual(resp.status_code, 200)
        report = ProcedureReport.objects.get()
        self.assertEqual((report.source, report.page), ("plugin", "idle"))
        self.assertEqual(report.plugin_version, "2.2.0")

    def test_plugin_report_needs_key_and_own_session(self):
        self.seed({})
        body = {"session_id": self.session.pk}
        self.assertEqual(self.post("api_plugin_report_procedure", body).status_code, 401)
        other = User.objects.create_user(username="other", password="pw")
        key = other.profile.set_api_key()
        resp = self.post(
            "api_plugin_report_procedure", body, HTTP_AUTHORIZATION=f"Bearer {key}"
        )
        self.assertEqual(resp.status_code, 404)

    def test_buttons_are_on_the_pages(self):
        for url in (reverse("checklist:idle"),
                    reverse("checklist:detail", args=["precruise"])):
            self.assertContains(self.client.get(url), "data-report-procedure")
