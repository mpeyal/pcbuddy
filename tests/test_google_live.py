"""Texts typed in Google Docs and Google Slides while the user watches."""

import asyncio
import zipfile
from io import BytesIO
from types import SimpleNamespace

import pytest

from freefall.decks import google
from freefall.papers import docx, write

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
PAPER = {"title": "On light", "style": "modern", "headings": True, "parts": [
    {"heading": "What light is", "text": "Light **moves very fast** through $c$ and it also bends in glass.\n\n$$E = mc^2$$\n\nShort one.\n\n- first point of the list\n- second point of the list"},
]}  # fmt: skip


def deck():
    from freefall.decks import write as slides
    from freefall.decks.build import Builder, icons
    from test_decks import ANSWER

    draft = slides.Draft(icons())
    draft.feed("".join(ANSWER))
    draft.end()
    return Builder(draft.deck()).bytes()


def texts(data):
    from pptx import Presentation

    return [[p.text for p in google._paragraphs(s.shapes)] for s in Presentation(BytesIO(data)).slides]


def test_a_text_is_begun_at_a_block():
    assert google.split("How to make tea") == ("How", " to make tea", "")
    assert google.split(" pulls it down ") == (" pulls", " it down", " ")
    assert google.split("Tea") is google.split("") is google.split("a\nb c") is google.split("a\tb c") is None
    assert google.split("95\u00a0\u00b0C is hot") == ("95\u00a0\u00b0C", " is hot", "")
    assert google.split("one two three", 3) is None and google.split("one two three four", 3)


def test_the_slides_miss_only_what_is_typed():
    whole = deck()
    begun, pages = google.slides(whole)
    assert len(pages) == len(texts(whole)) and any(pages)
    for before, after, spots in zip(texts(whole), texts(begun), pages, strict=True):
        waiting = iter(spots)
        assert before == [t.replace(google.BLOCK, next(waiting)["text"]) if google.BLOCK in t else t for t in after]
        assert next(waiting, None) is None
    from pptx import Presentation

    notes = [[s.notes_slide.notes_text_frame.text for s in Presentation(BytesIO(d)).slides if s.has_notes_slide] for d in (whole, begun)]
    assert notes[0] == notes[1]


def test_a_text_in_a_low_box_is_there_at_once():
    from pptx import Presentation
    from pptx.util import Inches

    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    for k, height in enumerate((0.28, 0.5)):  # Google's handles cover all of the first
        slide.shapes.add_textbox(Inches(1), Inches(1 + k), Inches(4), Inches(height)).text_frame.text = "From flower to comb"
    out = BytesIO()
    prs.save(out)
    begun, pages = google.slides(out.getvalue())
    assert texts(begun) == [["From flower to comb", "From" + google.BLOCK]] and len(pages[0]) == 1


def test_every_block_in_sight_has_a_colour_of_its_own():
    near = [google.spot(k, " x", page)["color"] for page in range(google.PAGES) for k in range(google.MOST)]
    assert len(set(near)) == len(near)
    parts = [tuple(int(c[i : i + 2], 16) for i in (0, 2, 4)) for c in near]  # the Mac app allows a difference of 2
    assert all(max(abs(a - b) for a, b in zip(p, q, strict=True)) >= google.STEP for k, p in enumerate(parts) for q in parts[:k])
    assert [google.spot(k, " x")["writer"] for k in range(5)] == [0, 1, 2, 3, 0]
    _, pages = google.slides(deck())
    for n in range(len(pages)):  # more slides than the side bar shows
        blocks = [s["color"] for spots in pages[n : n + google.PAGES] for s in spots]
        assert len(set(blocks)) == len(blocks)


def test_the_text_keeps_headings_and_equations():
    whole = docx.paper(PAPER)
    begun, spots = docx.begun(whole)
    old, new = (docx_root(d) for d in (whole, begun))
    line = lambda p: "".join(t.text for t in p.iter(f"{W}t"))  # noqa: E731
    waiting = iter(spots)
    for a, b in zip(old.iter(f"{W}p"), new.iter(f"{W}p"), strict=True):
        text = line(b)
        while google.BLOCK in text:
            text = text.replace(google.BLOCK, next(waiting)["text"], 1)
        assert text == line(a)
    assert next(waiting, None) is None
    assert any(s["text"].endswith("bends in glass.") for s in spots)
    math = "{http://schemas.openxmlformats.org/officeDocument/2006/math}"
    assert len(list(new.iter(f"{math}oMath"))) == len(list(old.iter(f"{math}oMath"))) == 2
    colors = [c.get(f"{W}val").lower() for c in new.iter(f"{W}color")]
    assert colors == [s["color"] for s in spots]
    assert not any(google.BLOCK in line(p) for p in new.iter(f"{W}p") if p.find(f"{W}pPr/{W}pStyle") is not None and p.find(f"{W}pPr/{W}pStyle").get(f"{W}val") in ("Title", "Heading1"))


