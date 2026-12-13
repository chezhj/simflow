# pylint: disable=missing-class-docstring
# pylint: disable=missing-function-docstring
"""Flight data chips on the procedure page (spec PR 2)."""

from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from checklist.models import FlightInfo, FlightSession, Procedure
from checklist.tests.testFactories import CheckItemFactory, SOPFactory

CHIP_ITEM = "{ofp.v1} · {ofp.vr} · {ofp.v2}"


@override_settings(DEBUG=False)
class TestChipsOnDetail(TestCase):
    def setUp(self):
        sop = SOPFactory()
        self.proc = Procedure.objects.create(title="P", step=1, slug="p", sop=sop)
        self.item = CheckItemFactory(procedure=self.proc, step=1, info=CHIP_ITEM)
        self.plain = CheckItemFactory(procedure=self.proc, step=2)
        self.session = FlightSession.objects.create(active_phase="p")
        s = self.client.session
        s["flight_session_key"] = self.session.session_key
        s.save()

    def _get(self):
        return self.client.get(reverse("checklist:detail", args=["p"]))

    def _plan(self, ofp):
        FlightInfo.objects.create(flight_session=self.session, ofp=ofp)

    def test_chips_render_with_plan(self):
        self._plan({"ofp.v1": "119", "ofp.vr": "119", "ofp.v2": "130"})
        html = self._get().content.decode()
        self.assertEqual(html.count('class="ci-info"'), 1)
        self.assertIn('data-token="ofp.v1"', html)
        self.assertIn('title="OFP: V2 130"', html)
        self.assertIn("info-chip--ofp", html)

    def test_no_plan_renders_no_info_element(self):
        html = self._get().content.decode()
        self.assertNotIn('class="ci-info"', html)
        self.assertNotIn('class="ci-info"', html)

    def test_flight_info_without_ofp_renders_no_info_element(self):
        self._plan({})
        self.assertNotIn('class="ci-info"', self._get().content.decode())

    def test_segment_without_value_is_dropped(self):
        self._plan({"ofp.v1": "119"})
        html = self._get().content.decode()
        self.assertIn('data-token="ofp.v1"', html)
        self.assertNotIn('data-token="ofp.vr"', html)

    def test_values_are_escaped(self):
        self._plan({"ofp.v1": "<script>alert(1)</script>", "ofp.vr": "1", "ofp.v2": "2"})
        html = self._get().content.decode()
        self.assertNotIn("<script>alert(1)</script>", html)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html)


@override_settings(DEBUG=False)
class TestDetailQueryCount(TestCase):
    def _count(self, n, slug, with_plan):
        sop = SOPFactory()
        proc = Procedure.objects.create(title="P", step=1, slug=slug, sop=sop)
        session = FlightSession.objects.create(active_phase=slug)
        for i in range(n):
            CheckItemFactory(procedure=proc, step=i, info="{ofp.ci}")
        if with_plan:
            FlightInfo.objects.create(flight_session=session, ofp={"ofp.ci": "20"})
        s = self.client.session
        s["flight_session_key"] = session.session_key
        s.save()
        with CaptureQueriesContext(connection) as ctx:
            resp = self.client.get(reverse("checklist:detail", args=[slug]))
        self.assertEqual(resp.status_code, 200)
        return len(ctx.captured_queries)

    def test_cost_does_not_grow_with_procedure_size(self):
        self.assertEqual(
            self._count(3, "small", True), self._count(30, "large", True)
        )

    def test_flight_data_adds_no_query(self):
        # FlightInfo is select_related with the session: the spec allows +1, we pay 0.
        self.assertEqual(
            self._count(5, "with-plan", True), self._count(5, "no-plan", False)
        )
