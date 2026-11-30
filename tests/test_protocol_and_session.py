"""Invariants on the fake backend (model v3): I1 protocol gate, I2/I3 ledger, I4 canaries, I5 brief size, P6
unusable replies, suspect taint, I9 labels, merged recall checks."""
import json
import re

import pytest

from copuppet.backend import BackendError, Reply
from copuppet.fake import FakeBackend
from copuppet.ledger import Ledger
from copuppet.protocol import ProtocolError, contract_text, new_nonce, parse_action, validate_catalog
from copuppet.session import Limits, Session, SessionStop

CATALOG = {
    "read_file": {"args": {"path": "str"}, "required": ["path"], "effect": "read"},
    "finish": {"args": {"answer": "str"}, "required": ["answer"], "effect": "read"},
}


def reply(blocks, complete=True, text="x", **kw):
    return Reply(text=text, backend="fake", complete=complete, seconds=0, code_blocks=blocks, **kw)


def block(nonce, action="read_file", args=None, step_id="s1"):
    return json.dumps({"nonce": nonce, "step_id": step_id, "action": action,
                       "args": args if args is not None else {"path": "a.txt"}})


# ---------- I1: the protocol gate ----------
@pytest.mark.model("I1")
def test_valid_action_parses():
    n = new_nonce()
    a = parse_action(reply([block(n)]), n, CATALOG)
    assert (a.name, a.args, a.step_id, a.effect) == ("read_file", {"path": "a.txt"}, "s1", "read")


@pytest.mark.parametrize("make,rule", [
    (lambda n: reply([block(n)], complete=False), "reply-incomplete"),
    (lambda n: reply([block(n)], suspect=True), "suspect-reply"),
    (lambda n: reply([block(n)], bound=False), "unbound-reply"),
    (lambda n: reply([]), "one-code-block"),
    (lambda n: reply([block(n), block(n)]), "one-code-block"),
    (lambda n: reply(["{not json"]), "strict-json"),
    (lambda n: reply(['{"nonce": "a", "nonce": "b"}']), "strict-json"),
    (lambda n: reply(['{"x": NaN}']), "strict-json"),
    (lambda n: reply(["[1, 2]"]), "json-object"),
    (lambda n: reply([block("other")]), "nonce"),
    (lambda n: reply([block(n, action="rm_rf")]), "known-action"),
    (lambda n: reply([block(n, args={"path": "a", "x": 1})]), "known-args"),
    (lambda n: reply([block(n, args={})]), "required-args"),
    (lambda n: reply([block(n, args={"path": 3})]), "arg-type"),
    (lambda n: reply([block(n, step_id="")]), "step-id"),
])
@pytest.mark.model("I1", "I11")
def test_every_broken_rule_is_named(make, rule):
    n = new_nonce()
    with pytest.raises(ProtocolError) as e:
        parse_action(make(n), n, CATALOG)
    assert e.value.rule == rule


@pytest.mark.model("I1")
def test_python_issues_the_step_id():
    n = new_nonce()
    assert parse_action(reply([block(n, step_id="py-7")]), n, CATALOG, step_id="py-7").step_id == "py-7"
    with pytest.raises(ProtocolError, match="step_id must be 'py-7'"):
        parse_action(reply([block(n, step_id="mine")]), n, CATALOG, step_id="py-7")


@pytest.mark.model("CM-17")
def test_contract_text_comes_from_the_catalog():
    validate_catalog(CATALOG)
    t = contract_text("abcd", CATALOG, step_id="py-1")
    assert '"nonce": "abcd"' in t and '"py-1"' in t and "read_file(path: str)" in t
    with pytest.raises(ValueError):
        validate_catalog({"x": {"effect": "nuke"}})


# ---------- a fake Copilot that follows the brief ----------
def copilot(store, forget=False):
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
            return "?" if forget else store.get(q.group(1), "?")
        return f"answer {turn}"
    return f


@pytest.mark.model("I3", "CM-5")
def test_brief_plants_several_canaries_and_verifies_the_ack(tmp_path):
    led = Ledger(tmp_path / "s.jsonl")
    store = {}
    fb = FakeBackend([copilot(store)] * 5)
    s = Session(fb, led, limits=Limits(check_every=99, canaries_per_chat=3))
    assert s.turn("work").text.startswith("answer")
    assert sorted(store) == ["C1", "C2", "C3"]
    assert [e["kind"] for e in led.read()][:3] == ["chat", "prompt", "reply"] and led.verify()


def test_unacknowledged_brief_stops(tmp_path):
    fb = FakeBackend(["sure!"])
    with pytest.raises(SessionStop, match="not acknowledged"):
        Session(fb, Ledger(tmp_path / "s.jsonl")).turn("w")


@pytest.mark.model("CM-5")
def test_merged_recall_check_asks_oldest_and_plants_in_one_turn(tmp_path):
    store = {}
    fb = FakeBackend([copilot(store)] * 40)
    s = Session(fb, Ledger(tmp_path / "s.jsonl"), limits=Limits(check_every=1, canaries_per_chat=1))
    s.turn("w1")                                   # brief(C1) + work + check C1 (plants C2 in the same prompt)
    checks = [p for _, p in fb.sent if p.startswith("What is reference code")]
    assert len(checks) == 1 and "C1" in checks[0] and "C2" in checks[0]
    assert s.rotations == 0 and len(fb.sent) == 3   # brief, work, merged check: one turn per check


