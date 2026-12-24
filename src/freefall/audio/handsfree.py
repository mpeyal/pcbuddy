"""Hands-free: take spoken requests with no keys held (macOS app).

The brain the app started opens the microphone, finds speech with the same
energy VAD as the rest of Freefall and transcribes it with the speech model on
this computer. Hands-free never starts with a cloud speech service.

  "Hey Freefall"                wakes it; from then on it takes commands
  "open Safari"                 runs while awake: it sounds like a command (audio/intent.py)
  "Hey Freefall, open Safari"   wakes it and runs, whatever follows the wake words
  "stop"                        stops the running task, or the timer or alarm that rings; with neither, back to sleep
  "no, open Chrome"             replaces the running task; other requests wait for it
  "yes" / "no" / "press it"     answers a question Freefall is asking on screen (audio/answers.py);
                                a new command there drops the question and runs instead
  "quit", "go to sleep"         back to sleep: only "Hey Freefall" is listened for
  "turn off hands-free"         turns the switch off until it is turned on again

When a task ends there is a sound, and for more than a quick command the result
in words ("Done. ..." or "Not done. ..."), so nobody has to watch the screen.

Everything else that is heard is dropped: not kept, logged or sent anywhere.
Requests take the same path as push to talk, so the safety gate, the mode and
the confirmations are the same.

While another app plays sound or uses the microphone (a video, a call), and
with the switch on "wake", every request needs the wake words.

The switch is the word in `<data_dir>/handsfree` ("on", "wake" or "off"), read
every second, so the app can change it without a restart. No file means off.
"""

from __future__ import annotations

import asyncio
import difflib
import re
import subprocess
import sys
import time
from collections.abc import AsyncIterator, Callable
from contextlib import aclosing
from pathlib import Path
from typing import Any

from ..name import NAME
from .answers import almost, answer
from .early import EarlyTranscriber
from .intent import command
from . import others as sounds
from .others import audio_in_use
from .stt import make_stt, voice_stays_local
from .utterance import clean_transcript, heard_speech, is_stop
from .vad import EnergyVAD

RATE = 16000
ARMED_S = 8.0  # after a bare "Hey Freefall", the next sentence started within this is the request
PUSH_TO_TALK_GAP_S = 1.5  # speech this close to a push to talk belongs to it
MAX_QUEUE = 5
FILTER_ON_S = 0.8  # a video or music plays for this long: filter it out (a short sound is not worth it)
FILTER_OFF_S = 4.0  # ... and stop this long after it ended
MIC_SILENT_S = 4.0  # no audio at all for this long: the input device changed, open it again
RETRY_S = 5.0
HOLD_S = 2.0  # a request that stops mid-sentence ("search YouTube for") waits this long for the rest
FOLLOW_S = 120.0  # this long after a request, everyday words count as a command too
STOPPED_S = 3.0  # "stop" this soon after a task ended was meant for the task
UNUSED_S = 10.0  # the speech model unused for this long is woken as soon as a voice begins
KEEP_S, KEEP_FOR_S = 45.0, 600.0  # ... and used this often for this long after a request
SLOW_S = 2.5  # understanding took longer than this: worth a line in the log
WORKING_S = 25.0  # a task running this long says so, then again at this pace
LISTEN_CHECK_S = 0.25  # how often, during speech, to look who else is using sound
ECHO_S = 30.0  # words Freefall said this recently, heard again, are its own voice
QUIET_DB = 13.0  # sound this far below the voice is the room, not the voice (measured in a noisy room)
LOW_DB = 8.0  # nothing within this of the voice for 1.2 s: the request is over
ROOM_DB = 6.0  # speech rises this far above the room as it was in the last seconds (a fan, a hum)
BLIP_MS = 200  # a knock or a key this short after the voice does not keep the request open
CHIME_S = 1.5  # speech that seems to begin this soon after our own sound is that sound
SPEAK_AFTER_S = 0.5  # the longest Freefall waits for the user to finish before it speaks
HANGOVER_MS = 750  # nobody releases a key here, so allow a little longer pause than push to talk

