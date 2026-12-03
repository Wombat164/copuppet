"""#155: undo a task's changes. Every change is journalled in the run's ledger; undo restores edited files from
their backups and moves created files away, after one approval that shows everything, and skips files changed
since (RT18-14: hash checked again right before, atomic replace, no writes through links)."""
import json

import pytest

import copuppet.edits as E
from copuppet.undo import apply, changes, plan, undo
from test_driver import planner
from test_documents_write import ALL

from copuppet.approvals import Broker, Question
from copuppet.driver import Driver
from copuppet.fake import FakeBackend
from copuppet.ledger import Ledger
from copuppet.policy import Policy
from copuppet.session import Limits, Session


@pytest.fixture(autouse=True)
def backups(tmp_path, monkeypatch):
    monkeypatch.setattr(E, "BACKUPS", tmp_path / "backups")


def run_task(tmp_path, steps):
    work = tmp_path / "work"
    work.mkdir(exist_ok=True)
    (work / "notes.md").write_text("old line\n", encoding="utf-8")
    fb = FakeBackend([])
    fb.script = [planner(steps)] * 40
    led = tmp_path / "run.jsonl"
    s = Session(fb, Ledger(led), limits=Limits(check_every=99))
    broker = Broker([Question(lambda t: True, ALL, "terminal")], ledger=s.ledger, run="r")
    d = Driver(s, Policy(work, effects=("read", "edit-text")), goal="g", approvals=broker)
    return d.run(), work, led


STEPS = [("replace_in_file", {"path": "notes.md", "search": "old line", "replace": "new line"}),
         ("create_file", {"path": "todo.md", "text": "- a\n"}),
         ("finish", {"answer": "done"})]


@pytest.mark.model("CM-101")
def test_a_task_journals_its_changes_and_undo_puts_them_back(tmp_path):
    res, work, led = run_task(tmp_path, STEPS)
    assert res.changed == 2 and res.ledger == str(led)
    recs = changes(led)
    assert [r["op"] for r in recs] == ["edited", "created"] and recs[0]["backup"]
    shown = []
    assert undo(led, lambda text: shown.append(text) or True, out=lambda s: None) == 0
    assert (work / "notes.md").read_text(encoding="utf-8") == "old line\n" and not (work / "todo.md").exists()
    assert "RESTORE notes.md" in shown[0] and "-new line" in shown[0] and "+old line" in shown[0]
    assert "REMOVE todo.md" in shown[0]
    kept = list((tmp_path / "backups" / "undone").rglob("todo.md"))
    assert kept and kept[0].read_text(encoding="utf-8") == "- a\n"              # moved, never deleted
    kinds = [json.loads(x)["kind"] for x in led.read_text(encoding="utf-8").splitlines()]
    assert kinds.count("change-undone") == 2 and Ledger(led).verify()


@pytest.mark.model("CM-101")
def test_a_file_changed_since_is_skipped_and_kept(tmp_path):
    res, work, led = run_task(tmp_path, STEPS)
    (work / "notes.md").write_text("my own later edit\n", encoding="utf-8")
    shown = []
    undo(led, lambda text: shown.append(text) or True, out=lambda s: None)
    assert (work / "notes.md").read_text(encoding="utf-8") == "my own later edit\n"
    assert "SKIP notes.md: it changed after the task" in shown[0] and not (work / "todo.md").exists()


@pytest.mark.model("CM-101")
def test_a_decline_changes_nothing_and_a_change_while_deciding_is_caught(tmp_path):
    res, work, led = run_task(tmp_path, STEPS)
    said = []
    assert undo(led, lambda text: False, out=said.append) == 1 and said[-1] == "Nothing was undone."
    assert (work / "todo.md").exists()
    steps = plan(changes(led))
    (work / "todo.md").write_text("edited while the card was open\n", encoding="utf-8")
    lines = apply(steps)
    assert any("changed while you were deciding" in x for x in lines) and (work / "todo.md").exists()


@pytest.mark.model("CM-101")
def test_one_step_can_be_undone_and_a_task_without_changes_says_so(tmp_path):
    res, work, led = run_task(tmp_path, STEPS)
    assert undo(led, lambda t: True, step="s2", out=lambda s: None) == 0
    assert not (work / "todo.md").exists() and (work / "notes.md").read_text(encoding="utf-8") == "new line\n"
    said = []
    empty = tmp_path / "empty.jsonl"
    Ledger(empty).append("task", goal="g")
    assert undo(empty, lambda t: True, out=said.append) == 1 and "changed no file" in said[0]
