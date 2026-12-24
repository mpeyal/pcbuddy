"""Apps themselves by voice, without a model: "install ParrotReady" (from its setup
file in Downloads), "add Safari to the dock", "remove Maps from the dock", "open Notes
from the dock", "quit Grammarly from the menu bar", "close all the apps", "eject all setup files". The words
become `system ...` names, which the Mac app carries out (FreefallClient/AppInstaller.swift,
DockControl.swift, SetupDisks.swift, SystemControl.swift). None: not this, the model reads it."""

from __future__ import annotations

import re

_APP = r"(?:the\s+|my\s+)?(?P<app>[\w.&+' -]{2,40}?)(?:\s+(?:app|application|icon|program))?"
_DOCK = r"(?:the\s+|my\s+)?(?:dock|docks|duck|task\s?bar)(?:\s+(?:bar|please|now))*"  # "duck": heard for it
_BAR = r"(?:the\s+|my\s+)?(?:dock|docks|duck|task\s?bar|(?:system\s+)?tray|menu\s?bar)(?:\s+(?:dock|bar|please|now))*"
_PIN = re.compile(rf"^(?:pin|add|put|keep|place|stick)\s+{_APP}\s+(?:to|in|into|on|onto|at)\s+{_DOCK}$|^pin\s+(?P<app2>[\w.&+' -]{{2,40}}?)\s+(?:to|in|on)\s+(?:the\s+)?doc$", re.I)
_UNPIN = re.compile(rf"^(?:remove|unpin|delete|take|get\s+rid\s+of|clear)\s+{_APP}\s+(?:from|off(?:\s+of)?|out\s+of|of|in|on)\s+{_DOCK}$|^unpin\s+(?P<app2>[\w.&+' -]{{2,40}}?)\s+from\s+(?:the\s+)?doc$", re.I)
_OPEN = re.compile(rf"^(?:open|launch|start|run|click(?:\s+on)?)\s+{_APP}\s+(?:from|in|on)\s+{_BAR}$", re.I)
_QUIT = re.compile(rf"^(?:quit|close|exit|kill|stop)\s+{_APP}\s+(?:from|in|on)\s+{_BAR}$", re.I)
_QUIT_ALL = re.compile(
    r"^(?:close|quit|exit|kill|shut(?:\s+down)?)\s+(?:down\s+)?(?:all|every)\s+(?:of\s+)?(?:(?:the|my|these|those|open|opened|running|other)\s+)*(?:apps?|applications?|programs?)"
    rf"(?:\s+(?:that\s+are\s+|which\s+are\s+)?(?:open|opened|running|now|please))*(?:\s+(?:from|in|on)\s+(?:{_BAR}|(?:the\s+|my\s+)?(?:mac(?:book)?|computer|screen|laptop)))?$",
    re.I,
)
# Not one app: things in an app, and more than one step.
_NOT_APP = re.compile(
    r"\b(?:it|this|that|these|those|them|all|every\w*|others?|and|then|or|but|with|without|for|in|on|to|from|of|window|windows|tabs?|page|folder|files?|documents?|video|picture|photo"
    r"|image|text|title|something|anything|things?|widgets?|badge|size|side|left|right|bottom|top|trash|bin|finder)\b",
    re.I,
)

_DMG = r"(?:d\W?\s?m\W?\s?[gz]\.?|p\W?k\W?g\.?)"
_FILE = rf"(?:(?:{_DMG}|set\s?up|installer|installation|install)(?:\s+(?:file|package|image))?)"
_WHERE = r"(?:\s+(?:from|in|on)\s+(?:the\s+|my\s+)?(?:downloads?(?:\s+folder)?|desktop|" + _FILE + r"))?"
_JUST = r"(?:\s+(?:that\s+|which\s+)?(?:i|i've|i\s+have|was|is)(?:\s+(?:just|have))*\s+(?:downloaded|got))?"
# "Install the app I just downloaded", "install the dmg": the newest setup file.
_NEWEST = re.compile(
    rf"^(?:install|set\s?up|run)\s+(?:(?:the|this|that|my|a)\s+)?(?:(?:new|newest|latest|last|downloaded)\s+)*(?:{_FILE}|app|application|program|software|download)(?:\s+file)?{_JUST}{_WHERE}$", re.I
)
_NAMED = re.compile(rf"^install\s+(?:(?:the|my|this)\s+)?(?P<app>[\w.&+' -]{{2,40}}?)(?:\s+(?:app|application|program|software))?(?:\s+{_FILE})?{_WHERE}$", re.I)
# "Set up a meeting" is no app: here a setup file, or "app", is said too.
_SET_UP = re.compile(
    rf"^set\s?up\s+(?:(?:the|my|this)\s+)?(?P<app>[\w.&+' -]{{2,40}}?)(?:\s+(?:app|application|program|software)(?:\s+{_FILE})?{_WHERE}|\s+{_FILE}{_WHERE}|\s+from\s+(?:the\s+|my\s+)?(?:downloads?(?:\s+folder)?|{_FILE}))$",
    re.I,
)
_NOT_SETUP = re.compile(
    r"\b(?:an?|it|this|that|these|those|them|all|and|then|or|but|with|without|for|in|on|to|from|of|using|updates?|upgrades?|extensions?|add-?ons?|add-?ins?|plug-?ins?|fonts?|packages?|drivers?"
    r"|themes?|librar(?:y|ies)|modules?|printers?|keyboard|language|voice|command|pip|brew|npm|python|mac\s?os|windows|linux|meeting|account|timer|alarm|appliance|machine|lights?|camera|buddy|freefall)\b",
    re.I,
)

