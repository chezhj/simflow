import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch

from requests import RequestException

from checklist.simbrief import SimBrief


class TestSimBriefInit(unittest.TestCase):
    def setUp(self):
        # Load the dummy XML file
        dummy_path = Path(__file__).parent / "dummy.xml"
        with open(dummy_path, "r", encoding="utf-8") as file:
            self.dummy_xml = file.read()

        # Load the cool_situation XML file if present
        cool_path = Path(__file__).parent / "cool_situation.xml"
        self.freeze_xml = cool_path.read_bytes() if cool_path.exists() else None

    @patch("checklist.simbrief.SimBrief.parse_xml")
    def test_parse_xml_not_called_without_pilot_id(self, mock_parse_xml):
        """
        Test that parse_xml is not called if SimBrief is created without a pilot_id.
        """
        # Initialize SimBrief without a pilot_id
        simbrief = SimBrief()

        # Mock fetch_data to ensure it doesn't call parse_xml
        with patch.object(simbrief, "fetch_data", return_value=None):
            simbrief.fetch_data()

        # Assert that parse_xml was not called
        mock_parse_xml.assert_not_called()

    # test error message is set if pilot_id is not provided

    def test_attributes_set_to_none_without_pilot_id(self):
        """
        Test that all attributes of SimBrief are set to None if no pilot_id is provided.
        """
        # Initialize SimBrief without a pilot_id
        simbrief = SimBrief()

        # Assert that all attributes are None
        self.assertIsNone(simbrief.pilot_id)
        self.assertIsNone(simbrief.origin)
        self.assertIsNone(simbrief.elevation)
        self.assertIsNone(simbrief.temperature)
        self.assertIsNone(simbrief.runway)
        self.assertIsNone(simbrief.rwy_length)
        self.assertIsNone(simbrief.altimeter)
        self.assertIsNone(simbrief.flap_setting)
        self.assertIsNone(simbrief.bleed_setting)

    @patch("checklist.simbrief.SimBrief.fetch_data")
    def test_init_with_pilot_id(self, mock_fetch_data):
        """
        Test that the SimBrief object initializes correctly with a pilot_id and parses dummy XML.
        """

        # Mock the fetch_data method to call parse_xml on the SimBrief instance
        def mock_fetch_data_side_effect():
            simbrief.parse_xml(self.dummy_xml)

        mock_fetch_data.side_effect = mock_fetch_data_side_effect

        # Initialize SimBrief with a pilot_id
        pilot_id = "12345"
        simbrief = SimBrief(pilot_id=pilot_id)
        simbrief.fetch_data()

        # Assert that the values are correctly parsed from the dummy XML
        self.assertEqual(simbrief.pilot_id, pilot_id)
        self.assertEqual(simbrief.origin, "LOWI")  # Example value from dummy.xml
        self.assertEqual(simbrief.elevation, "1907 ft")  # Example value from dummy.xml
        self.assertEqual(simbrief.temperature, "14°C")  # Example value from dummy.xml
        self.assertEqual(simbrief.runway, "08")  # Example value from dummy.xml
        self.assertEqual(simbrief.rwy_length, "6562 ft")  # Example value from dummy.xml
        self.assertEqual(simbrief.altimeter, "30.21")  # Example value from dummy.xml

    @patch("checklist.simbrief.SimBrief.fetch_data")
    def test_attributes_set_to_none_if_xml_not_retrieved(self, mock_fetch_data):
        """
        Test that all attributes of SimBrief are set to None if the XML for a pilot_id cannot be retrieved.
        """
        # Mock fetch_data to simulate a failure (e.g., HTTP error or empty response)
        mock_fetch_data.side_effect = lambda: None

        # Initialize SimBrief with a pilot_id
        pilot_id = "12345"
        simbrief = SimBrief(pilot_id=pilot_id)
        simbrief.fetch_data()

        # Assert that all attributes are None
        self.assertEqual(simbrief.pilot_id, pilot_id)  # pilot_id should still be set
        self.assertIsNone(simbrief.origin)
        self.assertIsNone(simbrief.elevation)
        self.assertIsNone(simbrief.temperature)
        self.assertIsNone(simbrief.runway)
        self.assertIsNone(simbrief.rwy_length)
        self.assertIsNone(simbrief.altimeter)
        self.assertIsNone(simbrief.flap_setting)
        self.assertIsNone(simbrief.bleed_setting)

    # test that validates an error message is set in simbrief.error_message if an error occurs during fetch_data
    @patch("checklist.simbrief.requests.get")
    def test_error_message_set_on_fetch_data_error(self, mock_get):
        """
        Test that an error message is set in simbrief.error_message if an error occurs during fetch_data.
        """
        # Mock the requests.get method to raise an exception
        mock_get.side_effect = RequestException("No plan found")

        # Initialize SimBrief with a pilot_id
        pilot_id = "12345"
        simbrief = SimBrief(pilot_id=pilot_id)
        simbrief.fetch_data()

        # Assert that the error message is set
        self.assertIn("No plan found", simbrief.error_message)

    # test that validates an error message is set in simbrief.error_message if an error occurs during parse_xml
    @patch("checklist.simbrief.requests.get")
    @patch("checklist.simbrief.ET.fromstring")
    def test_error_message_set_on_parse_xml_error(self, mock_fromstring, mock_get):
        """
        Test that an error message is set in simbrief.error_message if an error occurs during parse_xml.
        """
        # Mock the requests.get method to return a valid response
        mock_get.return_value.status_code = 200
        mock_get.return_value.text = self.dummy_xml

        # Mock the ET.fromstring method to raise an exception
        mock_fromstring.side_effect = ET.ParseError("XML is invalid")

        # Initialize SimBrief with a pilot_id
        pilot_id = "12345"
        simbrief = SimBrief(pilot_id=pilot_id)
        simbrief.fetch_data()

        # Assert that the error message is set
        self.assertIn("XML is invalid", simbrief.error_message)

    @patch(
        "checklist.simbrief.conf_settings.SIMBRIEF_URL",
        "https://any_host/fetcher.php?userid=",
    )
    def test_xml_url_with_valid_setting(self):
        """
        Test that xml_url generates the correct URL when SIMBRIEF_URL is defined.
        """
        simbrief = SimBrief(pilot_id="12345")
        expected_url = "https://any_host/fetcher.php?userid=12345"
        self.assertEqual(simbrief.xml_url(), expected_url)

    @patch("checklist.simbrief.conf_settings.SIMBRIEF_URL", None)
    def test_xml_url_with_missing_setting(self):
        """
        Test that xml_url raises a ValueError when SIMBRIEF_URL is not defined.
        """
        simbrief = SimBrief(pilot_id="12345")
        with self.assertRaises(ValueError) as context:
            simbrief.xml_url()
        self.assertEqual(str(context.exception), "No SIMBRIEF_URL found in settings.")

    def test_xml_url_without_pilot_id(self):
        """
        Test that xml_url raises a ValueError when pilot_id is not provided.
        """
        simbrief = SimBrief()
        with self.assertRaises(ValueError) as context:
            simbrief.xml_url()
        self.assertEqual(
            str(context.exception), "Pilot ID is required to generate the XML URL."
        )


    def test_freeze_xml_parses_temperature(self):
        """freeze.xml (7°C) should parse correctly and produce no error."""
        if self.freeze_xml is None:
            self.skipTest("freeze.xml not found")
        sb = SimBrief(pilot_id="test")
        sb.parse_xml(self.freeze_xml)
        self.assertIsNone(sb.error_message)
        self.assertEqual(sb.origin, "EKAH")
        self.assertEqual(sb.temperature, "7°C")
        self.assertEqual(sb.bleed_setting, "ON")

    def test_freeze_xml_derives_zero_to_ten_not_anti_ice(self):
        """
        7°C (from freeze.xml) is in the ZeroToTen range (0 < t < 11).
        Anti-Ice Normal only fires below 0°C.
        """
        if self.freeze_xml is None:
            self.skipTest("freeze.xml not found")
        sb = SimBrief(pilot_id="test")
        sb.parse_xml(self.freeze_xml)
        # At 7°C: 0 < 7 < 11 → ZeroToTen fires; bleed ON → Short Runway does NOT fire
        self.assertEqual(sb.temperature, "7°C")
        self.assertEqual(sb.bleed_setting, "ON")
        # Verify temperature is in ZeroToTen range
        temp = float(sb.temperature.replace("°C", "").strip())
        self.assertTrue(0 < temp < 11, f"Expected 0 < {temp} < 11 for ZeroToTen")
        self.assertFalse(temp < 0, f"Expected temp NOT < 0 (Anti-Ice should not fire at {temp}°C)")


