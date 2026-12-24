"""Hands-free: "Hey Freefall ..." with no keys held. No microphone, no speech model."""

import asyncio
import os
import time
from types import SimpleNamespace

import pytest

from freefall import instant
from freefall.audio import handsfree, others
from freefall.audio.handsfree import HandsFree, wake


class Session:
    def __init__(self, tmp_path, busy=False):
        self.cfg = SimpleNamespace(data_dir=str(tmp_path), stt="whisper:small")
        self.busy, self.done, self.audio = busy, [], b""
        self.transcription = self.live = self.request_pointer = None
        self.talked_at = 0.0
        self.asking, self.answers = None, []

    def turn_busy(self):
        return self.busy

    async def stop(self):
        self.busy = False
        self.done.append("STOP")

    async def emit(self, kind, **data):
        assert kind in ("handsfree.heard", "say") and (data["text"] or kind == "handsfree.heard")
        if kind == "say":
            self.done.append(("say", data["text"]))

    def resolve(self, key, value):
        self.answers.append((key, value))
        self.asking = None

    async def heard(self, text):
        self.done.append(text)


@pytest.mark.parametrize(
    ("text", "want"),
    [
        ("Hey Freefall, open Safari.", "open Safari."),
        ("Hey, free fall. Scroll down.", "Scroll down."),
        ("Freefall open notes", "open notes"),
        ("OK computer, new tab", "new tab"),
        ("Hey Freefall!", ""),
        ("Freefall", ""),
        ("Pay freefall.", ""),
        ("Pay Free Fall, open Safari", "open Safari"),
        ("Hey, Free Pool.", ""),
        ("Hey Buddy", ""),
        ("Hey, buddy! Open YouTube.", "Open YouTube."),
        ("He buddy, open Safari", "open Safari"),
        ("Hi Buddy.", ""),
        ("Hey body, open Safari", "open Safari"),
        ("Buddy, scroll down", "scroll down"),
        ("Buddy open Safari", "open Safari"),
        ("Buddy up with your brother", None),
        ("Buddy is my friend", None),
        ("My buddy came over", None),
        ("Everybody, open the book", None),
        ("Here free phone.", ""),
        ("Here, free phone, open Safari", "open Safari"),
        ("Here free phone calls are allowed", None),
        ("Get a free phone", None),
        ("Here is the free phone", None),
        ("A free fall in prices", None),
        ("The pool is free", None),
        ("Open Safari.", None),
        ("The computer is slow", None),
        ("computer, open Safari", None),
        ("I love freefall jumping", None),
        ("They freefall from planes", None),
    ],
)
def test_wake_words(text, want):
    assert wake(text) == want


SLEEPING = "Sleeping. Say “Hey Buddy” to wake me."


def said(tmp_path, *lines, busy=False, gap=0.0, switch="on", others=False, awake=False):
    s = Session(tmp_path, busy)
    handsfree.switch_path(s.cfg).write_text(switch)
    hf = HandsFree(s, sound=lambda _: None)
    hf.others_heard, hf.awake = others, awake

    async def go():
        for i, line in enumerate(lines):
            await hf.said(line, time.monotonic() + (gap if i else 0))

    asyncio.run(go())
    return [d for d in s.done if d != ("say", SLEEPING)]


def test_only_speech_for_freefall_runs(tmp_path):
    assert said(tmp_path, "Open Safari.", "", "What a day, stop.") == []
    assert said(tmp_path, "Hey Freefall, open Safari.") == ["open Safari."]


def test_name_then_request(tmp_path):
    assert said(tmp_path, "Hey Freefall.", "The blue one.", "The red one.") == ["The blue one."]  # the next sentence, whatever it is
    assert said(tmp_path, "Hey Freefall.", "The blue one.", gap=handsfree.ARMED_S + 1) == []


def test_stop_and_replace(tmp_path):
    assert said(tmp_path, "Stop.", busy=True) == ["STOP"]
    assert said(tmp_path, "Stop.") == []
    assert said(tmp_path, "Hey Freefall, stop.", busy=True) == ["STOP"]
    assert said(tmp_path, "Hey Freefall, no, open Notes", busy=True) == ["STOP", "open Notes"]
    assert said(tmp_path, "Hey Freefall, open Notes", busy=True) == []  # waits for the running task