# "Eject all setup files": the disks that opened setup files leave on the desktop. "Inject",
# "reject": heard for it. "All disks" may mean a USB drive too: the model reads that.
_EJECT = r"(?:eject|inject|reject|e-ject|unmount)"
_USELESS = r"(?:unnecessary|unneeded|unused|useless|un\s?wanted|extra|old)"
_KIND = rf"(?:{_DMG}|set\s?-?up|installer|installation|install|disk\s+image)s?"
_THINGS = r"(?:files?|disks?|discs?|drives?|images?|volumes?|apps?|icons?|things|stuff)"
_EACH = r"(?:(?:all|every|of|any|the|my|these|those|open|opened|mounted|other)\s+)*"
_ON = r"(?:\s+(?:from|on|in)\s+(?:the\s+|my\s+)?(?:desktop|mac(?:book)?|computer|finder|screen))?(?:\s+(?:please|now))*"
_EJECT_ALL = re.compile(
    rf"^(?:{_EJECT}|close)\s+{_EACH}(?:{_USELESS}\s+)?{_KIND}(?:\s+{_THINGS})?{_ON}$|^{_EJECT}\s+{_EACH}{_USELESS}\s+{_THINGS}{_ON}$|^{_EJECT}\s+(?:all|every)\s+(?:(?:of|the|my)\s+)*files?{_ON}$", re.I
)
_EJECT_ONE = re.compile(rf"^{_EJECT}\s+(?:(?:the|my)\s+)?(?P<app>[\w.&+' -]{{2,40}}?)(?:\s+{_KIND})?(?:\s+(?:file|disk|disc|image|volume))?{_ON}$", re.I)
_NOT_DISK = re.compile(
    r"\b(?:it|this|that|these|those|them|all|every\w*|any\w*|and|then|or|but|except|disks?|discs?|drives?|usb|cds?|dvds?|sd|card|stick|flash|external|hard|phone|iphone|ipad|camera|backup|time\s+machine|volumes?|files?|folder)\b", re.I
)


def _app(m: re.Match[str], no: re.Pattern[str]) -> str | None:
    found = m.groupdict()
    app = " ".join((found.get("app") or found.get("app2") or "").split()).strip(" .")
    return app if app and len(app.split()) <= 5 and not no.search(app) else None


def _clean(text: str) -> str:
    return " ".join(text.replace("’", "'").split()).strip(" .,!?")


def match(text: str) -> str | None:
    s = _clean(text)
    if len(s) > 110:
        return None
    if _QUIT_ALL.match(s):
        return "system quit all"
    for pattern, name in ((_UNPIN, "dock remove"), (_PIN, "dock add"), (_QUIT, "quit")):
        if m := pattern.match(s):
            app = _app(m, _NOT_APP)
            return f"system {name} {app}" if app else None
    if _EJECT_ALL.match(s):
        return "system eject all"
    if m := _EJECT_ONE.match(s):
        app = _app(m, _NOT_DISK)
        return f"system eject {app}" if app else None
    if _NEWEST.match(s):
        return "system install"
    for pattern in (_NAMED, _SET_UP):
        if (m := pattern.match(s)) and (app := _app(m, _NOT_SETUP)):
            return f"system install {app}"
    return None


def opens(text: str) -> str | None:
    """The app in "open Notes from the dock"."""
    m = _OPEN.match(_clean(text))
    return _app(m, _NOT_APP) if m else None
