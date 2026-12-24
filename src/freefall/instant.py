"""Instant commands: a small English grammar matched before any model call.

    open <app or folder>       -> open "<name>"
    scroll up|down [N]         -> scroll X Y 0 DY   (N notches of 3 lines, default 3)
    scroll down a [full] page | page down | scroll up 2 pages | half a page
                               -> scroll X Y 0 DY   (a page is 85% of the frame height)
    next tab | previous tab    -> press control+tab | press control+shift+tab
    zoom in | zoom out         -> press cmd+= | press cmd+-   (ctrl on Windows and Linux)
    find | open the find bar | go back | go forward | reload | new tab | undo
    (and Spanish: buscar en esta página, atrás, adelante, recargar, nueva pestaña, deshacer)
                               -> press cmd+f | cmd+[ | cmd+] | cmd+r | cmd+t | cmd+z
                                  (ctrl+f, alt+left, alt+right, ctrl+r, ctrl+t, ctrl+z off macOS)
                                  all but undo only in a known browser (is_browser)
    press <key chord>          -> press <chord>
    click | double click | right click   -> at the pointer
    type <text>                -> type "<text>"
    again | a little more      -> within 15 s of a scroll: the same scroll
                                  (a little more: half of it)
    another page | one more page -> the same scroll again within 15 s, else one page down

A match becomes ordinary command lines. The session runs them through the
safety gate and its mode (dry-run, background, drive) exactly like lines a
model wrote. Anything else, including a phrase that only looks like one of
these ("open the settings and turn on dark mode", "type a reply to Anna"),
returns None and goes to the model as before. No model, network or key is
needed for a match.
"""

from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import dataclass
from urllib.parse import quote_plus

from . import app_words, clock_words, window_words
from .act.keys import parse_combo
from .platforms import resolve_platform
from .commands import MAX_TYPE_CHARS, quote
from .commands import MAX_OPEN_CHARS as MAX_LINK_CHARS
from . import sites
from .open_links import instant_link, link_error

REPEAT_WINDOW_S = 15.0
NOTCH_PX = 120  # one scroll notch: 3 lines of 40 px in screenshot space
DEFAULT_NOTCHES = 3
MAX_NOTCHES = 30
MAX_OPEN_CHARS = 60
PAGE_FRACTION = 0.85  # a page: this much of the frame height, so a little context stays
MAX_PAGES = 10

