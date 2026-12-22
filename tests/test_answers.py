"""Answers by voice to a question on screen, websites by name, and Firefox's address bar."""

import asyncio
import time

import pytest
from test_handsfree import Session

from freefall import instant, sites
from freefall.audio import handsfree
from freefall.audio.answers import almost, answer
from freefall.audio.handsfree import HandsFree
from freefall.audio.intent import command
from freefall.commands import parse_line
from freefall.safety.gate import Verdict, return_may_send, search_or_address_field, system_asks, user_said_quit
from freefall.server.dispatch import harmless_return, plain_question

RETURN = 'press return (the focused element is field "City", where Return may send)'
DELETE = 'open "system alarm 07:30 delete" deletes the 07:30 alarm'


@pytest.mark.parametrize(
    ("words", "what", "light", "want"),
    [
        ("Yes.", RETURN, False, True),
        ("Yes, press it.", RETURN, False, True),
        ("press it", RETURN, False, True),
        ("Press enter", RETURN, False, True),
        ("press the enter key now", RETURN, False, True),
        ("hit enter please", RETURN, False, True),
        ("Yes, yes, go ahead", RETURN, False, True),
        ("yes you can", RETURN, False, True),
        ("I confirm, yes", RETURN, False, True),
        ("do it", DELETE, False, True),
        ("Delete it.", DELETE, False, True),
        ("yes, delete that alarm", DELETE, False, True),
        ("restart the computer", 'open "system restart" restarts this Mac', False, True),
        ("close it", "press cmd+w quits or closes: cmd+w", False, True),
        ("turn it off", 'open "system wifi off" turns Wi-Fi off', False, True),
        # casual words only where little can go wrong
        ("Okay.", RETURN, True, True),
        ("Yeah, sure", RETURN, True, True),
        ("that's fine", RETURN, True, True),
        ("Okay.", DELETE, False, None),
        ("Yeah", DELETE, False, None),
        ("okay yes", DELETE, False, True),
        ("thank you", RETURN, True, None),
        ("please", RETURN, True, None),
        # not an answer
        ("yes I had lunch", RETURN, True, None),
        ("delete it", RETURN, True, None),
        ("turn it on", 'open "system wifi off" turns Wi-Fi off', False, None),
        ("open Safari", RETURN, True, None),
        ("I will press it later", RETURN, True, None),
        ("", RETURN, True, None),
        ("don't worry about it", RETURN, True, None),
        # no
        ("No.", RETURN, False, False),
        ("no no", RETURN, False, False),
        ("nope", RETURN, False, False),
        ("don't press it", RETURN, False, False),
        ("no, don't do that", RETURN, False, False),
        ("Cancel it.", RETURN, False, False),
        ("never mind", RETURN, False, False),
        ("not now", RETURN, False, False),
        ("do not delete it", DELETE, False, False),
    ],
)
def test_answers(words, what, light, want):
    assert answer(words, what, light) is want


def test_a_casual_yes_is_known_as_one():
    assert almost("Okay!") and almost("yeah sure") and not almost("open Safari") and not almost("")


def hear(tmp_path, text, about, asked=5.0, others=False):
    s, sounds = Session(tmp_path, busy=True), []
    handsfree.turn(s.cfg, True)
    hf = HandsFree(s, sound=sounds.append, others=lambda: "")
    hf.awake, hf.others_heard = True, others
    now = time.monotonic()
    s.asking, s.asking_about = ("k", now - asked), about
    asyncio.run(hf.said(text, now))
    return s


def test_press_it_answers_the_question(tmp_path):
    s = hear(tmp_path, "Press it.", (RETURN, True))
    assert s.answers == [("k", True)] and s.done == []


def test_a_new_command_drops_the_question_and_runs(tmp_path):
    s = hear(tmp_path, "Open Safari.", (RETURN, True))
    assert s.done == ["STOP", "Open Safari."] and s.answers == []


def test_a_casual_yes_to_a_big_question_is_told_what_to_say(tmp_path):
    s = hear(tmp_path, "Okay.", (DELETE, False))
    assert s.answers == [] and s.done == [("say", "Please say yes or no.")]


def test_a_video_answers_nothing(tmp_path):
    s = hear(tmp_path, "Yes.", (RETURN, True), others="other")
    assert s.answers == [] and s.done == []


