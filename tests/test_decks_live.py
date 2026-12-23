"""Slides made while the user watches: what the app is asked, and that the finished
file is opened whatever happens there. The app is played by `App`; no PowerPoint."""

import asyncio
import json
import re
import time
from html import escape
from types import SimpleNamespace
from xml.etree import ElementTree

import pytest

pytest.importorskip("pptx")

from pptx import Presentation

from freefall.decks import art, live, run, write
from test_decks import ANSWER, CUP, deck, make, poster


class App:
    """The Mac app's answers to slides.live."""

    def __init__(self, s, fail=(), slow=(), changed=False):
        self.fail, self.slow, self.changed = fail, slow, changed
        self.seen, self.stops, self.pictures, self.designs = [], 0, [], {}
        s.capabilities, s.request, s.emit = {"slides"}, self.request, self.emit

    async def request(self, key, kind, timeout, **data):
        assert kind == "slides.live" and data["query_id"] == key
        op = data["op"]
        self.seen.append((op, data))
        if op == "open":
            self.page = Presentation(data["path"])
        if op == "slide":
            self.designs[data["slide"]] = open(data["path"]).read()
        if op == "picture":
            self.pictures.append((data["slide"], data["spot"], open(data["path"]).read()))
        await asyncio.sleep(30 if op in self.slow else 0.01)
        if op in self.fail:
            return {"query_id": key, "ok": False, "error": "failed"}
        return {"query_id": key, "ok": True, "changed": self.changed if op == "swap" else None}

    async def emit(self, kind, **data):
        if kind == "slides.live":
            assert data["op"] == "stop"
            self.stops += 1

    @property
    def ops(self):
        return [op for op, _ in self.seen]


def keep(page, all_of_them):
    for k, part in enumerate([page, *page["items"]]):
        part["draw"] = "another cup" if k == 0 and not all_of_them else "keep"
    return page


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setattr(live, "SHARED", tmp_path / "shared")

    def build(steps=6, busy=lambda: False, pause=0.03, **app):
        d, s, _, opened = make(tmp_path, monkeypatch, [], busy)
        s.cfg.provider = "claude-cli:claude-opus-5-6"

        class Provider:
            async def stream(self, messages, images=(), max_tokens=0):
                if messages[0].content != write.ARTIST:
                    new = "make it colorful" not in messages[1].content
                    for line in ({"deck": "Tea"}, poster(steps)) if new else ({"slide": 1, **keep(poster(steps), "keep the pictures" in messages[1].content)},):
                        yield json.dumps(line) + "\n"
                    return
                await asyncio.sleep(pause)
                for n in range(1, len(messages[1].content.split("Draw these:")[1].strip().split("\n")) + 1):
                    yield json.dumps({"n": n, "art": CUP}) + "\n"

        monkeypatch.setattr(run, "get_provider", lambda *a: Provider())
        return SimpleNamespace(d=d, s=s, opened=opened, app=App(s, **app), folder=tmp_path / "data" / "live", shared=tmp_path / "shared")

    return build


def play(w, text="make a slide about tea"):
    async def go():
        w.d.start(text, "new")
        await w.d.job
        await asyncio.sleep(0)
        assert w.d.live is None and len(asyncio.all_tasks()) == 1  # nothing is left running

    asyncio.run(go())


def texts(slide) -> list[str]:
    """Every text of a finished slide, tables too."""
    out = []
    for x in slide.shapes:
        if x.has_text_frame and not x.name.startswith(("Number ", "Slide number")):
            out.append(x.text_frame.text)
        if getattr(x, "has_table", False) and x.has_table:
            out += [c.text_frame.text for row in x.table.rows for c in row.cells]
    return sorted(x for x in out if x.strip())