# Words that make a phrase a task for the model rather than an instant command.
_TASKY = re.compile(
    r"\b(and|then|in|into|on|onto|to|with|for|from|at|about|after|before|until|so|that|which|if)\b|[,;:!?]", re.I
)
_ARTICLE = re.compile(r"^(a|an|the|my|some|this|that|new)\b", re.I)
_OPEN_NAME = re.compile(r"^[\w .'&+~/-]+$")
_POLITE = re.compile(r"^(?:please\s+|hey\s+freefall[,\s]+|freefall[,\s]+|can you\s+|could you\s+)+", re.I)
# For trailing words (also app, folder and key below), match only the last
# separator and strip the rest. On a miss, \s+ retries at every space in a run.
_PLEASE_SUFFIX = re.compile(r"\splease[.!]*$", re.I)
_SCROLL = re.compile(
    r"^scroll\s+(up|down)(?:\s+(?:by\s+)?(\d{1,3})(?:\s+(?:times|notches|steps|lines))?|\s+(a\s+(?:little\s+)?bit|a\s+little|a\s+lot|more))?$",
    re.I,
)
_NUM = {"a": 1, "one": 1, "1": 1, "two": 2, "three": 3, "four": 4, "five": 5}
_PAGE_SCROLL = re.compile(
    r"^(?:scroll|go|move)\s+(up|down)\s+(?:by\s+)?"
    r"(?:(half)\s+(?:a\s+|of\s+a\s+)?|(a|one|two|three|four|five|\d{1,2})\s+(?:full\s+|whole\s+|entire\s+)?)"
    r"(?:page|screen)s?$",
    re.I,
)
_PAGE_KEY = re.compile(r"^page\s+(up|down)$", re.I)
_ANOTHER_PAGE = re.compile(r"^(?:another|one\s+more|next)\s+(?:full\s+)?(?:page|screen)$|^another(?:\s+one)?$", re.I)
_TAB = re.compile(r"^(?:(?:go|switch)\s+to\s+)?(?:the\s+)?(next|previous|prev)\s+tab$", re.I)
_ZOOM = re.compile(r"^zoom\s+(in|out)$", re.I)
_CLICK = re.compile(r"^(?:(double|right)[\s-]+)?click(?:\s+(?:here|there|it|that))?$", re.I)
# Common app shortcuts, English and Spanish, by exact phrasing only: anything
# longer ("find Jev on this page", "go back to the inbox") goes to the model.
# Each is one key chord, so nothing is typed and no text field is involved.
_SHORTCUT_PHRASES = {
    "find": (
        r"find|find\s+(?:on|in)\s+(?:this\s+|the\s+)?page|(?:open|show)\s+(?:the\s+)?find(?:\s+bar)?"
        r"|search\s+(?:on\s+)?(?:this|the)\s+page"
        r"|abr[ea]\s+(?:la\s+)?barra\s+de\s+b[uú]squeda|buscar\s+en\s+(?:la|esta)\s+p[aá]gina"
    ),
    "back": r"(?:go\s+)?back|go\s+back\s+a\s+page|(?:ir\s+)?atr[aá]s|vuelve\s+atr[aá]s|volver(?:\s+atr[aá]s)?|regresar",
    "forward": r"go\s+forward|(?:ir\s+)?adelante|avanzar",  # a bare "forward" could mean an email
    "reload": (
        r"(?:reload|refresh)(?:\s+(?:the|this)\s+page)?"
        r"|(?:recarga|recargar|actualiza|actualizar)(?:\s+(?:la|esta)\s+p[aá]gina)?"
    ),
    "new_tab": r"(?:open\s+)?(?:a\s+)?new\s+tab|(?:abr[ea]\s+)?(?:una\s+)?nueva\s+pesta[nñ]a",
    "undo": r"undo(?:\s+(?:that|it|this))?|deshac(?:er|e)(?:\s+eso)?",
    "close_tab": r"close\s+(?:the\s+|this\s+)?tab",
    "reopen_tab": r"(?:reopen|restore)\s+(?:the\s+)?(?:last\s+|closed\s+)*tab",
    "redo": r"redo(?:\s+(?:that|it|this))?",
    "copy": r"copy(?:\s+(?:that|it|this))?",
    "paste": r"paste(?:\s+(?:that|it|this|here))?",
    "select_all": r"select\s+(?:all|everything)",
    "new_window": r"(?:open\s+)?(?:a\s+)?new\s+window",
    "minimize": r"minimi[sz]e(?:\s+(?:the\s+|this\s+)?window|\s+(?:that|it|this))?",
}
_SHORTCUT = re.compile("^(?:" + "|".join(f"(?P<{name}>{rx})" for name, rx in _SHORTCUT_PHRASES.items()) + ")$", re.I)
# These keys mean something else outside a browser: cmd+r is Run in Xcode and
# Reply in Mail, cmd+[ outdents in code editors, cmd+t opens the Fonts panel
# in Mail, cmd+f finds in the source, not on a page. They run locally only
# when the app input goes to is a known browser; anywhere else (or when the
# brain does not know the app) the phrase goes to the model. Undo is global.
BROWSER_ONLY = frozenset({"find", "back", "forward", "reload", "new_tab", "close_tab", "reopen_tab"})
# Browser app names as the clients report them (macOS localizedName, the
# Windows and Linux target's name), lowercased, without ".exe".
_BROWSER_NAMES = frozenset(
    {
        "chrome",
        "msedge",
        "edge",
        "arc",
        "orion",
        "zen",
        "zen browser",
        "duckduckgo",
        "librewolf",
        "tor browser",
        "mullvad browser",
        "waterfox",
        "floorp",
        "vivaldi",
        "sigmaos",
        "dia",
        "comet",
        "thorium",
        "yandex",
        "whale",
        "naver whale",
        "epiphany",
        "gnome web",
        "konqueror",
    }
)
# Families with channels and editions: "Google Chrome Canary", "Firefox
# Developer Edition", "Safari Technology Preview", "Microsoft Edge Beta".
_BROWSER_FAMILY = re.compile(
    r"^(?:google\s+chrome|chromium|microsoft\s+edge|mozilla\s+firefox|firefox|safari|brave(?:\s+browser)?|opera)"
    r"(?:\s.*)?$"
)


def is_browser(app: str | None) -> bool:
    """True when `app` (a reported or target app name) is a known web browser."""
    if not isinstance(app, str):
        return False
    name = re.sub(r"\.exe$", "", app.strip().lower()).strip()
    return name in _BROWSER_NAMES or bool(_BROWSER_FAMILY.match(name))


