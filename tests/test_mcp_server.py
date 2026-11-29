"""The MCP server on the fake backend, through an in-memory MCP client: tools, run settings fixed by the person who
starts the server, writes only via an approved elicitation."""
import asyncio
import json
import threading

import pytest

mcp = pytest.importorskip("mcp")

from copuppet import runner as runner_mod          # noqa: E402
from copuppet.fake import FakeBackend              # noqa: E402
from copuppet.mcp_server import build              # noqa: E402
from copuppet.runner import RunConfig              # noqa: E402

from test_driver import planner                    # noqa: E402


@pytest.fixture
def env(tmp_path, monkeypatch):
    (tmp_path / "work").mkdir()
    (tmp_path / "work" / "a.md").write_text("the answer is 42\n", encoding="utf-8")
    monkeypatch.setattr(runner_mod, "RUNS", tmp_path / "runs")
    monkeypatch.setattr(runner_mod, "load", lambda skin: type("S", (), {"backends": {"edge": {}}, "name": "t"})())
    return tmp_path


def serve(env, script, monkeypatch, **cfg):
    threads = set()

    def fake_make(name, skin):
        threads.add(threading.current_thread().name)
        return FakeBackend(script)
    monkeypatch.setattr(runner_mod, "make", fake_make)
    server, runner, worker = build(RunConfig(**cfg))
    return server, threads


def call(server, tool, args, elicit=None, mode="auto"):
    async def go():
        kw = {"elicitation_callback": elicit, "mode": mode} if elicit else {}
        async with mcp.Client(server, **kw) as c:
            tools = sorted(t.name for t in (await c.list_tools()).tools)
            r = await c.call_tool(tool, args)
            body = r.structured_content if getattr(r, "structured_content", None) else json.loads(r.content[0].text)
            return tools, body.get("result", body)
    return asyncio.run(go())


def test_tools_and_ask(env, monkeypatch):
    server, threads = serve(env, ["hello"], monkeypatch)
    tools, out = call(server, "copilot_ask", {"prompt": "hi"})
    assert tools == ["copilot_ask", "copilot_drive", "copilot_turn"]
    assert out["copilot_output"] == "hello" and out["complete"] and out["bound"]
    assert all(t.startswith("copuppet") for t in threads)          # backend made on the single worker thread


def test_drive_without_root_is_refused(env, monkeypatch):
    server, _ = serve(env, ["x"], monkeypatch)
    _, out = call(server, "copilot_drive", {"goal": "g"})
    assert "--root" in out["error"]


def test_drive_reads_and_finishes(env, monkeypatch):
    f = planner([("read_file", {"path": "a.md"}), ("finish", {"answer": "42"})])
    server, _ = serve(env, [f] * 20, monkeypatch, root=str(env / "work"))
    _, out = call(server, "copilot_drive", {"goal": "find the answer"})
    assert (out["status"], out["copilot_output"]) == ("finished", "42")


@pytest.mark.parametrize("allow,approve,mode,written", [
    (False, True, "legacy", False),     # server started without --allow-writes: not even offered
    (True, False, "legacy", False),     # elicitation declined
    (True, True, "legacy", True),       # approved through a session elicitation
    (True, True, "auto", False),        # stateless protocol: no back-channel, so declined (fail closed)
])
def test_writes_need_the_server_flag_and_an_approved_elicitation(env, monkeypatch, allow, approve, mode, written):
    from mcp import types

    async def elicit(context, params):
        return types.ElicitResult(action="accept", content={"approve": approve})
    f = planner([("write_file", {"path": "r.md", "text": "hi"}), ("finish", {"answer": "done"})])
    server, _ = serve(env, [f] * 20, monkeypatch, root=str(env / "work"), allow_writes=allow)
    _, out = call(server, "copilot_drive", {"goal": "write"}, elicit=elicit, mode=mode)
    assert out["status"] == "finished"
    assert (env / "work" / "_copuppet_out" / "r.md").exists() == written
