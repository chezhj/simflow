"""
xFlow plugin internals.

PI_xFlow.py, one folder up, is the entry point XPPython3 loads. It holds the
PythonInterface class and imports from this package with relative imports, so
the folder has to be loaded as a package (PythonPlugins.PI_xFlow.PI_xFlow).

Modules:
  xpapi     the `xp` module, or None outside X-Plane
  config    paths, version, config.ini and the limits derived from it
  errors    one-line descriptions of network errors for the log
  commands  X-Plane command registration
  net       HTTP transport and the worker thread that serialises it (NetMixin)
  session   the server calls: session lookup, state, check-next, report-miss (SessionMixin)
  flightloop  reading the watched datarefs every tick, the session retry timers (FlightLoopMixin)
  probe     the net_probe command: DNS / TCP / TLS / HTTP timings (ProbeMixin)
"""
