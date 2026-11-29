"""The relay backend: deterministic Python on one side, a stand-in answering files on the other."""
import json
import re
import subprocess
import sys
import threading
import time

from copuppet.ledger import Ledger
from copuppet.policy import Policy
from copuppet.relay import Relay, RelayBackend, person, render
from copuppet.driver import Driver
from copuppet.session import Limits, Session

from test_driver import planner


def stand_in(relay, copilot, people=None, stop=None):
    """A thread that answers relay items: copilot(prompt, turn) and people(item) -> text."""
    def loop():
        turn = 0
        while not stop.is_set():
            for item in relay.pending():
                if item["channel"] == "copilot":
                    turn += 1
                    relay.answer(item["id"], copilot(item["text"], turn))
                else:
                    relay.answer(item["id"], people(item))
            time.sleep(0.05)
    t = threading.Thread(target=loop, daemon=True)
    t.start()
    return t


def test_drive_end_to_end_over_the_relay(tmp_path):
    (tmp_path / "work").mkdir()
    (tmp_path / "work" / "a.md").write_text("the answer is 42\n", encoding="utf-8")
    relay = Relay(tmp_path / "relay")
    stop = threading.Event()
    asked = []
    steps = [("read_file", {"path": "a.md"}), ("write_file", {"path": "r.md", "text": "42"}),
             ("finish", {"answer": "42"})]
    stand_in(relay, planner(steps), people=lambda item: asked.append(item) or "yes", stop=stop)
    try:
        backend = RelayBackend({"dir": str(tmp_path / "relay"), "reply_seconds": 20})
        confirm, ask = person(relay, timeout=20)
        s = Session(backend, Ledger(tmp_path / "l.jsonl"), limits=Limits(check_every=99))
        res = Driver(s, Policy(tmp_path / "work", effects=("read", "write-local")), goal="g",
                     confirm=confirm, ask=ask).run()
    finally:
        stop.set()
    assert (res.status, res.answer) == ("finished", "42")
    assert asked and asked[0]["kind"] == "confirm" and "sha256" in asked[0]["text"]
    assert (tmp_path / "work" / "_copuppet_out" / "r.md").read_text(encoding="utf-8") == "42"
    items = sorted((tmp_path / "relay").glob("*-copilot.q.json"))
    first = json.loads(items[0].read_text(encoding="utf-8"))
    assert first["chat_turn"] == 1 and "NEW chat" in render(first)


def test_cli_next_and_answer(tmp_path):
    relay = Relay(tmp_path)
    qid = relay.post("copilot", "hello?", chat_id=1, chat_turn=1)
    env = {"PYTHONPATH": "src"}
    import os
    env = {**os.environ, **env}
    nxt = subprocess.run([sys.executable, "-m", "copuppet.cli", "relay", "next", "--dir", str(tmp_path), "--wait", "5"],
                         capture_output=True, text=True, env=env)
    assert nxt.returncode == 0 and f"id {qid}" in nxt.stdout and "hello?" in nxt.stdout
    ans = subprocess.run([sys.executable, "-m", "copuppet.cli", "relay", "answer", "--dir", str(tmp_path), "--id", qid],
                         input="hi there", capture_output=True, text=True, env=env)
    assert ans.returncode == 0 and relay.wait(qid, "copilot", 1) == "hi there"
    relay.end("finished")
    done = subprocess.run([sys.executable, "-m", "copuppet.cli", "relay", "next", "--dir", str(tmp_path), "--wait", "5"],
                          capture_output=True, text=True, env=env)
    assert done.returncode == 3 and "END" in done.stdout


def test_answering_twice_is_refused(tmp_path):
    import pytest
    from copuppet.backend import BackendError
    relay = Relay(tmp_path)
    qid = relay.post("person", "ok?", kind="confirm")
    relay.answer(qid, "yes")
    with pytest.raises(BackendError, match="already answered"):
        relay.answer(qid, "no")
    assert re.fullmatch(r"\d{4}", qid)
