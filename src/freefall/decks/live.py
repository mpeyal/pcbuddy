"""Slides made before the user's eyes, in PowerPoint: a presentation opens as soon as
the look is chosen, every slide's design appears when its words are written, coloured
cursors type the texts, and each drawing appears when it is done.

The Mac app does the work in PowerPoint (`slides.live`, LiveSlides.swift). What
it shows is only a view: the finished file is always written here, and takes the
view's place at the end. Whatever goes wrong, that file is opened as before."""

from __future__ import annotations

import asyncio
import copy
import sys
import uuid
from contextlib import suppress
from io import BytesIO
from pathlib import Path

from . import art

OPEN_S = 45.0  # PowerPoint starts, and the first time macOS asks the user
OPENING_S = 5.0  # how long the finished file waits for a page that is still opening
LAST_S = 3.0  # and for what is still being typed
SLIDE_S = 25.0
PICTURE_S = 12.0
SWAP_S = 25.0
ASKING_S = 4.0  # longer than this: macOS may be asking
HELPERS = 4
NAME = "Buddy is drawing"
# A folder PowerPoint may read without asking the user for every file.
SHARED = Path.home() / "Library" / "Application Support" / "Microsoft" / "Buddy"


def log(text: str) -> None:
    print(f"live view: {text}", file=sys.stderr, flush=True)


def empty(look: dict) -> bytes:
    """A presentation in this look with one empty slide."""
    from .build import PLAIN, Builder

    builder, out = Builder({**look, "slides": []}), BytesIO()
    slide = builder.prs.slides.add_slide(builder.prs.slide_layouts[PLAIN])
    for sp in list(slide.placeholders):
        sp._element.getparent().remove(sp._element)
    slide._element.set("showMasterSp", "0")
    builder.build(out)
    return out.getvalue()


def _wide(r: dict) -> dict:
    """A drawing may reach a little over its sheet: the picture file has that edge too."""
    edge = art.EDGE / art.SHEET * r["w"]
    return {k: round(v, 2) for k, v in dict(x=r["x"] - edge, y=r["y"] - edge, w=r["w"] + 2 * edge, h=r["h"] + 2 * edge).items()}


def view(deck: dict, n: int) -> dict:
    """Slide n (from 0) for the live page: its design, its texts with who types them, the places of its pictures."""
    from .build import Builder
    from .sketch import Sketch, hands

    builder = Builder(deck, waiting=True)
    builder.build(BytesIO(), only=n)
    sketch = Sketch(builder.prs, builder.slide, n + 1)
    hands(sketch.items, HELPERS)
    return {"svg": sketch.svg, "items": sketch.items, "spots": [_wide(r) for r in builder.spots], "colors": builder.look.colors[4:10]}


class View:
    """What the user watches, in an app that Buddy works in: opened early, changed as
    the work comes, and replaced by the finished file."""

    app = name = ending = ""

    def __init__(self, session, folder: Path):
        self.s, self.folder = session, folder
        self.opened: asyncio.Future[bool] = asyncio.get_running_loop().create_future()
        self.jobs: set[asyncio.Task] = set()
        self.file: Path | None = None
        self.over = False

    def _job(self, work) -> None:
        task = asyncio.create_task(work)
        self.jobs.add(task)
        task.add_done_callback(self.jobs.discard)

    async def _request(self, key: str, timeout: float, **data) -> dict | None:
        """Tell the Mac app; its answer."""
        raise NotImplementedError

    async def _halt(self) -> None:
        raise NotImplementedError

    async def _ask(self, op: str, timeout: float, **data) -> dict | None:
        """The app's answer when it did it, else None."""
        key = "live_" + uuid.uuid4().hex[:12]
        answer = await self._request(key, timeout, op=op, **data)
        if answer is None or answer.get("ok") is not True:
            log(f"{op}: {'no answer' if answer is None else answer.get('error')}")
            return None
        return answer

    async def _open(self, make, **more) -> bool:
        """Show the file that make() gives."""
        try:
            self.file = await asyncio.to_thread(lambda: self._store(make()))
            hint = asyncio.get_running_loop().call_later(ASKING_S, lambda: self._job(self._hint()))
            try:
                ok = await self._ask("open", OPEN_S, path=str(self.file), name=self.file.name, **more)
            finally:
                hint.cancel()
            if self.over or not ok:
                return False
            self.opened.set_result(True)
            return True
        except Exception as exc:  # the finished file is opened instead
            log(f"{type(exc).__name__}: {exc}"[:200])
            return False
        finally:
            if not self.opened.done():
                self.opened.set_result(False)

    async def _hint(self) -> None:
        if not self.over and not self.s.turn_busy():
            await self.s.progress(f"Opening {self.app}. If macOS asks, click Allow")

    def _store(self, data: bytes) -> Path:
        self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        for n in range(1, 100):
            path = self.folder / (f"{self.name}.{self.ending}" if n == 1 else f"{self.name} {n}.{self.ending}")
            if any((self.folder / f"~${path.name[cut:]}").exists() for cut in (0, 2)):  # Word leaves two letters out
                continue  # still open there
            path.write_bytes(data)
            return path
        raise OSError("too many open pages")

    def _share(self, data: bytes, ending: str) -> Path:
        SHARED.mkdir(parents=True, exist_ok=True)
        path = SHARED / f"{uuid.uuid4().hex}.{ending}"
        path.write_bytes(data)
        return path

    async def finish(self, path: Path) -> bool:
        """The finished file takes the page's place. False: open it yourself."""
        await asyncio.wait({self.opened}, timeout=OPENING_S)
        if not self.opened.done():  # PowerPoint or the user takes too long
            await self.stop()
            return False
        if self.jobs:  # the file is there: do not make the user wait for the show
            _, late = await asyncio.wait(set(self.jobs), timeout=LAST_S)
            for job in late:
                job.cancel()
            if late:
                await asyncio.wait(late)
        answer = await self._ask("swap", SWAP_S, path=str(path), name=path.name) if self.opened.result() else None
        if answer is None:
            await self.stop()
            return False
        self.over = True
        if not answer.get("changed"):
            await asyncio.to_thread(self._clear)
        return True

    async def stop(self) -> None:
        """Take the cursors away; what is in PowerPoint stays."""
        if self.over:
            return
        self.over = True
        for job in list(self.jobs):
            job.cancel()
        with suppress(Exception):
            await self._halt()

    def _clear(self) -> None:
        with suppress(OSError):
            if self.file:
                self.file.unlink(missing_ok=True)
        with suppress(OSError):
            SHARED.rmdir()  # only when it is empty


