"""A text typed before the user's eyes, in Word: title and headings are there at once,
then every writer's words appear in its own part, each with a coloured cursor.

Like the slides (decks/live.py) this is only a view; the finished file is written
here and takes its place at the end."""

from __future__ import annotations

import asyncio
from contextlib import suppress
from pathlib import Path

from ..decks.live import View, log
from . import docx

TYPE_S = 15.0
AT_ONCE = 90  # letters typed in one go when much is waiting


class Live(View):
    app, name, ending = "Word", "Buddy is writing", "docx"

    def __init__(self, session, paper: dict, folder: Path):
        super().__init__(session, folder)
        self.paper = paper
        self.waiting: dict[int, list[tuple[str, str]]] = {}  # part -> what is still to be typed
        self.more: dict[int, asyncio.Event] = {}
        self.ended: set[int] = set()

    def start(self) -> None:
        words = sum(p["words"] for p in self.paper["parts"])
        self._job(self._open(lambda: docx.paper(self.paper, empty=True), pages=max(1, round(words / (330 if self.paper["style"] == "academic" else 480) + 0.4))))

    async def _request(self, key: str, timeout: float, **data) -> dict | None:
        return await self.s.request(key, "pages.live", timeout, query_id=key, **data)

    async def _halt(self) -> None:
        await self.s.emit("pages.live", query_id="live_stop", op="stop")

    def begin(self, k: int, helper: int) -> None:
        """Part k (from 0) is being written; helper is whose cursor types it."""
        self.waiting[k], self.more[k] = [], asyncio.Event()
        self._job(self._part(k, helper))

    def add(self, k: int, pieces: list[tuple[str, str]]) -> None:
        if not self.over and k in self.waiting and pieces:
            self.waiting[k] += pieces
            self.more[k].set()

    def end(self, k: int) -> None:
        self.ended.add(k)
        if k in self.more:
            self.more[k].set()

    async def _part(self, k: int, helper: int) -> None:
        if not await asyncio.shield(self.opened):
            return
        failed = 0
        while not self.over and failed < 3:
            queue = self.waiting[k]
            if not queue:
                if k in self.ended:
                    break
                self.more[k].clear()
                await self.more[k].wait()
                continue
            if queue[0][0] == "eq":
                ok = await self._equation(k, helper, queue.pop(0)[1])
            else:
                ok = await self._ask("write", TYPE_S, spot=k + 1, helper=helper, text=self._next(queue))
            failed = 0 if ok else failed + 1
        if not self.over and k in self.ended:
            await self._ask("rest", TYPE_S, helper=helper)

    @staticmethod
    def _next(queue: list[tuple[str, str]]) -> str:
        """The next words: whole ones, and more at a time when Word is behind."""
        text = ""
        while queue and queue[0][0] == "text":
            text += queue.pop(0)[1]
        most = max(AT_ONCE, len(text) // 3)
        if len(text) > most and (cut := text.rfind(" ", 0, most) + 1):
            queue.insert(0, ("text", text[cut:]))
            text = text[:cut]
        return text

    async def _equation(self, k: int, helper: int, latex: str):
        path = await asyncio.to_thread(lambda: self._share(docx.one_equation(latex, self.paper["style"]), "docx"))
        try:
            return await self._ask("equation", TYPE_S, spot=k + 1, helper=helper, path=str(path))
        finally:
            with suppress(OSError):
                path.unlink()


__all__ = ["Live", "log"]