def _shortcut_keys(name: str, platform: str | None) -> tuple[str, ...]:
    mac = resolve_platform(platform) == "macos"
    if name == "back":
        return ("cmd", "[") if mac else ("alt", "left")
    if name == "forward":
        return ("cmd", "]") if mac else ("alt", "right")
    if name in ("reopen_tab", "redo"):
        return ("cmd" if mac else "control", "shift", "t" if name == "reopen_tab" else "z")
    key = {
        "find": "f",
        "reload": "r",
        "new_tab": "t",
        "undo": "z",
        "close_tab": "w",
        "copy": "c",
        "paste": "v",
        "select_all": "a",
        "new_window": "n",
        "minimize": "m",
    }[name]
    return ("cmd" if mac else "control", key)


# "new Safari tab" is one chord only when that browser is already in front.
_NAMED_TAB = re.compile(r"^(?:open\s+)?(?:a\s+)?new\s+(?:tab\s+in\s+(.+)|(.+?)\s+tab)$", re.I)
_SWITCH = re.compile(r"^(?:switch\s+to|launch|go\s+to)\s+(?:the\s+|my\s+)?(.+?)(?:\s+app)?$", re.I)
# A web search names the web, Google or YouTube; a bare "search for X" may
# mean the app in front, so the model decides.
_SEARCH = re.compile(
    r"^(?:google\s+(?:for\s+)?(?P<a>.+)"
    r"|search\s+(?P<where>google|youtube|the\s+web|online)\s+for\s+(?P<b>.+)"
    r"|search\s+(?:for\s+)?(?P<c>.+?)\s+(?:on|in)\s+(?P<on>google|youtube|the\s+web))$",
    re.I,
)
# A second step after the search ("... and play the first one") is the model's.
_MORE_STEPS = re.compile(
    r"\b(?:then|and\s+(?:open|play|click|tell|show|find|pick|choose|go|read|copy|send|write|save|download|buy|watch))\b"
    r"|[,;:]",
    re.I,
)


# "play a slideshow of the images in the Pictures folder" (personal build).
_SLIDES = re.compile(
    r"^(?:play|show|start|run|open|make|begin|view)\s+(?:me\s+)?(?:an?\s+|the\s+)?slide\s?-?show(?:\s+(?P<rest>.+))?$", re.I
)
_SLIDES_END = re.compile(r"^(?:stop|end|close|exit|quit|leave)\s+(?:the\s+|this\s+)?slide\s?-?show$", re.I)
_SLIDES_ANY = re.compile(
    r"^(?:(?:the|my|all|these|those|this|that|images?|pictures?|photos?|folders?|it|them|there|here|now)\s*)*$", re.I
)


def _slideshow(rest: str) -> str | None:
    """The folder a slideshow request names; "" when it only says "these images"."""
    parts = re.split(r"\b(?:of|for|from|in|inside|with)\b", rest, flags=re.I)
    tail = parts[-1].strip()
    if re.search(r"\b(?:and|then|about)\b|[,;:]", rest, re.I) or (len(parts) == 1 and not _SLIDES_ANY.match(tail)):
        return None  # more than this, or about something: the model's
    if re.fullmatch(r"(?:the\s+|my\s+)?(?:pictures?|photos?|images?)\s+folder", tail, re.I):
        return "Pictures"
    if _SLIDES_ANY.match(tail):
        return ""
    name = re.sub(r"^(?:(?:the|my|all)\s+)+|\s+folder$", "", tail, flags=re.I).strip()
    return name if _OPEN_NAME.match(name) and len(name.split()) <= 4 else None