def test_the_page_is_made_live_and_the_finished_file_takes_its_place(world):
    w = world()
    play(w)
    ops = w.app.ops
    assert ops[:2] == ["open", "slide"] and ops[-1] == "swap" and ops.count("picture") == 7 and len(ops) == 10
    assert not w.opened and w.app.stops == 0 and w.s.told[-1][0] == "done"
    page, final = w.app.seen[1][1], Presentation(w.app.seen[-1][1]["path"]).slides[0]
    assert len(w.app.page.slides) == 1 and not list(w.app.page.slides[0].shapes)  # it opens empty
    assert sorted(i["text"] for i in page["items"]) == texts(final)
    # Every cursor has work, every picture its own place, drawn by the one waiting there.
    assert {i["helper"] for i in page["items"]} == {0, 1, 2, 3} == {p["helper"] for p in page["spots"]}
    assert sorted(p["spot"] for p in page["spots"]) == list(range(7)) == sorted(k for _, k, _ in w.app.pictures)
    assert all(-30 <= p["x"] and p["x"] + p["w"] <= 990 and p["w"] == pytest.approx(p["h"]) for p in page["spots"])
    assert all(x.startswith("<svg ") for _, _, x in w.app.pictures) and w.app.designs[1].startswith("<svg ")
    # Nothing is left behind.
    assert not w.shared.exists() and not list(w.folder.iterdir())


@pytest.mark.parametrize("broken", ["open", "swap"])
def test_the_file_is_opened_when_the_live_page_fails(world, broken):
    w = world(fail=(broken,))
    play(w)
    assert len(w.opened) == 1 and w.app.stops == 1 and w.s.told[-1][0] == "done"
    assert ("slide" in w.app.ops) == (broken == "swap")


@pytest.mark.parametrize("broken", ["slide", "picture"])
def test_a_gap_in_the_live_page_is_filled_by_the_file(world, broken):
    w = world(fail=(broken,))
    play(w)
    assert w.app.ops[-1] == "swap" and not w.opened and w.s.told[-1][0] == "done"


def test_nobody_answers_the_question_of_macos(world, monkeypatch):
    monkeypatch.setattr(live, "ASKING_S", 0.01)
    monkeypatch.setattr(live, "OPENING_S", 0.05)
    w = world(slow=("open",))
    play(w)
    assert len(w.opened) == 1 and w.app.stops == 1 and w.s.told[-1][0] == "done"
    assert any("click Allow" in x for x in w.s.labels)


def test_a_file_that_is_ready_first_waits_for_the_page(world):
    w = world(pause=0)
    real = w.app.request

    async def slowly(key, kind, timeout, **data):
        if data["op"] == "open":
            await asyncio.sleep(0.6)  # the file is saved long before
        return await real(key, kind, timeout, **data)

    w.s.request = slowly
    play(w)
    assert w.app.ops[0] == "open" and w.app.ops[-1] == "swap" and not w.opened and w.app.stops == 0


def test_a_page_the_user_changed_stays(world):
    w = world(changed=True)
    play(w)
    assert not w.opened and [p.name for p in w.folder.iterdir()] == ["Buddy is drawing.pptx"]


def test_stop_takes_the_cursors_away(world):
    async def go():
        w = world(pause=5)
        w.d.start("make a slide about tea", "new")
        while "slide" not in w.app.ops:
            await asyncio.sleep(0.01)
        w.d.job.cancel()
        with pytest.raises(asyncio.CancelledError):
            await w.d.job
        await asyncio.sleep(0)
        assert w.app.stops == 1 and not w.opened and not w.s.told and len(asyncio.all_tasks()) == 1
        assert not w.shared.exists() or not list(w.shared.iterdir())

    asyncio.run(go())


def test_only_one_page_in_powerpoint_is_made_live(world, monkeypatch, tmp_path):
    w = world(busy=lambda: True)  # another task has the screen
    monkeypatch.setattr(run, "OPEN_WAIT_S", 0.05)
    play(w)
    assert not w.app.seen and len(w.opened) == 1
    w = world()
    w.s.capabilities = set()  # an app that cannot
    play(w)
    assert not w.app.seen and len(w.opened) == 1

