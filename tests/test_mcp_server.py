"""The MCP server on the fake backend, through an in-memory MCP client: tools, run settings fixed by the person who
starts the server, writes only via an approved elicitation."""
import asyncio
import json
import threading

import pytest

mcp = pytest.importorskip("mcp")

from test_driver import planner

from copuppet import runner as runner_mod
from copuppet.fake import FakeBackend
from copuppet.mcp_server import build
from copuppet.runner import RunConfig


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


# ---------- #10: progress per step, and a cancel that ends the drive on the record ----------
@pytest.mark.model("CM-35")
def test_drive_reports_progress_per_step(env, monkeypatch):
    f = planner([("set_plan", {"steps": ["read"]}), ("read_file", {"path": "a.md"}), ("finish", {"answer": "42"})])
    server, _ = serve(env, [f] * 20, monkeypatch, root=str(env / "work"))
    seen = []

    async def go():
        async def on_progress(progress, total, message):
            seen.append((progress, total, message))
        async with mcp.Client(server) as c:
            return await c.call_tool("copilot_drive", {"goal": "g"}, progress_callback=on_progress)
    asyncio.run(go())
    assert [p for p, _, _ in seen] == [1, 2, 3] and seen[0][1] == 25
    assert seen[1][2].startswith("s2 read_file: ok") and "Copilot: because" in seen[1][2]


@pytest.mark.model("CM-35")
def test_a_cancelled_drive_stops_before_the_next_action_and_records_it(tmp_path):
    from copuppet.driver import Driver
    from copuppet.ledger import Ledger
    from copuppet.policy import Policy
    from copuppet.session import Limits, Session
    (tmp_path / "w").mkdir()
    (tmp_path / "w" / "a.md").write_text("x\n", encoding="utf-8")
    f = planner([("read_file", {"path": "a.md"}), ("read_file", {"path": "a.md", "start_line": 2}),
                 ("finish", {"answer": "y"})])
    led = Ledger(tmp_path / "l.jsonl")
    done = []
    d = Driver(Session(FakeBackend([f] * 20), led, limits=Limits(check_every=99)), Policy(tmp_path / "w"), goal="g",
               progress=lambda n, total, text: done.append(n), cancelled=lambda: bool(done))
    res = d.run()
    kinds = [e["kind"] for e in led.read()]
    assert (res.status, res.steps, done) == ("cancelled", 1, [1])
    assert kinds.count("intent") == 1 and kinds[-1] == "task-end" and led.read()[-1]["data"]["status"] == "cancelled"


@pytest.mark.model("CM-35")
def test_a_client_cancel_over_mcp_ends_the_drive_on_the_record(env, monkeypatch):
    import time
    f = planner([("read_file", {"path": "a.md", "start_line": i}) for i in range(1, 40)])

    def slow(prompt, n):
        time.sleep(0.2)
        return f(prompt, n)
    monkeypatch.setattr(runner_mod, "make", lambda name, skin: FakeBackend([slow] * 200))
    server, runner, worker = build(RunConfig(root=str(env / "work")))

    async def go():
        async with mcp.Client(server) as c:
            with pytest.raises((asyncio.TimeoutError, TimeoutError)):
                await asyncio.wait_for(c.call_tool("copilot_drive", {"goal": "g"}), 1.0)
    asyncio.run(go())
    worker.shutdown(wait=True)                      # the drive ends at its next step boundary
    (led,) = list((env / "runs").glob("*-drive.jsonl"))
    last = json.loads(led.read_text(encoding="utf-8").splitlines()[-1])
    assert last["kind"] == "task-end" and last["data"]["status"] == "cancelled"
