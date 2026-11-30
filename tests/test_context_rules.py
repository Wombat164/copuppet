"""Context management rules (docs/model.md, Context management; docs/model-rules.yaml) on the fake backend."""
import pytest

from copuppet.backend import BackendError, Reply
from copuppet.driver import Driver
from copuppet.fake import FakeBackend
from copuppet.ledger import Ledger
from copuppet.policy import Policy
from copuppet.session import Limits, Session
from test_driver import planner
from test_protocol_and_session import copilot


def _session(tmp_path, **limits):
    store = {}
    fb = FakeBackend([copilot(store)] * 40)
    s = Session(fb, Ledger(tmp_path / "s.jsonl"), limits=Limits(check_every=99, **limits))
    s.turn("w0")
    return s, fb


@pytest.mark.model("CM-2")
def test_counted_characters_past_the_safety_share_trigger_a_rotation(tmp_path):
    s, _ = _session(tmp_path, recall_chars=100_000)
    s.chat.chars = 49_999
    assert s._trigger() == ""
    s.chat.chars = 50_000                       # recall_chars * char_safety
    assert s._trigger().startswith("chars")


@pytest.mark.model("CM-2")
def test_a_limit_notice_triggers_a_rotation(tmp_path):
    s, _ = _session(tmp_path)
    r = Reply(text="x", backend="fake", complete=True, seconds=0, markers=["limit_marker"])
    assert s._trigger(r) == "limit marker"


@pytest.mark.model("CM-3")
def test_the_turn_cap_less_the_margin_triggers_a_rotation(tmp_path):
    s, _ = _session(tmp_path, max_turns=10, margin_turns=3)
    s.chat.turns = 6
    assert s._trigger() == ""
    s.chat.turns = 7
    assert s._trigger().startswith("turns")


@pytest.mark.model("CM-4")
def test_latency_over_the_factor_twice_in_a_row_triggers_a_rotation(tmp_path):
    s, _ = _session(tmp_path)
    for _ in range(3):
        s._track_latency("work", 1.0)           # baseline (median of the first three)
    s._track_latency("work", 5.0)               # one slow turn is not enough
    assert s._trigger() == ""
    s._track_latency("work", 4.0)               # 4.0 is not above 4 x 1.0: the streak resets
    s._track_latency("work", 4.5)
    assert s._trigger() == ""
    s._track_latency("work", 4.5)
    assert s._trigger().startswith("first-token latency")


@pytest.mark.model("CM-17")
def test_every_step_prompt_restates_the_catalog_and_the_format(tmp_path_factory):
    root = tmp_path_factory.mktemp("r")
    (root / "a.md").write_text("alpha\n", encoding="utf-8")
    f = planner([("list_dir", {"path": "."}), ("read_file", {"path": "a.md"}), ("finish", {"answer": "x"})])
    s = Session(FakeBackend([f] * 20), Ledger(tmp_path_factory.mktemp("l") / "l.jsonl"), limits=Limits(check_every=99))
    assert Driver(s, Policy(root), goal="g").run().status == "finished"
    steps = [p for p in f.prompts if "Reply with exactly one JSON code block" in p]
    assert len(steps) >= 3
    assert all("read_file(" in p and "finish(" in p and '"nonce"' in p for p in steps)


@pytest.mark.model("I7")
def test_a_signed_out_backend_refuses_the_send(tmp_path):
    s, fb = _session(tmp_path)
    fb.signed_in = False
    with pytest.raises(BackendError, match="signed out"):
        s.turn("w1")