def test_a_whole_deck_is_filled_slide_by_slide(tmp_path, monkeypatch):
    monkeypatch.setattr(live, "SHARED", tmp_path / "shared")
    d, s, _, opened = make(tmp_path, monkeypatch, ANSWER)
    app = App(s)

    async def go():
        d.start("make slides about roofs", "new")
        await d.job

    asyncio.run(go())
    slides = [data for op, data in app.seen if op == "slide"]
    final = Presentation(app.seen[-1][1]["path"]).slides
    assert app.ops[0] == "open" and app.ops[-1] == "swap" and not opened
    assert [x["slide"] for x in slides] == list(range(1, len(final) + 1)) and len(final) > 8
    for x, slide in zip(slides, final):
        typed, design = [i["text"] for i in x["items"]], app.designs[x["slide"]]
        assert len(typed) <= 24 and all(i["helper"] in range(4) for i in x["items"])
        for text in texts(slide):  # typed, or part of the design
            assert text in typed or escape(text) in design or len(typed) == 24, text


def test_a_slow_show_does_not_keep_the_finished_file(tmp_path, monkeypatch):
    monkeypatch.setattr(live, "SHARED", tmp_path / "shared")
    monkeypatch.setattr(live, "LAST_S", 0.05)
    d, s, _, opened = make(tmp_path, monkeypatch, ANSWER)
    app = App(s, slow=("slide",))

    async def go():
        d.start("make slides about roofs", "new")
        await d.job
        await asyncio.sleep(0)
        assert len(asyncio.all_tasks()) == 1

    began = time.monotonic()
    asyncio.run(go())
    assert app.ops == ["open", "slide", "swap"] and not opened and time.monotonic() - began < 5
    assert not (tmp_path / "shared").exists()


def test_google_slides_and_a_change_of_a_whole_deck_just_open(tmp_path, monkeypatch):
    d, s, _, opened = make(tmp_path, monkeypatch, ANSWER)
    app = App(s)

    async def go():
        async def start(text):
            pass

        s.start = start
        d.start("make a google slides presentation about roofs", "new")
        await d.job
        assert not app.seen
        d.start("make slides about roofs", "new")
        await d.job
        app.seen.clear()
        d.start("make it green", "change")
        await d.job
        assert not app.seen and len(opened) == 1

    monkeypatch.setattr(live, "SHARED", tmp_path / "shared")
    asyncio.run(go())


def test_the_page_with_missing_pictures_is_shown_last(tmp_path):
    async def go():
        s = SimpleNamespace(cfg=None)
        app = App(s)
        page = live.Live(s, {}, tmp_path)
        page.told, page.shown, page.missing = True, 4, {0: {0}, 2: {1}, 4: set()}
        await page._look()
        assert app.seen[-1][0] == "show" and app.seen[-1][1]["slide"] == 1
        page.missing[0].clear()
        await page._look()
        assert app.seen[-1][1]["slide"] == 3 and len(app.seen) == 2
        await page._look()  # still being drawn
        assert len(app.seen) == 2

    asyncio.run(go())


def test_every_kind_can_be_taken_apart_in_every_look():
    from freefall.decks.build import MOTIFS, PALETTES

    looks = [dict(palette=p, motif=m) for p, m in zip(PALETTES, list(MOTIFS) * 9)]
    for look in looks:
        d = deck(**look)
        for n, s in enumerate(d["slides"]):
            made = live.view(d, n)
            ElementTree.fromstring(made["svg"])  # well formed
            assert "‹#›" not in made["svg"] and "<image" not in made["svg"] and "href" not in made["svg"]
            for i in made["items"]:
                assert i["text"].strip() and re.fullmatch("[0-9A-Fa-f]{6}", i["color"]) and 6 <= i["size"] <= 120 and i["w"] > 0
            if s["kind"] == "chart":
                assert made["svg"].count("<rect") + made["svg"].count("<path") + made["svg"].count("<circle") >= 4