# The Mac itself (personal build): FreefallCore/SystemAction.swift carries these out.
_THE_MAC = r"(?:\s+(?:the|my|this))?\s+(?:mac(?:book)?|pc|computer|laptop)"
_PANES = (
    r"wallpaper|background|appearance|theme|wi-?\s?fi|bluetooth|network|sound|displays?|battery|keyboard|mouse|trackpad"
    r"|notifications?|focus|lock\s+screen|desktop|dock"
)
_SYSTEM = [
    (r"(?:turn|switch)\s+on\s+(?:the\s+)?dark\s+(?:mode|theme)|(?:(?:turn|switch|change)\s+(?:it\s+|the\s+theme\s+)?to|enable|use)\s+(?:the\s+)?dark\s+(?:mode|theme)|dark\s+mode(?:\s+on)?"
     r"|(?:turn|switch)\s+off\s+(?:the\s+)?light\s+mode", "dark mode"),
    (r"(?:turn|switch)\s+on\s+(?:the\s+)?light\s+(?:mode|theme)|(?:(?:turn|switch|change)\s+(?:it\s+|the\s+theme\s+)?to|enable|use)\s+(?:the\s+)?light\s+(?:mode|theme)|light\s+mode(?:\s+on)?"
     r"|(?:turn|switch)\s+off\s+(?:the\s+)?dark\s+mode|disable\s+dark\s+mode|dark\s+mode\s+off", "light mode"),
    (r"(?:turn|switch)\s+on\s+(?:the\s+|my\s+)?wi-?\s?fi|(?:turn|switch)\s+(?:the\s+|my\s+)?wi-?\s?fi\s+on|wi-?\s?fi\s+on|enable\s+(?:the\s+)?wi-?\s?fi", "wifi on"),
    (r"(?:turn|switch)\s+off\s+(?:the\s+|my\s+)?wi-?\s?fi|(?:turn|switch)\s+(?:the\s+|my\s+)?wi-?\s?fi\s+off|wi-?\s?fi\s+off|disable\s+(?:the\s+)?wi-?\s?fi", "wifi off"),
    (rf"(?:restart|re-?boot){_THE_MAC}(?:\s+now)?", "restart"),
    (rf"(?:shut\s?down|turn\s+off|power\s+off){_THE_MAC}(?:\s+now)?|(?:shut|turn){_THE_MAC}\s+(?:down|off)", "shut down"),
    (rf"sleep{_THE_MAC}|put{_THE_MAC}\s+to\s+sleep", "sleep"),
]
_SYSTEM = [(re.compile(rf"^(?:{p})$", re.I), name) for p, name in _SYSTEM]
_PANE = re.compile(rf"^(?:open|show|go\s+to)\s+(?:me\s+)?(?:the\s+|my\s+)?({_PANES})\s+(?:settings?|preferences|page)$", re.I)


# Sound and brightness: "volume 40", "turn it up a bit", "make the screen brighter".
_NUMBERS = {
    w: n for n, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split())
} | {w: 10 * n for n, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)} | {
    "a hundred": 100, "one hundred": 100, "hundred": 100, "half": 50, "full": 100, "max": 100, "maximum": 100, "the maximum": 100,
    "minimum": 0, "the minimum": 0, "a quarter": 25,
}
_AMOUNT = r"(?P<n>\d{1,3}|" + "|".join(sorted((w.replace(" ", r"\s+") for w in _NUMBERS), key=len, reverse=True)) + r")(?:\s*(?:%|percent|per\s+cent))?"
_LITTLE = r"(?P<bit>\s+(?:a\s+)?(?:little|bit|tiny\s+bit|little\s+bit|lot|much))?"
_OF_MAC = r"(?:\s+(?:of|on)\s+(?:the\s+|my\s+|this\s+)?(?:mac(?:book)?|pc|computer|laptop|screen|display))?"
_SOUND = r"(?:(?:the|my)\s+)?(?:(?:mac|computer|system|pc|laptop)(?:'?s)?\s+)?(?:volume|sound|audio)" + _OF_MAC
_LIGHT = r"(?:(?:the|my)\s+)?(?:(?:mac|computer|screen|display|pc|laptop)(?:'?s)?\s+)?brightness" + _OF_MAC
_SCREEN = r"(?:(?:the|my)\s+)?(?:(?:mac|computer|pc|laptop)(?:'?s)?\s+)?(?:screen|display)"
_BY = rf"(?:\s+by\s+{_AMOUNT})?"


def _level_patterns():
    for name, thing in (("volume", _SOUND), ("brightness", _LIGHT)):
        yield name, "to", rf"(?:(?:set|put|turn|change|make|bring|raise|lower|increase|decrease|reduce)\s+)?{thing}(?:\s+(?:up|down))?\s+(?:to\s+|at\s+)?{_AMOUNT}"
        yield name, "to", rf"(?P<n>full|max|maximum|half|minimum)\s+{name}"
        yield name, "up", rf"(?:turn|put|bring)\s+(?:up\s+{thing}|{thing}\s+up){_LITTLE}{_BY}|(?:increase|raise)\s+{thing}{_LITTLE}{_BY}|(?:more|higher)\s+{name}|{thing}\s+up{_LITTLE}{_BY}"
        yield name, "down", rf"(?:turn|put|bring)\s+(?:down\s+{thing}|{thing}\s+down){_LITTLE}{_BY}|(?:decrease|lower|reduce)\s+{thing}{_LITTLE}{_BY}|(?:less|lower)\s+{name}|{thing}\s+down{_LITTLE}{_BY}"
    yield "volume", "up", rf"(?:make\s+(?:it|{_SOUND})\s+)?(?:(?P<bit>a\s+(?:little|bit|little\s+bit)|much)\s+)?louder"
    yield "volume", "down", rf"(?:make\s+(?:it|{_SOUND})\s+)?(?:(?P<bit>a\s+(?:little|bit|little\s+bit)|much)\s+)?(?:quieter|softer)"
    yield "brightness", "up", rf"(?:make\s+{_SCREEN}\s+)(?:(?P<bit>a\s+(?:little|bit|little\s+bit)|much)\s+)?brighter|brighten\s+{_SCREEN}{_LITTLE}"
    yield "brightness", "down", rf"(?:make\s+{_SCREEN}\s+)(?:(?P<bit>a\s+(?:little|bit|little\s+bit)|much)\s+)?(?:darker|dimmer|less\s+bright)|dim\s+{_SCREEN}{_LITTLE}"