def docx_root(data):
    from lxml import etree

    with zipfile.ZipFile(BytesIO(data)) as z:
        assert z.testzip() is None
        return etree.fromstring(z.read("word/document.xml"))


class Mac:
    """The Mac app's answers to web.live."""

    capabilities = {"web"}

    def __init__(self, *errors):
        self.errors, self.asked, self.stops, self.files = list(errors), [], 0, []

    def turn_busy(self):
        return False

    async def request(self, key, kind, timeout, **data):
        assert kind == "web.live" and data["query_id"] == key and timeout > 0
        self.asked.append(data)
        if data["op"] == "open":
            self.files.append(open(data["path"], "rb").read())
        error = self.errors.pop(0) if self.errors else ""
        return None if error == "silent" else {"query_id": key, "ok": not error, "error": error or None}

    async def emit(self, kind, **data):
        assert kind == "web.live" and data["op"] == "stop"
        self.stops += 1


async def quiet(*a):
    pass


@pytest.mark.parametrize(
    "errors, there, files",
    [
        ((), True, [b"begun"]),
        (("no_button",), False, [b"begun"]),
        (("", "no_caret"), True, [b"begun", b"whole"]),  # the complete file goes in
        (("", "", "silent", "not_opened"), False, [b"begun", b"whole"]),
        (("", "stopped"), False, [b"begun"]),  # the user said stop: nothing more happens
    ],
)
def test_what_happens_when_it_does_not_work(tmp_path, errors, there, files):
    mac = Mac(*errors)
    pages = [[google.spot(k, " more", n) for k in range(count)] for n, count in enumerate((30, 0, 2))]
    ok = asyncio.run(google.Typist(mac, tmp_path / "live").play("slides", "Tea.pptx", b"whole", b"begun", pages, quiet))
    assert ok is there and mac.files == files and mac.stops == 1
    assert not list((tmp_path / "live").iterdir())
    if not errors:
        typed = [(d["page"], len(d["spots"])) for d in mac.asked if d["op"] == "type"]
        assert typed == [(1, 24), (1, 6), (2, 0), (3, 2)]


@pytest.mark.parametrize("text, there", [
    ("write an essay about rivers in Google Docs", True),
    ("write a 500 word essay in a new google doc about rivers", True),
    ("open google docs and write an essay about rivers", True),
    ("Create a report on solar energy using Google Docs", True),
    ("write an essay about rivers in this google doc", False),
    ("write an essay about rivers in the google doc", False),
    ("write an essay about rivers in google keep", False),
    ("write an essay about google docs", None),
    ("write an essay about rivers", None),
])  # fmt: skip
def test_a_new_text_in_google_docs(text, there):
    assert write.makes(text) is (there is not False)
    if there is not False:
        assert write.google(text) is bool(there)


def test_a_presentation_for_google_is_typed_there(tmp_path, monkeypatch):
    from test_decks import ANSWER, make

    async def go(*errors):
        d, s, _, opened = make(tmp_path, monkeypatch, ANSWER)
        mac, asked = Mac(*errors), []
        s.request, s.emit, s.capabilities = mac.request, mac.emit, {"web", "slides"}
        s.cfg.data_dir = str(tmp_path / "data")

        async def start(text):
            asked.append(text)

        s.start = start
        d.start("make a google slides presentation about roofs", "new")
        await d.job
        assert not opened and mac.asked[0]["app"] == "slides" and mac.asked[0]["name"].endswith(".pptx")
        return mac, asked

    mac, asked = asyncio.run(go())
    assert not asked and any(d["op"] == "type" for d in mac.asked)
    _, asked = asyncio.run(go("no_app"))
    assert len(asked) == 1 and "drive.google.com" in asked[0]  # as before: a task for the browser


def test_an_essay_for_google_is_typed_there(tmp_path, monkeypatch):
    from test_papers import make

    async def go(*errors):
        w = make(tmp_path, monkeypatch, app=False)
        mac = Mac(*errors)
        w.s.request, w.s.emit, w.s.capabilities = mac.request, mac.emit, {"web", "pages"}
        w.p.start("write an essay about light in google docs", "new", user=True)
        await w.p.job
        return w, mac

    w, mac = asyncio.run(go())
    assert not w.opened and w.told[0][0] == "done" and "Google Docs" in w.told[0][1]
    assert {d["op"] for d in mac.asked} == {"open", "type"} and mac.asked[0]["app"] == "docs"  # nothing for Word
    w, mac = asyncio.run(go("signed_out"))
    assert w.opened and w.told[0][0] == "done" and "Google Docs" not in w.told[0][1]


def test_only_a_free_mac_that_can():
    assert google.ready(SimpleNamespace(capabilities={"web"}, turn_busy=lambda: False))
    assert not google.ready(SimpleNamespace(capabilities={"web"}, turn_busy=lambda: True))
    assert not google.ready(SimpleNamespace(capabilities={"pages"}, turn_busy=lambda: False))
