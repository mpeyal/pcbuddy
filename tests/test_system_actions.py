"""Direct commands for the Mac itself, lines of text and code, and clicks on a screen that moves a little."""

import asyncio
import io
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw

from freefall import instant
from freefall.audio.intent import command
from freefall.commands import parse_line
from freefall.safety.gate import MULTILINE_REASON, SafetyGate, is_code, lines_are_text
from freefall.server import dispatch


@pytest.mark.parametrize(
    ("said", "text"),
    [
        ("Turn on dark mode.", "system dark mode"),
        ("switch to dark mode", "system dark mode"),
        ("change the theme to light mode", "system light mode"),
        ("turn off dark mode", "system light mode"),
        ("turn on the Wi-Fi", "system wifi on"),
        ("turn wifi off", "system wifi off"),
        ("restart the pc", "system restart"),
        ("reboot my Mac now", "system restart"),
        ("shut down the computer", "system shut down"),
        ("turn off my laptop", "system shut down"),
        ("put the computer to sleep", "system sleep"),
        ("sleep pc", "system sleep"),
        ("open the wallpaper settings", "system wallpaper settings"),
        ("open Wi-Fi settings", "system wifi settings"),
        ("open lock screen settings", "system lock screen settings"),
    ],
)
def test_said_and_done_without_a_model(said, text):
    assert instant.match(said, platform="macos") == instant.Intent("open", text=text)
    assert command(said)


def test_near_misses_are_left_alone():
    for said in ("restart", "restart the video", "sleep", "turn off the lights", "is dark mode good for the eyes"):
        found = instant.match(said, platform="macos")
        assert found is None or not found.text.startswith("system"), said
    assert instant.match("shut down Safari", platform="macos").text == "system quit Safari"  # the app, not the Mac
    for said in ("go to sleep", "I need to sleep", "I will restart the computer science course", "put the baby to sleep"):
        assert not command(said), said
    assert instant.match("restart the computer", platform="windows") is None


@pytest.fixture(autouse=True)
def on_a_mac(monkeypatch):
    from brain_host import as_brain_host

    as_brain_host(monkeypatch, "macos")


def gate(asked, **kw):
    async def confirm(cmd, verdict):
        asked.append(verdict.reason)
        return False

    async def low(*a, **k):
        return 0.0, 0.0, "test"

    g = SafetyGate(None, live=True, platform="macos", confirm=confirm, **kw)
    g.risk = low
    return g


@pytest.mark.parametrize("confirmations", [True, False])
@pytest.mark.parametrize("name", ["system restart", "System  Shut Down", "system sleep", "system wifi off"])
def test_the_user_is_always_asked_before_the_mac_stops(name, confirmations):
    asked = []
    g = gate(asked)
    g.confirmations = confirmations
    v = asyncio.run(g.check(parse_line(f'open "{name}"', width=9, height=9)))
    assert v.action == "deny" and len(asked) == 1


def test_harmless_ones_run_at_once():
    asked = []
    for name in ("system dark mode", "system wifi on", "system bluetooth settings", "Safari"):
        assert asyncio.run(gate(asked).check(parse_line(f'open "{name}"', width=9, height=9))).action == "allow"
    assert asked == []


CODE = "def add(a, b):\\n    return a + b\\n\\nprint(add(2, 3))"
PROSE = "First line.\\nSecond line."


@pytest.mark.parametrize(
    ("text", "bundle", "asks"),
    [
        (PROSE, "com.microsoft.Word", False),
        (CODE, "com.apple.dt.Xcode", False),
        (CODE, "org.mozilla.firefox", False),  # pasted: nothing is sent
        (PROSE, "org.mozilla.firefox", True),  # a web chat would send the first line
        (CODE, "com.microsoft.VSCode", False),
        (PROSE, "com.microsoft.VSCode", True),  # its terminal would run it
        (CODE, "com.apple.Terminal", True),
        (PROSE, "com.tinyspeck.slackmacgap", True),
        (CODE, None, True),
        ("sudo rm -rf /\\n    x", "com.microsoft.Word", True),
    ],
)
def test_lines_ask_only_where_return_does_something(monkeypatch, text, bundle, asks):
    monkeypatch.setattr(dispatch, "FOCUS_WAIT_S", 0.1)
    asked = []
    g = gate(asked)
    b = object.__new__(dispatch.SessionBrain)
    b.gate, b.task, b.confirmed, b._opened_app = g, "t", [], None
    b.cfg = SimpleNamespace(app_client=True)
    # The line has number 16 and was not sent; the report was read after number 15.
    state = {"frontmost_bundle": bundle, "ax_focus": {"role": "AXTextArea", "after_cmd": "c_000000000015"}}
    s = SimpleNamespace(local=False, ring=SimpleNamespace(newest=lambda: None), state=state, serial=16, sent_cmd_id="c_000000000015")
    b.executor = SimpleNamespace(s=s)
    b._stopping = lambda: False
    b.client_focus = lambda: state["ax_focus"]
    cmd = parse_line(f'type "{text}"', width=9, height=9)

    async def go():
        return await b._finalize(cmd, await g.assess(cmd, None, ""))

    v = asyncio.run(go())
    assert v.action == ("deny" if asks else "allow"), (v, asked)
    if not asks:
        # Allowed for this line only.
        again = parse_line(f'type "{text}"', width=9, height=9)
        assert g.rule_check(again).reason == MULTILINE_REASON


