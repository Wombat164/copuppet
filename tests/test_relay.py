"""The relay backend: deterministic Python on one side, a stand-in answering files on the other (red team 4)."""
import json
import os
import subprocess
import sys
import threading
import time

import pytest
from test_driver import planner

from copuppet import tokens
from copuppet.backend import BackendError
from copuppet.driver import Driver
from copuppet.ledger import Ledger
from copuppet.policy import Policy
from copuppet.relay import Relay, RelayBackend, ReplayBackend, code_blocks, person, render
from copuppet.session import Limits, Session, SessionStop

ENV = {**os.environ, "PYTHONPATH": "src"}


def cli(*args, stdin=None):
    return subprocess.run([sys.executable, "-m", "copuppet.cli", "relay", *args], input=stdin,
                          capture_output=True, env=ENV)


def stand_in(relay, copilot, people=None, stop=None, meta=None):
    """A thread answering relay items through the stand-in API: copilot(prompt, turn), people(item) -> text."""
    made = {}                                  # #76: each item's answer is made once, even if handing it in fails

    def loop():
        side = Relay.attach(relay.run.parent)
        while not stop.is_set():
            for item in side.pending():
                key = (item["channel"], item["id"])
                if key not in made:
                    if item["channel"] == "copilot":
                        n = int(item["id"])                    # the question's own id: deterministic under races
                        made[key] = (copilot(item["text"], n), (meta or {}).get(n))
                    else:
                        made[key] = (people(item), None)
                try:
                    side.answer(item["id"], *made[key])
                except BackendError:                    # consumed or answered meanwhile: the next poll decides
                    pass
            time.sleep(0.05)
    t = threading.Thread(target=loop, daemon=True)
    t.start()
    return t


def approve(item):
    import re
    m = re.search(r"answer exactly: (yes \w+)", item["text"])
    return m.group(1) if m else "no"


def drive(tmp_path, steps, people=approve, effects=("read", "write-local"), meta=None, seed=7):
    (tmp_path / "work").mkdir(exist_ok=True)
    (tmp_path / "work" / "a.md").write_text("the answer is 42\n", encoding="utf-8")
    relay = Relay.start(tmp_path / "relay", seed=seed)
    stop = threading.Event()
    asked = []
    side = stand_in(relay, planner(steps), people=lambda i: asked.append(i) or people(i), stop=stop, meta=meta)
    try:
        backend = RelayBackend({"_relay": relay, "reply_seconds": 20})
        confirm, ask = person(relay, timeout=20)
        s = Session(backend, Ledger(tmp_path / f"l-{relay.run.name}.jsonl"), limits=Limits(check_every=99))
        res = Driver(s, Policy(tmp_path / "work", effects=effects), goal="g", confirm=confirm, ask=ask).run()
    finally:
        stop.set()
        side.join(10)          # #76: the stand-in may be mid-answer; checks run only after it has stopped
        relay.end("test")
    return res, asked, relay


STEPS = [("read_file", {"path": "a.md"}), ("write_file", {"path": "r.md", "text": "42"}), ("finish", {"answer": "42"})]


def test_drive_end_to_end_with_a_hash_bound_approval(tmp_path):
    res, asked, relay = drive(tmp_path, STEPS)
    done = sorted(p.name for p in (relay.run / "done").iterdir())
    why = f"status {res.status!r}, answer {res.answer!r}, asked {len(asked)}, done {done}"
    assert (res.status, res.answer) == ("finished", "42"), why                 # #76: say what happened if it flakes
    assert asked[0]["kind"] == "confirm" and "answer exactly: yes " in asked[0]["text"]
    assert str(tmp_path) not in asked[0]["text"]                        # relative path only
    assert (tmp_path / "work" / "_copuppet_out" / "r.md").read_text(encoding="utf-8") == "42"
    assert not list((relay.run / "copilot").glob("*.json"))             # consumed pairs moved to done/


def test_a_plain_yes_does_not_approve_a_write(tmp_path):
    res, _, _ = drive(tmp_path, STEPS, people=lambda i: "yes")
    assert res.status == "finished" and not (tmp_path / "work" / "_copuppet_out" / "r.md").exists()


def test_preanswered_and_stale_answers_never_count(tmp_path):
    relay = Relay.start(tmp_path, seed=1)
    forged = relay.run / "person" / "000001.a.json"
    forged.write_text(json.dumps({"id": "000001", "text": "yes"}), encoding="utf-8")
    confirm, _ = person(relay, timeout=1)
    assert confirm("write x? sha256 0123456789ab") is False                # forged file removed; timeout declines
    relay2 = Relay.start(tmp_path, seed=1)                                 # a new run never sees the old folder
    assert relay2.run != relay.run and relay2.pending() == []


def test_answers_must_echo_the_token(tmp_path):
    relay = Relay.start(tmp_path, seed=1)
    qid = relay.post("copilot", "hi", chat_id=1, chat_turn=1)
    (relay.run / "copilot" / f"{qid}.a.json").write_text(json.dumps({"id": qid, "token": "guess", "text": "x"}),
                                                         encoding="utf-8")
    with pytest.raises(BackendError, match="token"):
        relay.wait(qid, "copilot", 3)