def test_the_card_says_how_to_answer(tmp_path):
    s, playing = Session(tmp_path), [""]
    hf = HandsFree(s, sound=lambda _: None, others=lambda: playing[0])
    assert s.ask_hint() == ""  # hands-free is off
    handsfree.turn(s.cfg, True)
    assert "Hey Buddy" in s.ask_hint()  # asleep
    hf.awake = True
    assert s.ask_hint() == "Say “yes” or “no”"
    playing[0] = "other"
    assert "Hey Buddy" in s.ask_hint()


def test_a_question_at_the_end_of_a_task_takes_the_next_words(tmp_path):
    s = Session(tmp_path)
    handsfree.turn(s.cfg, True)
    hf = HandsFree(s, sound=lambda _: None)
    hf.awake = True

    async def go():
        await s.on_finish("done", "Which one do you want?", False, False)
        assert s.done == [("say", "Which one do you want?")]
        await hf.said("The blue one.", time.monotonic())

    asyncio.run(go())
    assert s.done[-1] == "The blue one."


def one(line):
    return parse_line(line)


@pytest.mark.parametrize(
    ("line", "what", "reason", "want", "light"),
    [
        ("press return", ' (the focused element is field "City", where Return may send)', 'the focused element is field "City", where Return may send', "Press Enter in “City”?", True),
        ("press return", ' (the focused element is textarea "Message Anna", where Return may send)', 'the focused element is textarea "Message Anna", where Return may send', "Press Enter in “Message Anna”?", False),
        ("press return", " (the focused element is textarea, where Return may send)", "the focused element is textarea, where Return may send", "Press Enter in this box?", False),
        ("press return", " (the focused element is unknown)", "the focused element is unknown", "Press Enter? I can't see what it will do", False),
        ('open "system restart"', "", "restarts this Mac", "Okay? This restarts this Mac", False),
        ("press cmd+w", "", "quits or closes: cmd+w", "Press Cmd+W? It quits or closes this window", False),
    ],
)
def test_the_question_is_in_plain_words(line, what, reason, want, light):
    cmd = one(line)
    assert plain_question(cmd, cmd.raw + what, reason) == want
    assert harmless_return(cmd, Verdict("confirm", reason)) is light


# ---------------------------------------------------------------- websites


@pytest.mark.parametrize(
    ("said", "link"),
    [
        ("Open YouTube.", "https://www.youtube.com"),
        ("open you tube", "https://www.youtube.com"),
        ("Go to YouTube", "https://www.youtube.com"),
        ("open the YouTube website", "https://www.youtube.com"),
        ("open Gmail please", "https://mail.google.com"),
        ("open Google Colab", "https://colab.research.google.com"),
        ("open Facebook in the browser", "https://www.facebook.com"),
    ],
)
def test_sites_open_by_name(monkeypatch, said, link):
    monkeypatch.setattr(sites, "installed", lambda name: False)
    assert instant.match(said, platform="macos") == instant.Intent("open", text=link)


def test_an_app_of_that_name_wins(monkeypatch):
    monkeypatch.setattr(sites, "installed", lambda name: name == "messenger")
    assert instant.match("open Messenger", platform="macos") == instant.Intent("open", text="Messenger")
    assert instant.match("open the Messenger website", platform="macos").text == "https://www.messenger.com"
    assert instant.match("open Notes", platform="macos").text == "Notes"
    assert sites.link("youtube and play a song") is None


# ----------------------------------------------------- Firefox's address bar


def test_return_in_firefox_s_address_bar_does_not_ask():
    for engine in ("Google", "DuckDuckGo", "Amazon.com", "Wikipedia (en)"[:9]):
        assert search_or_address_field({"role": "AXComboBox", "title": f"Search with {engine} or enter address"})
    for name in ("Search with Google", "Send with Google or enter address", "Search with Google or enter address, then Send", ""):
        assert return_may_send({"role": "AXComboBox", "title": name}), name
    assert return_may_send({"role": "AXTextArea", "title": "Search with Google or enter address"})


# ----------------------------------------------------------- closing an app


@pytest.mark.parametrize(
    ("said", "app"),
    [
        ("Close Firefox", "Firefox"),
        ("quit Safari.", "Safari"),
        ("please close the Firefox browser", "Firefox"),
        ("close Microsoft Word", "Microsoft Word"),
        ("exit PowerPoint now", "PowerPoint"),
    ],
)
def test_close_an_app_without_a_model(said, app):
    assert instant.match(said, platform="macos") == instant.Intent("open", text=f"system quit {app}")
    assert user_said_quit(f"system quit {app}", said) and system_asks(f"system quit {app}")


