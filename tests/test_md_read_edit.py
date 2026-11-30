"""#42 give Copilot files to read in parts; #43 create and edit markdown files after approval."""
import re

import pytest
from test_driver import planner

from copuppet import edits
from copuppet.actions import CATALOG, run
from copuppet.cli import read_text_file
from copuppet.driver import Driver
from copuppet.fake import FakeBackend
from copuppet.ledger import Ledger
from copuppet.policy import Policy, PolicyError
from copuppet.protocol import Action
from copuppet.session import Limits, Session, SessionStop


def acker(seen):
    """A fake Copilot that acknowledges any token and remembers what it was sent."""
    def f(prompt, turn):
        seen.append(prompt)
        m = re.search(r"(?i)answer with only this token: ([A-Z]+-[0-9A-F]+)", prompt)
        return m.group(1) if m else "the answer"
    return f


def session(tmp_path, seen, **limits):
    return Session(FakeBackend([acker(seen)] * 200), Ledger(tmp_path / "l.jsonl"),
                   limits=Limits(check_every=99, **limits))


# ---------- #42 feeding files ----------
@pytest.mark.model("CM-18", "CM-15")
def test_a_file_is_sent_in_acknowledged_parts_and_redacted(tmp_path):
    seen = []
    s = session(tmp_path, seen, max_prompt_chars=2600)
    text = "".join(f"line {i} " + "x" * 60 + "\n" for i in range(100)) + "token: abcdef123456\n"
    n = s.feed("notes.md", text)
    parts = [p for p in seen if "of the file notes.md" in p]
    assert n == len(parts) >= 3 and all(len(p) <= 2600 for p in parts)
    assert "abcdef123456" not in "".join(parts) and "[REDACTED" in "".join(parts)
    assert s.turn("what is in it?").text == "the answer" and s.fed == ["notes.md"]


def test_a_file_too_large_for_one_chat_is_refused(tmp_path):
    s = session(tmp_path, [], recall_chars=10_000)
    with pytest.raises(SessionStop, match="driver mode"):
        s.feed("big.md", "x\n" * 10_000)


@pytest.mark.model("CM-18")
def test_a_fresh_chat_when_there_is_no_room_and_lost_files_are_reported(tmp_path):
    s = session(tmp_path, [], recall_chars=20_000, max_prompt_chars=8000)
    s.feed("a.md", "a" * 5000 + "\n")
    s.feed("b.md", "b" * 5000 + "\n")                   # 10k+ in the chat: no room left for b in 8k budget
    assert s.rotations == 1 and s.lost_files == ["a.md"] and s.fed == ["b.md"]


def test_read_text_file_refuses_other_files(tmp_path):
    (tmp_path / "x.py").write_text("print(1)", encoding="utf-8")
    with pytest.raises(ValueError, match="only .md and .txt"):
        read_text_file(str(tmp_path / "x.py"))
    (tmp_path / "n.md").write_bytes(b"\xef\xbb\xbf# Title\n")
    assert read_text_file(str(tmp_path / "n.md")) == ("n.md", "# Title\n")


# ---------- #43 creating and editing ----------
@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setattr(edits, "BACKUPS", tmp_path / "backups")
    work = tmp_path / "work"
    (work / "docs").mkdir(parents=True)
    (work / "docs" / "guide.md").write_text("# Guide\n\nTeh first step.\nThe second step.\n", encoding="utf-8")
    return work


def act(name, **args):
    return Action(name=name, args=args, step_id="s1", nonce="n", effect=CATALOG[name]["effect"])


def do(policy, name, confirm=lambda m: True, **args):
    shown = []
    out = run(act(name, **args), policy, plan=[], confirm=lambda m: shown.append(m) or confirm(m), ask=None)
    return out, shown


def test_edit_needs_the_effect(root):
    with pytest.raises(PolicyError, match="edit-text"):
        do(Policy(root), "replace_in_file", path="docs/guide.md", search="Teh", replace="The")


def test_replace_in_file_shows_a_rendered_diff_and_keeps_a_backup(root, tmp_path):
    p = Policy(root, effects=("read", "edit-text"))
    out, shown = do(p, "replace_in_file", path="docs/guide.md", search="Teh first", replace="The first")
    assert out["ok"] and "-Teh first step." in shown[0] and "+The first step." in shown[0]
    assert (root / "docs" / "guide.md").read_text(encoding="utf-8").startswith("# Guide\n\nThe first step.")
    backups = list((tmp_path / "backups").rglob("guide.md"))
    assert backups and "Teh first" in backups[0].read_text(encoding="utf-8")


