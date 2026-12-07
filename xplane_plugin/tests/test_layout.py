"""
Tests for the folder layout of the plugin: where it finds its version and its
config, what it does on a first run, and how it reacts to a leftover 1.x install.

The plugin is a folder (xplane_plugin/PI_xFlow/) that users copy into
PythonPlugins/, or that the SkunkCrafts Updater keeps current. Everything the
updater must not overwrite (config.ini) lives beside everything it must
(PI_xFlow.py, version.txt, config.ini.example).
"""

import configparser
import pathlib
import re
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from loader import load_plugin

PLUGIN_DIR = pathlib.Path(__file__).resolve().parent.parent / "PI_xFlow"


def _load_module():
    """The plugin entry module, freshly imported, and the xp stand-in it got."""
    xp = MagicMock()
    return load_plugin(xp), xp


class TestShippedFolder(unittest.TestCase):
    """What is in the repository folder is what users and the updater get."""

    def test_the_entry_file_is_named_after_its_folder(self):
        # XPPython3 loads PythonPlugins/<folder>/<folder>.py.
        self.assertTrue((PLUGIN_DIR / "PI_xFlow.py").is_file())

    def test_version_txt_is_a_plain_version(self):
        text = (PLUGIN_DIR / "version.txt").read_text(encoding="utf-8")
        self.assertRegex(text.strip(), r"^\d+\.\d+\.\d+$")

    def test_the_module_reads_its_version_from_version_txt(self):
        module, _ = _load_module()
        expected = (PLUGIN_DIR / "version.txt").read_text(encoding="utf-8").strip()
        self.assertEqual(module.config.PLUGIN_VERSION, expected)

    def test_config_is_read_from_beside_the_entry_file_and_an_example_ships(self):
        """
        The example is the file that ships; config.ini is the user's and is
        gitignored. Were one tracked it would be published, and the next update
        would overwrite the user's api_key.
        """
        module, _ = _load_module()
        self.assertTrue((PLUGIN_DIR / "config.ini.example").is_file())
        self.assertEqual(module.config.CONFIG_PATH, PLUGIN_DIR / "config.ini")

    def test_the_example_config_parses_and_carries_the_placeholder_key(self):
        module, _ = _load_module()
        cfg = configparser.ConfigParser()
        cfg.read(PLUGIN_DIR / "config.ini.example")
        self.assertEqual(cfg.get("xflow", "api_key"), module.config.PLACEHOLDER)
        for key in ("backend_url", "log_level", "poll_interval"):
            self.assertTrue(cfg.has_option("xflow", key), key)


class TestLoadVersion(unittest.TestCase):

    def test_a_missing_version_file_is_unknown_not_a_crash(self):
        module, _ = _load_module()
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(module.config, "PLUGIN_DIR", pathlib.Path(tmp)):
                self.assertEqual(module.config.load_version(), "unknown")

    def test_whitespace_around_the_version_is_ignored(self):
        module, _ = _load_module()
        with tempfile.TemporaryDirectory() as tmp:
            (pathlib.Path(tmp) / "version.txt").write_text(" 9.8.7 \n", encoding="utf-8")
            with patch.object(module.config, "PLUGIN_DIR", pathlib.Path(tmp)):
                self.assertEqual(module.config.load_version(), "9.8.7")

    def test_an_empty_version_file_is_unknown(self):
        module, _ = _load_module()
        with tempfile.TemporaryDirectory() as tmp:
            (pathlib.Path(tmp) / "version.txt").write_text("\n", encoding="utf-8")
            with patch.object(module.config, "PLUGIN_DIR", pathlib.Path(tmp)):
                self.assertEqual(module.config.load_version(), "unknown")

    def test_unknown_is_something_the_server_warns_about_rather_than_blocks(self):
        """The reason the fallback is the string 'unknown' and not '0.0.0'."""
        from checklist.plugin_views import plugin_status_for_version

        self.assertEqual(plugin_status_for_version("unknown"), "warn")


