import json

import pytest

from copuppet.backend import BackendError
from copuppet.fake import FakeBackend
from copuppet.ledger import Ledger, LedgerError


def test_ledger_chain_verifies_and_detects_tampering(tmp_path):
    led = Ledger(tmp_path / "run.jsonl")
    led.append("start", goal="g")
    led.prompt(1, "hello")
    led.append("result", step_id="s1", ok=True)
    assert led.verify() == 3
    lines = (tmp_path / "run.jsonl").read_text(encoding="utf-8").splitlines()
    e = json.loads(lines[1])
    e["data"]["chars"] = 999                                  # edit one entry
    lines[1] = json.dumps(e)
    (tmp_path / "run.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    with pytest.raises(LedgerError, match="entry 2"):
        Ledger(tmp_path / "run.jsonl").verify()


def test_ledger_resumes_the_chain_after_reopen(tmp_path):
    Ledger(tmp_path / "r.jsonl").append("a")
    led = Ledger(tmp_path / "r.jsonl")
    led.append("b")
    assert led.verify() == 2


def test_prompt_text_kept_only_when_allowed(tmp_path):
    a = Ledger(tmp_path / "a.jsonl").prompt(1, "secret plan")
    b = Ledger(tmp_path / "b.jsonl", keep_text=True).prompt(1, "secret plan")
    assert "text" not in a["data"] and a["data"]["chars"] == 11 and b["data"]["text"] == "secret plan"


def test_executed_supports_at_most_once(tmp_path):
    led = Ledger(tmp_path / "x.jsonl")
    led.append("intent", step_id="s1")
    assert not led.executed("s1")
    led.append("result", step_id="s1")
    assert led.executed("s1")


def test_fake_backend_enforces_the_same_preconditions():
    fb = FakeBackend(["one", "```json\n{\"a\": 1}\n```"])
    chat = fb.new_chat()
    assert fb.send(chat, "p1").text == "one"
    r = fb.send(chat, "p2")
    assert r.code_blocks == ['{"a": 1}\n'] and fb.probe().reply_count == 2
    fb.model_label = "Other"
    with pytest.raises(BackendError, match="model changed"):
        fb.send(chat, "p3")
    fb.model_label, fb.temporary = "Auto", False
    with pytest.raises(BackendError, match="temporary"):
        fb.new_chat()
