# pylint: disable=missing-class-docstring
# pylint: disable=missing-function-docstring
"""Provider tests: SimBrief XML -> display-ready OFP token strings."""

import xml.etree.ElementTree as ET
from pathlib import Path

from django.test import SimpleTestCase

from checklist.flightdata.catalogue import TOKENS
from checklist.flightdata.providers import ofp

HERE = Path(__file__).parent
MINUS = "−"

# Tokens neither fixture can produce, with the reason. The catalogue invariant
# below fails for any ofp.* token that is neither emitted nor listed here.
KNOWN_ABSENT_IN_FIXTURES: dict[str, str] = {
    # Currently empty: the two fixtures together produce all 30 tokens.
    # Add "ofp.<name>": "reason" for a token that no fixture can emit.
}


def _root(name):
    return ET.parse(HERE / name).getroot()


def _extract(xml):
    return ofp.extract(ET.fromstring(xml))


def _plan(general="", origin_extra="", runway="", units="<params><units>kgs</units></params>",
          weights="", fuel="", dest_extra=""):
    """A minimal plan whose planned runway is 10R."""
    return f"""<OFP>
      {units}
      <origin><icao_code>EKAH</icao_code><plan_rwy>10R</plan_rwy>{origin_extra}</origin>
      <destination><icao_code>EHAM</icao_code>{dest_extra}</destination>
      <general>{general}</general>
      <weights>{weights}</weights>
      <fuel>{fuel}</fuel>
      <tlr><takeoff>
        <runway><identifier>10R</identifier>{runway}</runway>
      </takeoff></tlr>
    </OFP>"""


