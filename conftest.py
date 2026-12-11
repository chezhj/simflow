"""
Suite-wide guards.

The tests must never reach a real service. They stay safe by mocking
``requests.get`` (SimBrief) or by faking the plugin's HTTP session; a test that
forgets to do so used to pass anyway, because the code under test catches
``requests.RequestException`` and carries on (issue #92). These fixtures make
that mistake fail loudly instead.
"""

from urllib.parse import urlparse

import pytest
import requests

# Loopback only: nothing in the suite talks to another machine.
_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "[::1]"}


@pytest.fixture(autouse=True)
def _no_real_http(request, monkeypatch):
    """Fail any real outbound HTTP request that a test did not mock."""
    real_send = requests.sessions.Session.send

    def guarded_send(self, prepared, **kwargs):
        host = urlparse(prepared.url).hostname or ""
        if host not in _LOCAL_HOSTS:
            raise AssertionError(
                f"{request.node.nodeid} made a real HTTP request to "
                f"{prepared.url}. Mock it (e.g. @patch('checklist.views.SimBrief') "
                "or @patch('requests.get'))."
            )
        return real_send(self, prepared, **kwargs)

    monkeypatch.setattr(requests.sessions.Session, "send", guarded_send)


@pytest.fixture(autouse=True)
def _unroutable_simbrief_url(settings):
    """
    Second safety net: even if the guard above were bypassed, SimBrief lookups go
    to a name that cannot resolve (RFC 6761 ``.invalid``), not the live service
    that settings/dev.py points at.
    """
    settings.SIMBRIEF_URL = "http://simbrief.invalid/api/xml.fetcher.php?userid="
