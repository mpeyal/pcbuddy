"""Presentations: which requests are about slides, the check of what the model
writes, the file, and the job next to other tasks."""

import asyncio
import json
import time
from io import BytesIO
from types import SimpleNamespace

import pytest

pptx = pytest.importorskip("pptx")

from freefall.decks import art, run, write  # noqa: E402
from freefall.decks.build import KINDS, Builder, icon_for, icons  # noqa: E402
from freefall.decks.look import DARK, FONTS, PALETTES, Look, contrast, lines  # noqa: E402

I = lambda **k: {"icon": "leaf", "title": "A short title", "text": "One line of text that says a little more", **k}  # noqa: E731
RAW = [
    {"kind": "title", "title": "Green roofs", "text": "For a cooler city", "icon": "sprout", "notes": "Hello."},
    {"kind": "agenda", "kicker": "Overview", "title": "Today", "items": [I(), I(), I(), I()]},
    {"kind": "section", "title": "Why it matters", "text": "Heat", "icon": "sun"},
    {"kind": "points", "kicker": "Problem", "title": "Dark roofs store heat", "panel": "Hot nights are the hardest", "icon": "moon", "items": [I(), I(), I()]},
    {"kind": "cards", "title": "Four layers", "lead": True, "items": [I(), I(), I(), I()]},
    {"kind": "cards", "title": "Six people", "colorful": True, "items": [I()] * 6},
    {"kind": "stats", "title": "In numbers", "items": [I(value="40%"), I(value="1.5M"), I(value="7")], "source": "Example data"},
    {"kind": "chart", "title": "Cooler", "chart": "column", "labels": ["A", "B"], "series": [{"name": "x", "values": [3, 5.5]}], "unit": "%", "highlight": "B", "headline": "5.5%"},
    {"kind": "chart", "title": "Trend", "chart": "line", "labels": ["A", "B"], "series": [{"name": "x", "values": [3, None]}, {"name": "y", "values": [1, 2]}]},
    {"kind": "chart", "title": "Share", "chart": "doughnut", "labels": ["A", "B"], "series": [{"name": "x", "values": [30, 70]}], "unit": "%"},
    {"kind": "timeline", "title": "Plan", "items": [I(when="Jan"), I(when="Mar"), I(when="May")]},
    {"kind": "steps", "title": "How", "items": [I(), I(), I()]},
    {"kind": "compare", "title": "Choice", "left": {"title": "Bare", "icon": "flame", "mark": "x", "items": ["Hot", "Dry"]}, "right": {"title": "Green", "icon": "leaf", "items": ["Cool", "Wet"]}},
    {"kind": "table", "title": "Types", "columns": ["Type", "Depth"], "rows": [["Sedum", "5 cm"], ["Garden", 30]]},
    {"kind": "quote", "title": "Start with the roof you have.", "text": "A gardener"},
    {"kind": "poster", "kicker": "At home", "title": "Make a green roof", "text": "In four steps", "icon": "sprout", "draw": "a roof with grass", "colors": "green grass", "items": [I(draw="a roll of grass"), I(), I(), I()], "panel": "Start small"},
    {"kind": "closing", "title": "Let us begin", "text": "Next steps", "icon": "sprout", "items": [I(), I()]},
]


def draft(*rows, old=None):
    d = write.Draft(icons(), old)
    d.feed("\n".join(json.dumps(r) for r in rows) + "\n")
    return d


def deck(**look):
    d = draft({"deck": "Green roofs", "palette": "forest", **look}, *RAW)
    assert d.dropped == 0
    return d.deck()


@pytest.mark.parametrize("text", [
    "make a presentation about volcanoes", "Create a PowerPoint on the history of coffee", "I need slides about our bakery",
    "can you make me a google slides presentation about the sun", "turn this page into a presentation", "make slides from this document",
])
def test_requests_for_a_presentation(text):
    assert write.makes(text) and write.asks(text)


@pytest.mark.parametrize("text", [
    "write a paragraph about slides", "open PowerPoint", "make a new slide", "create a blank presentation", "make a slideshow of the pictures",
    "write an email about the presentation", "open the presentation",
])
def test_other_requests_are_not(text):
    assert not write.makes(text)


