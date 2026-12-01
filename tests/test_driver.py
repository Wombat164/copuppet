"""Driver mode on the fake backend: policy (I6, deny, egress), actions, and the plan-execute loop."""
import json
import os
import re
import subprocess

import pytest

from copuppet.driver import Driver
from copuppet.fake import FakeBackend
from copuppet.ledger import Ledger
from copuppet.policy import Policy, PolicyError
from copuppet.session import Limits, Session


@pytest.fixture
def root(tmp_path):
    (tmp_path / "notes").mkdir()
    (tmp_path / "notes" / "a.md").write_text("alpha line\nthe answer is 42\n", encoding="utf-8")
    (tmp_path / "notes" / "b.txt").write_text("beta\n", encoding="utf-8")
    (tmp_path / ".env").write_text("TOKEN=abc\n", encoding="utf-8")
    (tmp_path / "keys.txt").write_text("password = hunter2hunter2\nghp_" + "a" * 36 + "\n", encoding="utf-8")
    return tmp_path


# ---------- policy ----------
@pytest.mark.parametrize("path,rule", [
    ("..\\x", "path-escape"), ("../x", "path-escape"), ("C:\\Windows\\win.ini", "path-absolute"),
    ("\\\\server\\share\\f", "path-absolute"), ("\\x", "path-absolute"), ("notes/a.md:hidden", "path-stream"),
    ("notes/CON.txt", "path-device"), ("PROGRA~1", "path-shortname"), (".env", "path-denied"),
    ("", "path"),
])
@pytest.mark.model("I6")
def test_policy_rejects(root, path, rule):
    with pytest.raises(PolicyError) as e:
        Policy(root).resolve(path)
    assert e.value.rule == rule


@pytest.mark.model("I6")
def test_policy_rejects_junctions(root, tmp_path_factory):
    outside = tmp_path_factory.mktemp("outside")
    link = root / "jx"
    if os.name == "nt":
        r = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(outside)], capture_output=True)
        if r.returncode:
            pytest.skip("cannot create a junction here")
    else:
        link.symlink_to(outside, target_is_directory=True)
    with pytest.raises(PolicyError) as e:
        Policy(root).resolve("jx/f.txt")
    assert e.value.rule == "path-reparse"


def test_writes_only_below_output_and_never_code(root):
    p = Policy(root, effects=("read", "write-local"))
    assert p.output in p.resolve("r/out.md", for_write=True).parents
    with pytest.raises(PolicyError, match="write-suffix"):
        p.resolve("x.py", for_write=True)


def test_outbound_redacts_and_budgets(root):
    p = Policy(root, bytes_out_budget=200)
    out = p.outbound("key ghp_" + "b" * 36 + " and password: s3cretvalue")
    assert "ghp_" not in out and "s3cretvalue" not in out and "[REDACTED:github-token]" in out
    with pytest.raises(PolicyError, match="bytes-out"):
        p.outbound("x" * 300)


# ---------- a scripted planner ----------
def planner(steps, store=None):
    """A fake Copilot: answers briefs and checks, then emits the scripted actions in order, echoing nonce + step_id."""
    store = {} if store is None else store
    queue = list(steps)

    def f(prompt, turn):
        for label, tok in re.findall(r"reference code (C\d+) is (CANARY-[0-9A-F]+)", prompt):
            store[label] = tok
        plant = re.search(r"remember reference code (C\d+)[^:]*: (CANARY-[0-9A-F]+)", prompt)
        if plant:
            store[plant.group(1)] = plant.group(2)
        ack = re.search(r"answer with only this token: (ACK-[0-9A-F]+)", prompt)
        if ack:
            return ack.group(1)
        q = re.search(r"What is reference code (C\d+)\?", prompt)
        if q:
            return store.get(q.group(1), "?")
        nonce = re.search(r'"nonce": "([0-9a-f]+)"', prompt).group(1)
        step = re.search(r'"step_id": "(s\d+)"', prompt).group(1)
        f.prompts.append(prompt)
        item = queue.pop(0)
        if isinstance(item, str):
            return item                                    # raw (malformed) reply
        name, args = item
        return "```json\n" + json.dumps({"nonce": nonce, "step_id": step, "action": name, "args": args,
                                         "why": "because"}) + "\n```"
    f.prompts = []
    return f


def drive(root, steps, *, effects=("read",), confirm=None, max_steps=25, tmp=None):
    f = planner(steps)
    fb = FakeBackend([f] * 80)
    led = Ledger((tmp or root) / "_ledger.jsonl")
    s = Session(fb, led, limits=Limits(check_every=99))
    d = Driver(s, Policy(root, effects=effects), goal="find the answer", max_steps=max_steps, confirm=confirm)
    return d.run(), f, led, d


def test_reads_and_finishes(root, tmp_path_factory):
    res, f, led, d = drive(root, [("set_plan", {"steps": ["search", "read", "finish"]}),
                                 ("search_text", {"query": "answer"}),
                                 ("read_file", {"path": "notes/a.md"}),
                                 ("finish", {"answer": "42"})], tmp=tmp_path_factory.mktemp("l"))
    assert (res.status, res.answer, res.steps, res.plan[0]) == ("finished", "42", 4, "search")
    assert "notes/a.md:2: the answer is 42" in f.prompts[2]                 # search result came back as data
    assert "<<<RESULT" in f.prompts[2] and "2: the answer is 42" in f.prompts[3]
    kinds = [e["kind"] for e in led.read()]
    assert kinds.count("intent") == kinds.count("result") == 4 and led.verify()


