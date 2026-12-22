"""From a spoken wish to a deck description: which requests are about slides,
what the model is told, and the check of every line it writes."""

from __future__ import annotations

import json
import math
import re
from typing import Any

from .build import icon_for
from .look import FONTS, PALETTES

MOTIF_NAMES = ("circles", "tiles", "hexagons", "leaves", "diamonds")
CHARTS = ("column", "bar", "line", "area", "pie", "doughnut")
MOST_SLIDES = 25

_DECK = r"(?:presentations?|slide ?decks?|decks?|power ?points?(?: slides?| presentations?)?|google slides?|slides|key ?note presentations?)"
_MAKE = r"(?:make|create|build|design|prepare|generate|produce|draft|write|put together|come up with|turn|convert|i (?:need|want)|give me|do)"
# "Make a presentation about coffee", not "write a paragraph about slides".
_MAKES = re.compile(
    rf"\b{_MAKE}\b(?:(?!\b(?:about|on|regarding|paragraph|essay|letter|e-?mail|message|code|script|story|report|note)\b).){{0,80}}?\b{_DECK}\b"
    rf"|\b(?:turn|convert|make|change)\b.{{1,120}}\b(?:in ?to|as)\b.{{0,40}}\b{_DECK}\b",
    re.I | re.S,
)
_ASKS = re.compile(
    rf"^(?:(?:please|now|ok(?:ay)?|so|and|then|also|hey|can you|could you|would you|will you|i (?:want|need|would like) you to|let'?s|help me(?: to)?)[, ]+)*{_MAKE}\b"
    r"|^(?:(?:please|now|ok(?:ay)?|and|then|also|can you|could you)[, ]+)*(?:add|insert|remove|delete|change|turn|use|update|edit|shorten|rewrite|replace|move|swap|translate|simplify|improve)\b",
    re.I,
)
# Work inside PowerPoint itself, for the planner: an empty deck, one new slide.
_NOT = re.compile(
    r"\b(?:blank|empty|new)\s+(?:power ?point|presentation|slide|deck|google slides?)\s*(?:file|document|presentation)?\s*(?:please)?[.!]?$"
    r"|\bslide ?show\b|\b(?:font|text|title|window|zoom)\b.{0,20}\b(?:bigger|smaller|larger)\b",
    re.I,
)
_CHANGE = re.compile(
    r"\b(?:add|insert|remove|delete|drop|change|make|turn|use|update|edit|shorten|rewrite|redo|replace|move|swap|translate|give|put|set|simplify|improve)\b"
    rf".{{0,120}}\b(?:{_DECK}|slide)\b",
    re.I | re.S,
)
_IT = re.compile(
    r"^(?:(?:please|now|can you|could you|ok(?:ay)?|and)[, ]+)*(?:make|turn|change|give|use)\s+(?:it|them|this|everything|the)\b.{0,60}\b"
    r"(?:dark(?:er)?|light(?:er)?|colou?rs?|colou?rful|green|blue|red|purple|orange|pink|teal|black|grey|gray|shorter|longer|simpler|theme|style|fonts?|design|modern|elegant|friendly|professional)\b",
    re.I,
)


def makes(text: str) -> bool:
    """A request to make a presentation (not to open PowerPoint or add one slide to a file)."""
    return bool(_MAKES.search(text)) and not _NOT.search(text.strip())


def changes(text: str, *, soon: bool) -> bool:
    """A request to change the deck made last. soon: it was finished moments
    ago, so "make it green" is about it too."""
    return bool(_CHANGE.search(text) or (soon and _IT.search(text)))


def these(text: str) -> bool:
    """About slides that are there already: "the slides", "my presentation"."""
    return bool(re.search(rf"\b(?:the|this|these|those|that|my|your|our)\s+(?:\w+\s+)?(?:{_DECK}|slide)\b", text, re.I))


def has_topic(text: str) -> bool:
    return bool(re.search(rf"\b{_DECK}\b.{{0,30}}\b(?:about|on|explaining|covering)\b", text, re.I))


def asks(text: str) -> bool:
    """Said as a request, not told as a story ("he made a presentation")."""
    return bool(_ASKS.match(text.strip().replace("’", "'")))


