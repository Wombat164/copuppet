"""Structured approvals (#117; CM-61) and the two ports (CM-60): only an allow for this approval id and hash, in
time, from a front end with the guarantees the kind needs, executes; everything else is a refusal with a reason."""
import ast
import json
import re
from pathlib import Path

import pytest

from copuppet import approvals as AP
from copuppet.approvals import Adapter, Broker, Decision, Question
from copuppet.driver import Driver
from copuppet.fake import FakeBackend
from copuppet.ledger import Ledger
from copuppet.policy import Policy
from copuppet.session import Limits, Session

ALL = {"approve", "exact", "hidden", "trusted"}


class Clock:
    def __init__(self):
        self.wall, self.mono = 1000.0, 50.0

    def tick(self, wall, mono=None):
        self.wall += wall
        self.mono += wall if mono is None else mono


def broker(adapters, clock=None, **kw):
    c = clock or Clock()
    return Broker(adapters, clock=lambda: c.wall, mono=lambda: c.mono, **kw)


@pytest.mark.model("CM-61")
def test_an_approval_is_structured_and_the_ledger_records_its_outcome(tmp_path):
    seen = []
    led = Ledger(tmp_path / "l.jsonl")
    b = broker([Question(lambda t: seen.append(t) or True, ALL, "terminal")], ledger=led, run="r1")
    b.step = "s3"
    out = b.request("edit", "Copilot asks to EDIT a.md", paths=["a.md"], capability="edit-text")
    assert out and out.reason == "allowed" and seen == ["Copilot asks to EDIT a.md"]
    a = out.approval
    assert (a.kind, a.run, a.step, a.capability, a.paths) == ("edit", "r1", "s3", "edit-text", ("a.md",))
    assert a.sha == AP.digest("Copilot asks to EDIT a.md") and len(a.id) == 16 and a.ttl == AP.TTL_S
    rec = [e["data"] for e in led.read() if e["kind"] == "approval"]
    assert rec == [{"id": a.id, "approval": "edit", "step": "s3", "capability": "edit-text", "paths": 1,
                    "sha": a.sha[:16], "adapter": "terminal", "allowed": True, "reason": "allowed"}]


@pytest.mark.model("CM-61")
def test_a_front_end_without_the_guarantees_a_kind_needs_is_never_asked():
    asked = []
    mcp = Question(lambda t: asked.append(t) or True, {"approve"}, "mcp-elicitation")
    b = broker([mcp])
    assert b.request("edit", "x")                         # MCP writes: an elicitation may approve (recorded decision)
    for kind in ("script", "memory-read", "memory-keep", "project-rules"):
        out = b.request(kind, "y")
        assert not out and "trusted" in out.reason, kind
    assert asked == ["x"]
    assert not broker([]).request("resume", "z")          # no front end at all: refused, with the reason
    assert "approve" in broker([]).request("resume", "z").reason


@pytest.mark.model("CM-61")
def test_the_first_front_end_that_suffices_answers():
    calls = []
    relay = Question(lambda t: calls.append("relay") or True, {"approve", "exact", "hidden"}, "relay")
    term = Question(lambda t: calls.append("terminal") or True, ALL, "terminal")
    b = broker([relay, term])
    b.request("edit", "e")
    b.request("script", "s")
    assert calls == ["relay", "terminal"]                 # the relay stand-in never approves a script


@pytest.mark.model("CM-61")
def test_only_an_allow_for_this_id_and_this_hash_executes():
    class Forger(Adapter):
        name, guarantees = "forger", frozenset(ALL)

        def __init__(self, make):
            self.make = make

        def decide(self, a):
            return self.make(a)
    cases = {
        "other id": lambda a: Decision("0" * 16, a.sha, True),
        "other hash": lambda a: Decision(a.id, AP.digest("something else"), True),
        "not a decision": lambda a: True,
    }
    for label, make in cases.items():
        out = broker([Forger(make)]).request("edit", "text")
        assert not out and "does not match" in out.reason, label
    out = broker([Forger(lambda a: Decision(a.id, a.sha, False))]).request("edit", "text")
    assert not out and out.reason == "declined"

    def boom(a):
        raise RuntimeError("socket closed")
    out = broker([Forger(boom)]).request("edit", "text")
    assert not out and "failed" in out.reason


@pytest.mark.model("CM-61")
def test_approvals_expire_with_time_sleep_cancel_and_the_end_of_the_run():
    c = Clock()
    slow = Question(lambda t: c.tick(AP.TTL_S + 1) or True, ALL, "slow")
    assert "not answered in time" in broker([slow], c).request("edit", "x").reason
    c = Clock()
    slept = Question(lambda t: c.tick(AP.SLEEP_GAP_S + 5, 1) or True, ALL, "slept")      # wall moved, mono did not
    assert "slept" in broker([slept], c).request("edit", "x").reason
    flag = []
    cancelling = Question(lambda t: flag.append(1) or True, ALL, "c")
    out = broker([cancelling], cancelled=lambda: bool(flag)).request("edit", "x")
    assert not out and "cancelled while" in out.reason
    b = broker([Question(lambda t: True, ALL, "t")])
    b.close()
    assert "closed" in b.request("edit", "x").reason
    closing = broker([])
    closing.adapters = [Question(lambda t: closing.close() or True, ALL, "t")]
    assert "ended while" in closing.request("edit", "x").reason