# What speech-to-text writes for the name, alone at the start of a sentence or
# after a greeting. "Freefall" is the old name. "Computer" needs the greeting:
# it is an everyday word.
_NAME = r"budd(?:y|ie)|free[\s-]?fall(?:s|ing)?"
_LOOSE = r"budd(?:y|ie|i|ah)|bud[iy]|bod(?:y|i|hi)|badd?[iy]|bhai|free[\s-]?(?:fall?|for|four|full|fault|fold|foal|pool|fool|ball|foul)(?:s|ing)?|three[\s-]?fall|computer"
# "Hey" in a noisy room: heard as "pay", "they" ...; only with the exact name after it.
_MISHEARD = r"pay|they|hate|may|here|hear|eh|ay|a"
# "Hey Freefall" in some accents; only as a phrase of its own.
_PHONE = r"(?:hey|here|hear)\W+free[\s-]?phones?"
_WAKE = re.compile(
    rf"^\W*(?:(?:hey|hay|he|hi|ok|okay|hello)\W+(?:{_LOOSE})|{_PHONE}(?=\W*$|\s*[,.!?:])|(?:{_MISHEARD})\W+(?:{_NAME})(?=\W*$|\s*[,.!?:])|(?:{_NAME})(?=\W*$|\s*[,.!?:]|\s+\w))\b\W*", re.I)
# "Buddy open Safari" is for the computer, "buddy up with him" is not.
_BARE = re.compile(r"^\W*budd(?:y|ie)\s+(?=\w)", re.I)
# A request does not end on these words: the speaker paused, the rest is coming.
_UNFINISHED = re.compile(
    r"\b(?:for|to|the|a|an|and|or|in|on|of|with|my|from|at|into|about|then|called|open|search|find|type|write"
    r"|google|(?:search|on) youtube)[\s,.…-]*$",
    re.I,
)
_OFF = re.compile(r"^(?:please\s+)?turn\s+off\s+hands[\s-]?free$", re.I)
_SLEEP = re.compile(
    r"^(?:(?:ok(?:ay)?|please)[\s,]+)?(?:quit|quid|quits|quip|quidge|quidditch|kuwait|exit|stop\s+listening|stop\s+now|go\s+to\s+sleep|good\s?bye|bye(?:[\s-]bye)?"
    r"|that'?s\s+all|(?:quit|stop|bye|good\s?bye)[\s,]+(?:buddy|free[\s-]?fall))$",
    re.I,
)
_END = re.compile(r"^(?:stop|quit)$", re.I)
# A task that ends with these words is waiting for the user, not done.
_WAITING = re.compile(r"\b(?:i\s+(?:can'?t|cannot|can\s?not|couldn'?t|could\s+not|still\s+need|need\s+you|wasn'?t\s+able)|tell\s+me\s+(?:to|when))\b", re.I)
_SENTENCES = re.compile(r"(?<=[.!?])\s+")
_FIRST = re.compile(r"(?<=[.!?])\s+(?=[A-Z])")
ANSWER_S = 30.0  # after Freefall asked something, the next sentence within this is the answer
ANSWER_AFTER_S = 0.4  # an answer that began before the question could be read is not one
# "No, open Chrome", "actually open Chrome": this one replaces the running task.
_INSTEAD = re.compile(r"^(?:no|wait|actually|instead)\b[\s,.]*(?=\S)", re.I)
_QUESTION_ECHO = re.compile(r"^.*\byes or no\b", re.I | re.S)
_awake: dict[str, bool] = {}  # by data dir: a reconnect of the app keeps it awake
AWAKE_KEPT_S = 600.0  # so does a restart this soon after the last request; else a new brain starts asleep


def awake_path(config: Any) -> Path:
    """Its age is the time since the last request; there is none while asleep."""
    return switch_path(config).with_name("handsfree-awake")


def was_awake(config: Any) -> bool:
    try:
        return 0 <= time.time() - awake_path(config).stat().st_mtime < AWAKE_KEPT_S
    except OSError:
        return False


def keep_awake(config: Any, on: bool) -> None:
    try:
        if on:
            awake_path(config).touch()
        else:
            awake_path(config).unlink(missing_ok=True)
    except OSError:
        pass  # then a restart starts asleep


def wake(text: str) -> str | None:
    """The request after the wake words, "" for the wake words alone, None without them."""
    m = _WAKE.match(text)
    if m and (bare := _BARE.match(text)) and command(text[bare.end() :]) is None:
        return None
    return text[m.end() :].strip() if m else None