def test_a_changed_page_is_made_live_too(world):
    w = world()

    async def go():
        w.d.start("make a slide about tea", "new")
        await w.d.job
        w.app.seen.clear()
        w.d.start("make it colorful", "change")
        await w.d.job

    asyncio.run(go())
    assert w.app.ops[0] == "open" and w.app.ops[-1] == "swap" and not w.opened


def test_a_change_with_nothing_to_draw_just_opens(world):
    w = world()

    async def go():
        w.d.start("make a slide about tea", "new")
        await w.d.job
        w.app.seen.clear()
        w.d.start("make it colorful, keep the pictures", "change")
        await w.d.job

    asyncio.run(go())
    assert not w.app.seen and len(w.opened) == 1 and w.s.told[-1][0] == "done"


def test_a_page_still_open_in_powerpoint_is_not_written_over(tmp_path):
    async def go():
        page = live.Live(None, {}, tmp_path / "live")
        assert page._store(b"1").name == "Buddy is drawing.pptx" == page._store(b"2").name
        (tmp_path / "live" / "~$Buddy is drawing.pptx").touch()
        assert page._store(b"3").name == "Buddy is drawing 2.pptx"
        assert (tmp_path / "live" / "Buddy is drawing.pptx").read_bytes() == b"2"

    asyncio.run(go())


def test_pictures_from_before_are_there_from_the_start():
    d = deck()
    s = json.loads(json.dumps(poster(5)))
    d["slides"] = [s]
    bare = live.view(d, 0)
    s["art"] = CUP
    assert len(live.view(d, 0)["svg"]) > len(bare["svg"]) and len(bare["spots"]) == 6 and len(bare["colors"]) == 6


def test_the_picture_file_holds_only_shapes():
    text = art.svg('<script>alert(1)</script><path d="M10 10L90 10L50 90Z" fill="a2" onclick="x()"/><image href="file:///etc/passwd"/>', ("112233", "445566", "0", "0", "0", "0"))
    assert "#445566" in text and set(re.findall(r"<(\w+)", text)) == {"svg", "path"} and "href" not in text and "onclick" not in text


def test_every_message_goes_through_the_real_server_and_fits_the_protocol(tmp_path, monkeypatch):
    from freefall.config import Config
    from freefall.server.session import Session
    from test_protocol_spec import FakeWS, client_says, errors

    monkeypatch.setattr(live, "SHARED", tmp_path / "shared")
    page = json.loads(json.dumps(poster(4)))
    d = {**deck(), "slides": [page]}

    async def go():
        ws, sent = FakeWS(), []
        s = Session(Config(provider="fake:demo", decider="fake", stt="fake:search", data_dir=str(tmp_path)), ws)
        s.capabilities = {"slides"}
        parts = [page, *page["items"]]
        work = live.Live(s, {k: d[k] for k in ("title", "palette", "font", "motif")}, tmp_path / "live")
        work.start()
        work.slide(d, 0, {id(p): n % 4 for n, p in enumerate(parts)})
        work.written()
        for p in parts:
            p["art"] = CUP
            work.picture(p)
        end = asyncio.create_task(work.finish(tmp_path / "Tea.pptx"))
        ops = []
        async with asyncio.timeout(10):
            while not end.done():
                try:
                    ev = await asyncio.wait_for(ws.queue.get(), 0.2)
                except TimeoutError:
                    continue
                assert not errors(ev), errors(ev)
                ops.append(ev["data"]["op"])
                await client_says(s, "slides.result", sent, query_id=ev["data"]["query_id"], ok=True, error=None, changed=False)
        assert end.result() is True and sorted(ops) == sorted(["open", "slide", "swap", *["picture"] * 5]) and ops[-1] == "swap"
        await s.close()

    asyncio.run(go())
