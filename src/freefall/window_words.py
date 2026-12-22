"""Windows by voice without a model: "minimize Firefox", "make it full screen",
"put Word on the left". The words become `system window <what> [app]`, which the
Mac app carries out (FreefallClient/WindowControl.swift). No app named: the one
in front. None: not this, the model reads it."""

from __future__ import annotations

import re

_HERE = r"(?:it|this|that|(?:the|this|that|my|current)\s+(?:window|app|application|screen|program)|window)"
_APP = r"(?:the\s+|my\s+)?(?P<app>[\w.&+' -]{2,40}?)(?:\s+(?:windows?|app|application|browser))?"
_ONE = rf"(?:{_HERE}|{_APP})"
_SIDE = r"(?:(?:to|on|at|in)\s+)?(?:the\s+)?(?P<side>left|right)(?:\s+(?:half|side))?(?:\s+of\s+(?:the\s+|my\s+)?screen)?"
_BIG = r"(?:full\s?size|maximum(?:\s+size)?|as\s+big\s+as\s+possible|fill\s+the\s+screen)"
_FULL = r"full[\s-]?screen(?:\s+mode)?"

_WAYS: list[tuple[str, str]] = [
    ("desktop", r"(?:show|go\s+to|clear)\s+(?:me\s+)?(?:the\s+|my\s+)?desktop|(?:minimi[sz]e|hide)\s+(?:all|everything|all\s+(?:the\s+|my\s+)?(?:windows|apps|programs))"),
    ("unfullscreen", rf"(?:exit|leave|close|stop|end|turn\s+off|get\s+out\s+of|no)\s+(?:the\s+)?{_FULL}"),
    ("fullscreen", rf"(?:(?:go|make|put|turn|set|open|enter|view|show)\s+)?(?:{_ONE}\s+)?(?:(?:to|in|into|on)\s+)?{_FULL}"),
    ("fullscreen", rf"{_FULL}\s+{_ONE}"),
    ("minimize", rf"minimi[sz]e(?:\s+{_ONE})?"),
    ("hide", rf"hide\s+{_ONE}"),
    ("maximize", rf"maximi[sz]e(?:\s+{_ONE})?|(?:make|open|set)\s+{_ONE}\s+(?:to\s+)?{_BIG}"),
    ("restore", rf"(?:restore|un-?\s?minimi[sz]e|unhide|bring\s+back)\s+{_ONE}|bring\s+{_ONE}\s+back"),
    ("side", rf"(?:put|move|snap|place|dock|send)\s+{_ONE}\s+{_SIDE}"),
    ("closeall", r"close\s+(?:all|every)\s+(?:of\s+)?(?:the\s+|my\s+)?(?:windows?\s+(?:of|in|from)\s+(?:the\s+|my\s+)?(?P<app>[\w.&+' -]{2,40}?)|(?P<app2>[\w.&+' -]{2,40}?)\s+windows?)"),
    ("close", rf"close\s+(?:(?:the|this|that|my|current)\s+)*window|close\s+(?:the\s+|my\s+)?(?P<app>[\w.&+' -]{{2,40}}?)\s+window"),
]


def _numbered(pattern: str) -> re.Pattern[str]:
    count = iter(range(99))
    return re.compile("^(?:" + re.sub(r"\(\?P<(app|side)\d?>", lambda m: f"(?P<{m[1]}{next(count)}>", pattern) + ")$", re.I)


_PATTERNS = [(name, _numbered(p)) for name, p in _WAYS]
# Not an app: things in one, and more than one step.
_NOT_APP = re.compile(
    r"\b(?:it|this|that|these|those|them|all|every\w*|others?|tabs?|page|folder|files?|documents?|docs?|video|movie|picture|photo|image|text|popup|dialog|box|menu"
    r"|toolbar|ribbon|sidebar|row|column|cell|slide|slides|comment|notes? pane|sound|volume|and|then|or|but|without|on|in|of|for|from|to|with|cursor|mouse|pointer|icon|icons|go|make|here"
    r"|password|screen|window|windows|bigger|smaller|me|my|presentation|slide\s?show|desktop|keyboard|dock|taskbar|bar|line|word\s+count)\b",
    re.I,
)


def match(text: str) -> str | None:
    s = " ".join(text.replace("’", "'").split()).strip(" .!?")
    for name, pattern in _PATTERNS:
        m = pattern.match(s)
        if not m:
            continue
        found = {k.rstrip("0123456789"): v.strip() for k, v in m.groupdict().items() if v}
        app = found.get("app", "")
        if app and (_NOT_APP.search(app) or len(app.split()) > 4):
            continue
        what = found["side"].lower() if name == "side" else name
        return f"system window {what} {app}".strip()
    return None
