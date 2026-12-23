"""Long texts: which requests are for one, the plan, reading a part while it comes,
equations, the Word file, and the job with four writers and the live page."""

import asyncio
import json
import re
import time
import zipfile
from io import BytesIO
from types import SimpleNamespace
from xml.etree import ElementTree

import pytest

from freefall.papers import docx, live, run, tex, write

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
M = "{http://schemas.openxmlformats.org/officeDocument/2006/math}"


@pytest.mark.parametrize(
    "text",
    [
        "write an essay about rivers",
        "Write me a 1500 word essay on climate change with five paragraphs",
        "type a big essay about solar cells with equations",
        "open Word and write a report about electric cars",
        "Please write a research paper on ferroelectric materials",
        "write a 1000 word climate change essay",
        "can you write a short story about a lost dog",
        "create a word document about the history of tea",
        "write an essay of 3 pages about Bangladesh",
        "I need a lab report on the photoelectric effect",
        "write an essay in Word on friendship",
    ],
)
def test_a_long_text_is_meant(text):
    assert write.makes(text) and write.asks(text)


@pytest.mark.parametrize(
    "text",
    [
        "read the essay about rivers",
        "summarize this article",
        "write a paragraph about slides",
        "write an email about the report",
        "write an essay",
        "create a new word document",
        "open the report",
        "write an essay about rivers in my open google doc",
        "write a story about a dog in my notes",
        "write an essay about rivers here",
        "write a report about sales and email it to Sam",
        "make a presentation about essays",
        "make slides from my essay about rivers",
        "write my name in the document",
        "write a report generator in python",
        "change the title of the essay",
        "what is a good essay about",
        "make a paper airplane",
        "write a comment on the article about cats",
    ],
)
def test_something_else_is_meant(text):
    assert not write.makes(text)


def test_slides_and_texts_do_not_take_each_others_requests():
    from freefall.decks import write as slides

    assert not slides.makes("write an essay about slides") and write.makes("write an essay about slides") is False
    assert slides.makes("make a presentation about rivers") and not write.makes("make a presentation about rivers")
    assert not slides.makes("write an essay about rivers")


LOOK = {"title": "Light", "file": "light", "kind": "essay", "style": "academic", "headings": True}


def planned(*parts, **look):
    p = write.Plan()
    text = "\n".join(json.dumps(x) for x in ({**LOOK, **look}, *parts))
    for k in range(0, len(text), 7):
        p.feed(text[k : k + 7])
    return p.end()


def test_the_plan_is_checked():
    made = planned({"heading": "One", "words": 120, "covers": "x"}, {"heading": ""}, {"heading": "Two", "words": "many"}, {"heading": "Three", "words": 99999})
    assert [(p["heading"], p["words"]) for p in made["parts"]] == [("One", 120), ("Two", 150), ("Three", 600)]
    assert planned() is None  # a title without parts
    assert planned({"heading": "A"}, style="wild")["style"] == "academic"
    long = planned(*[{"heading": f"P{k}", "words": 600} for k in range(40)])
    assert len(long["parts"]) == write.MOST_PARTS and sum(p["words"] for p in long["parts"]) <= write.MOST_WORDS + 24
    assert planned({"heading": "A"}, file="how-rainbows_form.docx")["file"] == "How rainbows form"
    assert planned({"heading": "A"}, file="A well-known tale")["file"] == "A well-known tale"
    assert write.Plan().end() is None
    p = write.Plan()
    p.feed('Here is the plan:\n[1]\n"x"\n```\n')
    assert p.end() is None


PART = """The energy of a photon is **fixed** by its wavelength $\\lambda$:

$$E = \\frac{hc}{\\lambda}$$

where $h$ is the Planck constant. It costs $5 to $10 to try. Three things matter:
- the *colour* of the light
- the band gap $E_g$

1. Wait
2. Measure

The end, with \\(x^2\\) and \\[y = 1\\] after it."""


def test_a_part_is_read():
    kinds = [b["kind"] for b in write.blocks(PART)]
    assert kinds == ["p", "eq", "p", "li", "li", "ol", "ol", "p", "eq", "p"]
    assert write.plain(write.blocks(PART)[0]["text"]) == "The energy of a photon is fixed by its wavelength λ:"
    assert "$5 to $10" in write.plain(write.blocks(PART)[2]["text"])
    assert write.words("One two *three* $x$.") == 4


