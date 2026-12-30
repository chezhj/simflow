"""The depot lists must not depend on the platform that generated them."""
import importlib.util
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "make_plugin_depot", REPO_ROOT / "scripts" / "make_plugin_depot.py"
)
depot = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(depot)


class TestOrder(unittest.TestCase):
    def test_files_are_listed_in_plain_text_order(self):
        # Path sorting on Windows ignores case and would list config.ini.example
        # first; CI on Linux lists PI_xFlow.py first. The text order is the same everywhere.
        names = [f.relative_to(depot.PRODUCT).as_posix() for f in depot.published_files()]
        self.assertEqual(names, sorted(names))
        self.assertLess(names.index("PI_xFlow.py"), names.index("config.ini.example"))


if __name__ == "__main__":
    unittest.main()
