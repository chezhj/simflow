"""Tests for the redacted report export (public-repo digest source)."""

# pylint: disable=missing-class-docstring
# pylint: disable=missing-function-docstring

import json
import os
from datetime import datetime, timezone
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from checklist.models import FlightSession, ProcedureReport, RuleMissReport
from checklist.report_export import (
    LEAF_KEYS, redact_miss_report, redact_procedure_report,
)

User = get_user_model()
TOKEN = "t" * 40
WHEN = datetime(2026, 12, 30, 14, 37, 12, tzinfo=timezone.utc)

NEAR = {
    "op": "near", "ref_lat": "a/lat", "ref_lon": "a/lon",
    "ref_lat_val": 52.3, "ref_lon_val": 4.76,
    "ac_lat_val": 51.111111, "ac_lon_val": 5.222222,
    "threshold_m": 500, "dist_m": 120.5, "result": True,
}
LATLON = {"dataref": "sim/flightmodel/position/latitude", "op": "gt",
          "required": 0, "actual": 51.111111, "pass": True}
ALT = {"dataref": "alt", "op": "gt", "required": 9500, "actual": 9800, "pass": True}


class _Base(TestCase):
    def setUp(self):
        user = User.objects.create_user(username="secretpilot", password="pw")
        self.session = FlightSession.objects.create(
            user_profile=user.profile, is_active=True
        )
        self.url = reverse("checklist:api_export_reports")
        patcher = mock.patch.dict(os.environ, {"REPORT_EXPORT_TOKEN": TOKEN})
        patcher.start()
        self.addCleanup(patcher.stop)

    def procedure_report(self):
        return ProcedureReport.objects.create(
            flight_session=self.session, reported_at=WHEN, source="plugin",
            page="precruise", flight_phase="climb", last_popup="precruise",
            popup_history=[{"slug": "precruise", "title": "Pre-cruise",
                            "ts": "2026-12-30T14:37:12+00:00",
                            "conditions": [NEAR, LATLON, ALT]}],
            rules=[{"slug": "precruise", "title": "Pre-cruise", "passes": True,
                    "items_done": 1, "items_total": 4,
                    "conditions": [NEAR, LATLON, ALT], "internal": "x"}],
            sim_last_contact=WHEN, plugin_version="2.2.0",
        )

    def miss_report(self):
        return RuleMissReport.objects.create(
            flight_session=self.session, reported_at=WHEN,
            reported_item_label="Gear up", active_phase="climb",
            rule={"dataref": "alt"}, leaf_evaluations=[NEAR, ALT],
            conditions_total=2, conditions_failing=0, plugin_version="2.2.0",
        )


class TestRedaction(_Base):

    def test_exact_aircraft_coordinates_dropped_distance_kept(self):
        out = json.dumps([
            redact_procedure_report(self.procedure_report()),
            redact_miss_report(self.miss_report()),
        ])
        for secret in ("51.111111", "5.222222", "ac_lat_val", "ac_lon_val"):
            self.assertNotIn(secret, out)

    def test_distance_and_other_values_kept(self):
        out = redact_miss_report(self.miss_report())
        self.assertEqual(out["conditions"][0]["dist_m"], 120.5)
        self.assertEqual(out["conditions"][1]["actual"], 9800)

    def test_no_identifying_fields(self):
        out = json.dumps([
            redact_procedure_report(self.procedure_report()),
            redact_miss_report(self.miss_report()),
        ])
        for secret in ("secretpilot", "session", "sim_last_contact", "internal"):
            self.assertNotIn(secret, out)
        self.assertNotIn(str(self.session.session_key), out)

    def test_times_rounded_to_the_hour(self):
        p = redact_procedure_report(self.procedure_report())
        self.assertEqual(p["reported_hour"], "2026-12-30T14:00:00+00:00")
        self.assertEqual(p["popup_history"][0]["ts"], "2026-12-30T14")

    def test_unknown_leaf_keys_are_dropped(self):
        report = self.miss_report()
        report.leaf_evaluations = [{**ALT, "new_field": "leak"}]
        self.assertNotIn("new_field", json.dumps(redact_miss_report(report)))
        self.assertTrue(set(ALT) <= set(LEAF_KEYS))


class TestEndpoint(_Base):

    def get(self, token=TOKEN, **params):
        headers = {"HTTP_AUTHORIZATION": f"Bearer {token}"} if token else {}
        return self.client.get(self.url, params, **headers)

    def test_wrong_or_missing_token_is_404(self):
        self.assertEqual(self.get(token=None).status_code, 404)
        self.assertEqual(self.get(token="x" * 40).status_code, 404)

    def test_unset_or_short_token_is_404(self):
        with mock.patch.dict(os.environ, {"REPORT_EXPORT_TOKEN": ""}):
            self.assertEqual(self.get(token="").status_code, 404)
        with mock.patch.dict(os.environ, {"REPORT_EXPORT_TOKEN": "short"}):
            self.assertEqual(self.get(token="short").status_code, 404)

    def test_post_without_token_is_404_with_token_405(self):
        self.assertEqual(self.client.post(self.url).status_code, 404)
        r = self.client.post(self.url, HTTP_AUTHORIZATION=f"Bearer {TOKEN}")
        self.assertEqual(r.status_code, 405)

    def test_client_text_is_checked(self):
        report = self.procedure_report()
        report.page = "@everyone [x](http://evil)"
        report.suggested = "precruise"
        report.plugin_version = "1.0 <b>"
        report.save()
        report.rules = [{"slug": "a", "conditions": [{**ALT, "actual": "y" * 500}]}]
        out = redact_procedure_report(report, frozenset({"precruise"}))
        self.assertEqual(out["page"], "")
        self.assertEqual(out["suggested"], "precruise")
        self.assertEqual(out["plugin_version"], "")
        self.assertEqual(len(out["rules"][0]["conditions"][0]["actual"]), 80)

    def test_returns_reports_and_paginates_by_id(self):
        first = self.procedure_report()
        second = self.procedure_report()
        self.miss_report()
        data = self.get().json()
        self.assertEqual([r["id"] for r in data["procedure_reports"]],
                         [first.pk, second.pk])
        self.assertEqual(len(data["miss_reports"]), 1)
        later = self.get(procedure_after=first.pk, miss_after="junk").json()
        self.assertEqual([r["id"] for r in later["procedure_reports"]], [second.pk])
        self.assertEqual(len(later["miss_reports"]), 1)

    def test_not_cached(self):
        self.assertEqual(self.get()["Cache-Control"], "no-store")

    def test_no_queries_scale_with_rows(self):
        for _ in range(3):
            self.procedure_report()
        with self.assertNumQueries(3):
            self.get()