def test_switch(tmp_path):
    cfg = SimpleNamespace(data_dir=str(tmp_path))
    assert not handsfree.is_on(cfg)  # no file: off
    handsfree.turn(cfg, True)
    assert handsfree.is_on(cfg)
    assert said(tmp_path, "Freefall, turn off hands-free.") == []
    assert not handsfree.is_on(cfg)


def test_push_to_talk_is_not_heard_twice(tmp_path):
    s = Session(tmp_path)
    hf = HandsFree(s, sound=lambda _: None)
    now = time.monotonic()
    assert not hf.push_to_talk(now)
    s.talked_at = now + 0.5
    assert hf.push_to_talk(now)


@pytest.mark.parametrize(
    ("text", "app", "want"),
    [
        ("open a new Safari tab.", "Safari", "press cmd+t"),
        ("open a new Safari tab.", "Notes", None),
        ("close this tab", "Safari", "press cmd+w"),
        ("close this tab", "Notes", None),
        ("copy that", "Notes", "press cmd+c"),
        ("switch to Safari", "Notes", 'open "Safari"'),
        ("launch Notes", "Safari", 'open "Notes"'),
        ("go to youtube.com", "Safari", 'open "https://youtube.com"'),
        ("go to the inbox", "Mail", None),
        ("Google cats & dogs", "Notes", 'open "https://www.google.com/search?q=cats+%26+dogs"'),
        (
            "Search YouTube for cricket highlights.",
            "Notes",
            'open "https://www.youtube.com/results?search_query=cricket+highlights"',
        ),
        ("Search YouTube for cricket highlights and play the first video", "Notes", None),
        ("search for cats", "Mail", None),
    ],
)
def test_instant(text, app, want):
    intent = instant.match(text, platform="macos", app=app)
    assert (instant.plan(intent, 1440, 900)[0] if intent else None) == want


@pytest.mark.parametrize(("os_name", "owner", "starts"), [("macos", True, True), ("macos", False, False), ("linux", True, False)])
def test_starts_for_the_mac_app_which_sends_no_platform(monkeypatch, os_name, owner, starts):
    from freefall import platforms
    from freefall.config import Config
    from freefall.server import session as server

    ran = []

    class Fake:
        def __init__(self, session, **kw):
            pass

        async def run(self):
            ran.append(True)

    monkeypatch.setattr(server, "HandsFree", Fake)
    monkeypatch.setattr(platforms, "local_platform", lambda: os_name)

    class Socket:
        async def send(self, _):
            pass

    async def go():
        s = server.Session(Config(provider="fake", decider="fake", stt="fake:x"), Socket())
        s.owner = owner
        await s.create({"modes": ["dry-run"]})  # as app/Sources/FreefallClient sends it: no platform
        await asyncio.sleep(0)
        await s.close()

    asyncio.run(go())
    assert bool(ran) is starts


def test_a_pause_in_a_request_does_not_cut_it(tmp_path):
    assert said(tmp_path, "Hey Freefall, search YouTube for", "cricket highlights.") == [
        "search YouTube for cricket highlights."
    ]
    # A new wake phrase replaces the unfinished one; stop drops it.
    assert said(tmp_path, "Hey Freefall, search for", "Hey Freefall, scroll down") == ["scroll down"]
    assert said(tmp_path, "Hey Freefall, search for", "stop", "nice weather") == []


def test_an_unfinished_request_runs_alone_when_nothing_follows(tmp_path, monkeypatch):
    monkeypatch.setattr(handsfree, "HOLD_S", 0.02)
    s = Session(tmp_path)

    async def go():
        await HandsFree(s, sound=lambda _: None).said("Hey Freefall, what is this for?", time.monotonic())
        assert s.done == ["what is this for?"]  # a question is finished
        await HandsFree(s, sound=lambda _: None).said("Hey Freefall, turn it on.", time.monotonic())
        await asyncio.sleep(0.2)

    asyncio.run(go())
    assert s.done[1:] == ["turn it on."]


def test_a_looping_transcript_is_dropped():
    from freefall.audio.local_speech import drop_loop

    assert drop_loop("the state of " * 40) == ""
    assert drop_loop("no no no, open the state of the art page") == "no no no, open the state of the art page"


