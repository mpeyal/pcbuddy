"""Claude plan provider (personal build): plans through the user's own Claude Code CLI.

`claude-cli:<model>` (Claude in the app) runs the unmodified `claude` command the user installed and signed in
with, once per turn, in print mode.

- Freefall never reads, copies or forwards the Claude sign-in; the CLI signs in
  by itself. No API key is passed, and a turn that would bill one is refused.
- The CLI runs with no tools, MCP servers, plugins, hooks, skills or saved
  session. If it reports any tool, the step fails closed.
- Its text goes through the same parser and safety gate as every provider's.
- Starting the CLI takes about 0.4 s, so while a task runs the next turn's
  process is started ahead with the same instructions and waits for its input.
  Nothing about the screen is in it; an unused one is stopped after IDLE_S.
"""

from __future__ import annotations

import asyncio
import json
import os
import tempfile
from collections import deque
from pathlib import Path
from typing import Any, AsyncIterator, Sequence

from . import chatgpt
from .anthropic import build_payload
from .base import Frame, Message, ProviderError, StreamTiming, ToolSpec

INSTALL_HINT = "Buddy could not find a trusted Claude Code CLI. Install it, then run `claude` and sign in."
EFFORT = "low"
IDLE_S = 120.0


def find_claude(env: dict[str, str] | None = None, home: Path | None = None) -> str | None:
    """Absolute path to the user's `claude`, with the same trust checks as Codex."""
    env = dict(os.environ) if env is None else env
    for folder in [*chatgpt._candidate_dirs(home or Path.home()), *chatgpt._path_dirs(env)]:
        if chatgpt._safe_owner(Path(folder)):
            found = chatgpt.trusted_executable(os.path.join(folder, "claude"))
            if found:
                return found
    return None


def argv(claude: str, model: str, system_file: str) -> list[str]:
    return [
        claude,
        "--print",
        "--safe-mode",
        "--tools",
        "",
        "--strict-mcp-config",
        "--setting-sources",
        "",
        "--disable-slash-commands",
        "--no-session-persistence",
        "--permission-prompts",
        "none",
        "--input-format",
        "stream-json",
        "--output-format",
        "stream-json",
        "--include-partial-messages",
        "--verbose",
        "--effort",
        EFFORT,
        "--model",
        model,
        "--system-prompt-file",
        system_file,
    ]


def build_input(model: str, messages: list[Message], images: Sequence[Frame]) -> tuple[str, bytes]:
    """(system prompt, one stream-json user message). The CLI takes user turns
    only, so an earlier conversation is written out as labelled text."""
    payload = build_payload(model, messages, images, 1)
    convo = payload["messages"]
    if len(convo) == 1:
        content = convo[0]["content"]
    else:
        content = [b for m in convo for b in m["content"] if b["type"] == "image"]
        text = "\n\n".join(
            f"[{m['role']}]\n{b['text']}" for m in convo for b in m["content"] if b["type"] == "text" and b["text"]
        )
        content.append({"type": "text", "text": text or "Look at the screen and choose the next commands."})
    line = json.dumps({"type": "user", "message": {"role": "user", "content": content}}, separators=(",", ":"))
    return payload.get("system", ""), line.encode() + b"\n"


def check_init(ev: dict) -> None:
    """Fail closed unless the CLI says it has no tools and bills no API key."""
    if ev.get("tools") != [] or ev.get("mcp_servers") != []:
        raise ProviderError("Claude Code started with tools on, which Buddy does not allow; the step was stopped")
    if ev.get("apiKeySource") != "none":
        raise ProviderError("Claude Code would use an API key instead of your Claude plan; the step was stopped")


class Turn:
    """One CLI process: started with the instructions, then given one input."""

    def __init__(self, key: tuple, proc: asyncio.subprocess.Process, system_file: str):
        self.key, self.proc, self.system_file = key, proc, system_file
        self.loop = asyncio.get_running_loop()
        self.errors: deque[str] = deque(maxlen=5)
        self.helpers = [asyncio.create_task(self._drain())]
        self.expiry: asyncio.TimerHandle | None = None
        chatgpt._LIVE_PIDS.add(proc.pid)

    @classmethod
    async def start(cls, claude: str, model: str, workdir: str, system: str) -> Turn:
        Path(workdir).mkdir(mode=0o700, parents=True, exist_ok=True)
        # A private file, not an argument: arguments show up in `ps`.
        fd, system_file = tempfile.mkstemp(prefix="system-", dir=workdir)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(system)
            proc = await asyncio.create_subprocess_exec(
                *argv(claude, model, system_file),
                cwd=workdir,
                env=chatgpt.child_env(claude),
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                limit=32 * 1024 * 1024,
            )
        except OSError as exc:
            Path(system_file).unlink(missing_ok=True)
            raise ProviderError(f"could not start Claude Code ({exc.strerror or exc})") from exc
        except BaseException:
            Path(system_file).unlink(missing_ok=True)
            raise
        return cls((claude, model, workdir, system), proc, system_file)

    def send(self, line: bytes) -> None:
        self.helpers.append(asyncio.create_task(self._feed(line)))

    def close(self) -> None:
        if self.expiry is not None:
            self.expiry.cancel()
        for t in self.helpers:
            t.cancel()
        if self.proc.returncode is None:
            try:
                self.proc.kill()
            except ProcessLookupError:
                pass
        chatgpt._LIVE_PIDS.discard(self.proc.pid)
        Path(self.system_file).unlink(missing_ok=True)

    async def _feed(self, line: bytes) -> None:
        assert self.proc.stdin
        try:
            self.proc.stdin.write(line)
            await self.proc.stdin.drain()
            self.proc.stdin.close()
        except (BrokenPipeError, ConnectionResetError):
            pass  # the reader reports why the CLI stopped

    async def _drain(self) -> None:
        assert self.proc.stderr
        while line := await self.proc.stderr.readline():
            self.errors.append(line.decode("utf-8", "replace").rstrip())