@pytest.mark.parametrize(
    "said",
    ["close this window", "close the tab", "close all windows of PowerPoint", "close it", "close Firefox and open Safari", "close everything",
     "close the document in Word", "close the folder", "quit", "close Finder", "close the door", "turn off the lights", "close my account", "turn off Bluetooth"],
)
def test_other_closing_is_not_an_app(said):
    found = instant.match(said, platform="macos")
    assert found is None or not found.text.startswith("system quit") or said == "close the door", (said, found)


def test_only_an_app_the_user_named_closes_without_asking():
    assert user_said_quit("system quit Google Chrome", "close chrome and open Safari")
    assert user_said_quit("system quit Firefox", "I am done, quit Firefox please")
    for task in ("open Safari", "close Safari", "do not close Firefox", "tidy up my desktop", "", "find how to close a bank account"):
        assert not user_said_quit("system quit Firefox", task), task
    assert not user_said_quit("system restart", "close restart")


# ------------------------------------------------------------------ windows


@pytest.mark.parametrize(
    ("said", "line"),
    [
        ("minimize Firefox", "minimize Firefox"),
        ("Minimise the Firefox window.", "minimize Firefox"),
        ("maximize it", "maximize"),
        ("maximize", "maximize"),
        ("maximize Microsoft Word", "maximize Microsoft Word"),
        ("make it full screen", "fullscreen"),
        ("full screen", "fullscreen"),
        ("make Safari fullscreen", "fullscreen Safari"),
        ("exit full screen", "unfullscreen"),
        ("hide PowerPoint", "hide PowerPoint"),
        ("bring back Firefox", "restore Firefox"),
        ("bring it back", "restore"),
        ("put Word on the left", "left Word"),
        ("move this window to the right side of the screen", "right"),
        ("snap Chrome to the left half", "left Chrome"),
        ("show the desktop", "desktop"),
        ("minimize everything", "desktop"),
        ("hide all windows", "desktop"),
        ("close all windows of PowerPoint", "closeall PowerPoint"),
        ("close the Firefox window", "close Firefox"),
        ("close this window", "close"),
    ],
)
def test_windows_move_without_a_model(said, line):
    assert instant.match(said, platform="macos") == instant.Intent("open", text=f"system window {line}")
    assert command(said)


@pytest.mark.parametrize(
    "said",
    ["hide the ribbon", "hide this comment", "make the video full screen", "put the picture on the left", "move the text to the right", "minimize Firefox and open Safari",
     "hide row five", "bring me back", "play the video in full screen", "maximize the image", "hide my password", "put the cursor on the left", "close the tab"],
)
def test_things_inside_an_app_are_not_windows(said):
    found = instant.match(said, platform="macos")
    assert found is None or not str(found.text).startswith("system window"), (said, found)


def test_closing_a_window_asks_unless_the_user_said_it():
    assert system_asks("system window close") and system_asks("system window closeall Word") and not system_asks("system window minimize Word")
    assert user_said_quit("system window close", "close this window")
    assert user_said_quit("system window closeall Microsoft PowerPoint", "close all windows of PowerPoint")
    assert not user_said_quit("system window close", "tidy up") and not user_said_quit("system window close Mail", "close the Word window")


def test_the_gate_lets_only_that_line_through(monkeypatch):
    from brain_host import as_brain_host

    as_brain_host(monkeypatch, "macos")
    from freefall.commands import parse_line
    from freefall.safety.gate import SafetyGate

    asked = []

    async def confirm(cmd, verdict):
        asked.append(verdict.reason)
        return False

    async def go():
        g = SafetyGate(None, live=True, platform="macos", confirm=confirm)
        mine, other = (parse_line('open "system quit Firefox"', width=9, height=9) for _ in range(2))
        g.quit_ok = mine
        assert (await g.finalize(mine, Verdict("allow", "the user asked to close it"))).action == "allow" and not asked
        assert (await g.finalize(other, Verdict("allow", "x"))).action == "deny" and asked == ["closes firefox"]

    asyncio.run(go())


def test_an_instant_request_is_read_in_the_users_words():
    from freefall.server.dispatch import SessionBrain

    b = SessionBrain.__new__(SessionBrain)
    b.task = "Direct commands"  # as `raw` leaves it
    b.asked_for = "Close Firefox"
    assert user_said_quit("system quit Firefox", b.request())
    b.asked_for, b.task = "", "open Safari, then close Firefox"
    assert user_said_quit("system quit Firefox", b.request())
