"""Alarms, timers and the stopwatch by voice, without a model (personal build).

`match` turns "wake me up at half past six" into the name `system alarm 06:30`,
which FreefallClient/ClockControl.swift carries out in Apple's Clock. Anything
that says more than a time (a label, "every weekday") is left to the model.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta

_UNITS = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
_TENS = {w: 10 * n for n, w in enumerate("twenty thirty forty fifty".split(), 2)}
_WORDS = {w: n for n, w in enumerate(_UNITS)} | _TENS
_WORD = r"(?:" + "|".join(sorted(_WORDS, key=len, reverse=True)) + r")"
_N = rf"(?:\d{{1,3}}|(?:{'|'.join(_TENS)})[\s-]+(?:{'|'.join(_UNITS[1:10])})|{_WORD}|an?)"


def _number(s: str) -> int | None:
    s = s.lower().strip()
    if s.isdigit():
        return int(s)
    if s in ("a", "an"):
        return 1
    parts = re.split(r"[\s-]+", s)
    if len(parts) == 2 and parts[0] in _TENS and parts[1] in _UNITS[1:10]:
        return _TENS[parts[0]] + _WORDS[parts[1]]
    return _WORDS.get(s)


# ------------------------------------------------------------------ lengths
_PART = re.compile(rf"^(?P<n>{_N})(?P<half>\s+and\s+a\s+half)?[\s-]*(?P<u>hours?|hrs?|minutes?|mins?|seconds?|secs?)(?P<half2>\s+and\s+a\s+half)?$", re.I)
_SIZE = {"h": 3600, "m": 60, "s": 1}


def length(text: str) -> int | None:
    """Seconds in "10 minutes", "an hour and a half", "1 hour 20 minutes"."""
    s = " ".join(text.lower().split())
    if m := re.fullmatch(r"(?:a\s+)?half\s+(?:an?\s+|a\s+)?(hour|minute)", s):
        return _SIZE[m[1][0]] // 2
    if m := re.fullmatch(r"(?:a\s+)?quarter\s+of\s+an\s+hour", s):
        return 900
    total, last = 0, 7200
    unit = r"(?:hours?|hrs?|minutes?|mins?|seconds?|secs?)"
    for part in re.findall(rf"{_N}(?:\s+and\s+a\s+half)?[\s-]*{unit}(?:\s+and\s+a\s+half)?", s):
        m = _PART.match(part)
        size, n = _SIZE[m["u"][0]], _number(m["n"])
        if n is None or size >= last:
            return None
        total, last = total + n * size + (size // 2 if m["half"] or m["half2"] else 0), size
        s = s.replace(part, "", 1)
    return total if 0 < total < 86400 and re.fullmatch(r"(?:\s|,|and)*", s) else None


# -------------------------------------------------------------------- times
_AMPM = r"(?P<ap>[ap]\.?\s?m\b\.?)"
_DAYPART = r"(?:\s+(?:in\s+the\s+(?P<part>morning|afternoon|evening)|at\s+(?P<night>night)))"
_CLOCK = [
    re.compile(rf"^(?P<h>\d{{1,2}})\s*[:.]\s*(?P<m>\d{{2}})\s*{_AMPM}?{_DAYPART}?$", re.I),
    re.compile(rf"^(?P<h>\d{{1,2}})(?P<m>[0-5]\d)\s*{_AMPM}?{_DAYPART}?$", re.I),  # "730 am"
    re.compile(rf"^(?P<h>\d{{1,2}}|{_WORD})(?:\s+(?P<m>[0-5]\d|(?:oh\s+)?{_WORD}|(?:{'|'.join(_TENS)})[\s-]+{_WORD}))?(?:\s+o'?\s?clock)?\s*{_AMPM}?{_DAYPART}?$", re.I),
]
_PAST = re.compile(rf"^(?P<m>half|a?\s?quarter|{_N})(?:\s+minutes?)?\s+(?P<way>past|after|to|before)\s+(?P<h>\d{{1,2}}|{_WORD})\s*{_AMPM}?{_DAYPART}?$", re.I)


def time_of_day(text: str, now: datetime, morning: bool = False) -> tuple[int, int] | None:
    """(hour, minute) on the 24-hour clock. Without am or pm: the next one from
    `now` ("7" at 9 in the evening is 7 in the morning); `morning`: am."""
    s = " ".join(text.strip(" .,!?").split())
    day = None
    if m := re.search(r"^(?:(tomorrow|today|tonight|this\s+(?:morning|afternoon|evening))\s+(?:at\s+)?)|(?:\s+(tomorrow|today|tonight|this\s+(?:morning|afternoon|evening)))(\s+morning|\s+evening|\s+night)?$", s, re.I):
        day = " ".join((m[1] or m[2]).lower().split()) + (m[3] or "").lower()
        s = (s[: m.start()] + s[m.end() :]).strip()
        if s.lower().endswith(" at"):
            s = s[:-3]
    if s.lower() in ("noon", "midday", "midnight"):
        h, minute, half = (0 if s.lower() == "midnight" else 12), 0, "set"
    else:
        half = None
        if m := _PAST.match(s):
            h, word = _number(m["h"]), m["m"].lower()
            minute = 30 if word == "half" else 15 if "quarter" in word else _number(word)
            if h is None or minute is None or minute > 59:
                return None
            if m["way"].lower() in ("to", "before"):
                h, minute = h - 1 or 12, 60 - minute
        elif m := next(filter(None, (p.match(s) for p in _CLOCK)), None):
            h, minute = _number(m["h"]), 0 if m["m"] is None else _number(re.sub(r"^oh\s+", "", m["m"].lower()))
        else:
            return None
        if h is None or minute is None or h > 23 or minute > 59:
            return None
        if m["ap"]:
            half = m["ap"][0].lower()
        elif m["part"]:
            half = "a" if m["part"].lower() == "morning" else "p"
        elif m["night"]:
            half = "p" if 5 < h <= 11 else "a"
        elif day and ("night" in day or "evening" in day or "afternoon" in day):
            half = "p"
        elif day and "morning" in day or morning and h < 12:
            half = "a"
        if half and h > 12:
            half = "set"
        if half == "p" and h < 12:
            h += 12
        elif half == "a" and h == 12:
            h = 0
        if not half and (h > 12 or h == 0):
            half = "set"
    first = now.replace(second=0, microsecond=0)
    times = [first.replace(hour=x, minute=minute) for x in ((h,) if half else (h % 12, h % 12 + 12))]
    if day and day.startswith("tomorrow"):
        # An alarm rings at the next such time. "Tomorrow at 8" said at 5 in the
        # morning would ring today: not something this can set.
        coming = [t for t in times if t <= first]
        if half:
            return (h, minute) if coming else None
        return (coming[0].hour, minute) if coming and len(coming) == 1 or coming and times[0] in coming else None
    coming = min(t if t > first else t + timedelta(days=1) for t in times)
    return coming.hour, minute


# ------------------------------------------------------------------ phrases
_THE = r"(?:(?:the|my|a|an|this|that)\s+)?"
_WATCH = rf"{_THE}s?top\s?-?watch"  # "top watch": heard for it
_TIMER = rf"{_THE}(?:timer|countdown)"
_ALARM = rf"{_THE}alarms?(?:\s+clock)?"
_AT = r"(?:\s+(?:clock\s+)?(?:for|at|to))?"
_STOPWATCH = [
    ("start", rf"(?:start|begin|run|resume|continue|turn\s+on|open\s+and\s+start){'{0}'}|stop\s?-?watch\s+(?:start|on)|turn{'{0}'}\s+on"),
    ("stop", rf"(?:stop|pause|end|turn\s+off){'{0}'}|stop\s?-?watch\s+(?:stop|off)|turn{'{0}'}\s+off"),
    ("reset", rf"(?:reset|clear|restart){'{0}'}|stop\s?-?watch\s+reset"),
    ("lap", r"(?:new\s+|take\s+a\s+|add\s+a\s+)?lap(?:\s+(?:time|now))?"),
]
_STOPWATCH = [(name, re.compile(f"^(?:{p.replace('{0}', chr(92) + 's+' + _WATCH)})$", re.I)) for name, p in _STOPWATCH]
_TIMERS = [
    ("pause", re.compile(rf"^(?:pause|stop|hold)\s+{_TIMER}$", re.I)),
    ("resume", re.compile(rf"^(?:resume|continue|unpause)\s+{_TIMER}$", re.I)),
    ("cancel", re.compile(rf"^(?:cancel|end|delete|remove|clear|turn\s+off)\s+{_TIMER}$|^turn\s+{_TIMER}\s+off$", re.I)),
]
_TIMER_FOR = re.compile(
    rf"^(?:(?:set|start|make|create|run|put\s+on|give\s+me|add)\s+)?(?:up\s+)?{_THE}(?:timer|countdown)(?:\s+(?:for|of|to))?\s+(?P<a>.+)$"
    rf"|^(?:(?:set|start|make|create|run|put\s+on|give\s+me|add)\s+)?{_THE}(?P<b>.+?)[\s-]+(?:timer|countdown)$"
    r"|^(?:remind|wake)\s+me(?:\s+up)?\s+(?:in|after)\s+(?P<c>.+)$",
    re.I,
)
_WAKE = re.compile(r"^wake\s+me(?:\s+up)?\s+(?:at|by)\s+(?P<t>.+)$", re.I)
_SET = re.compile(rf"^(?:(?:set|make|create|add|put)\s+)(?:up\s+)?{_ALARM}{_AT}\s+(?P<t>.+)$|^{_ALARM}\s+(?:for|at)\s+(?P<t2>.+)$|^set\s+{_THE}(?P<t3>.+?)\s+alarm$", re.I)
# "Open the alarm": its page in Clock. There is no app of that name.
_SHOW = re.compile(
    r"^(?:open|show(?:\s+me)?|launch|display|view|check|see|bring\s+up|pull\s+up|go\s+to|switch\s+to)(?:\s+up)?\s+(?:(?:the|my|an?|all|of|to)\s+)*"
    r"(?:(?P<worldclock>world\s+clocks?)|(?P<alarm>alarms?)|(?P<timer>timers?|count\s?downs?)|(?P<stopwatch>s?top\s?-?watch))"
    r"(?:\s+(?:clock|app|application|page|tab|screen|window|please|now))*(?:\s+(?:in|on|from)\s+(?:the\s+)?clock(?:\s+app)?)?$",
    re.I,
)
# The sound of a timer that ended, or of an alarm. ("Turn off the sound" is the Mac's: mute.)
_RING = re.compile(
    r"^(?:stop|silence|end|quiet|kill)\s+(?:(?:the|that|this|my)\s+)?(?:(?:timers?|alarms?|clock)(?:'s)?\s+)?(?:ring(?:ing|tone|er)?|beeping|buzzing|noise|sound)$"
    r"|^(?:shut|turn|switch)\s+off\s+(?:(?:the|that|this|my)\s+)?(?:(?:timers?|alarms?|clock)(?:'s)?\s+(?:ring(?:ing|tone|er)?|beeping|buzzing|noise|sound)|ringing|beeping|buzzing)$"
    r"|^(?:silence|dismiss|quiet)\s+(?:(?:the|that|this|my)\s+)?(?:timer|alarm)$",
    re.I,
)
_WHICH = r"(?:(?P<all>all)\s+)?(?:(?:the|my|of|that|this)\s+)*"
_SWITCH = [
    (word, re.compile(rf"^(?:{verb})\s+{_WHICH}(?:(?P<t>.+?)\s+)?alarms?{tail}(?:\s+(?:for|at)\s+(?P<t2>.+))?$", re.I))
    for word, verb, tail in (
        ("off", r"turn\s+off|switch\s+off|disable|cancel|stop", ""), ("off", "turn|switch", r"\s+off"),
        ("on", r"turn\s+on|switch\s+on|enable", ""), ("on", "turn|switch", r"\s+on"),
        ("delete", "delete|remove|erase|clear", ""),
    )
]  # fmt: skip


def match(text: str, now: datetime | None = None) -> str | None:
    """The `system ...` name for a request about the clock, or None."""
    s = " ".join(text.replace("’", "'").strip(" .,!?").split())
    if not re.search(r"\b(?:alarms?|timers?|count\s?downs?|s?top\s?-?watch|world\s+clocks?|(?:wake|remind)\s+me|lap|ring\w*|beeping|buzzing|noise|sound)\b", s, re.I) or len(s) > 90:
        return None
    now = now or datetime.now()
    if _RING.match(s):
        return "system ring stop"
    if m := _SHOW.match(s):
        return f"system {m.lastgroup} show"
    for name, p in _STOPWATCH:
        if p.match(s):
            return f"system stopwatch {name}"
    for name, p in _TIMERS:
        if p.match(s):
            return f"system timer {name}"
    if m := _TIMER_FOR.match(s):
        seconds = length(m["a"] or m["b"] or m["c"])
        if seconds:
            return f"system timer {seconds // 3600}:{seconds // 60 % 60:02}:{seconds % 60:02}"
    if m := _WAKE.match(s) or _SET.match(s):
        groups = m.groupdict()
        t = time_of_day(groups.get("t") or groups.get("t2") or groups.get("t3") or "", now, morning=m.re is _WAKE)
        return f"system alarm {t[0]:02}:{t[1]:02}" if t else None
    for name, p in _SWITCH:
        if m := p.match(s):
            said = m["t"] or m["t2"]
            if m["all"]:
                return f"system alarm all {name}" if not said and name != "delete" else None
            if not said:
                return f"system alarm {name}"
            t = time_of_day(said, now)
            # Without am or pm either may be meant: the client takes the one that is there.
            loose = t and not re.search(r"[ap]\.?\s?m\b|morning|afternoon|evening|night|noon|midday|1[3-9]:|2[0-3]:|\b0", said, re.I)
            return f"system alarm {t[0]:02}:{t[1]:02}{'?' if loose else ''} {name}" if t else None
    return None
