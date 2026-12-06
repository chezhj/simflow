"""
The X-Plane API, resolved once.

Every module takes `xp` from here, so a test only has to put a stand-in
XPPython3 in sys.modules before importing the plugin. Outside X-Plane (tests,
tools) the import fails and `xp` is None.
"""

try:
    from XPPython3 import xp
except ImportError:
    xp = None
    print("xp module not found")
