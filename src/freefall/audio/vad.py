"""Energy VAD with adaptive noise floor and hangover. Pure Python.

The utterance ends after `hangover_ms` of silence. A steady sound below the
speech level (a fan or a hum close to the mic) is not silence to an energy
gate, so on its own it would keep the utterance open until it stops or
`max_utterance_s`. Noise escape: once the sound after the speech has stayed
at least `noise_escape_db` under its loudest part and within
`noise_steady_db` of one level for `noise_escape_ms`, the utterance ends
anyway. Speech rises and falls by more than that from syllable to syllable,
so it is never taken for that noise.
A shorter hangover was measured and dropped: below 500 ms it cut off words
said after a short pause (docs/benchmarks.md, end-of-speech replay).
"""

from __future__ import annotations

import array
import math
from dataclasses import dataclass, field


def rms_dbfs(pcm: bytes) -> float:
    s = array.array("h")
    s.frombytes(pcm[: len(pcm) // 2 * 2])
    if not s:
        return -120.0
    acc = sum(x * x for x in s) / len(s)
    if acc <= 0:
        return -120.0
    return 20 * math.log10(math.sqrt(acc) / 32768.0)


@dataclass
class VADEvent:
    kind: str  # start | speech | end
    pcm: bytes = b""  # whole utterance so far (speech) or final (end)
    t: float = 0.0  # seconds since stream start


@dataclass
class EnergyVAD:
    rate: int = 16000
    margin_db: float = 12.0  # above the noise floor
    min_db: float = -45.0  # absolute floor for speech
    start_ms: int = 90  # speech needed to open
    hangover_ms: int = 500  # silence needed to close
    noise_escape_ms: int = 750  # steady noise this long after speech closes too (0: off)
    noise_escape_db: float = 10.0  # at least this far below the loudest speech
    noise_steady_db: float = 6.0  # and within this range of levels the whole time
    # For a microphone that is always open, in a room with uneven sounds (0: off):
    # sound this far below the voice counts as silence, and so does a short
    # one (`blip_ms`) that is `noise_escape_db` below it.
    quiet_db: float = 0.0
    blip_ms: int = 0
    # Nothing this close to the voice for this long: over, whatever the fan does (0: off).
    low_db: float = 0.0
    low_ms: int = 1200
    pair_db: float = 3.0
    single_db: float = 10.0
    # Learn the room (0: off): its level is the quieter part of the last
    # `room_s` without a voice, and speech is what rises this far above it. A
    # sound that hardly changes for `steady_s` is the room too, however loud:
    # a fan is then not a voice, and nobody speaks that evenly.
    room_db: float = 0.0
    room_s: float = 8.0
    steady_s: float = 3.0
    _room: list[float] = field(default_factory=list)
    _last: list[float] = field(default_factory=list)
    max_utterance_s: float = 20.0
    noise_db: float = -60.0
    _voiced_samples: int = 0
    _silent_samples: int = 0
    _steady_samples: int = 0  # how long the sound has been steady and quiet
    _steady_lo: float = 0.0  # the range of levels in that run
    _steady_hi: float = 0.0
    _peak_db: float = -120.0  # loudest chunk of this utterance
    _loud: list[float] = field(default_factory=list)  # the three loudest chunks; one bang is not a voice
    _blip_samples: int = 0
    _low_samples: int = 0
    _active: bool = False
    _buf: bytearray = field(default_factory=bytearray)
    _pre: list[bytes] = field(default_factory=list)
    _total_samples: int = 0

    @property
    def _t(self) -> float:
        return self._total_samples / self.rate

    def feed(self, pcm: bytes, *, emit_speech: bool = True) -> list[VADEvent]:
        """Process every sample. Callers can skip the growing speech snapshot between partials."""
        # Count PCM16 samples so fractional milliseconds survive across chunks.
        if not pcm:
            return []
        samples = len(pcm) // 2
        self._total_samples += samples
        db = rms_dbfs(pcm)
        voiced = db > max(self.min_db, self.noise_db + self.margin_db)
        hum = False
        if self.room_db:
            per_s = self.rate / max(1, samples)
            self._last = [*self._last, db][-max(1, round(self.steady_s * per_s)) :]
            level = sorted(self._last)
            hum = len(level) >= self.steady_s * per_s - 1 and (
                level[int(len(level) * 0.95)] - level[int(len(level) * 0.05)] < self.noise_steady_db
            )
            if hum:
                self._room = list(self._last)
            elif not self._active:
                self._learn([db], per_s)
            if len(self._room) >= per_s:  # a second or more is known
                self.noise_db = sorted(self._room)[int(len(self._room) * 0.3)]
            voiced = db > max(self.min_db, self.noise_db + self.room_db)
        if not self.room_db and not voiced and not self._active:
            self.noise_db = 0.95 * self.noise_db + 0.05 * db
        out: list[VADEvent] = []
        if not self._active:
            self._pre = (self._pre + [pcm])[-10:]
            self._voiced_samples = self._voiced_samples + samples if voiced else 0
            self._peak_db = max(self._peak_db, db) if voiced else -120.0
            if self._voiced_samples * 1000 >= self.start_ms * self.rate:
                self._active = True
                self._silent_samples = 0
                self._steady_samples = 0
                self._loud, self._blip_samples, self._low_samples = [], 0, 0
                self._buf = bytearray(b"".join(self._pre))
                out.append(VADEvent("start", t=self._t))
            return out
        self._buf.extend(pcm)
        if voiced:
            self._peak_db = max(self._peak_db, db)
        near = not self._loud or db >= self._voice_db() - self.low_db
        self._low_samples = 0 if near else self._low_samples + samples
        if self._still_talking(db, voiced, samples):
            self._silent_samples = 0
        else:
            self._silent_samples += samples
            if self.room_db and not voiced:
                self._learn([db], self.rate / max(1, samples))
        self._steady(db, voiced, samples)
        if emit_speech:
            out.append(VADEvent("speech", bytes(self._buf), self._t))
        escaped = self.noise_escape_ms > 0 and self._steady_samples * 1000 >= self.noise_escape_ms * self.rate
        if escaped and not self.room_db:
            # That steady sound is the room now: the next request has to rise
            # above it, and the noise alone opens nothing.
            self.noise_db = max(self.noise_db, self._steady_hi)
        if (
            self._silent_samples * 1000 >= self.hangover_ms * self.rate
            or escaped
            or hum
            or (self.low_db > 0 and self._low_samples * 1000 >= self.low_ms * self.rate)
            or len(self._buf) / 2 / self.rate >= self.max_utterance_s
        ):
            out.append(VADEvent("end", bytes(self._buf), self._t))
            if self.room_db and self._silent_samples * 1000 < self.hangover_ms * self.rate:
                per_s = self.rate / max(1, samples)  # not silence, so what came last is how the room sounds now
                self._learn(self._last[-round(per_s) :] * 3, per_s)
            self._active = False
            self._voiced_samples = 0
            self._peak_db = -120.0
            self._buf = bytearray()
            self._pre = []
        return out

    def _learn(self, levels: list[float], per_s: float) -> None:
        self._room = [*self._room, *levels][-max(1, round(self.room_s * per_s)) :]

    def _voice_db(self) -> float:
        """How loud the voice is. One bang is not a voice, so the loudest chunk
        alone counts for less; but "quit" is only one or two chunks long, and
        then the third loudest is already the room."""
        a, b, c = [-120.0] * (3 - len(self._loud)) + self._loud
        return max(a, b - self.pair_db, c - self.single_db)

    def _still_talking(self, db: float, voiced: bool, samples: int) -> bool:
        if not self.quiet_db:
            return voiced
        if not voiced:
            self._blip_samples = 0
            return False
        self._loud = sorted([*self._loud, db])[-3:]
        top = self._voice_db()
        if db < top - self.quiet_db:
            self._blip_samples = 0
            return False
        self._blip_samples += samples
        short = self._blip_samples * 1000 <= self.blip_ms * self.rate
        return not (short and self._silent_samples and db < top - self.noise_escape_db)

    def utterance(self) -> bytes:
        """The open utterance so far (pre-roll included), or b"" between utterances."""
        return bytes(self._buf) if self._active else b""

    def _steady(self, db: float, voiced: bool, samples: int) -> None:
        """Track the run of quiet, steady sound (see the module doc). Silence
        neither extends nor breaks it: the hangover handles silence."""
        if not voiced:
            return
        top = self._voice_db() if self.quiet_db and self._loud else self._peak_db
        if db > top - self.noise_escape_db:
            self._steady_samples = 0  # speech-loud: not noise
            return
        lo, hi = min(self._steady_lo, db), max(self._steady_hi, db)
        if self._steady_samples and hi - lo <= self.noise_steady_db:
            self._steady_lo, self._steady_hi = lo, hi
            self._steady_samples += samples
        else:  # the first quiet chunk, or the level moved: a new run starts here
            self._steady_lo = self._steady_hi = db
            self._steady_samples = samples

    def flush(self) -> list[VADEvent]:
        if self._active and self._buf:
            self._active = False
            self._voiced_samples, self._peak_db, self._pre = 0, -120.0, []
            pcm, self._buf = bytes(self._buf), bytearray()
            return [VADEvent("end", pcm, self._t)]
        return []