@pytest.mark.parametrize("text", [
    "Create a slide about how to make a cup of tea.", "create one page slide on how to make a cup of coffee", "make a one page slide how to make coffee",
    "open PowerPoint and make a slide about how to make a cup of coffee", "design a poster slide about making coffee", "make an infographic about bees",
    "make a beautiful creative one page slide on how to make tea", "make a one page presentation about tea", "make a slide about 5 steps to make tea",
])
def test_requests_for_one_page(text):
    assert write.makes(text) and write.asks(text) and write.single(text)


@pytest.mark.parametrize("text", ["make 5 slides about tea", "make a presentation about coffee with one chart", "make a slide deck about a bee"])
def test_a_deck_is_not_one_page(text):
    assert write.makes(text) and not write.single(text)


@pytest.mark.parametrize("text", [
    "make a new slide", "create a blank slide", "make a new slide on the left", "add a slide about costs", "go to the next slide",
    "make the slide title bigger", "make the slide colorful and more creative", "duplicate this slide",
])
def test_work_on_slides_that_are_there_is_no_new_page(text):
    assert not write.makes(text)


CUP = "<path d='M18 38h56v26a24 24 0 0 1-24 24h-8a24 24 0 0 1-24-24z' fill='#FFFFFF'/><circle cx='46' cy='38' r='20' fill='a2' opacity='.5'/><path d='M36 26c-5-6 5-8 0-16' fill='none' stroke='#A9B4C4' stroke-width='3'/><line x1='50' y1='5' x2='50' y2='20' stroke='red'/>"


def test_a_drawing_becomes_bounded_shapes():
    cup, disc, steam, line = art.shapes(CUP)
    assert cup.fill == "FFFFFF" and disc.fill == "a2" and disc.opacity == 0.5 and steam.fill is None and steam.weight == 3 and line.line
    assert cup.box() == pytest.approx((18, 38, 74, 88), abs=0.01)
    assert [k for k, _ in cup.steps][:1] == ["M"] and cup.steps[-1][0] == "Z"
    turned = art.shapes("<g transform='translate(10 0) rotate(90 50 50)'><rect x='0' y='40' width='80' height='20' rx='5' fill='#000'/></g>")[0]
    assert turned.box() == pytest.approx((50, 0, 70, 80), abs=0.01)
    far = art.shapes("<path d='M0 0L9000 0L50 90z' fill='#123456'/>")[0]
    assert max(far.box()) <= 108
    again = art.shapes("<path d='M10 10h50v50zl20 20h9z' fill='#123456'/>")[0]  # PowerPoint needs a move after a close
    assert "ZL" not in "".join(k for k, _ in again.steps)


@pytest.mark.parametrize("bad", [
    None, 7, "", "a cup", "<text x='1' y='1'>hello there</text>", "<image href='file:///etc/passwd' width='90' height='90'/>", "<path d='M0 0L1e999 5'/>",
    "<circle cx='50' cy='50' r='2' fill='#fff'/>", "<path d='M" + "1 1 " * 3000 + "'/>", "<!DOCTYPE x [<!ENTITY e SYSTEM 'file:///etc/passwd'>]><p>&e;</p>",
])
def test_no_drawing_from_anything_else(bad):
    assert art.shapes(bad) == [] and art.clean(bad) == ""


def poster(n, **more):
    return {"kind": "poster", "title": "Make a good cup of tea at home", "text": "It takes five minutes", "icon": "coffee", "draw": "a cup", "colors": "white cup", "panel": "Warm the pot first",
            "items": [I(title=f"Watch the water {k}", draw=f"picture {k}") for k in range(n)], **more}  # fmt: skip


@pytest.mark.parametrize("n", [2, 3, 4, 5, 6])
@pytest.mark.parametrize("steps", [True, False])
def test_a_poster_holds_its_words_and_pictures(n, steps):
    for font in FONTS:
        for title in ("Pour", "Warm up the water slowly now"):
            d = draft({"deck": "Tea", "font": font, "palette": "coral"}, poster(n, steps=steps)).deck()
            for part in write.pictures(d["slides"][0]):
                part["art"] = CUP
            for item in d["slides"][0]["items"]:
                item["title"], item["text"] = title, "Use fresh cold water and heat it until it just boils, then wait"
            out = pptx.Presentation(BytesIO(Builder(d).bytes())).slides[0]
            by = {s.name: s for s in out.shapes}
            assert sum(s.shape_type == pptx.enum.shapes.MSO_SHAPE_TYPE.GROUP for s in out.shapes) == n + 1
            assert ("Number 1" in by) is steps and out._element.get("showMasterSp") == "0"
            for k in range(1, n + 1):
                card, head, text = by[f"Card {k}"], by[f"Heading {k}"], by[f"Text {k}"]
                size = text.text_frame.paragraphs[0].runs[0].font.size.pt
                need = lines(text.text_frame.text, Look(font=font).fonts[1], size, text.width / 12700) * size * 1.22 * 12700
                assert head.top + head.height <= text.top + 9000 and text.top + need <= card.top + card.height, (n, font, title, k)