@pytest.mark.model("I6")
def test_denied_and_escaping_paths_are_refused_as_observations(root, tmp_path_factory):
    res, f, _, _ = drive(root, [("read_file", {"path": ".env"}), ("read_file", {"path": "../x"}),
                               ("finish", {"answer": "none"})], tmp=tmp_path_factory.mktemp("l"))
    assert res.status == "finished"
    assert "refused by policy: path-denied" in f.prompts[1] and "path-escape" in f.prompts[2]
    assert "TOKEN=abc" not in "".join(f.prompts)


def test_list_dir_hides_denied_entries(root, tmp_path_factory):
    _, f, _, _ = drive(root, [("list_dir", {"path": "."}), ("finish", {"answer": "x"})],
                       tmp=tmp_path_factory.mktemp("l"))
    assert "notes/" in f.prompts[1] and ".env" not in f.prompts[1]


@pytest.mark.model("CM-15")
def test_secrets_in_files_are_redacted_before_sending(root, tmp_path_factory):
    _, f, led, _ = drive(root, [("read_file", {"path": "keys.txt"}), ("finish", {"answer": "x"})],
                         tmp=tmp_path_factory.mktemp("l"))
    sent = f.prompts[1]
    assert "hunter2hunter2" not in sent and "ghp_aaaa" not in sent and "[REDACTED:" in sent
    end = [e for e in led.read() if e["kind"] == "task-end"][0]["data"]
    assert end["redactions"]


def test_writes_need_the_effect_and_a_confirmation(root, tmp_path_factory):
    steps = [("write_file", {"path": "r.md", "text": "hello"}), ("finish", {"answer": "x"})]
    _, f, _, _ = drive(root, steps, tmp=tmp_path_factory.mktemp("l"))            # read-only run
    assert "write_file" not in f.prompts[0]                                       # not even offered
    assert "refused" in f.prompts[1] or "known-action" in f.prompts[1]
    _, f, _, d = drive(root, steps, effects=("read", "write-local"), confirm=lambda m: False,
                       tmp=tmp_path_factory.mktemp("l"))
    assert "declined" in f.prompts[1] and not (d.policy.output / "r.md").exists()
    _, _, _, d = drive(root, steps, effects=("read", "write-local"), confirm=lambda m: True,
                       tmp=tmp_path_factory.mktemp("l"))
    assert (d.policy.output / "r.md").read_text(encoding="utf-8") == "hello"


def test_one_format_error_is_corrected_two_stop(root, tmp_path_factory):
    res, f, _, _ = drive(root, ["no json here", ("finish", {"answer": "ok"})], tmp=tmp_path_factory.mktemp("l"))
    assert res.status == "finished" and "broke the output rule 'one-code-block'" in f.prompts[1]
    res, _, _, _ = drive(root, ["nope", "still nope"], tmp=tmp_path_factory.mktemp("l"))
    assert res.status == "format"


def test_loops_and_budget_stop(root, tmp_path_factory):
    same = ("read_file", {"path": "notes/b.txt"})
    res, _, _, _ = drive(root, [same] * 5, tmp=tmp_path_factory.mktemp("l"))
    assert (res.status, res.steps) == ("loop", 3)
    a, b = ("read_file", {"path": "notes/a.md"}), ("read_file", {"path": "notes/b.txt"})
    res, _, _, _ = drive(root, [a, b, a, b, a], tmp=tmp_path_factory.mktemp("l"))
    assert res.status == "loop" and "A-B-A-B" in res.reason
    res, _, _, _ = drive(root, [("list_dir", {"path": "notes"}), ("search_text", {"query": "x"})],
                         max_steps=2, tmp=tmp_path_factory.mktemp("l"))
    assert res.status == "budget"


def test_brief_on_rotation_carries_plan_and_history(root, tmp_path_factory):
    f = planner([("set_plan", {"steps": ["look"]}), ("list_dir", {"path": "notes"}), ("list_dir", {"path": "."}),
                 ("search_text", {"query": "answer"}), ("finish", {"answer": "y"})])     # rotation is deferred
    fb = FakeBackend([f] * 80)
    s = Session(fb, Ledger(tmp_path_factory.mktemp("l") / "l.jsonl"),
                limits=Limits(max_turns=4, margin_turns=0, check_every=99))
    res = Driver(s, Policy(root), goal="G").run()
    briefs = [p for _, p in fb.sent if p.startswith("You are the planner")]
    assert res.status == "finished" and len(briefs) >= 2
    assert "Plan you stored earlier" in briefs[-1] and "- look" in briefs[-1] and "set_plan(" in briefs[-1]


@pytest.mark.model("CM-16")
def test_observations_are_clipped_to_the_prompt_limit(root, tmp_path_factory):
    (root / "notes" / "big.md").write_text("\n".join(f"line {i} " + "w" * 60 for i in range(400)), encoding="utf-8")
    f = planner([("read_file", {"path": "notes/big.md", "max_lines": 400}), ("finish", {"answer": "x"})])
    s = Session(FakeBackend([f] * 20), Ledger(tmp_path_factory.mktemp("l") / "l.jsonl"),
                limits=Limits(check_every=99, max_prompt_chars=3000))
    res = Driver(s, Policy(root), goal="g").run()
    p = f.prompts[1]
    assert res.status == "finished" and len(p) <= 3000
    assert "line 0 " in p and "line 399 " in p and "omitted" in p and "start_line" in p     # CM-16: head and tail


def test_brief_explains_where_writes_go_only_when_writes_are_allowed(root, tmp_path_factory):
    for effects, expect in ((("read",), False), (("read", "write-local"), True)):
        f = planner([("finish", {"answer": "x"})])
        fb = FakeBackend([f] * 10)
        s = Session(fb, Ledger(tmp_path_factory.mktemp("l") / "l.jsonl"), limits=Limits(check_every=99))
        Driver(s, Policy(root, effects=effects), goal="g", confirm=lambda m: False).run()
        assert ("output folder" in fb.sent[0][1]) is expect