@pytest.mark.parametrize("step", [1, 2, 3, 7, 40, 10_000])
def test_the_live_page_types_each_word_once(step):
    flow, out = write.Flow(), []
    for k in range(0, len(PART), step):
        out += flow.feed(PART[k : k + step])
    out += flow.feed("", done=True)
    typed = "".join(t if kind == "text" else f"\n<{t}>\n" for kind, t in out)
    lines = [x.rstrip() for x in typed.split("\n") if x]
    want = [f"<{b['text']}>" if b["kind"] == "eq" else {"li": "•  ", "ol": "–  "}.get(b["kind"], "") + write.plain(b["text"]) for b in write.blocks(PART)]
    assert lines == want
    assert not any("$$" in t or "**" in t for kind, t in out if kind == "text")


@pytest.mark.parametrize(
    "latex, text",
    [
        (r"E_g = \frac{hc}{\lambda}", "E_g = hc/λ"),
        (r"\int_0^\infty e^{-x^2}\,dx", "∫₀^∞ e^(−x²)\u2009dx"),
        (r"H_2O \rightarrow x^{10}", "H₂O → x¹⁰"),
        (r"\begin{pmatrix} a & b \\ c & d \end{pmatrix}", "(a, b; c, d)"),
    ],
)
def test_maths_as_a_line(latex, text):
    assert tex.plain(latex) == text


@pytest.mark.parametrize(
    "latex",
    [r"\frac{a}{", "}}{{", "^2", "_", "\\", "&", r"\left(", r"\begin{matrix} a &", "{" * 400, r"\foo{b}", r"\sqrt[", "a<b & c>d \x07", r"\sum", r"\text{a & b < c}", ""],
)
def test_odd_maths_never_breaks_the_file(latex):
    data = docx.one_equation(latex, "academic")
    ElementTree.fromstring(zipfile.ZipFile(BytesIO(data)).read("word/document.xml"))
    tex.plain(latex)


def test_equations_are_words_own():
    root = ElementTree.fromstring(zipfile.ZipFile(BytesIO(docx.one_equation(r"x = \frac{-b \pm \sqrt{b^2 - 4ac}}{2a} + \sum_{n=1}^{N} n + \lim_{x \to 0} \sin x", "modern"))).read("word/document.xml"))
    for tag in ("oMathPara", "f", "rad", "sSup", "nary", "limLow"):
        assert root.find(f".//{M}{tag}") is not None, tag
    # No empty box anywhere: Word would show a dotted square.
    assert all(len(e) for tag in ("e", "num", "den") for e in root.iter(f"{M}{tag}"))


def body(data: bytes):
    return ElementTree.fromstring(zipfile.ZipFile(BytesIO(data)).read("word/document.xml"))


@pytest.mark.parametrize("style", write.STYLES)
def test_the_word_file(style):
    made = planned({"heading": "One & <two>"}, {"heading": "Next"}, style=style)
    for p in made["parts"]:
        p["text"] = PART
    data = docx.paper(made)
    z = zipfile.ZipFile(BytesIO(data))
    for name in z.namelist():
        ElementTree.fromstring(z.read(name))
    root = body(data)
    looks = [p.find(f"{W}pPr/{W}pStyle").get(f"{W}val") for p in root.iter(f"{W}p") if p.find(f"{W}pPr/{W}pStyle") is not None]
    assert looks.count("Title") == 1 and looks.count("Heading1") == 2 and looks.count("ListParagraph") == 8
    assert len(list(root.iter(f"{M}oMathPara"))) == 4
    ids = [n.get(f"{W}val") for n in root.iter(f"{W}numId")]
    assert ids == ["1", "1", "2", "2", "1", "1", "3", "3"]  # each numbered list starts again
    # Every relation and every style that is used is there.
    rels = {r.get("Target") for r in ElementTree.fromstring(z.read("word/_rels/document.xml.rels"))}
    assert all(f"word/{t}" in z.namelist() for t in rels)
    assert set(looks) <= {s.get(f"{W}styleId") for s in ElementTree.fromstring(z.read("word/styles.xml"))}