@pytest.mark.parametrize(
    "text",
    ["Open Safari.", "Okay. Now open Safari", "Can you search YouTube for cricket?", "scroll down", "close this tab",
     "please type hello world", "Go to gmail.com", "Send an email to Sam", "What is on my screen?", "Turn up the volume",
     "Make a new folder", "Play some music", "crop this image"],
)
def test_awake_commands_need_no_wake_words(tmp_path, text):
    assert len(said(tmp_path, text, awake=True)) == 1
    assert said(tmp_path, text) == []  # asleep
    assert said(tmp_path, text, awake=True, switch="wake") == []  # the setting
    assert said(tmp_path, text, awake=True, others=True) == []  # a video or a call
    assert len(said(tmp_path, f"Hey Freefall, {text}", others=True)) == 1


@pytest.mark.parametrize(
    "text",
    ["I think we should have dinner at seven.", "Did you open the door?", "Close the door please", "Go to bed",
     "Yeah I opened it yesterday", "What time is it?", "Thank you.", "Make sense", "How are you?", "Open the fridge",
     "He told me to click on the link and it did not work", "Don't open Safari", "Look at that", "Get me some water",
     "I was talking to my boss about it. Open the file, he said.", "Show me your hands", "Play with your brother"],
)
def test_ordinary_talk_is_ignored(tmp_path, text):
    assert said(tmp_path, text, awake=True) == []


def test_follow_ups_may_use_everyday_words(tmp_path):
    assert said(tmp_path, "make it bigger", awake=True) == []
    assert said(tmp_path, "Hey Freefall, open Notes", "make it bigger", "I am hungry") == ["open Notes", "make it bigger"]


def test_a_request_without_wake_words_tells_the_planner(tmp_path):
    s, seen = Session(tmp_path), []
    handsfree.turn(s.cfg, True)

    async def heard(text):
        seen.append(s.overheard)

    s.heard = heard

    async def go():
        hf = HandsFree(s, sound=lambda _: None)
        await hf.said("Hey Freefall, open Safari", time.monotonic())
        await hf.said("open Safari", time.monotonic())

    asyncio.run(go())
    assert seen == [False, True] and s.overheard is False


def test_wakes_once_then_listens_until_stop_or_quit(tmp_path):
    say = ["open Mail", "Hey Freefall", "open Safari", "nice weather today", "scroll down"]
    for end in ("stop", "Quit.", "Quid.", "Kuwait.", "- She's arriving. - Quit.", "go to sleep", "Okay, stop listening", "bye Freefall"):
        assert said(tmp_path, *say, end, "open Notes") == ["open Safari", "scroll down"]
    assert said(tmp_path, *say, "quit", "Hey Freefall", "open Notes")[-1] == "open Notes"
    # Quitting an app is a command, not the end.
    assert said(tmp_path, "Hey Freefall", "quit Safari", "open Notes") == ["quit Safari", "open Notes"]


def test_stop_during_a_task_keeps_it_awake(tmp_path):
    assert said(tmp_path, "stop", "open Notes", busy=True, awake=True) == ["STOP", "open Notes"]


def test_a_reconnect_keeps_it_awake(tmp_path):
    said(tmp_path, "Hey Freefall, open Safari")
    assert HandsFree(Session(tmp_path)).awake


def test_a_restart_soon_after_a_request_keeps_it_awake(tmp_path):
    def restarted():
        handsfree._awake.clear()
        return HandsFree(Session(tmp_path)).awake

    assert not restarted()  # never woken
    said(tmp_path, "Hey Freefall, open Safari")
    assert restarted()
    kept = handsfree.awake_path(Session(tmp_path).cfg)
    old = time.time() - handsfree.AWAKE_KEPT_S - 5
    os.utime(kept, (old, old))
    assert not restarted()  # long ago
    said(tmp_path, "open Notes", awake=True)
    assert restarted()  # each request counts
    said(tmp_path, "go to sleep", awake=True)
    assert not kept.exists() and not restarted()


