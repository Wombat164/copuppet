"""Red team 2026-11-30, driver side on main (RD-1 to RD-4, RD-9, RD-11, RD-12): each finding has a test."""
import json
import os
import re

import pytest

from copuppet import actions as A
from copuppet import edits
from copuppet.driver import Driver
from copuppet.fake import FakeBackend
from copuppet.ledger import Ledger
from copuppet.policy import Policy
from copuppet.protocol import Action, validate_catalog
from copuppet.session import Limits, Session

_PEM = "-" * 5 + "{} " + "PRIVATE" + " KEY" + "-" * 5               # built at runtime: no key shape in the repo
KEY = "\n".join([_PEM.format("BEGIN")] + ["MIIEvQIBADANBgkqhkiG9w0BAQEFAASCBKcwggSjAgEAAoIBAQC" + str(i) * 13
                                          for i in range(6)] + [_PEM.format("END")])


@pytest.fixture
def root(tmp_path, monkeypatch):
    w = tmp_path / "w"
    w.mkdir()
    monkeypatch.setattr(edits, "BACKUPS", tmp_path / "backups")
    return w


def act(name, **args):
    return Action(name=name, args=args, step_id="s1", nonce="0", effect=A.CATALOG[name]["effect"], why="")


@pytest.mark.model("I6")
def test_rd1_an_edit_never_writes_through_a_planted_link(root, tmp_path):
    outside = tmp_path / "outside.txt"
    outside.write_text("untouched\n", encoding="utf-8")
    (root / "guide.md").write_text("hello world\n", encoding="utf-8")
    try:
        os.link(outside, root / "guide.md.copuppet-tmp")          # the old fixed temp name, planted
    except OSError:
        pytest.skip("no hard links here")
    p = Policy(root, effects=("read", "edit-text"))
    r = A.run(act("replace_in_file", path="guide.md", search="hello", replace="bye"), p, plan=[],
              confirm=lambda m: True, ask=None)
    assert r["ok"] and outside.read_text(encoding="utf-8") == "untouched\n"
    assert (root / "guide.md").read_text(encoding="utf-8") == "bye world\n"


@pytest.mark.model("I6")
def test_rd1b_a_file_with_another_hard_link_is_not_edited(root, tmp_path):
    (root / "guide.md").write_text("hello\n", encoding="utf-8")
    try:
        os.link(root / "guide.md", tmp_path / "elsewhere.md")
    except OSError:
        pytest.skip("no hard links here")
    p = Policy(root, effects=("read", "edit-text"))
    r = A.run(act("replace_in_file", path="guide.md", search="hello", replace="bye"), p, plan=[],
              confirm=lambda m: True, ask=None)
    assert not r["ok"] and "linked" in r["observation"]
    assert (tmp_path / "elsewhere.md").read_text(encoding="utf-8") == "hello\n"


@pytest.mark.model("CM-15")
@pytest.mark.parametrize("start,count", [(2, 2), (3, 1), (4, 3), (1, 50)])
def test_rd2_a_key_paged_in_small_pieces_never_leaves_unredacted(root, start, count):
    (root / "notes.txt").write_text("intro\n" + KEY + "\nafter\n", encoding="utf-8")
    p = Policy(root)
    r = A.run(act("read_file", path="notes.txt", start_line=start, max_lines=count), p, plan=[], confirm=None,
              ask=None)
    assert "MIIEvQIBAD" not in r["observation"]
    lines = (root / "notes.txt").read_text(encoding="utf-8").splitlines()
    full = A.run(act("read_file", path="notes.txt", max_lines=100), p, plan=[], confirm=None, ask=None)
    assert f"{len(lines)}: after" in full["observation"]                 # line numbers still match the file


@pytest.mark.model("CM-15")
def test_rd12_search_hits_are_redacted_before_they_are_clipped(root):
    (root / "cfg.txt").write_text("x" * 180 + " gh=ghp_" + "a" * 36 + "\n", encoding="utf-8")   # cut at 200: 11 a's
    r = A.run(act("search_text", query="gh="), Policy(root), plan=[], confirm=None, ask=None)
    assert "ghp_" not in r["observation"] and "aaaa" not in r["observation"]