_LEVELS = []
for _name, _way, _p in _level_patterns():
    # The same group may stand in several alternatives of one pattern: number them.
    _count = iter(range(99))
    _LEVELS.append((_name, _way, re.compile(rf"^(?:{re.sub(r'[(][?]P<(n|bit)>', lambda m: f'(?P<{m[1]}{next(_count)}>', _p)})$", re.I)))
_MUTE = re.compile(rf"^(?:mute(?:\s+(?:{_SOUND}|(?:the\s+|my\s+|this\s+)?(?:mac(?:book)?|pc|computer|laptop)))?|(?:turn|switch)\s+(?:off\s+{_SOUND}|{_SOUND}\s+off))$", re.I)
_UNMUTE = re.compile(rf"^(?:un-?\s?mute(?:\s+(?:{_SOUND}|(?:the\s+|my\s+|this\s+)?(?:mac(?:book)?|pc|computer|laptop)))?|(?:turn|switch)\s+(?:(?:back\s+)?on\s+{_SOUND}|{_SOUND}\s+(?:back\s+)?on))$", re.I)


def _level(s: str) -> str | None:
    if _MUTE.match(s):
        return "system mute"
    if _UNMUTE.match(s):
        return "system unmute"
    for name, way, pattern in _LEVELS:
        m = pattern.match(s)
        if not m:
            continue
        found = {re.sub(r"\d", "", k): re.sub(r"\s+", " ", v.lower().strip()) for k, v in m.groupdict().items() if v}
        n = found.get("n")
        amount = None if n is None else int(n) if n.isdigit() else _NUMBERS[n]
        if amount is not None and amount > 100:
            return None
        if way == "to":
            return f"system {name} {amount}"
        bit = found.get("bit")
        return f"system {name} {way}" + (f" {amount}" if amount is not None else "" if not bit else " 25" if bit.endswith(("lot", "much")) else " 6")
    return None


# "close Firefox": the app is told to quit, as from its own menu, so it still
# asks about unsaved work. Windows, tabs and things in an app are the model's.
_QUIT = re.compile(r"^(?:close|quit|exit|shut|turn\s+off|kill)(?:\s+down)?\s+(?:the\s+|my\s+)?(?P<app>[\w.&+' -]{2,40}?)(?:\s+(?:app|application|browser|program|completely|now))*$", re.I)
_NO_APP = re.compile(
    r"\b(?:it|this|that|these|those|them|all|every\w*|other|others|window|windows|tabs?|page|folder|file|files|document|docs?|video|popup|pop-up|dialog|box|menu"
    r"|sound|music|song|alarm|timer|stopwatch|wi-?fi|bluetooth|computer|mac|pc|laptop|screen|display|slide\s?show|presentation|and|then|or|without|on|in|of|for"
    r"|hands[\s-]?free|finder|desktop|dock|freefall|buddy|lights?|mode|volume|brightness|notifications?|session|chat|account|down)\b",
    re.I,
)


def quits(s: str) -> str | None:
    """The app this request closes, by the name that was said."""
    m = _QUIT.match(s)
    return m["app"].strip() if m and not _NO_APP.search(m["app"]) and len(m["app"].split()) <= 4 else None


def _system(s: str) -> str | None:
    if found := _level(s) or clock_words.match(s) or app_words.match(s) or window_words.match(s):
        return found
    if app := quits(s):
        return f"system quit {app}"
    if m := _PANE.match(s):
        pane = re.sub(r"\s+", " ", m[1].lower())
        return f"system {'wifi' if pane.startswith('wi') else pane} settings"
    return next((f"system {name}" for pattern, name in _SYSTEM if pattern.match(s)), None)


