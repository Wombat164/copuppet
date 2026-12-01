"""Invariant gaps found by the conformance gate (#69): I2 in the driver, I3 order, I4 across chats, I8/I10/I11 binding
decisions, I12 no retry."""
import re

import pytest
from test_driver import planner
from test_protocol_and_session import copilot

from copuppet.backend import Reply
from copuppet.backends.edge_common import bind_verdict, join_blocks, may_resubmit
from copuppet.driver import Driver
from copuppet.fake import FakeBackend
from copuppet.ledger import Ledger, text_hash
from copuppet.policy import Policy
from copuppet.session import Limits, Session, SessionStop

CANARY = re.compile(r"CANARY-[0-9A-F]+")


def counts(**kw):
    b = {"fresh": 1, "before_anchor": 0, "anchored": True, "users_new": 1, "copies": 0, "virtualised": 0}
    b.update(kw)
    return b


# ---------- I2: the driver never re-executes a step the ledger holds ----------
@pytest.mark.model("I2")
def test_the_driver_stops_on_a_step_already_in_the_ledger(tmp_path):
    root = tmp_path / "w"
    root.mkdir()
    (root / "a.md").write_text("alpha\n", encoding="utf-8")
    led = Ledger(tmp_path / "l.jsonl")
    led.append("intent", step_id="s1", action="read_file", effect="read")      # a crashed earlier run
    f = planner([("read_file", {"path": "a.md"}), ("finish", {"answer": "x"})])
    s = Session(FakeBackend([f] * 20), led, limits=Limits(check_every=99))
    res = Driver(s, Policy(root), goal="g").run()
    assert res.status == "stopped" and "already executed" in res.reason
    assert [e for e in led.read() if e["kind"] == "intent"] == [e for e in led.read() if e["kind"] == "intent"][:1]


# ---------- I3: the prompt is in the ledger before the backend sees it ----------
class LoggingCheck(FakeBackend):
    def __init__(self, ledger, *a, **kw):
        super().__init__(*a, **kw)
        self.ledger, self.unlogged = ledger, []

    def send(self, chat, prompt, *, timeout=None):
        prompts = [e for e in self.ledger.read() if e["kind"] == "prompt"]
        if not prompts or prompts[-1]["data"]["sha"] != text_hash(prompt):
            self.unlogged.append(prompt[:40])
        return super().send(chat, prompt, timeout=timeout)


@pytest.mark.model("I3")
def test_every_prompt_is_logged_before_it_is_sent(tmp_path):
    led = Ledger(tmp_path / "s.jsonl")
    fb = LoggingCheck(led, [copilot({})] * 30)
    s = Session(fb, led, limits=Limits(check_every=1, max_turns=4, margin_turns=0))
    for i in range(5):
        s.turn(f"w{i}")
    assert fb.sent and not fb.unlogged


# ---------- I4: no canary of an earlier chat reaches a later chat ----------
@pytest.mark.model("I4")
def test_no_canary_from_an_earlier_chat_appears_in_a_later_one(tmp_path):
    fb = FakeBackend([copilot({})] * 60)
    s = Session(fb, Ledger(tmp_path / "s.jsonl"), limits=Limits(max_turns=4, margin_turns=0, check_every=1),
                brief=lambda: "BRIEF: goal G")
    for i in range(10):
        s.turn(f"w{i}")
    chats = sorted({c for c, _ in fb.sent})
    assert len(chats) >= 2
    seen: dict[str, int] = {}
    for chat, prompt in fb.sent:
        for tok in CANARY.findall(prompt):
            assert seen.setdefault(tok, chat) == chat, f"{tok} from chat {seen[tok]} was sent in chat {chat}"


# ---------- I8 and I11: binding decisions ----------
@pytest.mark.model("I8", "I11")
def test_one_new_node_after_this_turns_message_is_bound():
    bound, notes = bind_verdict(counts())
    assert bound and notes == []


@pytest.mark.model("I8")
def test_several_new_nodes_are_one_answer_joined_in_page_order():
    bound, notes = bind_verdict(counts(fresh=2))
    assert bound and any("joined in page order" in n for n in notes)
    assert join_blocks(["first", "", "second", "first"]) == "first\n\nsecond"


@pytest.mark.model("I8", "I11")
@pytest.mark.parametrize("kw,why", [
    ({"fresh": 0}, "no new reply"),
    ({"before_anchor": 1}, "before this turn's message"),
    ({"anchored": False}, "cannot be anchored"),
    ({"users_new": 2}, "2 new user messages"),
])
def test_anything_else_is_unbound_and_says_why(kw, why):
    bound, notes = bind_verdict(counts(**kw))
    assert not bound and any(why in n for n in notes)


# ---------- I10: resubmit only with proof that nothing was sent ----------
@pytest.mark.model("I10")
@pytest.mark.parametrize("attempt,users_new,replies,ok", [
    (1, 0, 0, True),          # proof: no new user message, no new reply
    (1, 1, 0, False),         # the message was sent: never resubmit
    (1, 0, 1, False),         # a reply started
    (1, None, 0, False),      # user messages cannot be seen: no proof
    (2, 0, 0, False),         # once only
])
def test_resubmit_needs_proof_that_nothing_was_sent(attempt, users_new, replies, ok):
    assert may_resubmit(attempt, users_new, replies) is ok


# ---------- I12: a challenge marker stops; nothing is resent, no other chat or display is tried ----------
@pytest.mark.model("I12")
def test_a_challenge_marker_stops_without_any_retry(tmp_path):
    store = {}
    fb = FakeBackend([copilot(store)] * 20)
    s = Session(fb, Ledger(tmp_path / "s.jsonl"), limits=Limits(check_every=99))
    s.turn("w0")
    sent, chats = len(fb.sent), fb.chats
    from copuppet.backend import Reply
    fb.script.insert(0, Reply(text="please verify", backend="fake", complete=True, seconds=0.0,
                              model_label=fb.model_label, markers=["challenge_marker"]))   # it appears in the reply
    with pytest.raises(SessionStop, match="I12"):
        s.turn("w1")
    assert len(fb.sent) == sent + 1 and fb.chats == chats          # the one turn, no resend, no new chat
    fb.markers = ["challenge_marker"]                              # the page keeps showing it
    from copuppet.backend import BackendError
    with pytest.raises(BackendError, match="I12"):
        s.turn("w2")                                               # and nothing more is sent
    assert len(fb.sent) == sent + 1


def test_reply_type_still_carries_markers():
    assert Reply(text="x", backend="fake", complete=True, seconds=0, markers=["challenge_marker"]).markers