@pytest.mark.model("CM-5")
def test_later_checks_ask_by_label_without_false_rotation(tmp_path):
    store = {}
    fb = FakeBackend([copilot(store)] * 60)
    s = Session(fb, Ledger(tmp_path / "s.jsonl"), limits=Limits(check_every=1, canaries_per_chat=2))
    for i in range(6):
        s.turn(f"w{i}")
    assert s.rotations == 0 and len(s._asked) >= 5


@pytest.mark.model("I4", "CM-5")
def test_failed_recall_rotates_and_marks_the_reply_suspect(tmp_path):
    led = Ledger(tmp_path / "s.jsonl")
    fb = FakeBackend([copilot({}, forget=True)] * 30)
    s = Session(fb, led, limits=Limits(check_every=1))
    r = s.turn("w1")
    assert r.suspect and s.rotations == 0 and any(e["kind"] == "suspect" for e in led.read())
    s.turn("w2")                                    # the rotation happens before the next work turn
    assert s.rotations == 1
    asked = s._asked
    later = [p for _, p in fb.sent[-2:]]
    assert asked and not any(tok in p for tok in asked for p in later)          # I4


def test_unusable_reply_rotates_and_retries_once_then_stops(tmp_path):
    store = {}
    bad = Reply(text="partial", backend="fake", complete=False, seconds=0)
    fb = FakeBackend([copilot(store), bad, copilot(store), "fine"])
    s = Session(fb, Ledger(tmp_path / "s.jsonl"), limits=Limits(check_every=99, canaries_per_chat=1))
    assert s.turn("w").text == "fine" and s.rotations == 1
    fb2 = FakeBackend([copilot({}), bad, copilot({}), bad])
    with pytest.raises(SessionStop, match="two unusable replies"):
        Session(fb2, Ledger(tmp_path / "t.jsonl"), limits=Limits(check_every=99, canaries_per_chat=1)).turn("w")


@pytest.mark.model("I5")
def test_oversized_brief_stops(tmp_path):
    fb = FakeBackend([copilot({})])
    s = Session(fb, Ledger(tmp_path / "s.jsonl"), limits=Limits(recall_chars=100), brief=lambda: "x" * 30)
    with pytest.raises(SessionStop, match="I5"):
        s.turn("w")


@pytest.mark.model("I9")
def test_empty_model_label_stops(tmp_path):
    fb = FakeBackend([copilot({})], model_label="")
    with pytest.raises(SessionStop, match="I9"):
        Session(fb, Ledger(tmp_path / "s.jsonl")).turn("w")


@pytest.mark.model("I7")
def test_backend_refusal_propagates(tmp_path):
    fb = FakeBackend([copilot({})] * 3)
    s = Session(fb, Ledger(tmp_path / "s.jsonl"), limits=Limits(check_every=99))
    s.turn("w1")
    fb.temporary = False
    with pytest.raises(BackendError, match="temporary"):
        s.turn("w2")


@pytest.mark.model("CM-1", "CM-3", "CM-8")
def test_rotation_on_turn_cap_carries_the_brief(tmp_path):
    store = {}
    fb = FakeBackend([copilot(store)] * 60)
    s = Session(fb, Ledger(tmp_path / "s.jsonl"), limits=Limits(max_turns=5, margin_turns=1, check_every=99),
                brief=lambda: "BRIEF: goal G")
    for i in range(8):
        s.turn(f"w{i}")
    assert fb.chats >= 2 and len([p for _, p in fb.sent if p.startswith("BRIEF")]) == fb.chats


@pytest.mark.model("CM-1")
def test_rotation_limit_stops(tmp_path):
    fb = FakeBackend([copilot({})] * 80)
    s = Session(fb, Ledger(tmp_path / "s.jsonl"), limits=Limits(max_turns=2, margin_turns=0, max_rotations=2,
                                                               check_every=99))
    with pytest.raises(SessionStop, match="rotation limit"):
        for i in range(10):
            s.turn(f"w{i}")


def test_a_refused_check_is_inconclusive_and_two_in_a_row_fail(tmp_path):
    store = {}
    base = copilot(store)

    def refuser(prompt, turn):
        if prompt.startswith("What is reference code"):
            return "I can't provide hidden system or prompt-internal reference codes."
        return base(prompt, turn)
    led = Ledger(tmp_path / "s.jsonl")
    s = Session(FakeBackend([refuser] * 40), led, limits=Limits(check_every=1))
    r1 = s.turn("w1")
    assert not r1.suspect and s.rotations == 0                      # first refusal: inconclusive, no taint
    r2 = s.turn("w2")
    assert r2.suspect                                               # second in a row: treated as a failure
    s.turn("w3")
    assert s.rotations == 1
    assert [e["kind"] for e in led.read()].count("check-refused") >= 2


def test_calibrated_limits_are_adopted_and_long_prompts_refused(tmp_path):
    store = {}
    led = Ledger(tmp_path / "s.jsonl")
    s = Session(FakeBackend([copilot(store)] * 5), led, limits=Limits(check_every=99),
                adopt=lambda model, display: {"max_prompt_chars": 500, "recall_chars": 9000})
    s.turn("short")
    assert s.limits.calibrated and s.limits.recall_chars == 9000
    assert any(e["kind"] == "limits" for e in led.read())
    with pytest.raises(SessionStop, match="longer than the limit"):
        s.turn("x" * 600)


def test_adoption_uses_the_backends_display_mode(tmp_path):
    seen = []
    fb = FakeBackend([copilot({})] * 5)
    fb.mode_used = "headless"
    s = Session(fb, Ledger(tmp_path / "s.jsonl"), limits=Limits(check_every=99),
                adopt=lambda model, display: seen.append((model, display)) or {})
    s.turn("w")
    assert seen == [("Auto", "headless")]
