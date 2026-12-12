# pylint: disable=missing-class-docstring
# pylint: disable=missing-function-docstring
"""Renderer and resolver tests for check-item flight data."""

from django.test import SimpleTestCase, TestCase

from checklist.flightdata import render, resolve
from checklist.flightdata.catalogue import TOKENS
from checklist.flightdata.render import Part, render_info
from checklist.flightdata.resolve import Value, values_for
from checklist.models import FlightInfo, FlightSession


def _value(key, text):
    token = TOKENS[key]
    return Value(text=text, source=token.source, label=token.label)


VALUES = {
    "ofp.v1": _value("ofp.v1", "119"),
    "ofp.vr": _value("ofp.vr", "120"),
    "ofp.v2": _value("ofp.v2", "130"),
    "ofp.orig_rwy": _value("ofp.orig_rwy", "10R"),
}


class TestRenderInfo(SimpleTestCase):
    def test_all_resolved(self):
        segments = render_info("{ofp.v1} · {ofp.vr} · {ofp.v2}", VALUES)
        self.assertEqual(len(segments), 3)
        self.assertEqual(
            segments[0], [Part(chip=VALUES["ofp.v1"], token="ofp.v1")]
        )

    def test_segment_with_a_missing_value_is_dropped_others_stay(self):
        segments = render_info("{ofp.orig_rwy} · {ofp.orig_rwy_hdg}", VALUES)
        self.assertEqual([[p.token for p in s] for s in segments], [["ofp.orig_rwy"]])

    def test_nothing_resolved_gives_empty_list(self):
        self.assertEqual(render_info("{ofp.v1} · {ofp.v2}", {}), [])

    def test_unknown_token_drops_its_segment(self):
        segments = render_info("{ofp.nope} · {ofp.v1}", VALUES)
        self.assertEqual(len(segments), 1)
        self.assertEqual(segments[0][0].token, "ofp.v1")

    def test_a_segment_is_all_or_nothing(self):
        self.assertEqual(render_info("{ofp.v1}/{ofp.nope}", VALUES), [])

    def test_empty_template(self):
        self.assertEqual(render_info("", VALUES), [])

    def test_none_and_non_string_do_not_raise(self):
        self.assertEqual(render_info(None, VALUES), [])
        self.assertEqual(render_info(42, VALUES), [])

    def test_literal_only_text_is_kept(self):
        self.assertEqual(render_info("As calculated", {}), [[Part(text="As calculated")]])

    def test_literal_text_around_a_token(self):
        segments = render_info("Rwy {ofp.orig_rwy} set", VALUES)
        self.assertEqual(
            segments,
            [[Part(text="Rwy "), Part(chip=VALUES["ofp.orig_rwy"], token="ofp.orig_rwy"), Part(text=" set")]],
        )

    def test_malformed_braces_are_literal(self):
        for template in ("{ofp.v1", "ofp.v1}", "{ofp.}", "{OFP.v1}", "{}"):
            parts = [p for s in render_info(template, VALUES) for p in s]
            self.assertEqual("".join(p.text for p in parts), template)
            self.assertTrue(all(p.chip is None for p in parts), template)

    def test_empty_segments_are_ignored(self):
        segments = render_info(" ·  · {ofp.v1} ·  ", VALUES)
        self.assertEqual(len(segments), 1)

    def test_regex_is_compiled_once_at_module_level(self):
        self.assertTrue(hasattr(render._TOKEN, "finditer"))  # pylint: disable=protected-access


class TestValuesFor(TestCase):
    def test_no_flight_info_gives_empty(self):
        self.assertEqual(values_for(FlightSession.objects.create()), {})

    def test_values_carry_label_and_source(self):
        fs = FlightSession.objects.create()
        FlightInfo.objects.create(flight_session=fs, ofp={"ofp.to_flaps": "5"})
        fs = FlightSession.objects.get(pk=fs.pk)
        self.assertEqual(
            values_for(fs),
            {"ofp.to_flaps": Value(text="5", source="ofp", label="FLAPS")},
        )

    def test_unknown_and_blank_entries_are_dropped(self):
        fs = FlightSession.objects.create()
        FlightInfo.objects.create(
            flight_session=fs,
            ofp={"ofp.renamed_long_ago": "x", "ofp.ci": "", "ofp.dest": "EHAM", "ofp.orig": 5},
        )
        self.assertEqual(list(values_for(FlightSession.objects.get(pk=fs.pk))), ["ofp.dest"])

    def test_at_most_one_query(self):
        fs = FlightSession.objects.create()
        FlightInfo.objects.create(flight_session=fs, ofp={"ofp.ci": "20"})
        fs = FlightSession.objects.get(pk=fs.pk)
        with self.assertNumQueries(1):
            values_for(fs)

    def test_resolve_module_exposes_value(self):
        self.assertIs(resolve.Value, Value)
