"""
Import the plugin the way XPPython3 does: as a package.

PI_xFlow.py uses relative imports (`from .xflow import config`), so it cannot be
loaded by file path as a top-level module. It is imported here as
`xplane_plugin.PI_xFlow.PI_xFlow`, which is what `PythonPlugins.PI_xFlow.PI_xFlow`
is in X-Plane. Neither `xplane_plugin` nor `PI_xFlow` has an __init__.py: both are
namespace packages, and only `xflow` is a regular one. The repository root has to
be on sys.path (pytest.ini sets `pythonpath = .`).
"""

import importlib
import sys
import types
from unittest.mock import MagicMock

PACKAGE = "xplane_plugin.PI_xFlow"


def load_plugin(xp_stub=None):
    """
    A freshly imported plugin entry module, with `xp_stub` standing in for
    XPPython3's xp (a MagicMock if none is given).

    Every module of the plugin is dropped from sys.modules first: they keep
    module-level state (the `requests` flag, the resolved `xp`), and a test that
    patches that state must not see a previous test's copy.
    """
    xp = xp_stub if xp_stub is not None else MagicMock()
    sys.modules["xp"] = xp
    sys.modules["XPPython3"] = types.ModuleType("XPPython3")
    sys.modules["XPPython3.xp"] = xp
    for name in [n for n in sys.modules if n == PACKAGE or n.startswith(PACKAGE + ".")]:
        del sys.modules[name]
    return importlib.import_module(PACKAGE + ".PI_xFlow")