def test_the_page_opens_with_headings_and_a_place_for_every_part():
    made = planned({"heading": "One"}, {"heading": "Two"})
    root = body(docx.paper(made, empty=True))
    assert [b.get(f"{W}name") for b in root.iter(f"{W}bookmarkStart")] == ["part1", "part2"]
    assert len(list(body(docx.paper({**made, "headings": False}, empty=True)).iter(f"{W}p"))) == 3


# The job.


class App:
    """The Mac app's answers to pages.live, and what Word would show."""

    def __init__(self, session, *, fail=(), slow=()):
        self.ops, self.parts, self.stops, self.at_once = [], {}, 0, 0
        self.fail, self.slow, self.name = set(fail), set(slow), ""
        session.request, session.emit, session.capabilities = self.request, self.emit, {"pages"}

    async def request(self, key, kind, timeout, **data):
        assert kind == "pages.live" and data["query_id"] == key
        op = data["op"]
        self.ops.append(op)
        try:
            async with asyncio.timeout(timeout):
                await asyncio.sleep(3600 if op in self.slow else 0.001)
        except TimeoutError:
            return None
        if op == "open":
            self.root, self.pages = body(open(data["path"], "rb").read()), data["pages"]
        if op == "write":
            self.parts[data["spot"]] = self.parts.get(data["spot"], "") + data["text"]
            assert 0 <= data["helper"] < 4
        if op == "equation":
            assert body(open(data["path"], "rb").read()).find(f".//{M}oMathPara") is not None
            self.parts[data["spot"]] = self.parts.get(data["spot"], "") + "<eq>"
        return {"query_id": key, "ok": op not in self.fail, **({"error": "failed"} if op in self.fail else {})}

    async def emit(self, kind, **data):
        if kind == "pages.live":
            assert data["op"] == "stop"
            self.stops += 1


def make(tmp_path, monkeypatch, *, parts=6, bad=0, app=None, text=PART, **options):
    monkeypatch.setattr("freefall.decks.live.SHARED", tmp_path / "shared")
    state = SimpleNamespace(now=0, most=0, calls=0, bad=bad, orders=[])

    class Provider:
        async def stream(self, messages, images=(), max_tokens=0):
            if messages[0].content == write.PLAN:
                for x in (LOOK, *({"heading": f"Part {k}", "words": 100, "covers": f"thing {k}"} for k in range(1, parts + 1))):
                    yield json.dumps(x) + "\n"
                return
            state.calls += 1
            state.orders.append(messages[1].content)
            state.now += 1
            state.most = max(state.most, state.now)
            try:
                await asyncio.sleep(0.01)
                if state.bad:
                    state.bad -= 1
                    raise RuntimeError("no")
                for k in range(0, len(text), 30):
                    yield text[k : k + 30]
                    await asyncio.sleep(0)
            finally:
                state.now -= 1

    monkeypatch.setattr(run, "get_provider", lambda *a: Provider())
    told, opened, notes, errors = [], [], [], []

    async def quiet(*a, **k):
        pass

    async def finished(status, words, **k):
        told.append((status, words))

    async def opener(path):
        opened.append(path)
        return "Microsoft Word"

    async def emit(kind, **data):
        errors.append((kind, data))

    s = SimpleNamespace(
        cfg=SimpleNamespace(provider="claude-cli:claude-opus-5-6", data_dir=str(tmp_path / "data")),
        tasks=SimpleNamespace(add=lambda t, activate=False: SimpleNamespace(id=1, title=t), note=lambda w, k: notes.append(w), done=lambda k: None),
        user_tasks=set(), stopped=set(), telemetry=None, mode="background", turn_busy=lambda: False, label=quiet, progress=quiet, publish_tasks=quiet,
        emit=emit, tell_finished=finished, describe=lambda t: t, ring=SimpleNamespace(newest=lambda: None), capabilities=set(),
    )  # fmt: skip
    view = App(s, **options) if app is not False else None
    return SimpleNamespace(p=run.Papers(s, (tmp_path / "out",), opener), s=s, app=view, told=told, opened=opened, state=state, errors=errors, out=tmp_path / "out", data=tmp_path / "data", shared=tmp_path / "shared")


