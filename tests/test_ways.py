import asyncio
import stat
from types import SimpleNamespace

from freefall import ways
from freefall.server.session import Session

STEPS = [f"click {n} 5 [on button \"Add\"] -> ok" for n in range(12)]
HOW = '1. open "Clock"\n2. press Add\n3. type <time>'


def test_similar_requests_find_the_recipe_and_others_do_not(tmp_path):
    w = ways.Ways(tmp_path)
    assert w.recall("Set an alarm for 7 am") is None
    assert w.learn("Set an alarm for 7:30 am every weekday", HOW, 14)
    assert w.recall("set an alarm for 6 pm every weekday")["how"] == HOW and w.recall("Please set alarm at 9:15 every weekday")
    assert w.recall("Write a letter to my landlord") is None and w.recall("") is None
    assert stat.S_IMODE((tmp_path / ways.FILE_NAME).stat().st_mode) == 0o600
    w.forget()
    assert w.recall("set an alarm for 6 pm every weekday") is None
    w.forget()  # twice is fine


def test_a_new_recipe_replaces_the_old_one_and_the_list_stays_short(tmp_path):
    w = ways.Ways(tmp_path)
    w.learn("write a paragraph about bees in word", "1. old", 9)
    w.learn("write a paragraph about bees in word", "1. new", 7)
    assert [r["how"] for r in w.load()] == ["1. new"]
    for n in range(ways.MOST + 5):
        w.learn(f"{'abcdefghij'[n % 10]}{'klmnopqrst'[n // 10]}x job", "1. do", 6)
    assert len(w.load()) == ways.MOST
    (tmp_path / ways.FILE_NAME).write_text("not json")
    assert w.load() == [] and w.learn("fix the file", "1. ok", 6)


def test_nothing_private_or_empty_is_kept(tmp_path):
    w = ways.Ways(tmp_path)
    assert not w.learn("open the bank site", "NONE", 9) and not w.learn("log in", "1. type the password hunter2", 9) and not w.learn("x", "", 9)
    assert not ways.worth("log in with my password abc", STEPS, None) and not ways.worth("open it", STEPS[:3], None)
    assert ways.worth("resize the picture", STEPS, None) and not ways.worth("resize the picture", STEPS, {"steps": 10}) and ways.worth("resize the picture", STEPS, {"steps": 5})


def _session(tmp_path, monkeypatch, memory="Recent tasks: x"):
    asked = []

    class Model:
        async def stream(self, messages, images=(), max_tokens=0):
            asked.append(messages[-1].content)
            yield HOW

    monkeypatch.setattr("freefall.server.session.get_provider", lambda *a: Model())
    s = object.__new__(Session)
    s.ways, s.learning, s.memory, s.user_tasks, s.mode = ways.Ways(tmp_path), set(), memory, {1}, "background"
    s.cfg, s.require_key = SimpleNamespace(provider="claude-cli:x"), lambda spec: None
    return s, asked


def _brain():
    return SimpleNamespace(cfg=SimpleNamespace(guide=False), hints=[], private_hints=[], did=[*STEPS, "wait 500 -> ok"])


def test_a_long_task_is_learned_once_and_helps_the_next_one(tmp_path, monkeypatch):
    s, asked = _session(tmp_path, monkeypatch)
    t = SimpleNamespace(id=1, title="Resize the picture to 800 pixels")

    async def go():
        b = _brain()
        assert s.way_for(t, b) is None and not b.hints
        s.learn(t, b, None, "Done.")
        await asyncio.gather(*s.learning)
        again = _brain()
        way = s.way_for(SimpleNamespace(id=1, title="resize the picture to 300 pixels"), again)
        assert way["how"] == HOW and HOW in again.hints[0] and again.private_hints == again.hints
        s.learn(t, again, way, "Done.")  # as quick as before: no second request
        assert not s.learning

    asyncio.run(go())
    assert len(asked) == 1 and "wait" not in asked[0] and "Resize the picture" in asked[0]


def test_nothing_is_learned_without_memory_or_for_other_peoples_tasks(tmp_path, monkeypatch):
    for memory, owner in (("", 1), ("on", 2)):
        s, asked = _session(tmp_path, monkeypatch, memory)
        t = SimpleNamespace(id=owner, title="Resize the picture to 800 pixels")

        async def go(s=s, t=t):
            s.learn(t, _brain(), None, "Done.")
            assert not s.learning and s.way_for(t, _brain()) is None

        asyncio.run(go())
        assert not asked and not (tmp_path / ways.FILE_NAME).exists()
