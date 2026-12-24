"""Is another app playing sound or using the microphone right now (macOS)?

A video that says "click subscribe" and a call with a colleague are not
requests, so hands-free then needs its wake words. Only the on/off state of
each process is read from Core Audio, never any sound.
"""

from __future__ import annotations

import ctypes
import os
import sys
import time

# Siri's own listener (always on), our chimes, and the `say` tool the spoken tests use.
_IGNORED = {"corespeechd", "afplay", "say"}
# Plays the sound of a timer or an alarm that rings, and of every notification: never words.
_RINGS = "NotificationCenter"
RANG_S = 5.0  # "stop" this soon after it was heard was meant for it
_GLOBAL = int.from_bytes(b"glob", "big")


class _Address(ctypes.Structure):
    _fields_ = [("selector", ctypes.c_uint32), ("scope", ctypes.c_uint32), ("element", ctypes.c_uint32)]


def _address(code: str) -> _Address:
    return _Address(int.from_bytes(code.encode(), "big"), _GLOBAL, 0)


def _name(pid: int) -> str:
    buf = ctypes.create_string_buffer(256)
    ctypes.CDLL("/usr/lib/libproc.dylib").proc_name(pid, buf, 256)
    return buf.value.decode("utf-8", "replace")


echo_free = False  # the microphone filters out what this computer plays (handsfree.mac_mic)
changed = 0.0  # when that was last switched (time.monotonic)
rang = float("-inf")  # when `audio_in_use` last found something ringing (time.monotonic)
last_other = ""  # the name of the app `audio_in_use` last answered "other" for


def audio_in_use() -> str:
    """ "other": another app; "own": only Freefall itself is speaking; "" no
    one, or it cannot be read (before macOS 14.2)."""
    global last_other, rang
    found = ""
    for pid, _plays, records in sound_users():
        if pid == os.getppid():  # the app that started this brain: reading a reply out
            found = "own"
        elif not records and _name(pid) == _RINGS:
            rang = time.monotonic()
        elif not (echo_free and not records):  # a filtered video is not heard at all
            last_other = _name(pid)
            return "other"
    return found


def _counts(name: str, records: bool) -> bool:
    """A sound player that has just ended has no name any more: our own chime, for a moment."""
    return name not in _IGNORED and bool(name or records)


def ringing() -> bool:
    """A timer, an alarm or a notification sounds, or did a moment ago."""
    return time.monotonic() - rang < RANG_S


def video_playing() -> bool:
    """Another app plays sound and nobody else uses the microphone. In a call
    the microphone is left alone: filtering it changes what the call gets."""
    users = sound_users()
    return any(plays and pid != os.getppid() for pid, plays, _ in users) and not any(records for _, _, records in users)


def sound_users() -> list[tuple[int, bool, bool]]:
    """(process, plays sound, uses the microphone) of the others."""
    if sys.platform != "darwin":
        return []
    found: list[tuple[int, bool, bool]] = []
    try:
        ca = ctypes.CDLL("/System/Library/Frameworks/CoreAudio.framework/CoreAudio")

        def value(obj: int, code: str) -> int:
            out, size = ctypes.c_uint32(0), ctypes.c_uint32(4)
            err = ca.AudioObjectGetPropertyData(
                ctypes.c_uint32(obj), ctypes.byref(_address(code)), 0, None, ctypes.byref(size), ctypes.byref(out)
            )
            return 0 if err else out.value

        size = ctypes.c_uint32(0)
        where = _address("prs#")
        if ca.AudioObjectGetPropertyDataSize(ctypes.c_uint32(1), ctypes.byref(where), 0, None, ctypes.byref(size)):
            return found
        ids = (ctypes.c_uint32 * (size.value // 4))()
        if ca.AudioObjectGetPropertyData(
            ctypes.c_uint32(1), ctypes.byref(where), 0, None, ctypes.byref(size), ids
        ):
            return found
        for obj in ids:
            plays, records = bool(value(obj, "piro")), bool(value(obj, "piri"))
            if plays or records:
                pid = value(obj, "ppid")
                if pid != os.getpid() and _counts(_name(pid), records):
                    found.append((pid, plays, records))
    except (OSError, AttributeError):
        pass
    return found