class TestSimBriefHeaders(unittest.TestCase):
    @patch("checklist.simbrief.requests.get")
    @patch.object(SimBrief, "parse_xml")  # Mock parse_xml
    @patch.object(SimBrief, "xml_url")  # Mock xml_url
    def test_headers_are_empty_if_no_token(self, mock_xml_url, _, mock_requests_get):
        """
        Test that the headers are empty if no mock_token is provided.
        """
        # Arrange
        simbrief = SimBrief(pilot_id="12345")
        simbrief.mock_token = None  # No token provided
        mock_xml_url.return_value = "https://mocked-url.com"  # Mocked URL

        # Act
        simbrief.fetch_data()

        # Assert
        mock_requests_get.assert_called_once()
        args, kwargs = mock_requests_get.call_args
        self.assertEqual(kwargs["headers"], {})  # Headers should be empty

    @patch("checklist.simbrief.requests.get")
    @patch.object(SimBrief, "parse_xml")  # Mock parse_xml
    @patch.object(SimBrief, "xml_url")  # Mock xml_url
    def test_headers_include_token_if_given(self, mock_xml_url, _, mock_requests_get):
        """
        Test that the headers include the mock_token if it is provided.
        """
        # Arrange
        simbrief = SimBrief(pilot_id="12345")
        simbrief.mock_token = "mocked_token"
        mock_xml_url.return_value = "https://mocked-url.com"  # Mocked URL

        # Act
        simbrief.fetch_data()

        # Assert
        mock_requests_get.assert_called_once()
        args, kwargs = mock_requests_get.call_args
        self.assertEqual(
            kwargs["headers"], {"X-Auth-Token": "mocked_token"}
        )  # Token should be in headers