# At most one process waits, for whichever instructions were used last.
_spare: Turn | None = None
_last_key: tuple | None = None
_starting: asyncio.Task | None = None


def drop_spare() -> None:
    global _spare
    if _spare is not None:
        spare, _spare = _spare, None
        spare.close()


def _take(key: tuple) -> Turn | None:
    """The waiting process when it fits this turn and still runs."""
    global _spare
    spare = _spare
    if spare is None:
        return None
    if spare.key != key or spare.loop is not asyncio.get_running_loop() or spare.proc.returncode is not None:
        drop_spare()
        return None
    _spare = None
    if spare.expiry is not None:
        spare.expiry.cancel()
    return spare


async def _prepare(key: tuple) -> None:
    global _spare
    if _spare is not None and _spare.key == key and _spare.proc.returncode is None:
        return
    drop_spare()
    try:
        turn = await Turn.start(*key)
    except ProviderError:
        return  # the next turn starts its own and reports why
    drop_spare()
    _spare = turn
    turn.expiry = asyncio.get_running_loop().call_later(IDLE_S, drop_spare)


def prepare(key: tuple) -> None:
    """Start the next turn's process in the background."""
    global _starting, _last_key
    _last_key = key
    if _starting is None or _starting.done():
        _starting = asyncio.create_task(_prepare(key))


class ClaudeCLIProvider:
    supports_images = True
    supports_audio_in = False

    def __init__(self, model: str, *, claude_bin: str | None, workdir: str, turn_timeout_s: float = 90.0):
        self.model = model
        self.name = f"claude-cli:{model}"
        self.claude_bin = claude_bin
        self.workdir = workdir
        self.turn_timeout_s = turn_timeout_s
        self.timing = StreamTiming()

    async def warm(self) -> None:
        """Start the first turn's process now, once the instructions are known."""
        if _last_key is not None and _last_key[:3] == (self.claude_bin, self.model, self.workdir):
            prepare(_last_key)

    async def stream(
        self,
        messages: list[Message],
        *,
        images: Sequence[Frame] = (),
        tools: Sequence[ToolSpec] = (),
        max_tokens: int = 800,
    ) -> AsyncIterator[str]:
        self.timing = StreamTiming()
        if not self.claude_bin:
            raise ProviderError(INSTALL_HINT)
        system, line = build_input(self.model, messages, images)
        key = (self.claude_bin, self.model, self.workdir, system)
        turn = _take(key) or await Turn.start(*key)
        proc, errors = turn.proc, turn.errors
        assert proc.stdout
        try:
            turn.send(line)
            deadline = asyncio.get_running_loop().time() + self.turn_timeout_s
            ready = False
            while True:
                try:
                    async with asyncio.timeout_at(deadline):
                        raw = await proc.stdout.readline()
                except TimeoutError as exc:
                    raise ProviderError(f"the Claude turn took longer than {self.turn_timeout_s:.0f} s") from exc
                if not raw:
                    raise ProviderError("Claude Code stopped mid-turn: " + (" | ".join(errors)[-300:] or "no details"))
                try:
                    ev = json.loads(raw)
                except ValueError:
                    continue
                if not isinstance(ev, dict):
                    continue
                kind = ev.get("type")
                if kind == "system" and ev.get("subtype") == "init":
                    check_init(ev)
                    ready = True
                elif kind == "stream_event":
                    if not ready:
                        raise ProviderError("Claude Code answered before reporting its tools; the step was stopped")
                    text = self._event(ev.get("event") or {})
                    if text:
                        if self.timing.first_token_at is None:
                            prepare(key)  # for the next turn, once this one has its answer
                        self.timing.mark_token()
                        yield text
                elif kind == "result":
                    if ev.get("is_error"):
                        why = ev.get("result") or ev.get("subtype") or "unknown"
                        raise ProviderError(f"Claude Code error: {str(why)[:300]}")
                    return
        finally:
            turn.close()
            self.timing.mark_done()

    def _event(self, ev: dict[str, Any]) -> str:
        """The text in one Messages API stream event, "" for the others."""
        kind = ev.get("type")
        if kind == "message_start":
            self.timing.mark_headers()
            usage = (ev.get("message") or {}).get("usage") or {}
            self.timing.input_tokens = sum(
                usage.get(k) or 0 for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
            )
        elif kind == "content_block_start":
            block = (ev.get("content_block") or {}).get("type")
            if block not in ("text", "thinking", "redacted_thinking"):
                raise ProviderError(f"Claude started a {block} step, which Buddy does not allow; the step was stopped")
        elif kind == "content_block_delta":
            delta = ev.get("delta") or {}
            if delta.get("type") == "text_delta":
                return str(delta.get("text") or "")
        elif kind == "message_delta":
            self.timing.output_tokens = (ev.get("usage") or {}).get("output_tokens")
            if (ev.get("delta") or {}).get("stop_reason") == "max_tokens":
                self.timing.truncated = True
        return ""


def create(model: str, config: Any) -> ClaudeCLIProvider:
    data_dir = Path(getattr(config, "data_dir", "") or Path.home() / ".freefall").expanduser()
    return ClaudeCLIProvider(model, claude_bin=find_claude(), workdir=str(data_dir / "claude-workdir"))
