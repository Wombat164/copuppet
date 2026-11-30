"""Resume a stopped drive from its ledger (#7; docs/model.md, CM-33 and CM-34)."""
import json
import re

import pytest

from copuppet.driver import Driver, ResumeError
from copuppet.fake import FakeBackend
from copuppet.ledger import Ledger
from copuppet.policy import Policy
from copuppet.session import Limits, Session


@pytest.fixture
def root(tmp_path):
    (tmp_path / "w").mkdir()
    (tmp_path / "w" / "a.md").write_text("alpha\nthe answer is 42\n", encoding="utf-8")
    return tmp_path / "w"


def planner(steps):
    queue = list(steps)

    def f(prompt, turn):
        ack = re.search(r"answer with only this token: (ACK-[0-9A-F]+)", prompt)
        if ack:
            return ack.group(1)
        nonce = re.search(r'"nonce": "([0-9a-f]+)"', prompt).group(1)
        step = re.search(r'"step_id": "(s\d+)"', prompt).group(1)
        f.steps.append(step)
        name, args = queue.pop(0)
        return "```json\n" + json.dumps({"nonce": nonce, "step_id": step, "action": name, "args": args,
                                         "why": "w"}) + "\n```"
    f.steps = []
    return f


def drive(root, led_path, steps, *, resume=False, goal="find the answer", effects=("read",), confirm=None,
          max_steps=25):
    f = planner(steps)
    fb = FakeBackend([f] * 40)
    s = Session(fb, Ledger(led_path), limits=Limits(check_every=99))
    d = Driver(s, Policy(root, effects=effects), goal="" if resume else goal, resume=resume, max_steps=max_steps,
               confirm=confirm)
    return d.run(), f, fb, d


PLAN = ("set_plan", {"steps": ["search", "read", "finish"]})


@pytest.mark.model("CM-33")
def test_a_stopped_drive_resumes_in_a_fresh_chat_with_its_plan_history_and_goal(root, tmp_path):
    led = tmp_path / "drive.jsonl"
    res, _, _, _ = drive(root, led, [PLAN, ("search_text", {"query": "answer"})], max_steps=2)
    assert res.status == "budget"
    res, f, fb, d = drive(root, led, [("read_file", {"path": "a.md"}), ("finish", {"answer": "42"})], resume=True)
    brief = fb.sent[0][1]
    assert (res.status, res.answer) == ("finished", "42") and f.steps == ["s3", "s4"]
    assert "Goal: find the answer" in brief and "resumed" in brief and "- search" in brief
    assert "set_plan(" in brief and 'search_text({"query": "answer"}) -> ok' in brief
    entries = Ledger(led).read()
    assert [e["data"]["resumed"] for e in entries if e["kind"] == "task"] == [False, True]
    assert Ledger(led).verify() == len(entries)


@pytest.mark.model("CM-33", "I2")
def test_a_change_started_before_a_crash_is_never_made_again(root, tmp_path):
    led = tmp_path / "drive.jsonl"
    write = ("create_file", {"path": "new.md", "text": "hello"})

    class Crash(Exception):
        pass

    def crash(message):
        raise Crash()
    with pytest.raises(Crash):
        drive(root, led, [write], effects=("read", "edit-text"), confirm=crash)
    asked = []
    res, f, fb, _ = drive(root, led, [write, ("finish", {"answer": "done"})], resume=True,
                          effects=("read", "edit-text"), confirm=lambda m: asked.append(m) or True)
    assert "create_file(" in fb.sent[0][1] and "-> unknown" in fb.sent[0][1]
    assert res.status == "finished" and asked == [] and not (root / "new.md").exists()
    assert any(e["kind"] == "duplicate" for e in Ledger(led).read())


@pytest.mark.model("CM-33")
def test_resume_refuses_a_finished_drive_another_folder_a_broken_chain_and_a_non_drive(root, tmp_path):
    led = tmp_path / "drive.jsonl"
    drive(root, led, [("finish", {"answer": "x"})])
    with pytest.raises(ResumeError, match="already finished"):
        drive(root, led, [], resume=True)
    led2 = tmp_path / "d2.jsonl"
    drive(root, led2, [PLAN], max_steps=1)
    other = tmp_path / "other"
    other.mkdir()
    with pytest.raises(ResumeError, match="--root"):
        drive(other, led2, [], resume=True)
    lines = led2.read_text(encoding="utf-8").splitlines()
    lines[1] = lines[1].replace('"kind": "', '"kind": "x', 1)
    led2.write_text("\n".join(lines) + "\n", encoding="utf-8")
    with pytest.raises(ResumeError, match="does not verify"):
        drive(root, led2, [], resume=True)
    led3 = tmp_path / "d3.jsonl"
    Ledger(led3).append("chat", chat_id=1)
    with pytest.raises(ResumeError, match="holds no drive"):
        drive(root, led3, [], resume=True)


@pytest.mark.model("CM-34")
def test_the_ledger_keeps_only_the_brief_view_of_steps_redacted(root, tmp_path):
    led = tmp_path / "drive.jsonl"
    secret = "ghp_" + "b" * 36
    drive(root, led, [("set_plan", {"steps": [f"use {secret}"]}), ("search_text", {"query": secret + " x" * 100})],
          max_steps=2)
    raw = led.read_text(encoding="utf-8")
    assert secret not in raw and "[REDACTED:" in raw
    args = [e["data"]["args"] for e in Ledger(led).read() if e["kind"] == "intent"]
    assert all(len(a) <= 120 for a in args)


def test_the_cli_needs_a_goal_or_resume_not_both(capsys):
    from copuppet.cli import main
    assert main(["drive", "--root", "."]) == 2
    assert main(["drive", "g", "--resume", "x.jsonl", "--root", "."]) == 2
    assert "--resume LEDGER" in capsys.readouterr().err