@pytest.mark.parametrize(
    ("text", "awake", "busy", "want", "after"),
    [
        ("Stop.", True, False, [("handsfree.heard", "")], True),  # it stays awake
        ("Hey Buddy, stop", False, False, [("handsfree.heard", "")], False),
        ("Stop.", False, False, [], False),
        ("Stop.", True, True, ["STOP", ("handsfree.heard", "")], True),
        ("Thank you. Stop. Bye.", True, False, [("handsfree.heard", "")], True),  # the tone around it
    ],
)
def test_stop_ends_what_rings(tmp_path, monkeypatch, text, awake, busy, want, after):
    s = Session(tmp_path, busy)
    seen = []

    async def emit(kind, **data):
        seen.append((kind, data.get("text", "")))

    async def stop():
        seen.append("STOP")

    s.emit, s.stop = emit, stop
    hf = HandsFree(s, sound=lambda _: None)
    hf.awake = awake
    monkeypatch.setattr(others, "rang", time.monotonic())
    asyncio.run(hf.said(text, time.monotonic()))
    assert seen == want and hf.awake is after
    monkeypatch.setattr(others, "rang", time.monotonic() - others.RANG_S - 1)
    if awake and not busy:
        asyncio.run(hf.said("Stop.", time.monotonic()))
        assert not hf.awake  # nothing rings: back to sleep, as ever


def test_a_ringing_tone_heard_as_words_does_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(others, "rang", time.monotonic())
    s = Session(tmp_path)
    handsfree.switch_path(s.cfg).write_text("on")
    hf = HandsFree(s, sound=lambda _: None)
    hf.awake, hf.follow_until = True, time.monotonic() + 60
    for tone in ("Bye.", "Goodbye.", "Quit.", "Thank you.", "Make it bigger."):
        asyncio.run(hf.said(tone, time.monotonic()))
        assert hf.awake and s.done == [], tone
    asyncio.run(hf.said("Open Notes.", time.monotonic()))
    assert s.done == ["Open Notes."]  # a clear command still runs
    asyncio.run(hf.said("Hey Buddy, go to sleep.", time.monotonic()))
    assert not hf.awake
    monkeypatch.setattr(others, "rang", float("-inf"))
    hf.awake = True
    asyncio.run(hf.said("Bye.", time.monotonic()))
    assert not hf.awake


def test_our_own_chime_is_no_other_app():
    assert not others._counts("afplay", False) and not others._counts("", False)  # playing, and just ended
    assert others._counts("Music", False) and others._counts("zoom.us", True) and others._counts("", True)


def test_what_rings_is_no_other_app(monkeypatch):
    monkeypatch.setattr(others, "echo_free", False)
    monkeypatch.setattr(others, "rang", float("-inf"))
    monkeypatch.setattr(others, "_name", {1: "NotificationCenter", 2: "Music"}.get)
    users = [(1, True, False)]
    monkeypatch.setattr(others, "sound_users", lambda: users)
    assert not others.ringing() and others.audio_in_use() == "" and others.ringing()
    assert others.video_playing()  # but it is filtered out of the microphone
    users.append((2, True, False))
    assert others.audio_in_use() == "other"


@pytest.mark.parametrize(
    ("text", "awake", "others", "early", "want"),
    [
        ("Yes.", True, False, False, [("k", True)]),
        ("go ahead", True, False, False, [("k", True)]),
        ("No.", True, False, False, [("k", False)]),
        ("Yeah", True, False, False, []),  # small talk approves nothing
        ("yes I had lunch", True, False, False, []),
        ("Yes.", False, False, False, []),  # asleep
        ("Yes.", True, True, False, []),  # a video or a call
        ("Hey Freefall, yes", True, True, False, [("k", True)]),
        ("Okay to press Return? Yes or no? Yes.", True, "own", False, [("k", True)]),  # heard with our own question
        ("Okay to press Return? Yes or no?", True, "own", False, []),
        ("Yes.", True, False, True, []),  # said before the question was there
    ],
)
def test_yes_and_no_by_voice(tmp_path, text, awake, others, early, want):
    s = Session(tmp_path, busy=True)
    handsfree.turn(s.cfg, True)
    hf = HandsFree(s, sound=lambda _: None)
    hf.awake, hf.others_heard = awake, others
    now = time.monotonic()
    s.asking = ("k", now if early else now - 5)
    asyncio.run(hf.said(text, now))
    assert s.answers == want
    assert s.done == ([("say", "Please say yes or no.")] if text == "Yeah" else [])