def google(text: str) -> bool:
    return bool(re.search(r"\bgoogle\b", text, re.I))


def system(icons) -> str:
    return f"""You design presentations. The user says what they want; you write the whole deck: clear story, few words, a strong visual on every slide. It must look like the work of a professional design studio.

Write JSON Lines: one complete JSON object per line, no line breaks inside an object, no code fence, nothing else. They are drawn as you write them.

First line, the deck:
{{"deck":"short file title","palette":"...","font":"...","motif":"..."}}
palette: {", ".join(PALETTES)} (space and neon are dark on every slide). Choose what suits the topic, and what the user asks for ("green" = forest, "blue" = midnight or ocean, "red" = coral or terracotta, "purple" = violet, "pink" = berry, "grey" = graphite, "dark" = space or neon).
font: modern, business, elegant, friendly. motif: {", ".join(MOTIF_NAMES)}.

Then one line per slide. Every slide has "kind", "title", and "notes" (2 or 3 spoken sentences for the presenter). Content slides also have "kicker" (1 to 3 words over the title).
{{"kind":"title","title":"max 45 characters","text":"one line, max 90","icon":"..."}}
{{"kind":"agenda","kicker":"","title":"","items":[{{"title":"max 28","text":"max 45"}}]}}  3 to 6 items
{{"kind":"section","title":"max 35","text":"max 80","icon":"..."}}
{{"kind":"points","kicker":"","title":"max 45","panel":"the one thing to remember, max 70","icon":"...","items":[{{"icon":"...","title":"max 32","text":"max 85"}}]}}  3 or 4 items
{{"kind":"cards","kicker":"","title":"","lead":true,"items":[{{"icon":"...","title":"max 22","text":"max 80"}}]}}  2 to 6 items; "lead":true makes the first of 3 or 4 stand out; "colorful":true gives each its own colour
{{"kind":"stats","kicker":"","title":"","items":[{{"value":"max 8, like 40% or 1.5M","title":"what it is, max 40","text":"max 60"}}],"source":""}}  2 to 4 items, the main one first
{{"kind":"chart","kicker":"","title":"the finding","chart":"{"|".join(CHARTS)}","labels":["..."],"series":[{{"name":"...","values":[1,2]}}],"unit":"%","highlight":"one of the labels, or leave out","headline":"a number or max 40","text":"what it means, max 130","source":""}}
{{"kind":"timeline","kicker":"","title":"","items":[{{"when":"max 8","title":"max 24","text":"max 60"}}]}}  3 to 6 items
{{"kind":"steps","kicker":"","title":"","items":[{{"icon":"...","title":"max 20","text":"max 70"}}]}}  3 to 5 items
{{"kind":"compare","kicker":"","title":"","left":{{"title":"max 22","icon":"...","mark":"x|check","items":["max 42"]}},"right":{{...}}}}  3 to 5 items a side; the right side stands out
{{"kind":"table","kicker":"","title":"","columns":["..."],"rows":[["..."]],"source":""}}  up to 5 columns and 7 rows, short cells
{{"kind":"quote","title":"max 120","text":"who said it"}}
{{"kind":"closing","title":"max 40","text":"max 80","icon":"...","items":[{{"icon":"...","title":"next step, max 50"}}]}}  up to 4 items

Story
- Slide 1 is "title", the last one is "closing". Without a wish for a length: 8 slides. Use "section" and "agenda" only from 11 slides on.
- One message per slide. A title says the message ("Dark roofs make cities hotter"), not a topic ("Roofs"), max 55 characters, no full stop.
- Never the same kind twice in a row; use at least 5 kinds in a deck of 8. Short, concrete words. Sentence case. Write in the language of the request.
- Use everything the user told you: names, numbers, order, audience, tone.

Truth
- Numbers, quotes and dates: only those the user gave, or ones you are sure are true and widely known; then name where they come from in "source". Never make up a quote or a source.
- A chart needs numbers. If the user gave none and you know none for certain, choose another kind. Only if the user asks for a chart anyway: use round example numbers and write "Example data, replace with your own" as the source.

Icons (only these names): {" ".join(sorted(icons))}"""