def brief(text: str, most: int = 90) -> str:
    """The first sentence, cut at a comma or a word when it is long: a long
    answer is on screen, and nobody can talk while it is read out."""
    text = _FIRST.split(text, maxsplit=1)[0].rstrip(" .")
    if len(text) <= most:
        return text
    cut = text[:most]
    return cut[: max(cut.rfind(","), cut.rfind(";")) if max(cut.rfind(","), cut.rfind(";")) > 30 else cut.rfind(" ")].rstrip(" ,;.")


def switch_path(config: Any) -> Path:
    return Path(config.data_dir).expanduser() / "handsfree"


def setting(config: Any) -> str:
    """ "on" (commands without wake words), "wake" (wake words only) or "off"."""
    try:
        word = switch_path(config).read_text(encoding="utf-8").strip().lower()
    except (OSError, UnicodeDecodeError):
        return "off"
    return word if word in ("on", "wake") else "off"


def is_on(config: Any) -> bool:
    return setting(config) != "off"


def turn(config: Any, on: bool) -> None:
    path = switch_path(config)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.write_text("on\n" if on else "off\n", encoding="utf-8")


def chime(name: str) -> None:
    """A short, soft system sound: the microphone is open, and a long loud one hides a "stop" said over it."""
    if sys.platform == "darwin":
        subprocess.Popen(
            ["/usr/bin/afplay", "-v", "0.2", "-t", "0.5", f"/System/Library/Sounds/{name}.aiff"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )


async def mac_mic() -> AsyncIterator[bytes]:
    """The microphone; while a video or music plays, with the computer's own
    sound filtered out, so a request is heard over it and the video is not."""
    can_filter = True
    try:
        while True:
            filtered = sounds.echo_free
            since, looked, switch = 0.0, 0.0, False
            try:
                async with aclosing(_mac_mic(filtered)) as chunks:
                    async for pcm in chunks:
                        yield pcm
                        now = time.monotonic()
                        if now - looked < LISTEN_CHECK_S:
                            continue
                        looked = now
                        if (can_filter and sounds.video_playing()) == filtered:
                            since = 0.0
                            continue
                        since = since or now
                        users = sounds.sound_users() if filtered else []
                        if now - since >= (FILTER_OFF_S if filtered and not any(u[2] for u in users) else FILTER_ON_S if not filtered else 0):
                            switch = True
                            break
            except RuntimeError:
                if not filtered:
                    raise
                can_filter = False  # this microphone cannot do it: the wake words are needed over a video
                switch = True
            if not switch:
                return
            sounds.echo_free, sounds.changed = not filtered, time.monotonic()
    finally:
        sounds.echo_free = False


async def _mac_mic(filtered: bool) -> AsyncIterator[bytes]:
    """PCM16 mono at RATE from the default input, through AVAudioEngine. Ends
    when the device goes quiet for good (unplugged, switched); the caller
    opens it again. `filtered`: with Apple's echo cancellation."""
    import AVFoundation as av
    import numpy as np

    if av.AVCaptureDevice.authorizationStatusForMediaType_("soun") != 3:
        raise PermissionError("Buddy has no microphone permission")
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[bytes] = asyncio.Queue(maxsize=200)
    engine = av.AVAudioEngine.alloc().init()
    node = engine.inputNode()
    if filtered:
        ok, err = node.setVoiceProcessingEnabled_error_(True, None)
        if not ok:
            raise RuntimeError(f"no echo cancellation ({err})")
        node.setVoiceProcessingOtherAudioDuckingConfiguration_((False, 10))  # leave the video as loud as it may stay
    fmt = node.outputFormatForBus_(0)
    rate = float(fmt.sampleRate())
    if rate <= 0:
        raise RuntimeError("no microphone")

    def put(pcm: bytes) -> None:
        if not queue.full():
            queue.put_nowait(pcm)

    def tap(buffer, _when):
        n = int(buffer.frameLength())
        if not n:
            return
        wave = np.frombuffer(buffer.floatChannelData()[0].as_buffer(n), np.float32)
        at = np.arange(int(n * RATE / rate)) * rate / RATE
        pcm = (np.clip(np.interp(at, np.arange(n), wave), -1, 1) * 32767).astype(np.int16).tobytes()
        try:
            loop.call_soon_threadsafe(put, pcm)
        except RuntimeError:
            pass  # the loop is closing

    node.installTapOnBus_bufferSize_format_block_(0, 1024, fmt, tap)
    try:
        ok, err = engine.startAndReturnError_(None)
        if not ok:
            raise RuntimeError(f"the microphone did not start ({err})")
        while True:
            try:
                async with asyncio.timeout(MIC_SILENT_S):
                    chunk = await queue.get()
            except TimeoutError:
                return
            yield chunk
    finally:
        node.removeTapOnBus_(0)
        engine.stop()


def _sides(session) -> list:
    """What is written next to other tasks: slides and long texts."""
    return [side for name in ("decks", "papers") if (side := getattr(session, name, None))]


class HandsFree:
    """One app session's hands-free listener."""

    def __init__(
        self,
        session: Any,
        source: Callable[[], AsyncIterator[bytes]] = mac_mic,
        log: Callable[[str], None] = lambda _: None,
        sound: Callable[[str], None] = chime,
        others: Callable[[], str | bool] = audio_in_use,
    ):
        self.session, self.source, self.log = session, source, log
        self.sounded = 0.0  # when it last played a short sound

        def play(name: str) -> None:
            self.sounded = time.monotonic()
            sound(name)

        self.sound = play
        self.armed_until = 0.0
        self.last_problem = ""
        session.on_ask = self.asked
        session.ask_hint = self.how_to_answer
        session.on_finish = self.finished
        self.working: asyncio.Task | None = None
        self.told: list[tuple[float, str]] = []  # what Freefall said, to know its own voice
        self.others = others
        self.queue: list[tuple[str, bool]] = []  # requests said while a task runs: they run in order
        self.next: asyncio.Task | None = None
        self.others_heard: str | bool = False  # another app had the sound or the microphone when this speech began
        self.follow_until = 0.0
        self.ended = 0.0  # when the last task ended
        self.used = 0.0  # when the speech model was last used
        self.touching: asyncio.Task | None = None
        self.speaking = False  # speech is coming in, or being transcribed
        self.talking = False  # speech is coming in
        self.hushed = False  # Freefall went quiet for this speech
        self.dropped = False  # and it was nothing for Freefall
        self.repeated = ""
        self.looks: list[str | bool] = []  # who used sound, each time it looked during this speech
        self.held = ""  # an unfinished request
        self.held_named = False  # ... that came with the wake words
        self.held_until = 0.0
        self.holding: asyncio.Task | None = None

    @property
    def cfg(self) -> Any:
        return self.session.cfg

    @property
    def awake(self) -> bool:
        key = str(self.cfg.data_dir)
        if key not in _awake:
            _awake[key] = was_awake(self.cfg)
            if _awake[key]:
                self.log("hands-free: still awake")
        return _awake[key]

    @awake.setter
    def awake(self, on: bool) -> None:
        if on != self.awake:
            _awake[str(self.cfg.data_dir)] = on
            keep_awake(self.cfg, on)
            self.log("hands-free: awake" if on else "hands-free: asleep")

    async def finished(self, status: str, text: str, instant: bool, spoke: bool) -> None:
        """Say how a task ended, for a user who is not looking at the screen.
        The sound always plays; the words go to the app, which shows them and
        reads them out when "Speak replies" is on."""
        if self.working is not None:
            self.working.cancel()
            self.working = None
        if not self.awake:
            return
        self.ended = time.monotonic()
        if text.lower().startswith("not for me"):  # people talking (OVERHEARD_HINT): no sound, no words
            if self.queue and self.next is None:
                self.next = asyncio.create_task(self.run_next())
            return
        self.follow_until = time.monotonic() + FOLLOW_S
        if self.queue and self.next is None:
            self.next = asyncio.create_task(self.run_next())
        text = " ".join(text.split()).rstrip(" .")
        if spoke and text:
            self.told.append((time.monotonic(), text))
        waiting = text.endswith("?") or bool(_WAITING.search(text.replace("’", "'")))
        if status == "asked" or (status == "done" and waiting and (spoke or text.endswith("?"))):
            self.sound("Ping")
            if status == "done" and not spoke:  # else the question itself was already said
                await self.tell(text)
            # Reading it out takes about a second per 14 letters.
            self.armed_until = time.monotonic() + len(text) / 14 + ANSWER_S
            return
        if status == "done" and _WAITING.search(text.replace("’", "'")):
            status = "stopped"
        if status == "done":
            self.sound("Glass")
            if not instant:
                known = text.lower() not in ("", "done")
                await self.tell("Done." if spoke or not known else f"Done. {brief(text)}.")
            return
        self.sound("Basso")
        if status == "unverified":
            await self.tell("I did the steps, but I could not check that it worked.")
        else:
            await self.tell(f"Not done. {text[0].upper()}{text[1:]}."[:300] if text else "Not done.")

    async def run_next(self) -> None:
        """The oldest waiting request, once the finished task let go of the turn."""
        try:
            while self.session.turn_busy():
                await asyncio.sleep(0.02)
            request, named = self.queue.pop(0) if self.queue else ("", False)
        finally:
            self.next = None
        if request:
            try:
                await self.act(request, named)
            except Exception as exc:
                self.problem(f"{type(exc).__name__}: {exc}"[:200])

    async def still_working(self) -> None:
        while True:
            await asyncio.sleep(WORKING_S)
            if not self.session.turn_busy():
                return
            if self.awake and self.session.asking is None:
                await self.tell("Still working.")

    async def asked(self, what: str) -> None:
        if self.awake:
            self.sound("Ping")
            await self.tell(f"Okay to {what[:1].lower()}{what[1:60]}? Yes or no?")

    def how_to_answer(self) -> str:
        """What the card says under the question."""
        if not is_on(self.cfg):
            return ""
        if self.awake and setting(self.cfg) == "on" and self.others() != "other":
            return "Say “yes” or “no”"
        return f"Say “Hey {NAME}, yes” or “Hey {NAME}, no”"

    def problem(self, why: str) -> None:
        if why != self.last_problem:
            self.last_problem = why
            if why:
                self.log(f"hands-free: {why}")

    async def run(self) -> None:
        """Until cancelled: listen while the switch is on."""
        while True:
            if not is_on(self.cfg):
                self.last_problem = ""
                await asyncio.sleep(1.0)
                continue
            if not voice_stays_local(self.cfg):
                self.problem("off, it needs a speech model on this computer (Settings > Voice)")
                await asyncio.sleep(RETRY_S)
                continue
            try:
                await self.listen()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.problem(f"{type(exc).__name__}: {exc}"[:200])
                await asyncio.sleep(RETRY_S)

    async def listen(self) -> None:
        """One microphone run: ends when it is switched off or the device goes away."""
        stt = make_stt(self.cfg.stt, self.cfg)
        vad = EnergyVAD(rate=RATE, hangover_ms=HANGOVER_MS, quiet_db=QUIET_DB, blip_ms=BLIP_MS, low_db=LOW_DB, room_db=ROOM_DB)
        early: EarlyTranscriber | None = None
        started = looked = 0.0
        checked = time.monotonic()
        try:
            async with aclosing(self.source()) as chunks:
                async for pcm in chunks:
                    if self.last_problem != "listening":
                        self.problem("listening")
                    now = time.monotonic()
                    if now - checked >= 1.0:
                        checked = now
                        if not is_on(self.cfg):
                            self.problem("off")
                            return
                        if self.awake and not self.talking and now - self.used > KEEP_S and now < self.follow_until + KEEP_FOR_S:
                            self.touch(stt)
                    if self.talking and now - looked >= LISTEN_CHECK_S:
                        # A reply or a video that starts after this speech began counts too.
                        looked = now
                        who = self.who(started)
                        ding = -0.2 < started - self.sounded < CHIME_S  # it began with our own sound, not with the user
                        if who == "own" and not self.others_heard and not ding:
                            # Both began at the same time: the user goes on, Freefall goes quiet.
                            if not self.hushed:
                                self.hushed = True
                                await self.session.emit("handsfree.heard", text="")
                        else:
                            self.note_others(who)
                    fed = False
                    for ev in vad.feed(pcm, emit_speech=False):
                        if ev.kind == "start":
                            started, self.speaking, self.talking = now, True, True
                            if now - self.used > UNUSED_S:
                                self.touch(stt)
                            before, self.looks = self.others_heard, []
                            self.note_others(self.others())
                            looked, self.hushed, self.dropped = now, False, False
                            if self.awake and (before == "other") != (self.others_heard == "other"):
                                uses = "uses" if self.others_heard == "other" else "stopped using"
                                self.log(f"hands-free: another app {uses} sound")
                            early = EarlyTranscriber(stt, RATE, noise_db=vad.noise_db)
                            fed = True  # the pre-roll
                        elif ev.kind == "end":
                            self.talking = False
                            who = self.who(started)
                            if not (self.hushed and who == "own"):
                                self.note_others(who)
                            run, early, fed = early, None, True
                            try:
                                await self.utterance(stt, ev.pcm, run, started)
                            finally:
                                self.speaking = False
                            if self.hushed and self.dropped:
                                self.repeat()
                    if early is not None and not fed:
                        early.feed(pcm, vad.utterance)
            self.last_problem = ""  # it is opened again: that is worth a line
        finally:
            if early is not None:
                early.cancel()
            self.speaking = self.talking = False
            self.drop_held()
            if self.working is not None:
                self.working.cancel()
                self.working = None

    def touch(self, stt: Any) -> None:
        """Have the speech model back in memory by the time the sentence is over."""
        self.used = time.monotonic()
        if (use := getattr(stt, "touch", None)) is None or (self.touching is not None and not self.touching.done()):
            return

        async def run() -> None:
            try:
                await use()
            except Exception as exc:
                self.problem(f"speech model: {type(exc).__name__}")

        self.touching = asyncio.create_task(run())

    def who(self, started: float) -> str | bool:
        """Who uses sound now. Speech that began before the filter came on may be the video's own."""
        return "other" if started < sounds.changed else self.others()

    def note_others(self, now: str | bool) -> None:
        """Who used sound during this speech: another app when it did for half
        of it (a notification is over sooner), else Freefall itself."""
        self.looks.append(now)
        if 2 * self.looks.count("other") >= len(self.looks):
            self.others_heard = "other"
        else:
            self.others_heard = next((w for w in self.looks if w and w != "other"), "")

    async def tell(self, text: str) -> None:
        until = time.monotonic() + SPEAK_AFTER_S
        while self.talking and time.monotonic() < until:  # not over the user
            await asyncio.sleep(0.05)
        self.told = [(t, w) for t, w in self.told if time.monotonic() - t < ECHO_S][-5:]
        self.told.append((time.monotonic(), text))
        await self.session.emit("say", text=text)

    def after_own(self, text: str) -> str:
        """What the user said right after Freefall's own voice in one stretch of
        sound ("Still working. Stop." is "Stop"); `text` when it was not heard."""
        if not self.spoke_too():
            return text
        found = list(re.finditer(r"\w+", text))
        heard = [m.group().lower() for m in found]
        for at, words in reversed(self.told):
            said = re.findall(r"\w+", words.lower())
            if not said or time.monotonic() - at > ECHO_S:
                continue
            blocks = difflib.SequenceMatcher(None, heard, said, autojunk=False).get_matching_blocks()
            end = max((b.a + b.size for b in blocks if b.size and b.b + b.size == len(said)), default=0)
            if end and sum(b.size for b in blocks if b.a < end) >= 0.6 * end:
                return text[found[end - 1].end() :].strip(" .,!?\"'”’")
        # A word of it was misheard: leave out the sentences that are mostly its own.
        parts = _SENTENCES.split(text.strip())
        own = 0
        while own < len(parts) and self.own_words(parts[own], 1, 0.5):
            own += 1
        if own:
            return " ".join(parts[own:]).strip(" .,!?\"'”’")
        if self.others_heard == "own":
            # Its last word was misheard: a stop or quit said after it still counts.
            last = re.split(r"[.!?]\s+", text.strip())[-1].strip(" .!?")
            if is_stop(last) or _SLEEP.match(last):
                return last
        return text

    def repeat(self) -> None:
        """A noise or other talk cut Freefall off: say the last thing again, once."""
        if self.told and self.told[-1][1] != self.repeated and time.monotonic() - self.told[-1][0] < ECHO_S:
            self.repeated = self.told[-1][1]
            self.repeating = asyncio.create_task(self.tell(self.repeated))

    def ignored(self, why: str) -> None:
        """For brain.log, while awake: the reason only, never what was said."""
        self.dropped = True
        if self.awake:
            self.log(f"hands-free: ignored speech ({why})")

    def spoke_too(self) -> bool:
        """Freefall spoke at some moment of this speech. If not, "rotate it to
        the right" after "Rotated it to the right" is the user, not an echo."""
        return self.others_heard == "own" or self.hushed or "own" in self.looks

    def own_words(self, text: str, least: int = 3, share: float = 0.6) -> bool:
        """The microphone heard what Freefall just said, or a part of it."""
        if not self.spoke_too():
            return False
        heard = re.findall(r"\w+", text.lower())
        for at, words in self.told:
            said = re.findall(r"\w+", words.lower())
            if len(heard) < least or time.monotonic() - at > ECHO_S:
                continue
            blocks = difflib.SequenceMatcher(None, heard, said, autojunk=False).get_matching_blocks()
            if sum(b.size for b in blocks) >= (share if len(heard) > 2 else 1) * len(heard):
                return True
        return False

    def drop_held(self) -> None:
        self.held = ""
        if self.holding is not None and self.holding is not asyncio.current_task():
            self.holding.cancel()
        self.holding = None

    async def finish_held(self) -> None:
        """No rest came: run what was said."""
        await asyncio.sleep(HOLD_S)
        while self.speaking:
            await asyncio.sleep(0.05)
        request, self.held, self.holding = self.held, "", None
        # Without the wake words, half a sentence is not enough to act on.
        if request and (self.held_named or len(request.split()) > 2):
            try:
                await self.act(request, self.held_named)
            except Exception as exc:
                self.problem(f"{type(exc).__name__}: {exc}"[:200])

    def push_to_talk(self, started: float) -> bool:
        """The talk keys were held during this speech: it is not ours."""
        s = self.session
        busy = s.transcription is not None and not s.transcription.done()
        return bool(s.audio) or busy or s.talked_at >= started - PUSH_TO_TALK_GAP_S

    async def utterance(self, stt: Any, pcm: bytes, early: EarlyTranscriber | None, started: float) -> None:
        if self.push_to_talk(started) or self.session.live is not None or not heard_speech(pcm, RATE):
            if early is not None:
                early.cancel()
            self.ignored("no clear speech in the sound")
            return
        begun = time.monotonic()
        try:
            text = await early.take() if early is not None else None
            if text is None:
                text = await stt.transcribe(pcm, RATE)
        except Exception as exc:
            self.problem(f"could not transcribe ({type(exc).__name__})")
            return
        self.used = time.monotonic()
        if self.used - begun > SLOW_S:
            self.log(f"hands-free: slow, {self.used - begun:.1f} s to understand {len(pcm) / 2 / RATE:.1f} s of speech")
        if not text.strip():
            self.ignored("no words understood")
        if not self.push_to_talk(started):
            await self.said(clean_transcript(text), started)

    async def said(self, text: str, started: float) -> None:
        """Act on one transcript. Only a request, a stop or the switch does anything."""
        s = self.session
        rest = self.after_own(text)
        after_own = rest != text.strip(" .,!?\"'”’")
        if after_own:
            text = rest
        if not text:
            self.dropped = True
            return
        last = _SENTENCES.split(text.strip())[-1].strip(" .!?-")
        if self.awake and last != text and _END.match(last):
            text = last  # "- She's here. - Quit.": other talk, then the word on its own
        # A ringing tone is understood as words too, often "Bye.", also before and after what is
        # said over it: a "stop" in there counts, and else only clear commands do.
        rings = sounds.ringing()
        if self.awake and rings and any(is_stop(part) for part in _SENTENCES.split(text.strip())):
            text = "stop"
        request = wake(text)
        named = request is not None
        if is_stop(text) or (request and is_stop(request)):
            self.queue.clear()
            self.armed_until = 0.0
            self.drop_held()
            if s.turn_busy() or any(side.busy for side in _sides(s)):
                await s.stop()
                self.sound("Pop")
                if rings:
                    await s.emit("handsfree.heard", text="")
            elif rings and (self.awake or named):
                self.sound("Pop")
                await s.emit("handsfree.heard", text="")  # the app stops what rings; no reason to sleep
            elif self.awake and time.monotonic() - self.ended < STOPPED_S:
                self.sound("Pop")
                await s.emit("handsfree.heard", text="")
            elif self.awake:
                self.sound("Pop")
                await s.emit("handsfree.heard", text="")  # a slideshow ends too
                await self.sleep()
            return
        words = (text if request is None else request).strip(" .!?")
        if s.asking is not None and (echo := _QUESTION_ECHO.match(words)):
            # The microphone heard our own question, and perhaps the answer right after it.
            words = words[echo.end() :].strip(" .!?")
            if not words:
                return
        if s.asking is not None and (
            named or (self.awake and self.others_heard in (False, "", "own"))
        ):
            key, asked = s.asking
            what, light = getattr(s, "asking_about", ("", False))
            reply = answer(words, what, light)
            if reply and started < asked + ANSWER_AFTER_S:
                reply = None
            if reply is not None:
                self.follow_until = time.monotonic() + FOLLOW_S
                await s.emit("handsfree.heard", text=words)  # the card on screen goes away
                s.resolve(key, reply)
                return
            if almost(words) and started >= asked + ANSWER_AFTER_S:
                await self.tell("Please say yes or no.")
                return
        if rings and not named and _SLEEP.match(words):
            self.ignored("something rings")
            return
        if (named or self.awake) and _SLEEP.match(words):
            self.armed_until = 0.0
            self.drop_held()
            self.queue.clear()
            if s.turn_busy():
                await s.stop()
            self.sound("Pop")
            await self.sleep()
            return
        if named and not self.awake:
            self.awake = True
            self.follow_until = time.monotonic() + FOLLOW_S
        if request is None and self.own_words(text):
            self.ignored("its own voice")
            return
        held = self.held if started < self.held_until else ""
        if request is None and held:
            request, named = f"{held.rstrip(' ,.…-')} {text}", self.held_named
        elif request is None and started < self.armed_until and (after_own or self.others_heard != "own"):
            request, named = text, True
        elif request is None:
            clear = not self.others_heard or (after_own and self.others_heard == "own")
            if self.awake and setting(self.cfg) == "on" and clear:
                request = command(text, following=(started < self.follow_until or s.turn_busy()) and not rings)
                if request is None and any(side.asked(text) for side in _sides(s)):
                    request = text.strip()
            if request is None:
                self.ignored("not a command" if clear else f"sound from {sounds.last_other or 'another app'}" if self.others_heard == "other" else "it was speaking itself")
                return  # not for Freefall: forget it
        self.armed_until = 0.0
        self.drop_held()
        if not request:
            self.armed_until = time.monotonic() + ARMED_S
            self.sound("Tink")
            await s.emit("handsfree.heard", text="", listening=ARMED_S)  # seen as well as heard
            return
        if _OFF.match(request.strip(" .!?")):
            turn(self.cfg, False)
            self.awake = False
            self.sound("Pop")
            return
        if _UNFINISHED.search(request):
            self.held, self.held_named, self.held_until = request, named, time.monotonic() + HOLD_S
            self.holding = asyncio.create_task(self.finish_held())
            return
        await self.act(request, named)

    async def sleep(self) -> None:
        self.awake = False
        await self.tell(f"Sleeping. Say “Hey {NAME}” to wake me.")

    async def act(self, request: str, named: bool = True) -> None:
        s = self.session
        if self.awake:
            keep_awake(self.cfg, True)
        self.sound("Tink")
        if s.turn_busy():
            instead = _INSTEAD.match(request)
            # A task that waits for an answer goes nowhere: this command is the answer.
            if not instead and s.asking is None and len(self.queue) < MAX_QUEUE:
                self.queue.append((request, named))  # after the running one
                self.follow_until = time.monotonic() + FOLLOW_S
                return
            self.queue.clear()
            await s.stop()
            request = request[instead.end() :] if instead else request
        s.request_pointer = None
        # The app takes requests again after Esc or Stop, as for a typed one.
        await s.emit("handsfree.heard", text=request)
        self.follow_until = time.monotonic() + FOLLOW_S
        s.overheard = not named  # the planner may then say it was not for it
        try:
            await s.heard(request)
        finally:
            s.overheard = False
        if self.working is not None:
            self.working.cancel()
        self.working = asyncio.create_task(self.still_working())