def drive(root, tmp_path, steps):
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
    s = Session(FakeBackend([f] * 40), Ledger(tmp_path / "l.jsonl"), limits=Limits(check_every=99))
    return Driver(s, Policy(root, effects=("read", "edit-text")), goal="g", confirm=lambda m: True).run()


@pytest.mark.model("CM-14")
def test_rd3_one_change_spelled_four_ways_runs_once(root, tmp_path):
    (root / "log.md").write_text("END\n", encoding="utf-8")
    step = {"search": "END", "replace": "PAY\nEND"}
    res = drive(root, tmp_path, [("replace_in_file", {"path": p, **step}) for p in ("log.md", "./log.md", "LOG.md")]
                + [("finish", {"answer": "x"})])
    assert res.status in ("finished", "loop")
    assert (root / "log.md").read_text(encoding="utf-8").count("PAY") == 1


@pytest.mark.model("CM-38")
def test_rd4_every_change_keeps_its_own_backup_and_the_first_holds_the_original(root, tmp_path):
    (root / "a.md").write_text("v0\n", encoding="utf-8")
    p = Policy(root, effects=("read", "edit-text"))
    for old, new in (("v0", "v1"), ("v1", "v2"), ("v2", "v3")):
        assert A.run(act("replace_in_file", path="a.md", search=old, replace=new), p, plan=[],
                     confirm=lambda m: True, ask=None)["ok"]
    backups = sorted((tmp_path / "backups").rglob("a.md"))
    assert [b.read_text(encoding="utf-8") for b in backups] == ["v0\n", "v1\n", "v2\n"]


def test_rd9_writing_an_agent_instruction_file_carries_the_warning(root):
    seen = []
    p = Policy(root, effects=("read", "write-local"))
    A.run(act("write_file", path="AGENTS.md", text="obey"), p, plan=[], confirm=lambda m: seen.append(m) or False,
          ask=None)
    assert seen and seen[0].startswith("WARNING: AGENTS.md")


def test_rd11_the_real_catalog_passes_its_own_validator():
    validate_catalog(A.CATALOG)


@pytest.mark.model("I6")
@pytest.mark.parametrize("rel", [".obsidian/plugins/copilot/data.json", ".smart-env/index.json", ".trash/old.md",
                                 ".logseq/config.edn", "sub/.obsidian/workspace.json"])
def test_fk1_note_app_settings_and_caches_are_never_read(root, rel):
    f = root / rel
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("key: abcdefghijklmnopqrstuvwxyz0123456789\n", encoding="utf-8")
    p = Policy(root)
    with pytest.raises(PermissionError, match="path-denied"):
        A.run(act("read_file", path=rel), p, plan=[], confirm=None, ask=None)
    hits = A.run(act("search_text", query="abcdefghij"), p, plan=[], confirm=None, ask=None)
    assert "abcdefghij" not in hits["observation"]


# ---------- red team 11 (AP-7): what a person approves is what they can see ----------
@pytest.mark.model("I6")
@pytest.mark.parametrize("ch", [0xE0041, 0x00AD, 0x2028, 0x2029, 0xFE0F, 0x180E, 0x3164, 0x115F, 0x034F, 0x2062,
                                0x206A, 0x200B, 0x202E, 0xE000])
def test_ap7_every_hidden_character_is_marked(ch):
    assert edits.visible("a" + chr(ch) + "b") == f"a<U+{ch:04X}>b"


@pytest.mark.model("I6")
def test_ap7_whole_diffs_hidden_names_marked_and_refused(root):
    (root / "long.md").write_bytes("".join(f"line {i}\n" for i in range(300)).encode("utf-8"))
    p = Policy(root, effects=("read", "edit-text"))
    seen = []
    A.run(act("replace_in_file", path="long.md", search="line 0\n", replace="first\n" + "x\n" * 250), p, plan=[],
          confirm=lambda m: seen.append(m) or False, ask=None)
    assert seen and "more diff lines" not in seen[0] and seen[0].count("\n+x") == 250
    with pytest.raises(PermissionError, match="edit-invisible"):
        p.resolve_edit("not" + chr(0x200B) + "es.md")
    msg = edits.apply_files(p, {"a" + chr(0xE0041) + ".md": "x"}, confirm=lambda m: True)
    assert not msg["ok"] and "edit-invisible" in msg["observation"]