def test_an_old_report_does_not_count():
    b = object.__new__(dispatch.SessionBrain)
    state = {"frontmost_bundle": "com.microsoft.Word", "ax_focus": {"after_cmd": "c_000000000014"}}  # then Terminal was opened
    b.executor = SimpleNamespace(s=SimpleNamespace(state=state, serial=16, sent_cmd_id="c_000000000015"))
    b.client_focus = lambda: state["ax_focus"]
    assert b.front_before_line() is None


def test_code_is_told_from_prose():
    assert is_code("for i in range(3):\n    print(i)") and is_code("int main() {\n}") and is_code("import os\nx = 1")
    assert not is_code("Dear Anna,\nthank you.\nBest") and not is_code("print(1)")
    assert not lines_are_text(parse_line("press return", width=9, height=9), "com.microsoft.word")


def shot(seq, draw=lambda d: None, shade=200, **meta):
    im = Image.new("RGB", (200, 200), (shade, shade, shade))
    d = ImageDraw.Draw(im)
    d.rectangle((60, 80, 140, 120), fill=(40, 90, 200))
    d.text((85, 93), "Save", fill="white")
    draw(d)
    out = io.BytesIO()
    im.save(out, "JPEG", quality=80)
    return SimpleNamespace(seq=seq, t=float(seq), width=200, height=200, jpeg=out.getvalue(), meta={"display": 1, **meta})


def test_a_click_survives_small_changes_and_not_a_different_button():
    click = parse_line("click 100 100", width=200, height=200)
    old = shot(1)
    tinted = shot(5, shade=212)  # a see-through window over something that moves
    elsewhere = shot(5, lambda d: d.rectangle((0, 0, 200, 40), fill="red"))
    other = shot(5, lambda d: (d.rectangle((60, 80, 140, 120), fill=(40, 90, 200)), d.text((80, 93), "Delete all", fill="white")))
    gone = shot(5, lambda d: d.rectangle((60, 80, 140, 120), fill="white"))
    for new in (tinted, elsewhere):
        assert not dispatch.stale(click, old, new, 5.0) and dispatch.checked_seq(click, old, new) == 5
    for new in (other, gone):
        assert dispatch.stale(click, old, new, 5.0) and dispatch.checked_seq(click, old, new) == 1
    assert dispatch.checked_seq(click, old, shot(5, region=[0, 0, 9, 9])) == 1  # another crop: other coordinates
    assert dispatch.checked_seq(parse_line("press return", width=200, height=200), old, tinted) == 1


def test_alarms_timers_and_the_stopwatch_are_commands():
    from freefall.audio.intent import command

    for said in (
        "Set an alarm for 7 am.", "Wake me up at 6:30.", "Turn off the alarm.", "Turn on the 7 am alarm.", "Delete the alarm.",
        "Start the stopwatch.", "Stop the stopwatch.", "Reset the stopwatch.", "Set a timer for 10 minutes.", "Cancel the timer.",
        "Pause the timer.", "Start stopwatch.", "Remind me in ten minutes.", "Can you set an alarm for tomorrow at eight?",
    ):
        assert command(said), said
    for talk in ("I was alarmed by the news.", "The alarm woke me up at six.", "He will wake me up later.", "It reminds me of home.", "Cancel dinner with them."):
        assert command(talk) is None, talk


@pytest.mark.parametrize(
    "said, name",
    [
        ("Set the volume to 40%.", "system volume 40"), ("Volume 25", "system volume 25"), ("set volume to fifty percent", "system volume 50"),
        ("Turn the volume up.", "system volume up"), ("Turn down the volume a little.", "system volume down 6"), ("volume up by 20 percent", "system volume up 20"),
        ("Increase the sound.", "system volume up"), ("Make it louder.", "system volume up"), ("make it a bit quieter", "system volume down 6"),
        ("Full volume.", "system volume 100"), ("Mute.", "system mute"), ("Mute my Mac.", "system mute"), ("Turn off the sound.", "system mute"),
        ("Unmute.", "system unmute"), ("Turn the sound back on.", "system unmute"),
        ("Set brightness to 70 percent.", "system brightness 70"), ("Turn up the brightness.", "system brightness up"), ("Lower the screen brightness by 30.", "system brightness down 30"),
        ("Make the screen brighter.", "system brightness up"), ("Dim the screen a little.", "system brightness down 6"), ("Maximum brightness.", "system brightness 100"),
        ("Can you increase the brightness of my Mac?", "system brightness up"),
    ],
)
def test_sound_and_brightness_are_instant_and_heard(said, name):
    from freefall import instant
    from freefall.audio.intent import command

    found = instant.match(said.rstrip("?"), platform="macos")
    assert found is not None and (found.kind, found.text) == ("open", name)
    assert command(said), said


@pytest.mark.parametrize("said", ["set the volume to 140", "mute the video", "turn up the heat", "set the brightness of this photo to 40", "make it brighter", "turn down the offer", "volume of a cube"])
def test_other_things_are_not_the_macs_sound_or_screen(said):
    from freefall import instant

    found = instant.match(said, platform="macos")
    assert found is None or not found.text.startswith("system")


def test_deleting_an_alarm_asks_and_setting_one_does_not():
    from freefall.safety.gate import system_asks

    assert system_asks("system alarm 07:30 delete") == "deletes the 07:30 alarm" and system_asks("System  alarm delete") == "deletes the alarm"
    assert system_asks("system restart") and not any(map(system_asks, ("system alarm 07:30", "system alarm all off", "system timer cancel", "system volume 40")))