class TestCoolSituation(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.out = ofp.extract(_root("cool_situation.xml"))

    def test_every_token_has_its_display_string(self):
        expected = {
            "ofp.orig": "EKAH",
            "ofp.dest": "EHAM",
            "ofp.altn": "EHEH",
            "ofp.callsign": "TRA4D",
            "ofp.flight_no": "TRA344",
            "ofp.orig_rwy": "10R",
            "ofp.dest_rwy": "06",
            "ofp.orig_rwy_hdg": "096",
            "ofp.orig_ils": "111.90",
            "ofp.orig_elev": "82 ft",
            "ofp.dest_elev": f"{MINUS}11 ft",
            "ofp.orig_trans_alt": "3000",
            "ofp.dest_trans_lvl": "FL040",
            "ofp.crz_alt": "FL370",
            "ofp.ci": "20",
            "ofp.avg_wind": "097/48",
            "ofp.isa_dev": f"{MINUS}3",
            "ofp.zfw": "44.1 t",
            "ofp.payload": "1000 kg",
            "ofp.block_fuel": "4882 kg",
            "ofp.reserve": "847 kg",
            "ofp.finres_altn": "1862 kg",
            "ofp.to_flaps": "5",
            "ofp.to_bleed": "ON",
            "ofp.to_flex": "54 °C",
            "ofp.v1": "119",
            "ofp.vr": "119",
            "ofp.v2": "130",
            "ofp.orig_wind": "000/0",
            "ofp.orig_qnh": "1030 hPa",
            "ofp.orig_metar": "EKAH 021920Z AUTO 00000KT 9999 NCD 07/03 Q1030",
            "ofp.dest_metar": "EHAM 021925Z 08013KT CAVOK 14/03 Q1021 NOSIG",
        }
        self.assertEqual(self.out, expected)


class TestDummy(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.root = _root("dummy.xml")
        cls.out = ofp.extract(cls.root)

    def test_empty_general_block_is_absent_not_blank(self):
        for key in (
            "ofp.crz_alt",
            "ofp.ci",
            "ofp.avg_wind",
            "ofp.isa_dev",
            "ofp.flight_no",
        ):
            self.assertNotIn(key, self.out)

    def test_no_token_is_ever_empty(self):
        self.assertTrue(all(isinstance(v, str) and v for v in self.out.values()))

    def test_values_come_from_the_file(self):
        root = self.root
        self.assertEqual(self.out["ofp.orig"], root.findtext("origin/icao_code"))
        self.assertEqual(self.out["ofp.orig_elev"], f"{root.findtext('origin/elevation')} ft")
        self.assertEqual(self.out["ofp.zfw"], "60.1 t")
        self.assertEqual(self.out["ofp.block_fuel"], "6795 kg")
        self.assertEqual(self.out["ofp.finres_altn"], "2432 kg")

    def test_planned_runway_is_the_one_used(self):
        self.assertEqual(self.out["ofp.to_flaps"], "25")
        self.assertEqual(self.out["ofp.v1"], "131")
        self.assertEqual(self.out["ofp.orig_ils"], "109.70")

    def test_empty_flex_is_absent(self):
        self.assertNotIn("ofp.to_flex", self.out)

    def test_metar_whitespace_is_collapsed(self):
        self.assertEqual(
            self.out["ofp.orig_metar"], "LOWI 201820Z AUTO VRB06KT 9999 NCD 14/M04 Q1023 NOSIG"
        )


def _with_metar(metar):
    from xml.etree.ElementTree import fromstring

    return ofp.extract(fromstring(f"<OFP><origin><metar>{metar}</metar></origin></OFP>"))


class TestDepartureWeather(SimpleTestCase):
    def test_variable_wind_and_hpa(self):
        out = ofp.extract(_root("dummy.xml"))
        self.assertEqual((out["ofp.orig_wind"], out["ofp.orig_qnh"]), ("VRB/6", "1023 hPa"))

    def test_gusts_are_kept(self):
        self.assertEqual(_with_metar("EGLL 1 09708G25KT 9999 Q1005")["ofp.orig_wind"], "097/8G25")

    def test_inhg_altimeter(self):
        self.assertEqual(_with_metar("KJFK 1 27010KT 10SM A2992")["ofp.orig_qnh"], "29.92 inHg")

    def test_a_group_inside_another_word_is_not_a_pressure(self):
        self.assertNotIn("ofp.orig_qnh", _with_metar("XXXX 1 09010KT 9999 RMK QFE1013X"))

    def test_metres_per_second_wind_is_left_out(self):
        out = _with_metar("UUEE 1 09005MPS 9999 Q1010")
        self.assertNotIn("ofp.orig_wind", out)
        self.assertEqual(out["ofp.orig_qnh"], "1010 hPa")

    def test_no_metar_no_tokens(self):
        out = _with_metar("")
        self.assertNotIn("ofp.orig_wind", out)
        self.assertNotIn("ofp.orig_qnh", out)


class TestCatalogueInvariants(SimpleTestCase):
    def _emitted(self):
        emitted = set()
        for name in ("cool_situation.xml", "dummy.xml"):
            emitted |= set(ofp.extract(_root(name)))
        return emitted

    def test_everything_the_provider_emits_is_in_the_catalogue(self):
        self.assertLessEqual(self._emitted(), set(TOKENS))

    def test_every_catalogue_token_is_emitted_or_explained(self):
        ofp_tokens = {k for k, t in TOKENS.items() if t.source == "ofp"}
        self.assertEqual(ofp_tokens - self._emitted() - set(KNOWN_ABSENT_IN_FIXTURES), set())

    def test_keys_match_their_source_prefix(self):
        for key, token in TOKENS.items():
            self.assertEqual(key, token.key)
            self.assertTrue(key.startswith(f"{token.source}."))
            self.assertTrue(token.label)


class TestEdgeCases(SimpleTestCase):
    def test_no_matching_runway_drops_all_runway_tokens(self):
        xml = _plan(runway="<flap_setting>5</flap_setting>").replace(
            "<identifier>10R</identifier>", "<identifier>28L</identifier>"
        )
        out = _extract(xml)
        for key in ("ofp.to_flaps", "ofp.to_bleed", "ofp.to_flex", "ofp.v1", "ofp.vr",
                    "ofp.v2", "ofp.orig_rwy_hdg", "ofp.orig_ils"):
            self.assertNotIn(key, out)
        self.assertEqual(out["ofp.orig_rwy"], "10R")

    def test_no_planned_runway_at_all(self):
        out = _extract("<OFP><origin><icao_code>EKAH</icao_code></origin></OFP>")
        self.assertEqual(out, {"ofp.orig": "EKAH"})

    def test_lbs_units(self):
        out = _extract(
            _plan(
                units="<params><units>lbs</units></params>",
                weights="<est_zfw>98000</est_zfw><payload>2000</payload>",
                fuel="<plan_ramp>10000</plan_ramp><reserve>800</reserve>"
                "<alternate_burn>200</alternate_burn>",
            )
        )
        self.assertEqual(out["ofp.zfw"], "98.0 klb")
        self.assertEqual(out["ofp.payload"], "2000 lb")
        self.assertEqual(out["ofp.block_fuel"], "10000 lb")
        self.assertEqual(out["ofp.reserve"], "800 lb")
        self.assertEqual(out["ofp.finres_altn"], "1000 lb")

    def test_missing_units_assume_kgs(self):
        out = _extract(
            _plan(units="", weights="<est_zfw>44000</est_zfw><payload>10</payload>")
        )
        self.assertEqual(out["ofp.zfw"], "44.0 t")
        self.assertEqual(out["ofp.payload"], "10 kg")

    def test_negative_elevation_uses_the_real_minus_sign(self):
        out = _extract(_plan(dest_extra="<elevation>-11</elevation>"))
        self.assertEqual(out["ofp.dest_elev"], "−11 ft")
        self.assertNotIn("-", out["ofp.dest_elev"])

    def test_isa_signs(self):
        for raw, shown in (("2", "+2"), ("0", "0"), ("-3", f"{MINUS}3")):
            out = _extract(_plan(general=f"<avg_temp_dev>{raw}</avg_temp_dev>"))
            self.assertEqual(out["ofp.isa_dev"], shown)

    def test_malformed_number_drops_only_that_token(self):
        out = _extract(
            _plan(
                general="<costindex>abc</costindex><initial_altitude>35000</initial_altitude>",
                weights="<est_zfw>n/a</est_zfw>",
                runway="<speeds_v1>fast</speeds_v1><speeds_vr>140</speeds_vr>"
                "<flex_temperature>x</flex_temperature><flap_setting>5</flap_setting>",
            )
        )
        for key in ("ofp.ci", "ofp.zfw", "ofp.v1", "ofp.to_flex"):
            self.assertNotIn(key, out)
        self.assertEqual(out["ofp.crz_alt"], "FL350")
        self.assertEqual(out["ofp.vr"], "140")
        self.assertEqual(out["ofp.to_flaps"], "5")

    def test_wind_needs_both_parts_and_pads_direction(self):
        out = _extract(_plan(general="<avg_wind_dir>7</avg_wind_dir><avg_wind_spd>5</avg_wind_spd>"))
        self.assertEqual(out["ofp.avg_wind"], "007/5")
        out = _extract(_plan(general="<avg_wind_dir>7</avg_wind_dir>"))
        self.assertNotIn("ofp.avg_wind", out)

    def test_flight_number_without_airline(self):
        out = _extract(_plan(general="<flight_number>344</flight_number>"))
        self.assertEqual(out["ofp.flight_no"], "344")

    def test_finres_uses_whichever_part_exists(self):
        out = _extract(_plan(fuel="<alternate_burn>300</alternate_burn>"))
        self.assertEqual(out["ofp.finres_altn"], "300 kg")
        self.assertNotIn("ofp.reserve", out)

    def test_garbage_input_never_raises(self):
        self.assertEqual(_extract("<OFP/>"), {})
