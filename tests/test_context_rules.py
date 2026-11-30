"""Context management rules (docs/model.md, Context management; docs/model-rules.yaml) on the fake backend."""
import re
import pytest
from test_driver import planner
from test_protocol_and_session import copilot

from copuppet.backend import BackendError, Reply
from copuppet.driver import Driver
from copuppet.fake import FakeBackend
from copuppet.ledger import Ledger
from copuppet.policy import Policy
from copuppet.session import Limits, Session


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


# ---------- CM-16: head and tail ----------
@pytest.mark.model("CM-16")
def test_an_oversized_observation_keeps_head_and_tail_and_says_how_to_page():
    from copuppet.driver import OBSERVATION_CAP, size_observation
    text = "\n".join(f"{i}: row {i}" for i in range(1, 5001))
    out = size_observation(text, OBSERVATION_CAP)
    assert len(out) <= OBSERVATION_CAP + 200
    assert out.startswith("1: row 1\n") and out.rstrip().endswith("5000: row 5000")
    m = re.search(r"lines (\d+) to (\d+) of this result omitted", out)
    assert m and "start_line" in out
    first, last = int(m.group(1)), int(m.group(2))
    assert f"{first - 1}: row" in out and f"{last + 1}: row" in out and f"\n{first + 1}: row {first + 1}\n" not in out
    assert size_observation("short", OBSERVATION_CAP) == "short"


# ---------- CM-14: never the same change twice ----------
@pytest.mark.model("CM-14")
def test_an_identical_change_is_refused_also_after_a_restart(tmp_path_factory):
    root = tmp_path_factory.mktemp("r")
    led_path = tmp_path_factory.mktemp("l") / "l.jsonl"
    write = ("write_file", {"path": "r.md", "text": "42"})
    f = planner([write, write, ("finish", {"answer": "x"})])
    s = Session(FakeBackend([f] * 30), Ledger(led_path), limits=Limits(check_every=99))
    res = Driver(s, Policy(root, effects=("read", "write-local")), goal="g", confirm=lambda m: True).run()
    led = Ledger(led_path)
    assert res.status == "finished" and [e["data"]["of"] for e in led.read() if e["kind"] == "duplicate"] == ["s1"]
    assert "identical to step s1" in f.prompts[2]
    # a resumed run on the same ledger knows the change was made
    f2 = planner([write, ("finish", {"answer": "y"})])
    s2 = Session(FakeBackend([f2] * 30), Ledger(led_path), limits=Limits(check_every=99))
    d2 = Driver(s2, Policy(root, effects=("read", "write-local")), goal="g", confirm=lambda m: True)
    d2.run()                                   # stops on I2 (step ids restart; resuming is #7) ...
    assert list(d2.changes.values()) == ["s1"]   # ... but the change made earlier is known from the ledger


# ---------- CM-7: rot signals rotate before the next step ----------
@pytest.mark.model("CM-7")
def test_the_same_action_twice_rotates_the_chat(tmp_path_factory):
    root = tmp_path_factory.mktemp("r")
    (root / "a.md").write_text("alpha\n", encoding="utf-8")
    read = ("read_file", {"path": "a.md"})
    f = planner([read, read, ("finish", {"answer": "x"})])
    fb = FakeBackend([f] * 30)
    s = Session(fb, Ledger(tmp_path_factory.mktemp("l") / "l.jsonl"), limits=Limits(check_every=99))
    assert Driver(s, Policy(root), goal="g").run().status == "finished"
    assert s.rotations == 1 and fb.chats == 2


@pytest.mark.model("CM-7")
def test_two_protocol_rejects_within_six_steps_rotate_the_chat(tmp_path_factory):
    root = tmp_path_factory.mktemp("r")
    (root / "a.md").write_text("alpha\n", encoding="utf-8")
    f = planner([("list_dir", {"path": "."}), "BROKEN", ("read_file", {"path": "a.md"}), "BROKEN",
                 ("finish", {"answer": "x"})])
    fb = FakeBackend([f] * 30)
    s = Session(fb, Ledger(tmp_path_factory.mktemp("l") / "l.jsonl"), limits=Limits(check_every=99))
    res = Driver(s, Policy(root), goal="g").run()
    assert res.status == "finished" and s.rotations == 1
