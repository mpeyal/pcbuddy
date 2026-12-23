"""Texts typed before the user's eyes in Google Docs and Google Slides.

Google gives other programs no way in without its own sign-in, so the finished file goes
in through the user's browser. In that file most texts stop after their first word, at a
coloured block: there one of the writers types the rest (`web.live`, LiveWeb.swift). The
block tells the Mac app where on the screen a text goes on, and what is typed before it
takes the look of the first word. If the typing fails, the complete file goes in instead."""

from __future__ import annotations

import asyncio
import copy
import re
import sys
import uuid
from contextlib import suppress
from io import BytesIO
from pathlib import Path

A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
BLOCK = "\u2588"
WRITERS = ((255, 45, 155), (10, 132, 255), (255, 140, 0), (160, 51, 255))  # the cursors' colours in the Mac app
SOFT = (2, 0, 2, 0)  # of these colours: the part that is another one on every slide
STEP, STEPS, PAGES = 5, 12, 8  # one writer's blocks differ a little, so that each can be told from the others in sight
AT_ONCE = 24  # texts in one order to the app
MOST = 48  # blocks on one slide
LOW = 365760  # 0.4 inch: in a lower box Google's handles cover the block, so its text is there at once
OPEN_S = 120.0  # the browser starts, Google takes the file
TYPE_S = 90.0  # for an order, and for each of its texts:
TEXT_S = 8.0
NAMES = {"slides": "Google Slides", "docs": "Google Docs"}
_SPLIT = re.compile(r"( *[^ \n\t\r\v]+)( [^\n\t\r\v]*[^ \n\t\r\v])( *)")  # no line breaks


def log(text: str) -> None:
    print(f"google: {text}", file=sys.stderr, flush=True)


def split(text: str, least: int = 1) -> tuple[str, str, str] | None:
    """What is there at once, what is typed, and the space after it. None: too short to type."""
    m = _SPLIT.fullmatch(text)
    return (m[1], m[2], m[3]) if m and len(m[2].split()) >= least else None


def block_color(writer: int, n: int, page: int = 0) -> str:
    color = list(WRITERS[writer])
    color[1] += STEP * (n % STEPS)
    color[SOFT[writer]] += STEP * (page % PAGES)  # the side bar shows the slides before and after
    return "%02x%02x%02x" % tuple(color)


def spot(k: int, text: str, page: int = 0) -> dict:
    """Text k of a page: the writers take turns, so that they are never far from each other."""
    writer = k % len(WRITERS)
    return {"writer": writer, "color": block_color(writer, k // len(WRITERS), page), "text": text}


def _paragraphs(shapes, low: int = 0):
    """All of the text, without the boxes that are lower than this."""
    for shape in shapes:
        if shape.shape_type == 6:  # a group
            yield from _paragraphs(shape.shapes, low)
        elif getattr(shape, "has_table", False) and shape.has_table:
            for row in shape.table.rows:
                for cell in row.cells:
                    yield from cell.text_frame.paragraphs
        elif shape.has_text_frame and not (shape.height and shape.height < low):
            yield from shape.text_frame.paragraphs


def _block(run, color: str):
    """A copy of this run: one block in this colour."""
    new = copy.deepcopy(run)
    new.find(f"{A}t").text = BLOCK
    look = new.find(f"{A}rPr")
    if look is None:
        look = new.makeelement(f"{A}rPr", {})
        new.insert(0, look)
    for tag in ("noFill", "solidFill", "gradFill", "blipFill", "pattFill", "grpFill", "hlinkClick"):
        for old in look.findall(A + tag):
            look.remove(old)
    fill = look.makeelement(f"{A}solidFill", {})
    fill.append(fill.makeelement(f"{A}srgbClr", {"val": color.upper()}))
    look.insert(1 if look.find(f"{A}ln") is not None else 0, fill)
    return new


def slides(data: bytes) -> tuple[bytes, list[list[dict]]]:
    """The presentation with its texts begun, and for every slide what is still to be typed."""
    from pptx import Presentation

    prs, pages = Presentation(BytesIO(data)), []
    for slide in prs.slides:
        spots: list[dict] = []
        for p in _paragraphs(slide.shapes, LOW):
            for run in p._p.findall(f"{A}r"):
                words = run.find(f"{A}t")
                if len(spots) >= MOST or words is None or (parts := split(words.text or "")) is None:
                    continue
                spots.append(spot(len(spots), parts[1], len(pages)))
                block = _block(run, spots[-1]["color"])
                if parts[2]:
                    after = copy.deepcopy(run)
                    after.find(f"{A}t").text = parts[2]
                    run.addnext(after)
                run.addnext(block)
                words.text = parts[0]
        pages.append(spots)
    out = BytesIO()
    prs.save(out)
    return out.getvalue(), pages


class Typist:
    """One file on its way into Google, with the user watching."""

    def __init__(self, session, folder: Path):
        self.s, self.folder = session, folder

    async def _ask(self, op: str, timeout: float, **data) -> str:
        """"" when the Mac app did it, else what went wrong."""
        key = "web_" + uuid.uuid4().hex[:12]
        answer = await self.s.request(key, "web.live", timeout, query_id=key, op=op, **data)
        error = "" if answer and answer.get("ok") is True else (answer or {}).get("error") or "no_answer"
        if error:
            log(f"{op}: {error}")
        return error

    async def _upload(self, app: str, name: str, data: bytes) -> str:
        path = self.folder / name

        def store() -> None:
            self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            path.write_bytes(data)

        await asyncio.to_thread(store)
        try:
            return await self._ask("open", OPEN_S, app=app, path=str(path), name=name)
        finally:
            with suppress(OSError):
                path.unlink()

    async def play(self, app: str, name: str, whole: bytes, begun: bytes, pages: list[list[dict]], label) -> bool:
        """Put the file `name` into Google. True: it is there, complete."""
        try:
            await label(f"Opening {NAMES[app]}")
            if error := await self._upload(app, name, begun):
                return False
            await label(f"Typing in {NAMES[app]}. Please leave the mouse")
            for n, spots in enumerate(pages, 1):
                for k in range(0, max(1, len(spots)), AT_ONCE):
                    some = spots[k : k + AT_ONCE]
                    if error := await self._ask("type", TYPE_S + TEXT_S * len(some), page=n, spots=some):
                        break
                if error:
                    break
            if not error:
                return True
            if error == "stopped":
                return False
            await label(f"The typing did not work: uploading the finished file to {NAMES[app]}")
            return not await self._upload(app, name, whole)
        finally:
            with suppress(Exception):
                await self.s.emit("web.live", query_id="web_stop", op="stop")


def ready(session) -> bool:
    return "web" in getattr(session, "capabilities", ()) and not session.turn_busy()


__all__ = ["Typist", "ready", "slides", "split", "spot"]
