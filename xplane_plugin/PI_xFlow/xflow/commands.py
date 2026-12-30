"""X-Plane commands the plugin registers."""

from __future__ import annotations

from .xpapi import xp

# (name, description) of each command, in the order they are registered.
CHECK_NEXT = ("xFlow/check_next_item", "xFlow – Check next checklist item")
DUMP_WATCH = ("xFlow/dump_watch", "xFlow – Dump watch list and current dataref values to log")
REPORT_MISS = ("xFlow/report_miss", "xFlow – Report rule miss for the first unchecked checklist item")
REPORT_PROCEDURE = ("xFlow/report_procedure", "xFlow – Report a wrong or missing procedure popup")
NET_PROBE = ("xFlow/net_probe", "xFlow – Time DNS, TCP, TLS and HTTP to the backend")


class CheckCommand:
    """
    Creates and registers a single X-Plane command.
    The callback receives the phase (0=begin, 1=continue, 2=end).
    The handler always returns 1 (pass-through) so other plugins and
    X-Plane itself can still process the same binding.
    """

    def __init__(self, name: str, description: str, callback):
        self._cmd = xp.createCommand(name, description)
        self._handler = self._on_command
        self._callback = callback
        xp.registerCommandHandler(self._cmd, self._handler, 1, 0)

    def _on_command(self, cmd, phase, ref):
        self._callback(phase)
        return 1  # always pass through

    def destroy(self):
        xp.unregisterCommandHandler(self._cmd, self._handler, 1, 0)