@pytest.mark.parametrize(
    ("end", "sound", "words"),
    [
        (("done", "", True, False), "Glass", None),  # a quick command: only the sound
        (("done", "Wrote hello in TextEdit.", False, False), "Glass", "Done. Wrote hello in TextEdit."),
        (("done", "It is 84", False, True), "Glass", "Done."),  # it spoke the answer already
        (("done", "done", False, False), "Glass", "Done."),
        (("asked", "", False, True), "Ping", None),
        (("stopped", "Task stopped", False, False), "Basso", "Not done. Task stopped."),
        (("stopped", "no app or folder by that name", True, False), "Basso", "Not done. No app or folder by that name."),
        (("unverified", "It is saved", False, False), "Basso", "I did the steps, but I could not check that it worked."),
    ],
)
def test_the_end_of_a_task_is_heard(tmp_path, end, sound, words):
    for awake in (True, False):
        s, sounds = Session(tmp_path), []
        hf = HandsFree(s, sound=sounds.append)
        hf.awake = awake
        asyncio.run(s.on_finish(*end))
        assert sounds == ([sound] if awake else [])
        assert s.done == ([("say", words)] if awake and words else [])


def test_a_long_task_says_it_is_still_working(tmp_path, monkeypatch):
    monkeypatch.setattr(handsfree, "WORKING_S", 0.03)
    s = Session(tmp_path)

    async def heard(text):
        s.busy = True

    s.heard = heard

    async def go():
        hf = HandsFree(s, sound=lambda _: None)
        await hf.said("Hey Freefall, book a table", time.monotonic())
        await asyncio.sleep(0.08)
        assert ("say", "Still working.") in s.done
        s.busy = False
        await s.on_finish("done", "Booked", False, False)
        n = len(s.done)
        await asyncio.sleep(0.08)
        assert len(s.done) == n and s.done[-1] == ("say", "Done. Booked.")

    asyncio.run(go())


def test_the_session_reports_how_an_instant_command_ended():
    from freefall.config import Config
    from freefall.server.session import Session as Real

    class Socket:
        async def send(self, _):
            pass

    async def go():
        s, ends = Real(Config(provider="fake", decider="fake", stt="fake:x"), Socket()), []

        async def on_finish(*a):
            ends.append(a)

        s.on_finish = on_finish

        async def crash(*a, **k):
            raise RuntimeError("no screen")

        s.fresh = crash
        await s.create({"modes": ["dry-run"]})
        await s.start("scroll down", user=True)
        await asyncio.wait_for(s.job, 5)
        await s.close()
        return ends

    ends = asyncio.run(go())
    assert len(ends) == 1 and ends[0][0] == "error" and ends[0][2] is True


def test_requests_said_during_a_task_run_after_it(tmp_path):
    s = Session(tmp_path)
    handsfree.turn(s.cfg, True)

    async def heard(text):
        s.done.append(text)
        s.busy = True

    s.heard = heard

    async def end():
        await s.on_finish("done", "", True, False)
        s.busy = False
        await asyncio.sleep(0.06)

    async def go():
        hf = HandsFree(s, sound=lambda _: None)
        for line in ("Hey Freefall, open Safari", "open Notes", "nice weather", "scroll down"):
            await hf.said(line, time.monotonic())
        assert s.done == ["open Safari"]
        await end()
        assert s.done == ["open Safari", "open Notes"]
        await end()
        assert s.done == ["open Safari", "open Notes", "scroll down"]
        await hf.said("open Mail", time.monotonic())
        await hf.said("stop", time.monotonic())  # drops what waits too
        await end()
        assert s.done[3:] == ["STOP"]

    asyncio.run(go())


def test_return_in_calculator_does_not_ask(monkeypatch):
    from brain_host import as_brain_host

    as_brain_host(monkeypatch, "macos")
    from freefall.commands import parse_line
    from freefall.safety.gate import SafetyGate

    async def go(app):
        gate = SafetyGate(None, live=True, platform="macos")

        async def risk(*a, **k):
            return 0.0, 0.0, "test"

        gate.risk = risk
        return (await gate.assess(parse_line("press return", width=100, height=100), None, "", app=app)).action

    assert asyncio.run(go("com.apple.calculator")) == "allow"
    assert asyncio.run(go("com.tinyspeck.slackmacgap")) == "confirm"
    assert asyncio.run(go(None)) == "confirm"


