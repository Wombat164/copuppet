"""CM-39 (#87): the hand-over brief has a budget per part; text Copilot wrote never stops a run through I5."""
import json
import re

import pytest

from copuppet.driver import Driver
from copuppet.fake import FakeBackend
from copuppet.ledger import Ledger
from copuppet.policy import Policy
from copuppet.rules import Personal
from copuppet.session import Limits, Session

LONG_PLAN = [f"step {i}: " + "w" * 190 for i in range(20)]


def planner(steps):
    queue = list(steps)

    def f(prompt, turn):
        ack = re.search(r"answer with only this token: (ACK-[0-9A-F]+)", prompt)
        if ack:
            return ack.group(1)
        nonce = re.search(r'"nonce": "([0-9a-f]+)"', prompt).group(1)
        step = re.search(r'"step_id": "(s\d+)"', prompt).group(1)
        name, args = queue.pop(0)
        return "```json\n" + json.dumps({"nonce": nonce, "step_id": step, "action": name, "args": args,
                                         "why": "w"}) + "\n```"
    return f


@pytest.fixture
def root(tmp_path):
    (tmp_path / "w").mkdir()
    (tmp_path / "w" / "a.md").write_text("alpha\n", encoding="utf-8")
    return tmp_path / "w"


def run(root, tmp_path, *, personal=None, recall=20000):
    same = ("read_file", {"path": "a.md"})
    f = planner([("set_plan", {"steps": LONG_PLAN}), same, same, ("finish", {"answer": "done"})])
    fb = FakeBackend([f] * 40)
    led = Ledger(tmp_path / "l.jsonl")
    s = Session(fb, led, limits=Limits(check_every=99, recall_chars=recall), personal=personal)
    res = Driver(s, Policy(root, effects=("read", "edit-text")), goal="g", confirm=lambda m: False).run()
    briefs = [p for _, p in fb.sent if p.startswith("You are the planner")]
    return res, briefs, led, recall


@pytest.mark.model("CM-39", "I5")
def test_rd7_a_long_plan_and_a_rotation_no_longer_stop_the_run(root, tmp_path):
    res, briefs, led, recall = run(root, tmp_path)
    assert res.status == "finished" and len(briefs) >= 2               # the same action twice rotated (CM-7)
    assert all(len(b.split("These are my own test values")[0]) <= 0.25 * recall for b in briefs)
    assert all(f"- step {i}:" in briefs[-1] for i in range(20))       # every plan step is still there
    assert any(e["kind"] == "brief-fit" for e in led.read())


@pytest.mark.model("CM-39", "CM-29")
def test_room_is_kept_for_the_persons_rules_at_their_maximum(root, tmp_path):
    p = Personal(tmp_path / "home")
    p.ensure()
    p.agents_path.write_text("- prefer short answers and plain words\n" * 38, encoding="utf-8")   # near the cap
    res, briefs, _, recall = run(root, tmp_path, personal=p)
    assert res.status == "finished"
    assert len(briefs[-1].split("These are my own test values")[0]) <= 0.25 * recall


@pytest.mark.model("CM-39")
def test_oldest_steps_go_first_then_plan_steps_shorten_then_a_note(root, tmp_path):
    s = Session(FakeBackend([]), Ledger(tmp_path / "l.jsonl"), limits=Limits())
    d = Driver(s, Policy(root), goal="g")
    d.plan = ["p" * 100, "q" * 100]
    d.history = [(f"read_file", json.dumps({"path": f"f{i}.md"}), True) for i in range(5)]
    full = d._fit_notes(10_000)
    assert "f0.md" in full and "p" * 100 in full
    no_old = d._fit_notes(len(full) - 30)
    assert "f0.md" not in no_old and "f4.md" in no_old and "p" * 100 in no_old
    short = d._fit_notes(120)
    assert "f4.md" not in short and "- ppp" in short and "- qqq" in short and "p" * 100 not in short
    assert "left out" in d._fit_notes(10)