@pytest.mark.parametrize("bad", ["*", "000[2]", "../x", "C:/x", ""])
def test_ids_are_digits_only(tmp_path, bad):
    relay = Relay.start(tmp_path, seed=1)
    relay.post("copilot", "hi", chat_id=1, chat_turn=1)
    with pytest.raises(BackendError, match="invalid relay id"):
        Relay.attach(tmp_path).answer(bad, "x")


@pytest.mark.parametrize("payload", [b"", b"[]", b'{"text": 5}', b"\xff\xfe\x00bad"])
def test_malformed_answers_are_backend_errors(tmp_path, payload):
    relay = Relay.start(tmp_path, seed=1)
    qid = relay.post("copilot", "hi", chat_id=1, chat_turn=1)
    (relay.run / "copilot" / f"{qid}.a.json").write_bytes(payload)
    with pytest.raises(BackendError):
        relay.wait(qid, "copilot", 5)


def test_person_timeout_declines_and_question_gets_no_person(tmp_path):
    relay = Relay.start(tmp_path, seed=1)
    confirm, ask = person(relay, timeout=0.5)
    assert confirm("x") is False and "no person" in ask("what now?")


def test_cli_next_answer_utf8_meta_and_end(tmp_path):
    relay = Relay.start(tmp_path, seed=1)
    qid = relay.post("copilot", "hello?", chat_id=1, chat_turn=1)
    nxt = cli("next", "--dir", str(tmp_path), "--wait", "5", "--channel", "copilot")
    assert nxt.returncode == 0 and f"id {qid}".encode() in nxt.stdout and b"NEW chat" in nxt.stdout
    assert b"token" not in nxt.stdout
    ans = cli("answer", "--dir", str(tmp_path), "--id", qid, "--meta", '{"bound": false}', stdin="café →".encode())
    assert ans.returncode == 0
    data = relay.wait(qid, "copilot", 2)
    assert data["text"] == "café →" and data["bound"] is False
    assert cli("answer", "--dir", str(tmp_path), "--id", "1", "--meta", '{"evil": 1}', stdin=b"x").returncode == 2
    relay.end("finished")
    done = cli("next", "--dir", str(tmp_path), "--wait", "5")
    assert done.returncode == 3 and b"END" in done.stdout


@pytest.mark.model("I11")
def test_unbound_and_marker_answers_reach_the_session(tmp_path):
    # turn 2 (first work turn) comes back unbound twice in a row: P6 rotates once, then stops
    steps = [("finish", {"answer": "x"})] * 4
    res, _, _ = drive(tmp_path, steps, meta={2: {"bound": False}, 4: {"bound": False}})
    assert res.status == "stopped" and "unusable" in res.reason


@pytest.mark.model("I12")
def test_a_challenge_marker_stops_the_run(tmp_path):
    res, _, _ = drive(tmp_path, [("finish", {"answer": "x"})] * 3, meta={2: {"markers": ["challenge_marker"]}})
    assert res.status == "stopped" and "challenge" in res.reason


def test_fences_are_line_anchored_and_an_unclosed_fence_is_incomplete():
    assert code_blocks('```json\n{"a": "x ``` y"}\n```')[0] == ['{"a": "x ``` y"}\n']
    assert code_blocks("~~~\nz\n~~~")[0] == ["z\n"]
    assert code_blocks("```json\n{}")[1] is False


def test_a_recorded_run_replays_prompt_for_prompt(tmp_path):
    res, _, relay = drive(tmp_path, STEPS, seed=42)
    assert res.status == "finished"
    (tmp_path / "work" / "_copuppet_out" / "r.md").unlink()               # same starting state
    rb = ReplayBackend(relay.run)
    confirm, ask = rb.person()
    s = Session(rb, Ledger(tmp_path / "replay.jsonl"), limits=Limits(check_every=99))
    again = Driver(s, Policy(tmp_path / "work", effects=("read", "write-local")), goal="g",
                   confirm=confirm, ask=ask).run()
    assert (again.status, again.answer) == ("finished", "42")
    tokens.seed(None)


def test_replay_detects_divergence(tmp_path):
    _, _, relay = drive(tmp_path, STEPS, seed=42)
    rb = ReplayBackend(relay.run)
    confirm, ask = rb.person()
    s = Session(rb, Ledger(tmp_path / "replay.jsonl"), limits=Limits(check_every=99))
    res = Driver(s, Policy(tmp_path / "work", effects=("read", "write-local")), goal="a different goal",
                 confirm=confirm, ask=ask).run()
    assert res.status == "stopped" and "diverged" in res.reason
    tokens.seed(None)
    _ = render, SessionStop


def test_pending_skips_a_question_consumed_mid_read(tmp_path, monkeypatch):
    import copuppet.relay as relay_mod
    relay = Relay.start(tmp_path, seed=1)
    relay.post("copilot", "a", chat_id=1, chat_turn=1)
    qid2 = relay.post("copilot", "b", chat_id=1, chat_turn=2)
    real = relay_mod._read

    def racing(path):
        if path.name.startswith("000001.q"):
            raise FileNotFoundError(path)                # moved to done/ between glob and read
        return real(path)
    monkeypatch.setattr(relay_mod, "_read", racing)
    assert [i["id"] for i in Relay.attach(tmp_path).pending()] == [qid2]