def test_a_story_about_slides_is_no_request():
    assert not write.asks("He made a presentation about coffee yesterday")


def test_changes():
    assert write.changes("add a slide about costs", soon=False) and write.changes("make it green", soon=True)
    assert not write.changes("make it green", soon=False) and not write.changes("open Safari", soon=True)
    assert not write.changes("turn on dark mode", soon=True)


def test_every_kind_is_drawn_in_every_look():
    assert {s["kind"] for s in RAW} == set(KINDS)
    for palette, font, motif in zip(PALETTES, list(FONTS) * 3, write.MOTIF_NAMES * 3):
        d = deck(palette=palette, font=font, motif=motif)
        out = pptx.Presentation(BytesIO(Builder(d).bytes()))
        assert len(out.slides) == len(RAW)
        assert [s.shapes.title.text for s in out.slides] == [r["title"].removesuffix("." if r["kind"] != "quote" else "\0") for r in RAW]
        assert out.slides[0].notes_slide.notes_text_frame.text == "Hello."
        w, h = out.slide_width, out.slide_height
        for s in out.slides:
            for sp in s.shapes:
                if sp.has_text_frame and sp.text_frame.text:  # no text outside the slide
                    assert sp.left >= 0 and sp.top >= 0 and sp.left + sp.width <= w and sp.top + sp.height <= h, (s.shapes.title.text, sp.name)


def test_words_are_readable_on_every_colour():
    for name, c in PALETTES.items():
        look = Look(name)
        page, text = (c[0], c[1]) if name in DARK else (c[1], c[0])
        assert contrast(page, text) > 10
        for n in range(1, 7):
            on = {"page": page, "text": text}[look.on(n)]
            assert contrast(on, c[3 + n]) >= 3, (name, n)
        assert contrast(c[1], c[4]) >= 4.4, name  # white words on the main colour


def test_long_words_get_smaller_not_cut():
    look = Look()
    long = "A rather long heading that needs a smaller size to fit"
    size = look.fit([long], 4, 0.8, (40, 10), head=True, bold=True)
    assert 10 < size < 40 and lines(long, look.fonts[0], size, 4 * 72, True) * size * 1.22 <= 0.8 * 72


def test_bad_lines_are_dropped_and_text_is_bounded():
    d = draft({"deck": "T", "palette": "nope", "font": 3}, {"kind": "zap", "title": "x"}, {"kind": "chart", "title": "x", "labels": ["a", "b"], "series": [{"values": [1]}]}, {"kind": "title", "title": "word " * 80})
    d.feed('{"kind": "title", broken\n```\n')
    assert d.dropped == 3 and len(d.slides) == 1
    assert d.look["palette"] == "midnight" and len(d.slides[0]["title"]) <= 90 and not d.slides[0]["title"].endswith(" ")


def test_icons_by_name_and_by_word():
    assert icon_for("coffee") == "coffee" and icon_for("team") == "users" and icon_for("goat") == "paw-print"
    assert icon_for("no such thing at all") in icons() and icon_for(None) in icons()
    assert not [n for n, p in icons().items() if "Z L" in p or "Z C" in p]  # PowerPoint draws nothing then


def test_a_change_keeps_the_rest():
    old = deck()
    d = draft({"deck": "Green roofs", "palette": "ocean"}, {"remove": 2}, {"slide": 3, "kind": "section", "title": "New", "icon": "sun"}, {"after": 17, "kind": "quote", "title": "Last"}, {"slide": 99, "kind": "quote", "title": "x"}, old=old)
    new = d.deck()
    assert new["palette"] == "ocean" and new["font"] == old["font"] and d.dropped == 1
    assert [s["title"] for s in new["slides"]] == ["Green roofs", "New", *[s["title"] for s in old["slides"][3:]], "Last"]
    assert draft(old=old).deck() is None
    assert '"slide": 17' in write.outline(old)


def test_one_slide_alone_keeps_its_number():
    b = Builder(deck())
    out = BytesIO()
    b.build(out, only=3)
    s = pptx.Presentation(out).slides
    assert len(s) == 1 and next(x for x in s[0].shapes if x.name == "Slide number").text_frame._txBody.xml.count("<a:t>4</a:t>") == 1