class Live(View):
    """A presentation, slide by slide."""

    app, name, ending = "PowerPoint", NAME, "pptx"

    def __init__(self, session, look: dict, folder: Path):
        super().__init__(session, folder)
        self.look = look
        self.todo: asyncio.Queue = asyncio.Queue()
        self.sent: dict[int, asyncio.Event] = {}  # slides that PowerPoint knows about
        self.where: dict[int, tuple[int, int]] = {}  # id(picture) -> its slide and its place there
        self.missing: dict[int, set[int]] = {}  # slide -> places whose picture is still being drawn
        self.shown = 0
        self.told = False  # every slide is written
        self.colors: tuple[str, ...] = ()

    def start(self) -> None:
        self._job(self._play())

    async def _request(self, key: str, timeout: float, **data) -> dict | None:
        return await self.s.request(key, "slides.live", timeout, query_id=key, **data)

    async def _halt(self) -> None:
        await self.s.emit("slides.live", query_id="live_stop", op="stop")

    async def _play(self) -> None:
        if not await self._open(lambda: empty(self.look)):
            return
        try:
            while (job := await self.todo.get()) is not None:
                await self._slide(*job)
            await self._look()
        except Exception as exc:  # the finished file is opened instead
            log(f"{type(exc).__name__}: {exc}"[:200])

    # What the slide job tells.

    def slide(self, deck: dict, n: int, helpers: dict[int, int]) -> None:
        """Slide n is written. helpers: id(part) -> who draws its picture."""
        s = deck["slides"][n]
        parts = [s, *(s.get("items") or [])]
        who = {k: helpers[id(p)] for k, p in enumerate(parts) if id(p) in helpers}
        self.where |= {id(p): (n, k) for k, p in enumerate(parts) if id(p) in helpers}
        self.missing[n], self.sent[n] = set(who), asyncio.Event()
        # A copy: the pictures drawn meanwhile come one by one.
        self.todo.put_nowait((copy.deepcopy(deck), n, who))

    def written(self) -> None:
        """There are no more slides to come."""
        self.told = True
        self.todo.put_nowait(None)

    def picture(self, part: dict) -> None:
        """This picture is drawn: show it."""
        if not self.over and (at := self.where.get(id(part))):
            self._job(self._picture(*at, part))

    # What PowerPoint gets.

    async def _slide(self, deck: dict, n: int, who: dict[int, int]) -> None:
        made = await asyncio.to_thread(view, deck, n)
        self.colors = made["colors"]
        path = await asyncio.to_thread(self._share, made["svg"].encode(), "svg")
        try:
            spots = [{"helper": h, "spot": k, **made["spots"][k]} for k, h in who.items() if k < len(made["spots"])]
            self.shown = n
            self.sent[n].set()
            await self._ask("slide", SLIDE_S, slide=n + 1, path=str(path), items=made["items"], spots=spots)
        finally:
            with suppress(OSError):
                path.unlink()

    async def _picture(self, n: int, k: int, part: dict) -> None:
        if not await asyncio.shield(self.opened):
            return
        await self.sent[n].wait()
        if self.over:
            return
        path = await asyncio.to_thread(lambda: self._share(art.svg(part["art"], self.colors).encode(), "svg"))
        try:
            await self._ask("picture", PICTURE_S, path=str(path), slide=n + 1, spot=k)
        finally:
            with suppress(OSError):
                path.unlink()
        self.missing[n].discard(k)
        await self._look()

    async def _look(self) -> None:
        """All is typed: watch a slide where pictures are still being drawn."""
        if self.told and self.todo.empty() and not self.missing.get(self.shown) and (left := [n for n, k in self.missing.items() if k]):
            self.shown = left[0]
            await self._ask("show", PICTURE_S, slide=left[0] + 1)