def play(w, during=None):
    async def go():
        w.p.start("write an essay about light", "new", user=True)
        if during:
            await during()
        await w.p.job
        await asyncio.sleep(0.02)
        assert len(asyncio.all_tasks()) == 1  # nobody works on

    asyncio.run(go())


def test_four_write_at_once_and_all_is_typed(tmp_path, monkeypatch):
    w = make(tmp_path, monkeypatch)
    play(w)
    assert w.state.most == 4 and w.state.calls == 6
    assert w.told == [("done", w.told[0][1])] and "saved as Light.docx in out" in w.told[0][1] and "12 equations" in w.told[0][1]
    assert w.app.ops[0] == "open" and w.app.ops[-1] == "swap" and not w.opened and w.app.stops == 0
    want = "\n".join("<eq>" if b["kind"] == "eq" else write.plain(b["text"]) for b in write.blocks(PART))
    plain = lambda t: re.sub(r"\n+", "\n", re.sub(r"[•–]  ", "", t.replace("<eq>", "\n<eq>\n"))).strip()  # noqa: E731
    assert len(w.app.parts) == 6 and all(plain(t) == plain(want) for t in w.app.parts.values())
    # Every writer knows the whole plan and its own part.
    assert all("6. Part 6 (100 words): thing 6" in o for o in w.state.orders) and len({o.rsplit("Write part", 1)[1] for o in w.state.orders}) == 6
    assert body((w.out / "Light.docx").read_bytes()) is not None
    assert not w.shared.exists() and not list((w.data / "live").iterdir())


def test_without_the_live_page_the_file_opens(tmp_path, monkeypatch):
    w = make(tmp_path, monkeypatch, app=False)
    play(w)
    play(w)  # and never over an older file
    assert [p.name for p in w.opened] == ["Light.docx", "Light 2.docx"]


@pytest.mark.parametrize("broken", ["open", "swap"])
def test_a_page_that_fails_leaves_the_finished_file(tmp_path, monkeypatch, broken):
    w = make(tmp_path, monkeypatch, fail=(broken,))
    play(w)
    assert len(w.opened) == 1 and w.told[0][0] == "done" and w.app.stops == 1


def test_word_too_slow_does_not_keep_the_file(tmp_path, monkeypatch):
    monkeypatch.setattr("freefall.decks.live.LAST_S", 0.05)
    w = make(tmp_path, monkeypatch, slow=("write",))
    began = time.monotonic()
    play(w)
    assert time.monotonic() - began < 5 and w.app.ops[-1] == "swap" and w.told[0][0] == "done" and not w.shared.exists()


def test_a_part_that_fails_is_written_again(tmp_path, monkeypatch):
    w = make(tmp_path, monkeypatch, bad=1)
    play(w)
    assert w.told[0][0] == "done" and w.state.calls == 7
    w = make(tmp_path, monkeypatch, bad=12)
    play(w)
    assert w.told[-1][0] == "failed" and w.app.stops == 1 and not w.opened


def test_stop_ends_the_writers_and_the_cursors(tmp_path, monkeypatch):
    w = make(tmp_path, monkeypatch, text=PART * 40)

    async def during():
        while "write" not in w.app.ops:
            await asyncio.sleep(0.001)
        w.p.job.cancel()
        with pytest.raises(asyncio.CancelledError):
            await w.p.job
        w.p.job = asyncio.create_task(asyncio.sleep(0))

    play(w, during)
    assert w.app.stops == 1 and not w.opened and not w.told and w.state.now == 0


def test_behind_word_catches_up_in_larger_steps():
    queue = [("text", "word " * 400), ("eq", "x")]
    first = live.Live._next(queue)
    assert first.endswith(" ") and 600 < len(first) < 700 and queue[-1] == ("eq", "x")
    sizes = []
    while queue and queue[0][0] == "text":
        sizes.append(len(live.Live._next(queue)))
    assert len(first) + sum(sizes) == 2000 and len(sizes) < 9


def test_asked_without_the_name(tmp_path, monkeypatch):
    p = make(tmp_path, monkeypatch).p
    assert p.asked("write an essay about rivers") and not p.asked("he wants to write an essay about rivers") and not p.busy
