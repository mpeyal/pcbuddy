"""Is this sentence a command for the computer? For hands-free without wake words.

Rules on the words only, on this computer: talk that is not a command is
dropped before any model or network sees it. When in doubt the answer is no;
"Hey Freefall ..." always works.
"""

from __future__ import annotations

import re

from .. import app_words, clock_words, window_words

MAX_WORDS = 30

_LEAD = re.compile(
    r"^(?:(?:ok(?:ay)?|alright|now|and|after that|then|so|please|hey|also|just|next,|um+|uh+|(?:can|could|would|will) you"
    r"|i (?:want|need) you to|i (?:want|need) to|i(?:'d| would) like (?:you )?to|go ahead and|let'?s)\b[\s,]*)+",
    re.I,
)
# Words people say to a computer: enough on their own.
_STRONG = re.compile(
    r"^(?:open|launch|search|google|scroll|(?:double|right)[\s-]?click|click|type|paste|copy|minimi[sz]e|maximi[sz]e"
    r"|refresh|reload|zoom (?:in|out)|select|undo|redo|mute|unmute|download|switch to|close|quit|go (?:to|back)"
    r"|(?:next|previous|new|reopen) (?:tab|window|page|song|video|slide)|play|pause|take a screenshot|screenshot"
    r"|louder|quieter|softer|(?:full|half|max(?:imum)?|minimum|more|less) (?:volume|brightness)|(?:make|turn) it (?:up|down|(?:a (?:little|bit|little bit) |much )?(?:louder|quieter|softer))"
    r"|(?:un-?)mute|dim the|brighten the|(?:the )?(?:volume|brightness|sound) (?:up|down|to|at|\d+)|wake me(?: up)? (?:at|in|by)|remind me (?:to|in|at|about)|snooze)\b",
    re.I,
)
# Everyday words: a command only about something on a computer, or right after another command.
_WEAK = re.compile(
    r"^(?:go|look up|find|show|hide|make|create|write|draft|reply|send|email|message|move|drag|drop|delete|remove"
    r"|rename|save|upload|add|insert|change|edit|run|check|read|summari[sz]e|translate|explain|turn|set|increase"
    r"|decrease|raise|lower|start|exit|leave|press|hit|tap|fill|submit|sign|log|highlight|export|import|crop|resize"
    r"|rotate|draw|replace|format|sort|filter|print|share|put|use|pick|choose|enter|skip|rewind|resume|continue"
    r"|compare|calculate|plot|cut|clear|get|bring|do|flip|mirror|invert|adjust|straighten|trim|duplicate|blur|sharpen|brighten|darken|colou?r|erase|annotate|convert|stop|end|cancel|reset|restart)\b",
    re.I,
)
# "What is this?", not "What I would do is ...".
_QUESTION = re.compile(
    r"^(?:(?:what|where|how|why|who|when)(?!\s+(?:i|you|we|they|he|she|it)\b)|which|is|are|does|do|did)\b", re.I
)
_THING = re.compile(
    r"\b(?:windows?|tabs?|pages?|screen|apps?|application|browser|safari|chrome|firefox|files?|folders?|e?-?mails?|gmail"
    r"|inbox|documents?|photos?|pictures?|images?|videos?|music|songs?|playlist|web ?sites?|links?|buttons?|desktop"
    r"|finder|terminal|youtube|google|excel|powerpoint|slides?|slide ?-?shows?|spreadsheets?|sheet|pdf|calendar|reminders?|notes?"
    r"|settings|downloads?|cursor|mouse|matlab|illustrator|photoshop|acrobat|paragraph|cells?|rows?|columns?|menu"
    r"|volume|brightness|wi-?fi|bluetooth|(?:dark|light) mode|wallpaper|theme|appearance|network|battery|display|keyboard|terminal|command|python|program|function|colab|notebook|code|script|text|font|layer|canvas|toolbar|clipboard|messages?|computer|mac"
    r"|(?:the|my) (?:sound|audio)|alarms?|timers?|stop ?-?watch|countdown)\b",
    re.I,
)
_SCREEN = re.compile(r"\b(?:screen|page|tab|window|e?-?mail|document|website|app|computer|mac)\b", re.I)
# Things around the house, and phrases that only start like a command.
_NOT = re.compile(
    r"\b(?:doors?|fridge|curtains?|lights?(?! mode| theme)|mouth|eyes|bottle|gate|car|bag|box|lid|oven|fan|kitchen|bed|school|toilet"
    r"|bathroom|shop|market|sleep|home and|dinner|lunch|breakfast)\b"
    r"|^(?:open to|open for|close to|play with|play around|go to (?:hell|work|him|her|them)|close enough|copy that"
    r"|type of|select few|search party|pause for)\b",
    re.I,
)
# "sleep" alone is for Freefall; with the Mac named it is a command.
_POWER = re.compile(
    r"^(?:(?:restart|re-?boot|shut ?down|turn off|power off|sleep|lock)|put)(?: (?:the|my|this))? (?:mac(?:book)?|pc|computer|laptop)"
    r"(?: to sleep| down| off| now)*$",
    re.I,
)
_SENTENCE = re.compile(r"(?<=[.!?])\s+")


def _command(sentence: str, following: bool) -> str | None:
    s = _LEAD.sub("", sentence.strip()).strip()
    words = s.split()
    if not words or len(words) > MAX_WORDS:
        return None
    if _POWER.match(s.rstrip(" .!?")):
        return s
    if clock_words.match(s) or window_words.match(s):
        return s
    if _NOT.search(s):
        return None
    if _STRONG.match(s) or app_words.match(s) or app_words.opens(s):
        return s
    thing = bool(_THING.search(s))
    if _WEAK.match(s):
        return s if thing or (following and len(words) <= 12) else None
    if _QUESTION.match(s) and (_SCREEN.search(s) if not following else thing or re.search(r"\b(?:this|that|here)\b", s)):
        return s
    return None


def command(text: str, following: bool = False) -> str | None:
    """The command in `text`, or None. `following`: another command ran a
    moment ago, so everyday words ("make it bigger") count too. A command may
    come after a few short words ("Okay. Open Safari."), not in the middle of
    a conversation."""
    sentences = _SENTENCE.split(text.strip())
    for i, s in enumerate(sentences):
        found = _command(s, following)
        if found:
            return " ".join([found, *sentences[i + 1 :]])
        if len(s.split()) > 3:
            return None
    return None