def _search_link(m: re.Match) -> str | None:
    words = (m["a"] or m["b"] or m["c"]).strip()
    if _MORE_STEPS.search(words) or len(words) > 200:
        return None
    if (m["where"] or m["on"] or "").lower() == "youtube":
        return "https://www.youtube.com/results?search_query=" + quote_plus(words)
    return "https://www.google.com/search?q=" + quote_plus(words)


_REPEAT = re.compile(
    r"^(?:(again|once\s+more|one\s+more\s+time|keep\s+going|keep\s+scrolling|scroll\s+more|more)"
    r"|((?:a\s+)?(?:little|tiny|bit|wee)(?:\s+bit)?\s+more))$",
    re.I,
)


class InstantError(ValueError):
    """A matched command that cannot run here; the message is for the user."""


@dataclass(frozen=True)
class Intent:
    kind: str  # open | scroll | press | click | type | repeat
    text: str = ""  # open: the name; type: the text
    keys: tuple[str, ...] = ()
    dx: int = 0
    dy: int = 0
    button: str = "left"
    count: int = 1
    scale: float = 1.0  # repeat: 1 = again, 0.5 = a little more
    pages: float = 0.0  # scroll: signed pages (down > 0); plan() turns it into pixels of the frame


def _quoted(s: str) -> str | None:
    s = s.strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in "\"'“":
        return s[1:-1]
    if len(s) >= 2 and s[0] == "“" and s[-1] == "”":
        return s[1:-1]
    return None


