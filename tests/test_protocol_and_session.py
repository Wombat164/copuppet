"""Invariants on the fake backend: I1 (protocol gate), I3 (prompt logged first), I4 (canaries single-use),
rotation triggers, hand-over, model change (I9)."""
import json

import pytest

from copuppet.backend import BackendError, Reply
from copuppet.fake import FakeBackend
from copuppet.ledger import Ledger
from copuppet.protocol import ProtocolError, contract_text, new_nonce, parse_action, validate_catalog
from copuppet.session import Limits, Session

CATALOG = {
    "read_file": {"args": {"path": "str"}, "required": ["path"], "effect": "read"},
    "finish": {"args": {"answer": "str"}, "required": ["answer"], "effect": "read"},
}


def reply(blocks, complete=True, text="x"):
    return Reply(text=text, backend="fake", complete=complete, seconds=0, code_blocks=blocks)


def block(nonce, action="read_file", args=None, step_id="s1"):
    return json.dumps({"nonce": nonce, "step_id": step_id, "action": action, "args": args if args is not None else {"path": "a.txt"}})


# ---------- I1: the protocol gate ----------
def test_valid_action_parses():
    n = new_nonce()
    a = parse_action(reply([block(n)]), n, CATALOG)
    assert (a.name, a.args, a.step_id, a.effect) == ("read_file", {"path": "a.txt"}, "s1", "read")


@pytest.mark.parametrize("make,rule", [
    (lambda n: reply([block(n)], complete=False), "reply-incomplete"),
    (lambda n: reply([]), "one-code-block"),
    (lambda n: reply([block(n), block(n)]), "one-code-block"),
    (lambda n: reply(["{not json"]), "strict-json"),
    (lambda n: reply(["[1, 2]"]), "json-object"),
    (lambda n: reply([block("other")]), "nonce"),
    (lambda n: reply([block(n, action="rm_rf")]), "known-action"),
    (lambda n: reply([block(n, args={"path": "a", "x": 1})]), "known-args"),
    (lambda n: reply([block(n, args={})]), "required-args"),
    (lambda n: reply([block(n, args={"path": 3})]), "arg-type"),
    (lambda n: reply([block(n, step_id="")]), "step-id"),
])
def test_every_broken_rule_is_named(make, rule):
    n = new_nonce()
    with pytest.raises(ProtocolError) as e:
        parse_action(make(n), n, CATALOG)
    assert e.value.rule == rule


def test_contract_text_comes_from_the_catalog():
    validate_catalog(CATALOG)
    t = contract_text("abcd", CATALOG)
    assert '"nonce": "abcd"' in t and "read_file(path: str)" in t and "finish(answer: str)" in t
    with pytest.raises(ValueError):
        validate_catalog({"x": {"effect": "nuke"}})


# ---------- session lifecycle ----------
def echo_canary(prompt, turn):
    return "OK"


def recaller(store):
    """Fake Copilot: remembers labelled codes it is told, answers 'What is reference code Cn?' with that code."""
    import re
    def f(prompt, turn):
        m = re.search(r"reference code (C\d+)[^:]*: (CANARY-[0-9A-F]+)", prompt)
        if m:
            store[m.group(1)] = m.group(2)
            return "OK"
        q = re.search(r"What is reference code (C\d+)\?", prompt)
        if q:
            return store.get(q.group(1), "?")
        return f"answer {turn}"
    return f


def test_prompt_is_logged_before_send_and_chain_holds(tmp_path):
    led = Ledger(tmp_path / "s.jsonl")
    fb = FakeBackend([echo_canary, "a1"])
    s = Session(fb, led, limits=Limits(check_every=99))
    s.turn("work one")
    kinds = [e["kind"] for e in led.read()]
    assert kinds[:5] == ["chat", "prompt", "reply", "prompt", "reply"] and led.verify() == len(kinds)


def test_rotation_on_turn_cap_opens_a_new_chat_with_the_brief(tmp_path):
    led = Ledger(tmp_path / "s.jsonl")
    store = {}
    fb = FakeBackend([recaller(store)] * 40)
    s = Session(fb, led, limits=Limits(max_turns=6, margin_turns=1, check_every=99), brief=lambda: "BRIEF: goal G")
    for i in range(8):
        s.turn(f"w{i}")
    assert fb.chats >= 2 and s.rotations >= 1
    briefs = [p for _, p in fb.sent if p.startswith("BRIEF")]
    assert len(briefs) == fb.chats                                   # every chat starts with the hand-over brief
    assert any(e["kind"] == "rotate" for e in led.read())


def test_failed_canary_rotates_and_canaries_are_single_use(tmp_path):
    led = Ledger(tmp_path / "s.jsonl")
    fb = FakeBackend([lambda p, t: "OK" if "Reply OK" in p else ("WRONG" if "What is reference" in p else "a")] * 30)
    s = Session(fb, led, limits=Limits(check_every=2))
    s.turn("w1")
    s.turn("w2")                                                     # check fires, canary not recalled -> rotate
    assert s.rotations == 1 and any(e["kind"] == "trigger" and e["data"]["reason"] == "canary not recalled"
                                    for e in led.read())
    asked = s._asked
    later = [p for _, p in fb.sent[-3:]]
    assert asked and not any(tok in p for tok in asked for p in later)   # I4


def test_model_change_rotates(tmp_path):
    led = Ledger(tmp_path / "s.jsonl")
    fb = FakeBackend([echo_canary, Reply(text="a", backend="fake", complete=True, seconds=0, model_label="New"),
                      echo_canary, "b"])
    s = Session(fb, led, limits=Limits(check_every=99))
    s.turn("w1")
    assert s.rotations == 1 and "model label changed" in [e["data"].get("reason") for e in led.read()
                                                          if e["kind"] == "trigger"]


def test_backend_refusal_stops_instead_of_continuing(tmp_path):
    fb = FakeBackend([echo_canary, "a"])
    s = Session(fb, Ledger(tmp_path / "s.jsonl"))
    fb.temporary = False
    with pytest.raises(BackendError, match="temporary"):
        s.turn("w1")


def test_rotation_limit_stops(tmp_path):
    fb = FakeBackend([lambda p, t: "OK"] * 50)
    s = Session(fb, Ledger(tmp_path / "s.jsonl"), limits=Limits(max_turns=2, margin_turns=0, max_rotations=2,
                                                               check_every=99))
    with pytest.raises(BackendError, match="rotation limit"):
        for i in range(10):
            s.turn(f"w{i}")


def test_a_later_canary_is_asked_by_its_own_label(tmp_path):
    """Live finding: asking for 'the code at the start' after a mid-chat plant made a correct answer look wrong."""
    store = {}
    fb = FakeBackend([recaller(store)] * 40)
    s = Session(fb, Ledger(tmp_path / "s.jsonl"), limits=Limits(check_every=2))
    for i in range(6):                                   # two recall checks: C1, then the mid-chat C2
        s.turn(f"w{i}")
    assert s.rotations == 0 and len(s._asked) >= 2