def test_its_own_voice_is_not_a_command(tmp_path):
    s = Session(tmp_path)
    handsfree.turn(s.cfg, True)
    hf = HandsFree(s, sound=lambda _: None)
    hf.awake = True

    async def go():
        await s.on_finish("done", "Opened TextEdit, made a new document and typed Good morning everyone", False, False)
        s.done.clear()
        hf.looks = ["", "own", "own"]
        await hf.said('Open text edit. Made a new document and type "Good morning everyone".', time.monotonic())
        assert s.done == []
        hf.looks = [""]
        await hf.said("open Safari", time.monotonic())  # the user, right after
        await hf.said("Open TextEdit, make a new document and type Good morning everyone", time.monotonic())
        assert len(s.done) == 2  # nearly the same words, but Freefall was silent

    asyncio.run(go())


@pytest.mark.parametrize(
    ("looks", "want"),
    [
        (["", "", ""], ""),
        (["other"], "other"),
        (["other", "", "", ""], ""),  # a notification sound
        (["", "", "other", "other"], "other"),  # a video began
        (["", "own", "", ""], "own"),
        (["other", "own", ""], "own"),
    ],
)
def test_who_made_sound_during_speech(tmp_path, looks, want):
    hf = HandsFree(Session(tmp_path), sound=lambda _: None)
    for now in looks:
        hf.note_others(now)
    assert hf.others_heard == want


@pytest.mark.parametrize(
    ("told", "heard", "rest"),
    [
        ("Done. Closed the Calculator window.", "Done. Closed the calculator window. Quit.", "Quit"),
        ("Still working.", "Still working. Stop.", "Stop"),
        ("Done.", "Done. Open Safari.", "Open Safari"),
        ("Done. Closed the Calculator window.", "Done, closed the calculator window.", ""),
        ("Done. Closed the Calculator window.", "Done. Closed the calculator windows. Quit.", "Quit"),
        ("Done.", "I am not done with it", "I am not done with it"),
        ("Done. The sunflower picture from your Downloads is open in Preview.",
         "Done. The sunflower picture from your downloads is opening to you. Make this picture black and white and save it.",
         "Make this picture black and white and save it"),
        ("Done. Closed the Calculator window.", "open Safari", "open Safari"),
    ],
)
def test_what_the_user_says_right_after_its_voice(tmp_path, told, heard, rest):
    hf = HandsFree(Session(tmp_path), sound=lambda _: None)
    hf.others_heard = "own"
    asyncio.run(hf.tell(told))
    assert hf.after_own(heard) == rest


@pytest.mark.parametrize(
    ("text", "spoke", "want"),
    [
        ("I can’t go on until the Downloads access box is answered.", True, None),  # already said, no "Done."
        ("I couldn't find the picture.", False, "Not done. I couldn't find the picture."),
        ("Rotated the picture and saved it.", False, "Done. Rotated the picture and saved it."),
        ("Rotated the picture and saved it.", True, "Done."),
    ],
)
def test_done_is_said_only_when_it_is_done(tmp_path, text, spoke, want):
    s = Session(tmp_path)
    hf = HandsFree(s, sound=lambda _: None)
    hf.awake = True
    asyncio.run(hf.finished("done", text, False, spoke))
    assert s.done == ([("say", want)] if want else [])


def test_the_next_sentence_answers_its_question(tmp_path):
    s = Session(tmp_path)
    handsfree.turn(s.cfg, True)
    hf = HandsFree(s, sound=lambda _: None)
    hf.awake = True

    async def go():
        await hf.finished("asked", "What should the picture show?", False, True)
        hf.others_heard = "own"
        await hf.said("What should the picture show?", time.monotonic())  # its own voice
        assert s.done == []
        hf.others_heard = ""
        await hf.said("A sunflower.", time.monotonic())
        await hf.said("A nice day.", time.monotonic())  # not an answer any more
        assert s.done == ["A sunflower."]

    asyncio.run(go())


