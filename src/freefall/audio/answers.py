"""What people say to a question on screen ("Press Enter? Say yes or no").

A yes is only a yes when the whole sentence is one: "yes I had lunch" approves
nothing. What is asked may be named ("press it", "yes, delete it"). "Okay" and
"sure" are said to other people all the time, so they count only for a
question where little can go wrong (`light`).
"""

from __future__ import annotations

import re

_CLEAR = r"yes|confirm(?:ed)?|approved?"
_DO = r"go ahead(?: and)?|do (?:it|that)|(?:allow|accept|press|click|tap|push|hit|run) (?:it|that|this)"
_CASUAL = (
    r"yeah|yep|yup|ok(?:ay)?|sure|all\s?right|fine|of course|absolutely|definitely|correct|right|continue|proceed|now|go on"
    r"|no problem|why not|(?:yes )?you (?:can|may)|(?:it|that)'?s (?:ok(?:ay)?|fine|right)|please do"
)
_FILL = r"please|just|right now|now|thanks?|thank you|buddy|free\s?fall|i (?:confirm|agree|allow it)|i'?m sure"
_YES = re.compile(rf"^(?:(?:{_FILL}|{_CASUAL})\s+)*(?:{_CLEAR}|{_DO})(?:\s+(?:{_CLEAR}|{_CASUAL}|{_FILL}|{_DO}))*$", re.I)
_LIGHT = re.compile(rf"^(?:(?:{_FILL})\s+)*(?:{_CLEAR}|{_CASUAL}|{_DO})(?:\s+(?:{_CLEAR}|{_CASUAL}|{_FILL}|{_DO}))*$", re.I)
_NO = re.compile(
    r"^(?:(?:no|nope|nah)(?: (?:no|nope|thanks?|thank you|stop|wait|cancel(?: (?:it|that))?|not now|never|never ?mind|please))*"
    r"|(?:(?:no|please) )*(?:don'?t|do not)(?! (?:worry|know|forget|mind|care|think))(?: \w+){0,3}|(?:please )?(?:cancel|deny|skip|refuse|reject|leave)(?: (?:it|that|this))?"
    r"|never ?mind|not now)(?: please)?$",
    re.I,
)
# Small words around the thing itself: "press the enter key now", "delete that alarm".
_SMALL = frozenset(
    "yes yeah yep yup okay ok sure please just now it that this them these the a my to in and go ahead you can may key button"
    " box mac computer pc laptop alarm message email file window app right".split()
)
# How people name an action, by the word the line or the button has for it.
_SAME = {
    "return": "enter return submit",
    "press": "press hit push tap click",
    "click": "click press tap push hit select choose",
    "double": "open click",
    "type": "type write enter",
    "open": "open launch start",
    "restart": "restart reboot",
    "shut": "shut down turn off",
    "sleep": "sleep put",
    "off": "turn off",
    "delete": "delete remove erase",
    "remove": "remove delete",
    "send": "send submit post",
}
_DEEDS = frozenset(
    "press hit push tap click select choose type write enter open launch start restart reboot shut turn put delete remove erase send"
    " submit post save close quit pay buy order publish share upload install move replace discard reset sign log empty return".split()
)


def answer(words: str, what: str = "", light: bool = False) -> bool | None:
    """True, False, or None when `words` do not answer the question. `what` is
    the line asked about, as the brain writes it: `press return (…)`."""
    said = re.sub(r"[^\w\s']", " ", words.lower().replace("’", "'"))
    said = " ".join(said.split())
    if not said:
        return None
    if _NO.match(said):
        return False
    if _YES.match(said) or (light and _LIGHT.match(said)):
        return True
    named = set(re.findall(r"\w+", what.lower()))
    named |= {w[:-1] for w in named if w.endswith("s")}  # "deletes the alarm"
    same = named.union(*(_SAME[w].split() for w in named if w in _SAME))
    heard = said.replace("'", "").split()
    deeds = [w for w in heard if w in _DEEDS]
    if deeds and len(heard) <= 8 and all(w in same for w in deeds) and all(w in same or w in _SMALL for w in heard):
        return True
    return None


def almost(words: str) -> bool:
    """A casual yes, where the question needs a clear one."""
    return bool(_LIGHT.match(" ".join(re.sub(r"[^\w\s']", " ", words.lower().replace("’", "'")).split())))
