"""An always-open microphone in a room with uneven sounds still hears the end of a request."""

import array
import asyncio
import random
import time

import pytest

from freefall.audio import handsfree
from freefall.audio.handsfree import HandsFree
from freefall.audio.vad import EnergyVAD
from test_handsfree import Session

VOICE = [-24, -26, -23, -30, -25, -24, -28, -25, -24, -27]


def chunk(db):
    return array.array("h", [round(32768 * 10 ** (db / 20))] * 1600).tobytes()  # 100 ms


def ends(levels, **settings):
    vad = EnergyVAD(hangover_ms=750, **settings)
    return [i for i, db in enumerate(levels) for ev in vad.feed(chunk(db), emit_speech=False) if ev.kind == "end"]


def room(n, seed):
    r = random.Random(seed)
    return [r.uniform(-52, -38) for _ in range(n)]  # often above the fixed speech level of -45


@pytest.mark.parametrize("seed", range(5))
def test_ends_soon_after_the_voice(seed):
    levels = VOICE + room(40, seed)
    want = {"quiet_db": handsfree.QUIET_DB, "blip_ms": handsfree.BLIP_MS, "low_db": handsfree.LOW_DB, "room_db": handsfree.ROOM_DB}
    assert ends(levels, **want)[0] <= len(VOICE) + 9
    assert ends([*VOICE, *[-60] * 5, *VOICE, *[-60] * 20], **want) == [32]  # a short pause does not end it


def test_a_loud_fan_does_not_keep_it_open():
    r = random.Random(1)
    fan = [r.uniform(-37, -33) if i % 3 else -40 for i in range(60)]  # too loud to be silence, too uneven for a hum
    want = {"quiet_db": handsfree.QUIET_DB, "blip_ms": handsfree.BLIP_MS}
    assert ends(VOICE + fan, **want, low_db=handsfree.LOW_DB, room_db=handsfree.ROOM_DB)[0] <= len(VOICE) + 13


@pytest.mark.parametrize("seed", range(4))
def test_a_short_word_over_a_fan(seed):
    r = random.Random(seed)
    fan = lambda n: [r.uniform(-40.5, -36) for _ in range(n)]  # louder than the fixed speech level of -45
    want = {"quiet_db": handsfree.QUIET_DB, "blip_ms": handsfree.BLIP_MS, "low_db": handsfree.LOW_DB, "room_db": handsfree.ROOM_DB}
    found = ends([*fan(60), -29, -24, *fan(40)], **want)
    assert len(found) >= 1 and 62 <= found[-1] <= 73  # "quit": heard, and over within about a second
    assert [e for e in ends(fan(300), **want) if e > 30] == []  # after 3 s to learn it, the fan alone is nobody talking


def test_a_knock_does_not_keep_it_open_and_a_bang_is_not_the_voice():
    want = {"quiet_db": handsfree.QUIET_DB, "blip_ms": handsfree.BLIP_MS, "low_db": handsfree.LOW_DB, "room_db": handsfree.ROOM_DB}
    assert ends([*VOICE, *[-60] * 4, -36, *[-60] * 20], **want)[0] <= len(VOICE) + 8
    assert ends([-5, *VOICE, *VOICE, *[-60] * 20], **want)[0] >= 2 * len(VOICE)


@pytest.mark.parametrize("for_it", [True, False, "ding"])
def test_it_goes_quiet_when_the_user_talks_at_the_same_time(tmp_path, monkeypatch, for_it):
    s = Session(tmp_path)
    handsfree.turn(s.cfg, True)
    who, heard, sent = [""], [], []

    async def emit(kind, **data):
        sent.append((kind, data["text"]))
        if data["text"] == "":
            who[0] = ""  # the client stops speaking

    s.emit = emit

    async def mic():
        for i, db in enumerate([*[-60] * 5, *VOICE, *VOICE, *[-60] * 12]):
            if i == 4 and for_it == "ding":
                hf.sound("Glass")
            if i == 12:
                who[0] = "own"  # Freefall starts to speak in the middle
            await asyncio.sleep(0.03)
            yield chunk(db)

    hf = HandsFree(s, source=mic, sound=lambda _: None, others=lambda: who[0])
    hf.awake = True
    monkeypatch.setattr(handsfree, "LISTEN_CHECK_S", 0.01)
    monkeypatch.setattr(handsfree, "make_stt", lambda *a: None)
    monkeypatch.setattr(handsfree, "EarlyTranscriber", lambda *a, **k: type("E", (), {"feed": lambda *a: 0, "cancel": lambda *a: 0})())

    async def utterance(stt, pcm, early, started):
        heard.append((len(pcm) // 3200, hf.others_heard))
        if not for_it:
            hf.ignored("not a command")

    hf.utterance = utterance

    async def go():
        await hf.tell("Done.")
        await hf.listen()
        await asyncio.sleep(0.05)

    asyncio.run(go())
    if for_it == "ding":  # its own sound opened the microphone: it does not interrupt itself
        assert sent == [("say", "Done.")] and heard[0][1] == "own"
        return
    assert len(heard) == 1 and heard[0][0] >= 20 and heard[0][1] == ""  # one whole sentence, the user's
    want = [("say", "Done."), ("handsfree.heard", "")]
    assert sent == (want if for_it else [*want, ("say", "Done.")])  # cut off by other talk: said again


def test_it_waits_for_the_user_before_it_speaks(tmp_path):
    s = Session(tmp_path)
    hf = HandsFree(s, sound=lambda _: None)

    async def go():
        hf.talking = True
        task = asyncio.create_task(hf.tell("Done."))
        await asyncio.sleep(0.15)
        assert s.done == []
        hf.talking, t = False, time.monotonic()
        await task
        assert s.done == [("say", "Done.")] and time.monotonic() - t < 0.5

    asyncio.run(go())
