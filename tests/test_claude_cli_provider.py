"""`claude-cli:<model>`: the user's own Claude Code CLI. Never runs the real CLI."""

import asyncio
import json
import sys

import pytest

from freefall.config import Config
from freefall.providers import chatgpt, claude_cli, get_provider
from freefall.providers.base import Message, ProviderError

INIT = {"type": "system", "subtype": "init", "tools": [], "mcp_servers": [], "apiKeySource": "none"}
MSGS = [Message("system", "SYS"), Message("user", "go")]


def event(**ev):
    return {"type": "stream_event", "event": ev}


TEXT = event(type="content_block_delta", delta={"type": "text_delta", "text": "press cmd+t"})
DONE = {"type": "result", "is_error": False}


@pytest.fixture(autouse=True)
def _no_spare(monkeypatch):
    monkeypatch.setattr(claude_cli, "_starting", None)
    monkeypatch.setattr(claude_cli, "_spare", None)
    yield


def test_next_turn_uses_the_process_started_ahead(tmp_path):
    exe = tmp_path / "claude"
    body = "\n".join(map(json.dumps, [INIT, TEXT, DONE]))
    exe.write_text(f"#!{sys.executable}\nimport sys\nsys.stdin.read()\nprint({body!r})\n")
    exe.chmod(0o700)
    work = tmp_path / "work"

    async def go():
        async def turn(system):
            p = claude_cli.ClaudeCLIProvider("claude-x", claude_bin=str(exe), workdir=str(work))
            assert "".join([t async for t in p.stream([Message("system", system), MSGS[1]])]) == "press cmd+t"
            await claude_cli._starting
            return claude_cli._spare.proc.pid

        first = await turn("A")
        assert claude_cli._take((str(exe), "claude-x", str(work), "A")).proc.pid == first
        await turn("A")
        await turn("B")  # other instructions: the waiting process is not used
        assert claude_cli._spare.key[-1] == "B"
        claude_cli.drop_spare()

    asyncio.run(go())


def run(tmp_path, events):
    exe = tmp_path / "claude"
    exe.write_text(f"#!{sys.executable}\nimport sys\nsys.stdin.read()\nprint({chr(10).join(map(json.dumps, events))!r})\n")
    exe.chmod(0o700)
    work = tmp_path / "work"
    p = claude_cli.ClaudeCLIProvider("claude-x", claude_bin=str(exe), workdir=str(work))

    async def go():
        try:
            return "".join([t async for t in p.stream(MSGS)])
        finally:
            if claude_cli._starting is not None:
                await asyncio.gather(claude_cli._starting, return_exceptions=True)
            claude_cli.drop_spare()

    try:
        return asyncio.run(go())
    finally:
        assert list(work.iterdir()) == []  # the system prompt file is gone


def test_text(tmp_path):
    assert run(tmp_path, [INIT, TEXT, DONE]) == "press cmd+t"


@pytest.mark.parametrize(
    "events",
    [
        [{**INIT, "tools": ["Bash"]}, TEXT, DONE],
        [{**INIT, "mcp_servers": [{"name": "x"}]}, TEXT, DONE],
        [{**INIT, "apiKeySource": "ANTHROPIC_API_KEY"}, TEXT, DONE],
        [TEXT, DONE],
        [INIT, event(type="content_block_start", content_block={"type": "tool_use"}), DONE],
        [INIT, {"type": "result", "is_error": True, "result": "limit reached"}],
        [INIT],
    ],
)
def test_fails_closed(tmp_path, events):
    with pytest.raises(ProviderError):
        run(tmp_path, events)


def test_routing_and_environment(monkeypatch):
    assert isinstance(get_provider("claude-cli:claude-opus-5-6", Config()), claude_cli.ClaudeCLIProvider)
    assert isinstance(get_provider("chatgpt:default", Config()), chatgpt.ChatGPTProvider)
    env = chatgpt.child_env("/usr/bin/true", {"ANTHROPIC_API_KEY": "k", "ANTHROPIC_BASE_URL": "u", "HOME": "/h"})
    assert not [k for k in env if k.startswith("ANTHROPIC")]