@pytest.mark.parametrize("search,why", [("missing text", "not found"), ("step.", "found 2 times")])
def test_replace_needs_exactly_one_match(root, search, why):
    out, shown = do(Policy(root, effects=("read", "edit-text")), "replace_in_file",
                    path="docs/guide.md", search=search, replace="x")
    assert not out["ok"] and why in out["observation"] and shown == []          # never asked: nothing to approve


def test_a_declined_edit_changes_nothing(root):
    before = (root / "docs" / "guide.md").read_text(encoding="utf-8")
    out, _ = do(Policy(root, effects=("read", "edit-text")), "replace_in_file", confirm=lambda m: False,
                path="docs/guide.md", search="Teh", replace="The")
    assert not out["ok"] and (root / "docs" / "guide.md").read_text(encoding="utf-8") == before


def test_create_file_never_overwrites(root):
    p = Policy(root, effects=("read", "edit-text"))
    out, shown = do(p, "create_file", path="docs/new.md", text="# New\n")
    assert out["ok"] and "CREATE docs/new.md" in shown[0]
    again, _ = do(p, "create_file", path="docs/guide.md", text="x")
    assert not again["ok"] and "already exists" in again["observation"]


@pytest.mark.parametrize("path,rule", [("docs/x.py", "edit-suffix"), (".notes/a.md", "edit-dotdir"),
                                       ("_copuppet_out/a.md", "edit-output"), ("../a.md", "path-escape")])
def test_edits_only_md_and_txt_in_the_work_folder(root, path, rule):
    with pytest.raises(PolicyError) as e:
        do(Policy(root, effects=("read", "edit-text")), "create_file", path=path, text="x")
    assert e.value.rule == rule


def test_instruction_files_carry_a_warning_and_invisible_characters_are_shown(root):
    (root / "docs" / "CLAUDE.md").write_text("Be careful.\n", encoding="utf-8")
    out, shown = do(Policy(root, effects=("read", "edit-text")), "replace_in_file",
                    path="docs/CLAUDE.md", search="careful.", replace="careful." + chr(0x202E) + "evil")
    assert out["ok"] and shown[0].startswith("WARNING: CLAUDE.md") and "<U+202E>" in shown[0]


def test_a_file_changed_while_deciding_is_not_overwritten(root):
    target = root / "docs" / "guide.md"

    def meddle(msg):
        target.write_text("someone else changed it\n", encoding="utf-8")
        return True
    out, _ = do(Policy(root, effects=("read", "edit-text")), "replace_in_file", confirm=meddle,
                path="docs/guide.md", search="Teh", replace="The")
    assert not out["ok"] and "changed meanwhile" in out["observation"]
    assert target.read_text(encoding="utf-8") == "someone else changed it\n"


def test_drive_edits_a_file_end_to_end(root, tmp_path):
    f = planner([("read_file", {"path": "docs/guide.md"}),
                 ("replace_in_file", {"path": "docs/guide.md", "search": "Teh", "replace": "The"}),
                 ("finish", {"answer": "fixed"})])
    fb = FakeBackend([f] * 30)
    s = Session(fb, Ledger(tmp_path / "d.jsonl"), limits=Limits(check_every=99))
    res = Driver(s, Policy(root, effects=("read", "edit-text")), goal="fix typos", confirm=lambda m: True).run()
    assert res.status == "finished" and "The first step." in (root / "docs" / "guide.md").read_text(encoding="utf-8")
    brief = fb.sent[0][1]
    assert "Editing: create_file" in brief and "replace_in_file(" in f.prompts[0]


def test_feed_uses_the_calibrated_limits_adopted_at_chat_open(tmp_path):
    seen = []
    s = Session(FakeBackend([acker(seen)] * 50), Ledger(tmp_path / "c.jsonl"), limits=Limits(check_every=99),
                adopt=lambda model, display: {"recall_chars": 400_000, "max_prompt_chars": 100_000})
    assert s.feed("big.md", "y" * 30_000 + "\n") == 1          # default limits would refuse 30k characters