def match(
    text: str,
    *,
    last_scroll: tuple[float, int, int] | None = None,
    now: float | None = None,
    platform: str | None = None,
    app: str | None = None,
) -> Intent | None:
    """The instant command `text` asks for, or None (send it to the model).

    `last_scroll` is (time, dx, dy) of the last scroll that ran in this
    session; "again" and "a little more" match only within 15 s of it.
    `platform` (session.create; None: the brain's own OS): zoom uses ctrl off macOS.
    `app` is the app input goes to (the target app, else the frontmost app
    the client reports; None: unknown). Find, back, forward, reload and new
    tab match only when it is a known browser (BROWSER_ONLY).
    """
    if not isinstance(text, str) or "\n" in text.strip() or len(text) > MAX_TYPE_CHARS + 16:
        return None
    # Do this before stripping sentence punctuation: a final dot or ! may
    # belong to the address. Keep multi-part requests on the planner path.
    request = _POLITE.sub("", text.strip())
    if please := _PLEASE_SUFFIX.search(request):
        request = request[: please.start()].rstrip().removesuffix(",")
    if match_open := re.fullmatch(r"open\s+(.+)", request, re.I):
        rest = match_open[1]
        quoted = _quoted(rest)
        if quoted is not None or not any(c.isspace() for c in rest):
            link = instant_link(quoted or rest)
            # A dictated sentence ends in a full stop: "Open Amazon.com."
            # Retry an unquoted bare name without one trailing period, and
            # keep the result only when it is an https link to a host with a
            # real TLD. Quoted addresses and anything with a path, query or
            # fragment keep the period, which may belong to the address.
            # App names win: "Notes." and "Safari.app." are no host, so they
            # stay app names below. The retry runs before accepting a
            # scheme-like reading ("example.org:8443." reads as a scheme).
            if (
                quoted is None
                and rest.endswith(".")
                and not any(c in rest for c in "/#?")
                and (link is None or not link.startswith("https://"))
            ):
                retry = instant_link(rest[:-1])
                if retry is not None and retry.startswith("https://"):
                    link = retry
            if link:
                return Intent("open", text=link)
    s = request.replace("’", "'").rstrip(" .!").strip()
    if not s:
        return None
    low = s.lower()
    # Split the verb on any whitespace run, not just a literal space: pasted
    # or dictated text may carry a tab or nonbreaking space after the verb
    # ("press\tcmd+t"), which must not send the command to the model (#422).
    verb_match = re.match(r"^(\S+)(?:\s+(.*))?$", s, re.S)
    if verb_match is None:
        return None
    verb = verb_match.group(1).lower()
    rest = (verb_match.group(2) or "").strip()

    # Quoted words are text to act on, never a shortcut ("search 'undo'").
    if not any(q in s for q in "\"'“”‘«»"):
        # Dictation and some keyboards send decomposed accents ("atra" plus a
        # combining acute), which the phrases below never match. Normalise
        # only this copy: the text that gets typed must stay as it was sent.
        m = _SHORTCUT.match(unicodedata.normalize("NFC", low).lstrip("¡¿").strip())
        if m and m.lastgroup:
            if m.lastgroup in BROWSER_ONLY and not is_browser(app):
                # Not here, and not as anything else either: "open the find
                # bar" must not become `open "find bar"`.
                return None
            return Intent("press", keys=_shortcut_keys(m.lastgroup, platform))

    if not any(q in s for q in "\"“”‘«»"):
        if (platform or "macos") == "macos" and (name := _system(s)):
            return Intent("open", text=name)
        if docked := app_words.opens(s):
            return match(f"open {docked}", platform=platform, app=app)
        if _SLIDES_END.match(s):
            return Intent("open", text="slideshow stop")
        m = _SLIDES.match(s)
        if m:
            folder = _slideshow(m["rest"] or "")
            return None if folder is None else Intent("open", text=f"slideshow {folder}".strip())
        m = _SEARCH.match(s)
        if m:
            link = _search_link(m)
            return Intent("open", text=link) if link else None
        m = _NAMED_TAB.match(low)
        if m and is_browser(app) and (m[1] or m[2]).strip() in app.lower():
            return Intent("press", keys=_shortcut_keys("new_tab", platform))
        m = _SWITCH.match(s)
        if m:
            # "launch X", "switch to X", "go to youtube.com" are "open X". A
            # plain word after "go to" may be a place in the app in front.
            name = m[1]
            if not low.startswith("go") or instant_link(name) or sites.link(name):
                return match(f"open {name}", platform=platform, app=app)

    if verb == "type" and rest:
        q = _quoted(rest)
        if q is not None:
            body = q
        else:
            # Unquoted: literal text only when it does not read like a task
            # ("type a reply to Anna" goes to the model; quote it to type it).
            body = rest
            if _ARTICLE.match(body) or _TASKY.search(body):
                return None
        if not body or len(body) > MAX_TYPE_CHARS or "\n" in body or not body.isprintable():
            return None
        return Intent("type", text=body)

    if verb == "open" and rest:
        if link := sites.link(rest):
            return Intent("open", text=link)
        name = re.sub(r"^(the|my)\s+", "", rest, flags=re.I).strip()
        name = re.sub(r"\s(app|application)$", "", name, flags=re.I).strip()
        name = re.sub(r"\sfolder$", "", name, flags=re.I).strip()
        if (
            not name
            or len(name) > MAX_OPEN_CHARS
            or len(name.split()) > 4
            or not _OPEN_NAME.match(name)
            or _ARTICLE.match(name)
            or _TASKY.search(name)
            or name.lower() in {"tab", "window", "it", "this", "that", "up", "a new tab", "new tab"}
        ):
            return None
        return Intent("open", text=name)

    m = _SCROLL.match(low)
    if m:
        sign = 1 if m.group(1) == "down" else -1
        notches = DEFAULT_NOTCHES
        if m.group(2):
            notches = int(m.group(2))
            if not 1 <= notches <= MAX_NOTCHES:
                return None
        elif m.group(3):
            word = m.group(3)
            notches = 8 if "lot" in word else DEFAULT_NOTCHES if word == "more" else 1
        return Intent("scroll", dy=sign * notches * NOTCH_PX)

    m = _PAGE_SCROLL.match(low)
    if m:
        sign = 1 if m.group(1) == "down" else -1
        if m.group(2):
            return Intent("scroll", pages=sign * 0.5)
        n = _NUM.get(m.group(3)) or int(m.group(3))
        if not 1 <= n <= MAX_PAGES:
            return None
        return Intent("scroll", pages=float(sign * n))

    m = _PAGE_KEY.match(low)
    if m:
        return Intent("scroll", pages=1.0 if m.group(1) == "down" else -1.0)

    if _ANOTHER_PAGE.match(low):
        if last_scroll is not None and now is not None:
            t, dx, dy = last_scroll
            if 0 <= now - t <= REPEAT_WINDOW_S and (dx or dy):
                return Intent("repeat", dx=dx, dy=dy)
        if low.startswith("another") and "page" not in low and "screen" not in low:
            return None  # a bare "another" means nothing without a scroll just before
        return Intent("scroll", pages=1.0)

    m = _TAB.match(low)
    if m:
        keys = ("control", "tab") if m.group(1) == "next" else ("control", "shift", "tab")
        return Intent("press", keys=keys)

    m = _ZOOM.match(low)
    if m:
        shortcut = "cmd" if resolve_platform(platform) == "macos" else "control"  # ctrl on Windows and Linux
        return Intent("press", keys=(shortcut, "=") if m.group(1) == "in" else (shortcut, "-"))

    if verb == "press" and rest:
        chord = re.sub(r"^(the\s+)", "", rest, flags=re.I)
        chord = re.sub(r"\s(key|keys)$", "", chord, flags=re.I).strip()
        words = chord.replace("+", " ").split()
        if not words or len(words) > 5:
            return None
        keys = parse_combo("+".join(words))
        if keys is None:
            return None
        return Intent("press", keys=tuple(keys))

    m = _CLICK.match(low)
    if m:
        modifier = m.group(1)
        if modifier == "double":
            return Intent("click", count=2)
        if modifier == "right":
            return Intent("click", button="right")
        return Intent("click")

    m = _REPEAT.match(low)
    if m and last_scroll is not None and now is not None:
        t, dx, dy = last_scroll
        if 0 <= now - t <= REPEAT_WINDOW_S and (dx or dy):
            return Intent("repeat", dx=dx, dy=dy, scale=0.5 if m.group(2) else 1.0)
    return None