CHANGE = """This deck exists. The user wants it changed. Write only what changes, one JSON object per line, with the slide numbers of the deck below:
{"deck":"...","palette":"...","font":"...","motif":"..."}  only when the look or the title changes
{"slide":3,"kind":...}  slide 3 in full, as it should be now
{"after":3,"kind":...}  a new slide after slide 3
{"remove":3}
Leave everything the user did not mention as it is.

The deck now:
"""


def _words(v: Any, most: int) -> str:
    """One line of text. Longer than `most`: cut after a sentence or a word."""
    if not isinstance(v, (str, int, float)) or isinstance(v, bool):
        return ""
    s = " ".join(str(v).split())
    s = "".join(c for c in s if c.isprintable())
    if len(s) <= most:
        return s
    cut = s[: most + 1]
    at = max(cut.rfind(". "), cut.rfind("; "))
    return (cut[: at + 1] if at > most // 2 else cut.rsplit(" ", 1)[0]).rstrip(" ,;:–-") if " " in cut else s[:most]


def _number(v: Any) -> float | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        return None
    return v


def _items(raw: Any, icons, most: int, need: tuple[str, ...] = ("title",)) -> list[dict]:
    out = []
    for item in raw if isinstance(raw, list) else []:
        if isinstance(item, str):
            item = {"title": item}
        if not isinstance(item, dict):
            continue
        icon = item.get("icon")
        clean = dict(
            icon=icon_for(icon),
            title=_words(item.get("title"), 70),
            text=_words(item.get("text"), 170),
            value=_words(item.get("value"), 14),
            when=_words(item.get("when"), 16),
        )
        if all(clean[k] for k in need):
            out.append(clean)
    return out[:most]


def slide(raw: dict, icons) -> dict | None:
    """The slide with only known, bounded fields; None when it cannot be drawn."""
    kind = raw.get("kind")
    icon = raw.get("icon")
    s: dict[str, Any] = dict(
        kind=kind,
        title=_words(raw.get("title"), 170 if kind == "quote" else 90).removesuffix("." if kind != "quote" else "\0"),
        text=_words(raw.get("text"), 260),
        kicker=_words(raw.get("kicker"), 30),
        notes=_words(raw.get("notes"), 900),
        source=_words(raw.get("source"), 120),
        icon=icon_for(icon),
    )
    if not s["title"]:
        return None
    if kind in ("title", "section", "quote"):
        return s
    if kind == "closing":
        return s | {"items": _items(raw.get("items"), icons, 4)}
    if kind in ("agenda", "points", "cards", "stats", "timeline", "steps"):
        most = {"agenda": 6, "points": 5, "cards": 6, "stats": 4, "timeline": 6, "steps": 5}[kind]
        need = {"stats": ("value", "title"), "timeline": ("when", "title")}.get(kind, ("title",))
        s["items"] = _items(raw.get("items"), icons, most, need)
        s["panel"] = _words(raw.get("panel"), 120)
        s["lead"], s["colorful"] = raw.get("lead") is True, raw.get("colorful") is True
        return s if len(s["items"]) >= (1 if kind in ("stats", "cards") else 2) else None
    if kind == "compare":
        for side in ("left", "right"):
            c = raw.get(side)
            if not isinstance(c, dict):
                return None
            items = [w for w in (_words(i.get("title") if isinstance(i, dict) else i, 90) for i in c.get("items") or []) if w][:5]
            s[side] = dict(
                title=_words(c.get("title"), 40),
                icon=icon_for(c.get("icon")),
                mark="x" if c.get("mark") == "x" else "check",
                items=items,
            )
            if not items or not s[side]["title"]:
                return None
        return s
    if kind == "table":
        cols = [_words(c, 40) for c in raw.get("columns") or [] if isinstance(c, (str, int, float))][:6]
        rows = [[_words(c, 70) for c in r][: len(cols)] for r in raw.get("rows") or [] if isinstance(r, list)][:8]
        return s | {"columns": cols, "rows": rows} if len(cols) >= 2 and rows else None
    if kind == "chart":
        labels = [_words(v, 28) for v in raw.get("labels") or [] if isinstance(v, (str, int, float))][:14]
        series = []
        for row in raw.get("series") or []:
            values = [_number(v) for v in (row.get("values") or [])] if isinstance(row, dict) else []
            if len(values) == len(labels) and any(v is not None for v in values):
                series.append(dict(name=_words(row.get("name"), 28) or "Value", values=values))
        chart = raw.get("chart") if raw.get("chart") in CHARTS else "column"
        if chart in ("pie", "doughnut") and any(v is None or v < 0 for r in series[:1] for v in r["values"]):
            chart = "column"
        s |= dict(chart=chart, labels=labels, series=series[:4], unit=_words(raw.get("unit"), 8), headline=_words(raw.get("headline"), 60))
        s["highlight"] = raw.get("highlight") if raw.get("highlight") in labels else None
        return s if len(labels) >= 2 and series else None
    return None


def style(raw: dict, old: dict | None = None) -> dict:
    """The deck's title and look; what is missing or unknown stays as it was."""
    old = old or dict(title="Presentation", palette="midnight", font="modern", motif="circles")
    pick = lambda key, known: raw[key] if isinstance(raw.get(key), str) and raw[key] in known else old[key]  # noqa: E731
    return dict(
        title=_words(raw.get("deck"), 70) or old["title"],
        palette=pick("palette", PALETTES),
        font=pick("font", FONTS),
        motif=pick("motif", MOTIF_NAMES),
    )


class Draft:
    """The deck as the model writes it, line by line."""

    def __init__(self, icons, old: dict | None = None):
        self.icons = icons
        self.old = old
        self.look = style({}, {k: old[k] for k in ("title", "palette", "font", "motif")} if old else None)
        self.slides: list[dict] = []
        self.edits: list[tuple[str, int, dict | None]] = []
        self.dropped = 0
        self._text = ""

    def feed(self, text: str) -> list[dict]:
        """Take more of the answer; the slides that became complete."""
        self._text += text
        *whole, self._text = self._text.split("\n")
        return [s for line in whole if (s := self._line(line))]

    def end(self) -> list[dict]:
        line, self._text = self._text, ""
        return [s for s in [self._line(line)] if s]

    def _line(self, line: str) -> dict | None:
        line = line.strip().rstrip(",")
        if not line.startswith("{"):
            return None  # a code fence or a remark
        try:
            raw = json.loads(line)
        except ValueError:
            self.dropped += 1
            return None
        if "deck" in raw:
            self.look = style(raw, self.look)
            if self.old is not None:
                self.edits.append(("look", 0, None))
            return None
        if self.old is not None:
            for op in ("remove", "slide", "after"):
                n = raw.get(op)
                if isinstance(n, int) and (0 if op == "after" else 1) <= n <= len(self.old["slides"]):
                    s = None if op == "remove" else slide(raw, self.icons)
                    if op == "remove" or s:
                        self.edits.append((op, n, s))
                        return s
            self.dropped += 1
            return None
        s = slide(raw, self.icons)
        if s is None:
            self.dropped += 1
        elif len(self.slides) < MOST_SLIDES:
            self.slides.append(s)
        return s

    def deck(self) -> dict | None:
        """The finished description, or None when there is nothing to draw."""
        slides = self.slides
        if self.old is not None:
            if not self.edits:
                return None
            gone = {n for op, n, _ in self.edits if op == "remove"}
            new = {n: s for op, n, s in self.edits if op == "slide"}
            slides = []
            for n in range(len(self.old["slides"]) + 1):
                if n and n not in gone:
                    slides.append(new.get(n) or self.old["slides"][n - 1])
                slides += [s for op, at, s in self.edits if op == "after" and at == n]
        return self.look | {"slides": slides[:MOST_SLIDES]} if slides else None


def outline(deck: dict) -> str:
    """The deck as the model wrote it, numbered, for a change."""
    rows = [json.dumps({"deck": deck["title"], **{k: deck[k] for k in ("palette", "font", "motif")}}, ensure_ascii=False)]
    for n, s in enumerate(deck["slides"], 1):
        rows.append(json.dumps({"slide": n, **{k: v for k, v in s.items() if v not in ("", None, [], False)}}, ensure_ascii=False))
    return "\n".join(rows)


def file_name(title: str) -> str:
    """A safe file name without its ending."""
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', " ", title)
    return " ".join(name.split()).strip(" .")[:70] or "Presentation"