@pytest.mark.model("CM-61")
def test_kinds_and_guarantees_are_closed_sets():
    with pytest.raises(ValueError):
        broker([]).request("delete-everything", "x")
    with pytest.raises(ValueError):
        Question(lambda t: True, {"approve", "telepathy"}, "x")
    assert all(need <= AP.GUARANTEES and "approve" in need for need in AP.KINDS.values())
    assert not AP.terminal(lambda t: True, interactive=False).guarantees


def planner(steps):
    queue = list(steps)

    def f(prompt, turn):
        ack = re.search(r"answer with only this token: (ACK-[0-9A-F]+)", prompt)
        if ack:
            return ack.group(1)
        nonce = re.search(r'"nonce": "([0-9a-f]+)"', prompt).group(1)
        step = re.search(r'"step_id": "(s\d+)"', prompt).group(1)
        f.prompts.append(prompt)
        name, args = queue.pop(0)
        return "```json\n" + json.dumps({"nonce": nonce, "step_id": step, "action": name, "args": args,
                                         "why": "w"}) + "\n```"
    f.prompts = []
    return f


@pytest.mark.model("CM-61")
def test_a_drive_routes_every_write_through_the_broker_and_shows_the_whole_text(tmp_path):
    work = tmp_path / "w"
    work.mkdir()
    text = "line\n" * 200 + "the end\u200b\n"
    steps = [("write_file", {"path": "out.md", "text": text}), ("finish", {"answer": "x"})]
    seen = []
    led = Ledger(tmp_path / "l.jsonl")
    s = Session(FakeBackend([planner(steps)] * 10), led, limits=Limits(check_every=99))
    b = Broker([Question(lambda t: seen.append(t) or True, {"approve", "exact", "hidden"}, "t")], ledger=led)
    Driver(s, Policy(work, effects=("read", "write-local")), goal="g", approvals=b).run()
    assert "the end<U+200B>" in seen[0] and seen[0].count("+line") == 200      # AP-7: no preview, the whole text
    rec = [e["data"] for e in led.read() if e["kind"] == "approval"]
    assert [(r["approval"], r["step"], r["allowed"]) for r in rec] == [("write-output", "s1", True)]
    assert b.closed                                                            # the run ended: approvals expired


@pytest.mark.model("CM-61")
def test_a_refusal_that_is_not_a_decline_says_why(tmp_path):
    from copuppet.edits import create_file
    work = tmp_path / "w"
    work.mkdir()
    out = create_file(Policy(work, effects=("read", "edit-text")), "a.md", "x", broker([]))
    assert not out["ok"] and "not approved: no front end" in out["observation"]
    assert not (work / "a.md").exists()


# ---------- CM-60: wire adapters hold no policy ----------
SRC = Path(__file__).resolve().parents[1] / "src" / "copuppet"
WIRE = ("cli.py", "mcp_server.py", "api.py", "serve.py", "app/server.py", "app/launch.py")
POLICY_MODULES = {"policy", "codegate", "psgate", "edits", "actions", "rules", "driver", "session", "ledger",
                  "tools", "protocol", "provider"}
ALLOWED_INTO = {"serve.py": {"provider"}}     # the /v1 adapter talks to the provider service, its ModelService


def _imported(tree):
    """Every copuppet module a file imports, relative or absolute, at any depth in the file (SX14-6)."""
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            if node.level == 1:
                out += [mod.split(".")[0]] if mod else [a.name for a in node.names]
            elif mod == "copuppet":
                out += [a.name for a in node.names]
            elif mod.startswith("copuppet."):
                out.append(mod.split(".")[1])
        elif isinstance(node, ast.Import):
            out += [a.name.split(".")[1] for a in node.names if a.name.startswith("copuppet.")]
        elif isinstance(node, ast.Call) and getattr(node.func, "attr", getattr(node.func, "id", "")) in (
                "import_module", "__import__"):
            out.append("<dynamic import>")
    return out


@pytest.mark.model("CM-60")
def test_wire_adapters_import_no_module_that_holds_policy():
    for name in WIRE:
        mods = _imported(ast.parse((SRC / name).read_text(encoding="utf-8")))
        bad = sorted({m for m in mods if m in POLICY_MODULES or m == "<dynamic import>"} - ALLOWED_INTO.get(name, set()))
        assert not bad, f"{name} imports {bad}; go through ports.py or runner.py"


def test_the_import_check_sees_absolute_and_dynamic_imports():
    src = ("import copuppet.edits\n"
           "from copuppet.policy import x\n"
           "from copuppet import rules\n"
           "importlib.import_module('a')\n")
    assert _imported(ast.parse(src)) == ["edits", "policy", "rules", "<dynamic import>"]


@pytest.mark.model("CM-60")
def test_the_agent_run_port_takes_only_adapters_and_cancels_across_threads():
    from copuppet.ports import AgentRun
    with pytest.raises(TypeError):
        AgentRun(object(), [lambda t: True])
    seen = {}

    class R:
        def driver(self, goal, **kw):
            seen.update(kw, goal=goal)

            class D:
                def run(self):
                    return kw["cancelled"]()
            return D()
    run = AgentRun(R(), [AP.terminal(lambda t: True, True)])
    assert run.run("g") is False
    run.cancel()
    assert run.run("g") is True and run.cancelled
    assert seen["goal"] == "g" and seen["approvers"][0].name == "terminal" and "confirm" not in seen