class Tasks:
    def __init__(self):
        self.done_ids, self.notes_ = [], []

    def add(self, text, activate=False):
        return SimpleNamespace(id=1, title=text)

    def note(self, text, key):
        self.notes_.append(text)

    def done(self, key):
        self.done_ids.append(key)


def session(tmp_path, answer, busy=lambda: False):
    async def nothing(*a, **k):
        pass

    class Provider:
        async def stream(self, messages, images=(), max_tokens=0):
            Provider.asked = messages
            for line in answer:
                await asyncio.sleep(0)
                yield line

    labels, told = [], []

    async def label(text):
        labels.append(text)

    async def finished(status, text, **k):
        told.append((status, text))

    s = SimpleNamespace(cfg=SimpleNamespace(provider="x", data_dir=str(tmp_path / "data")), tasks=Tasks(), user_tasks=set(), stopped=set(), telemetry=None,
                        mode="background", turn_busy=busy, label=label, progress=label, publish_tasks=nothing, emit=nothing, tell_finished=finished,
                        describe=lambda t: t, ring=SimpleNamespace(newest=lambda: None), labels=labels, told=told)
    return s, Provider


def make(tmp_path, monkeypatch, answer, busy=lambda: False):
    s, provider = session(tmp_path, answer, busy)
    monkeypatch.setattr(run, "get_provider", lambda *a: provider())
    opened = []

    async def opener(path):
        opened.append(path)
        return "PowerPoint"

    return run.Decks(s, (tmp_path / "no" / "way", tmp_path / "out"), opener), s, provider, opened


ANSWER = [json.dumps({"deck": 'Green: "roofs"/1'}) + "\n", *(json.dumps(r) + "\n" for r in RAW)]


def test_the_job_saves_opens_and_tells(tmp_path, monkeypatch):
    async def go():
        d, s, provider, opened = make(tmp_path, monkeypatch, ANSWER)
        for _ in range(2):
            d.start("make slides about roofs", "new")
            await d.job
        assert [p.name for p in opened] == ["Green roofs 1.pptx", "Green roofs 1 2.pptx"] and opened[0].read_bytes()[:2] == b"PK"
        assert "Slide 4: Dark roofs store heat" in s.labels and s.labels[-1] == "Listening"
        assert s.told[0][0] == "done" and "slide 7 are examples" in s.told[0][1]
        # Known again after a restart, for a change.
        again = run.Decks(s, d.folders, d.opener)
        assert again.wants("make it green") == "change" and again.wants("add a slide about cost") == "change"
        assert again.wants("make a presentation about cats") == "new" and again.wants("open Safari") is None
        assert again.wants("change the slides to a presentation style that is dark") == "change"
        for new in ("turn this page into a short dark presentation", "make a presentation from this page", "make slides about tea"):
            assert again.wants(new) == "new", new
        for same in ("make the slides shorter", "turn my presentation into a dark one", "give the third slide a chart", "use a green colour for the slides"):
            assert again.wants(same) == "change", same
        provider.asked = None
        again.start("make it green", "change")
        await again.job
        assert "The user says: make it green" in provider.asked[1].content and s.told[-1][0] == "done"
        again.last["at"] = time.time() - run.KEEP_S - 1
        assert again.wants("make it green") is None and again.wants("make the slides shorter") is None

    asyncio.run(go())


