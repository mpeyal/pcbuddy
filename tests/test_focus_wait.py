"""A line is checked again with the client's fresh focus before the user is asked."""

import asyncio
from types import SimpleNamespace

import pytest

from freefall.commands import parse_line
from freefall.safety.gate import SafetyGate
from freefall.server import dispatch
from freefall.server.dispatch import SessionBrain


@pytest.mark.parametrize(
    ("line", "focus", "app", "asks"),
    [
        ('type "good morning everyone"', {"role": "AXTextArea"}, "com.apple.TextEdit", False),
        ('type "good morning everyone"', {"role": "AXTextField", "title": "Name"}, None, False),
        ('type "good morning everyone"', {"role": "AXButton", "title": "Delete selected"}, None, True),
        ('type "good morning everyone"', None, None, True),  # no report: ask, as before
        ("press return", {"role": "AXTextArea", "title": "Message"}, "com.tinyspeck.slackmacgap", True),
        ("press return", {"role": "AXButton", "title": "Send"}, None, True),
        ("press return", {"role": "AXTextArea"}, "com.apple.TextEdit", False),
    ],
)
def test_waits_for_the_focus_before_asking(monkeypatch, line, focus, app, asks):
    from brain_host import as_brain_host

    as_brain_host(monkeypatch, "macos")
    monkeypatch.setattr(dispatch, "FOCUS_WAIT_S", 0.2)
    asked = []

    async def confirm(cmd, verdict):
        asked.append(verdict.reason)
        return False

    async def low(*a, **k):
        return 0.0, 0.0, "test"

    async def go():
        gate = SafetyGate(None, live=True, platform="macos", confirm=confirm)
        gate.risk = low
        b = object.__new__(SessionBrain)
        reports = iter([None, None])  # the report comes a little later
        b.gate, b.task, b.confirmed, b._opened_app = gate, "t", [], None
        b.cfg = SimpleNamespace(app_client=True)
        b.executor = SimpleNamespace(s=SimpleNamespace(local=False, ring=SimpleNamespace(newest=lambda: None)))
        b._stopping = lambda: False
        b.client_focus = lambda: next(reports, focus)

        async def front():
            return app

        b.front_bundle = front
        cmd = parse_line(line, width=100, height=100)
        first = await gate.assess(cmd, None, "")
        assert first.reason == "the focused element is unknown"
        return await b._finalize(cmd, first)

    verdict = asyncio.run(go())
    assert bool(asked) is asks and verdict.action == ("deny" if asks else "allow")