def test_quit_right_after_its_voice_sleeps(tmp_path):
    s = Session(tmp_path)
    handsfree.turn(s.cfg, True)
    hf = HandsFree(s, sound=lambda _: None)
    hf.awake, hf.others_heard = True, "own"

    async def go():
        await hf.tell("Done. Closed the Calculator window.")
        await hf.said("Done. Closed the calculator window. Open Safari.", time.monotonic())
        assert s.done[-1] == "Open Safari"
        await hf.said("Done. Closed the calculator window. Quit.", time.monotonic())
        assert not hf.awake

    asyncio.run(go())


@pytest.mark.parametrize(
    ("text", "want"),
    [
        ("Calculator shows 12 × 7 = 84", "Calculator shows 12 × 7 = 84"),
        ("Opened the file. The page is still loading", "Opened the file"),
        ("I opened the sunflower picture from your Downloads in Preview, rotated it to the right, made it smaller and saved it",
         "I opened the sunflower picture from your Downloads in Preview, rotated it to the right"),
        ("word " * 40, ("word " * 18).strip()),
    ],
)
def test_spoken_results_are_short(text, want):
    assert handsfree.brief(text.strip()) == want


def test_a_video_is_filtered_out_and_a_call_is_not(monkeypatch):
    app, me = os.getppid(), 4242
    now = {"users": [(me, True, False)]}
    monkeypatch.setattr(others, "sound_users", lambda: now["users"])
    monkeypatch.setattr(others, "echo_free", False)
    assert others.video_playing() and others.audio_in_use() == "other"
    monkeypatch.setattr(others, "echo_free", True)
    assert others.audio_in_use() == ""  # not heard any more: commands need no wake words
    now["users"] = [(me, True, True)]  # a call
    assert not others.video_playing() and others.audio_in_use() == "other"
    now["users"] = [(me, True, False), (app, False, True)]  # the app's own microphone is open
    assert not others.video_playing()
    now["users"] = [(app, True, False)]
    assert not others.video_playing() and others.audio_in_use() == "own"


@pytest.mark.parametrize("can", [True, False])
def test_the_microphone_changes_over_for_a_video(monkeypatch, can):
    monkeypatch.setattr(others, "echo_free", False)
    monkeypatch.setattr(others, "sound_users", lambda: [])
    for name in ("FILTER_ON_S", "FILTER_OFF_S", "LISTEN_CHECK_S"):
        monkeypatch.setattr(handsfree, name, 0.0)
    playing, opened = [False], []
    monkeypatch.setattr(others, "video_playing", lambda: playing[0])

    async def mic(filtered):
        opened.append(filtered)
        if filtered and not can:
            raise RuntimeError("no echo cancellation")
        for _ in range(20):
            yield b"f" if filtered else b"-"

    monkeypatch.setattr(handsfree, "_mac_mic", mic)

    async def go():
        got = []
        async for pcm in handsfree.mac_mic():
            got.append(pcm)
            playing[0] = 3 <= len(got) < 8
        return got

    got = b"".join(asyncio.run(go()))
    assert opened == [False, True, False] and not others.echo_free
    assert (b"f" in got) == can and len(got) >= 20


def test_stopping_a_video_is_a_command():
    for text in ("Stop the video.", "Show me the slideshow", "Close the Firefox."):
        assert handsfree.command(text)
    assert not handsfree.command("Stop it, that hurts")


def test_talk_that_starts_like_a_question_is_no_command():
    assert not handsfree.command("What I would do if I can solve this problem.", following=True)
    assert handsfree.command("What is this?", following=True)