def test_the_illustrators_work_at_the_same_time(tmp_path, monkeypatch):
    """Words by the chosen model, pictures by several quick ones at once; a failed one leaves its icon."""

    async def go():
        d, s, _, opened = make(tmp_path, monkeypatch, [])
        s.cfg.provider = "claude-cli:claude-opus-5-6"
        used, now, most = [], 0, 0

        class Provider:
            def __init__(self, spec):
                used.append(spec)
                self.spec = spec

            async def stream(self, messages, images=(), max_tokens=0):
                nonlocal now, most
                if messages[0].content != write.ARTIST:
                    assert write.ONE in messages[1].content or "The user says" in messages[1].content
                    for line in answers.pop(0):
                        yield json.dumps(line) + "\n"
                    return
                now, most = now + 1, max(most, now + 1)
                try:
                    await asyncio.sleep(0.03)
                    asked = messages[1].content.split("Draw these:")[1].strip().split("\n")
                    if "picture 5" in asked[-1]:
                        raise RuntimeError("no luck")
                    if "sonnet" in self.spec and "picture 0" in asked[0]:
                        return  # draws nothing: the chosen model is asked
                    for n in range(1, len(asked) + 1):
                        yield json.dumps({"n": n, "art": CUP}) + "\n"
                finally:
                    now -= 1

        monkeypatch.setattr(run, "get_provider", lambda spec, cfg: Provider(spec))
        answers = [[{"deck": "Tea"}, poster(6), poster(3)]]
        d.start("make a slide about tea", "new")
        await d.job
        page = d.last["deck"]["slides"]
        assert len(page) == 1 and page[0]["art"] == CUP and most == 4 and s.told[-1][0] == "done" and "1 slide," in s.told[-1][1]
        assert [bool(i.get("art")) for i in page[0]["items"]] == [True, True, False, True, True, False]
        assert used[0] == "claude-cli:claude-opus-5-6" and used[1:5] == ["claude-cli:claude-sonnet-5-6"] * 4 and used[5:] == [used[0]] * 2
        # A change: pictures to keep are neither written out nor drawn again.
        old = write.outline(d.last["deck"])
        assert "<path" not in old and '"draw": "keep"' in old
        used.clear()
        new = poster(6, draw="keep")
        for k, item in enumerate(new["items"]):
            item["draw"] = "a new picture" if k == 1 else "keep"
        answers = [[{"slide": 1, **new}]]
        d.start("make it colorful", "change")
        await d.job
        page = d.last["deck"]["slides"][0]
        assert page["art"] == CUP and page["items"][0]["art"] == CUP and page["items"][1]["art"] == CUP and len(opened) == 2
        # The writer, then the new picture and the two that failed before (one again with the chosen model).
        assert len(used) == 5

    asyncio.run(go())


def test_stop_and_failure(tmp_path, monkeypatch):
    async def go():
        d, s, _, opened = make(tmp_path, monkeypatch, ["Sorry, no.\n"])
        d.start("make slides about roofs", "new")
        await d.job
        assert s.told == [("failed", "Claude did not write any slides. Please try again")] and not opened and 1 in s.stopped
        d, s, _, opened = make(tmp_path, monkeypatch, ANSWER)
        d.start("make slides about roofs", "new")
        await asyncio.sleep(0)
        d.job.cancel()
        with pytest.raises(asyncio.CancelledError):
            await d.job
        assert not opened and s.tasks.done_ids == [1] and not s.told

    asyncio.run(go())


def test_it_opens_only_when_the_other_task_is_over(tmp_path, monkeypatch):
    async def go():
        free = time.monotonic() + 0.4
        d, s, _, opened = make(tmp_path, monkeypatch, ANSWER, busy=lambda: time.monotonic() < free)
        d.start("make slides about roofs", "new")
        await d.job
        assert opened and time.monotonic() >= free
        assert not [x for x in s.labels if x.startswith("Slide ")]  # the other task keeps the label

    asyncio.run(go())


def test_google_slides_goes_through_the_browser(tmp_path, monkeypatch):
    async def go():
        d, s, _, opened = make(tmp_path, monkeypatch, ANSWER)
        asked = []

        async def start(text):
            asked.append(text)

        s.start = start
        d.start("make a google slides presentation about roofs", "new")
        await d.job
        assert not opened and len(asked) == 1 and str(tmp_path / "out" / "Green roofs 1.pptx") in asked[0]

    asyncio.run(go())


@pytest.mark.parametrize("scope, goes_on", [("userInput", True), ("escape", False)])
def test_taking_the_mouse_does_not_end_the_slides(scope, goes_on):
    from freefall.server.session import Session

    async def go():
        async def nothing(*a, **k):
            pass

        s = object.__new__(Session)
        s.drop_audio, s.live, s.live_stop, s.label, s.publish_tasks = (lambda: None), None, nothing, nothing, nothing
        s.clock, s.current = SimpleNamespace(now=lambda: 0.0), None
        s.transcription = None
        s.job, writing = asyncio.create_task(asyncio.sleep(9)), asyncio.create_task(asyncio.sleep(9))
        s.decks, s.papers = SimpleNamespace(job=writing), SimpleNamespace(job=None)
        await s.receive(json.dumps({"type": "computer.input.nack", "data": {"scope": scope, "cmd_ids": [], "released": []}}))
        assert s.job.cancelled() and writing.done() is not goes_on
        writing.cancel()

    asyncio.run(go())