class TestEnsureConfig(unittest.TestCase):

    def setUp(self):
        self.module, _ = _load_module()
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = pathlib.Path(self._tmp.name)
        self.example = self.dir / "config.ini.example"
        self.config = self.dir / "config.ini"
        self.example.write_text("[xflow]\napi_key = from-example\n", encoding="utf-8")

    def test_creates_config_from_the_example_on_first_run(self):
        self.assertTrue(self.module.config.ensure_config(self.config, self.example))
        self.assertEqual(self.config.read_text(encoding="utf-8"), self.example.read_text(encoding="utf-8"))

    def test_never_overwrites_an_existing_config(self):
        self.config.write_text("[xflow]\napi_key = mine\n", encoding="utf-8")
        self.assertFalse(self.module.config.ensure_config(self.config, self.example))
        self.assertIn("mine", self.config.read_text(encoding="utf-8"))

    def test_a_missing_example_is_not_fatal(self):
        self.example.unlink()
        self.assertFalse(self.module.config.ensure_config(self.config, self.example))
        self.assertFalse(self.config.exists())

    def test_an_unwritable_folder_is_not_fatal(self):
        with patch("shutil.copyfile", side_effect=PermissionError):
            self.assertFalse(self.module.config.ensure_config(self.config, self.example))


class TestLegacyInstallWarning(unittest.TestCase):
    """
    A 1.x install left behind next to the new folder is the one way an upgrade
    goes wrong silently: two plugins with the same module name. The plugin that
    does load says so.
    """

    def setUp(self):
        self.module, self.xp = _load_module()
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.plugins = pathlib.Path(self._tmp.name)  # stands in for PythonPlugins/
        self.folder = self.plugins / "PI_xFlow"
        self.folder.mkdir()
        patcher = patch.object(self.module.config, "PLUGIN_DIR", self.folder)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _enable(self, config_created=False):
        with patch("configparser.ConfigParser.read"), patch.object(
            self.module.config, "ensure_config", return_value=config_created
        ):
            plugin = self.module.PythonInterface()
        plugin._log_level = 0
        plugin.XPluginEnable()
        plugin.XPluginDisable()
        return "\n".join(c.args[0] for c in self.xp.log.call_args_list)

    def test_a_clean_install_is_quiet(self):
        self.assertEqual(self.module.config.legacy_install_paths(), [])
        self.assertNotIn("old 1.x install", self._enable())

    def _lines(self, **kwargs):
        self._enable(**kwargs)
        return [c.args[0] for c in self.xp.log.call_args_list if "old 1.x install" in c.args[0]]

    def test_the_old_single_file_is_reported_as_a_name_clash(self):
        (self.plugins / "PI_xFlow.py").write_text("", encoding="utf-8")
        (line,) = self._lines()
        self.assertRegex(line, r"old 1\.x install found at .*PI_xFlow\.py")
        self.assertIn("delete it", line)
        self.assertIn("same name", line)
        # Its settings are in the other leftover, not in this one.
        self.assertNotIn("api_key", line)

    def test_the_old_settings_folder_is_reported_without_claiming_a_clash(self):
        (self.plugins / "xFlow").mkdir()
        (line,) = self._lines()
        self.assertRegex(line, r"old 1\.x install found at .*xFlow")
        self.assertIn("copy api_key from xFlow/config.ini into config.ini if you have not", line)
        self.assertIn("then delete it", line)
        # Nothing loads this folder, so it must not say two plugins may load.
        self.assertNotIn("either one", line)
        self.assertNotIn("same name", line)

    def test_both_leftovers_are_one_warning_that_names_both(self):
        (self.plugins / "PI_xFlow.py").write_text("", encoding="utf-8")
        (self.plugins / "xFlow").mkdir()
        (line,) = self._lines()
        self.assertRegex(line, r"PI_xFlow\.py and .*xFlow")
        self.assertIn("copy api_key", line)
        self.assertIn("delete them", line)
        self.assertIn("same name", line)

    def test_the_leftover_warning_is_a_warning(self):
        (self.plugins / "PI_xFlow.py").write_text("", encoding="utf-8")
        (line,) = self._lines()
        self.assertTrue(line.startswith("[xFlow] [WARNING] "), line)

    def test_nothing_left_over_is_no_warning(self):
        self.assertIsNone(self.module.config.legacy_install_warning())

    def test_a_freshly_created_config_tells_the_user_to_set_the_key(self):
        out = self._enable(config_created=True)
        self.assertIn("created", out)
        self.assertIn("set api_key", out)


if __name__ == "__main__":
    unittest.main()