def test_a_video_heard_before_the_filter_is_on_gives_no_commands(tmp_path, monkeypatch):
    """The sentence began unfiltered; the filter came on in the middle of it."""
    monkeypatch.setattr(others, "changed", 0.0)
    s = Session(tmp_path, False)
    s.cfg.stt = "whisper:small"
    handsfree.switch_path(s.cfg).write_text("on")
    heard = []

    async def mic():
        for i in range(60):
            if i == 28:
                others.changed = time.monotonic()
            yield b"\x00\x20" * 1600 if 20 <= i < 30 else b"\x01\x00" * 1600

    hf = HandsFree(s, source=mic, sound=lambda _: None, others=lambda: "" if others.changed else "other")
    hf.awake = True

    class Early:
        def __init__(self, *a, **k): pass
        def feed(self, *a, **k): pass
        def cancel(self): pass

    async def end(*a):
        heard.append(hf.others_heard)

    monkeypatch.setattr(handsfree, "LISTEN_CHECK_S", 0.0)
    monkeypatch.setattr(handsfree, "EarlyTranscriber", Early)
    monkeypatch.setattr(handsfree, "make_stt", lambda *a: None)
    monkeypatch.setattr(hf, "utterance", end)
    asyncio.run(hf.listen())
    assert heard == ["other"]


def test_it_says_when_it_goes_to_sleep_and_a_late_stop_does_not_wake_the_wrong_thing(tmp_path):
    s, sounds = Session(tmp_path), []
    handsfree.turn(s.cfg, True)
    hf = HandsFree(s, sound=sounds.append)
    hf.awake = True

    async def go():
        await s.on_finish("done", "", True, False)
        await hf.said("Stop.", time.monotonic())  # meant for the task that just ended
        assert hf.awake and s.done == []
        hf.ended -= 10
        await hf.said("Stop.", time.monotonic())
        assert not hf.awake and s.done == [("say", SLEEPING)]

    asyncio.run(go())


def test_the_name_alone_shows_that_it_listens(tmp_path):
    s, seen = Session(tmp_path), []
    handsfree.turn(s.cfg, True)

    async def emit(kind, **data):
        seen.append((kind, data))

    s.emit = emit
    asyncio.run(HandsFree(s, sound=lambda _: None).said("Hey Buddy", time.monotonic()))
    assert seen == [("handsfree.heard", {"text": "", "listening": handsfree.ARMED_S})]


def test_people_talking_end_without_a_sound(tmp_path):
    s, sounds = Session(tmp_path), []
    hf = HandsFree(s, sound=sounds.append)
    hf.awake = True
    asyncio.run(s.on_finish("done", "Not for me", False, False))
    assert sounds == [] and s.done == []


def test_the_speech_model_is_used_as_soon_as_a_voice_begins(tmp_path):
    used = []

    class Model:
        async def touch(self):
            used.append(1)
            raise RuntimeError("busy")  # never the end of listening

    async def go():
        hf = HandsFree(Session(tmp_path), sound=lambda _: None)
        hf.touch(Model())
        hf.touch(Model())  # one at a time
        hf.touch(SimpleNamespace())  # a speech service has nothing to wake
        await asyncio.sleep(0.01)

    asyncio.run(go())
    assert used == [1]


def test_whisper_is_told_the_names_and_the_answer_leaves_them_out():
    import numpy as np

    from freefall.audio import local_speech

    letters = {b: chr(b if b > 32 else 256 + b) for b in range(128)}
    words = {c: i for i, c in enumerate(sorted(set(letters.values())))}
    for name in ("<|startofprev|>", "<|startoftranscript|>", "<|en|>", "<|bn|>", "<|transcribe|>"):
        words[name] = len(words)
    seen = []

    class Whisper:
        _tokens = words
        _byte_decoder = {c: b for b, c in letters.items()}

        def _decoding(self, features, tokens, most):
            seen.append((tokens.shape[1], most))
            return np.hstack((tokens, [[7]]))

    decode = local_speech.prompted(Whisper(), lambda: 50)
    long = len(local_speech.PROMPT) + 1
    out = decode(None, np.array([[words["<|startoftranscript|>"], words["<|en|>"], words["<|transcribe|>"]]]))
    assert out.tolist() == [[words["<|startoftranscript|>"], words["<|en|>"], words["<|transcribe|>"], 7]]
    assert seen == [(long + 3, 50 + long)]
    for other in ([[words["<|startoftranscript|>"]]], [[words["<|startoftranscript|>"], words["<|bn|>"], words["<|transcribe|>"]]]):
        decode(None, np.array(other))
        assert seen[-1] == (len(other[0]), 50)
    assert local_speech.drop_loop(local_speech.PROMPT.strip()) == ""  # its own words, on noise
    assert local_speech.drop_loop("Hey Buddy, open YouTube.") == "Hey Buddy, open YouTube."