def _scaled(v: int, k: float) -> int:
    """`v` times `k`, at least one 40 px line, same direction."""
    if not v:
        return 0
    return int(math.copysign(max(40, round(abs(v) * k)), v))


def plan(intent: Intent, width: int, height: int, pointer: tuple[int, int] | None = None) -> list[str]:
    """Command lines for `intent` on a frame of `width` x `height` pixels.

    `pointer` is the user's pointer in that frame's pixels, or None when it
    is unknown or outside the frame. Scrolls land at the pointer when known
    (the pointer then does not jump), else at the frame centre. A click
    needs the pointer.
    """
    if width <= 0 or height <= 0:
        raise InstantError("no screen frame yet")
    if pointer is not None and not (0 <= pointer[0] < width and 0 <= pointer[1] < height):
        pointer = None
    x, y = pointer if pointer is not None else (width // 2, height // 2)
    k = intent.kind
    if k == "scroll":
        dy = intent.dy
        if intent.pages:
            dy = int(math.copysign(max(NOTCH_PX, round(abs(intent.pages) * height * PAGE_FRACTION)), intent.pages))
        return [f"scroll {x} {y} {intent.dx} {dy}"]
    if k == "repeat":
        return [f"scroll {x} {y} {_scaled(intent.dx, intent.scale)} {_scaled(intent.dy, intent.scale)}"]
    if k == "press":
        return ["press " + "+".join(intent.keys)]
    if k == "type":
        return ["type " + quote(intent.text)]
    if k == "open":
        if error := link_error(intent.text):
            raise InstantError(error)
        if len(intent.text) > MAX_LINK_CHARS:
            raise InstantError(f"open address exceeds {MAX_LINK_CHARS} characters")
        return ["open " + quote(intent.text)]
    if k == "click":
        if pointer is None:
            raise InstantError(
                "Point at what to click, then hold the talk keys and say “click”: "
                "the pointer is not over the screen Buddy sees."
            )
        if intent.count == 2:
            return [f"double {x} {y}"]
        return [f"click {x} {y}" + (" right" if intent.button == "right" else "")]
    raise InstantError(f"unknown instant command {k!r}")


def pointer_in_frame(gx: float, gy: float, frame, displays: dict) -> tuple[int, int] | None:
    """Global Quartz point -> pixels of `frame`, or None when outside it.

    A cropped frame (target-app capture) carries `region` [x, y, w, h] in
    global points; a whole-display frame maps through its display's origin
    and size from `session.create`.
    """
    if not (isinstance(gx, (int, float)) and isinstance(gy, (int, float)) and math.isfinite(gx) and math.isfinite(gy)):
        return None
    region = frame.meta.get("region")
    if isinstance(region, list) and len(region) == 4 and all(isinstance(v, (int, float)) for v in region):
        ox, oy, w_pt, h_pt = region
    else:
        d = displays.get(frame.meta.get("display"))
        if not d:
            return None
        try:
            ox, oy = float(d["origin"][0]), float(d["origin"][1])
            w_pt, h_pt = float(d["width_pt"]), float(d["height_pt"])
        except (KeyError, IndexError, TypeError, ValueError):
            return None
    if not (w_pt > 0 and h_pt > 0):
        return None
    lx, ly = gx - ox, gy - oy
    if not (0 <= lx < w_pt and 0 <= ly < h_pt):
        return None
    return int(lx * frame.width / w_pt), int(ly * frame.height / h_pt)