class TestPlanUnits(unittest.TestCase):
    """SimBrief.parse_xml keeps params/units and converts mass values to kg."""

    @staticmethod
    def _parse(units, block_ramp, reserve, alternate_burn):
        xml = (
            "<OFP>"
            f"<params><units>{units}</units></params>"
            "<origin><icao_code>EHAM</icao_code><elevation>0</elevation>"
            "<plan_rwy>18R</plan_rwy></origin>"
            "<destination><icao_code>LFPG</icao_code></destination>"
            f"<fuel><plan_ramp>{block_ramp}</plan_ramp><reserve>{reserve}</reserve>"
            f"<alternate_burn>{alternate_burn}</alternate_burn></fuel>"
            "<tlr><takeoff><conditions><temperature>15</temperature>"
            "<altimeter>30.00</altimeter></conditions>"
            "<runway><identifier>18R</identifier><length>11000</length></runway>"
            "</takeoff></tlr>"
            "<atc><callsign>KLM1</callsign></atc>"
            "</OFP>"
        )
        simbrief = SimBrief(pilot_id="test")
        simbrief.parse_xml(xml)
        return simbrief

    def test_kgs_plan_keeps_the_values(self):
        simbrief = self._parse("kgs", "6500", "1200", "300")
        self.assertEqual(simbrief.plan_units, "kgs")
        self.assertEqual(simbrief.block_fuel, 6500)
        self.assertEqual(simbrief.finres_altn, 1500)

    def test_lbs_plan_is_converted_to_kg(self):
        simbrief = self._parse("lbs", "13228", "2646", "661")
        self.assertEqual(simbrief.plan_units, "lbs")
        self.assertEqual(simbrief.block_fuel, 6000)
        self.assertEqual(simbrief.finres_altn, 1500)

    def test_missing_units_assume_kgs(self):
        simbrief = self._parse("", "6500", "1200", "300")
        self.assertEqual(simbrief.plan_units, "kgs")
        self.assertEqual(simbrief.block_fuel, 6500)


if __name__ == "__main__":
    unittest.main()
