"""#154: the usage meter states what it measures. The chat fill is characters against the point where copuppet moves
to a fresh chat, marked as an estimate (Copilot counts tokens; RT18-16); today's turns and characters are counted on
this PC by real runs only."""
import json
import re

import pytest

import copuppet.skin
from copuppet.fake import FakeBackend
from copuppet.ledger import Ledger
from copuppet.session import Limits, Session, meter_line, usage_today


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(copuppet.skin, "HOME", tmp_path / "home")
    return tmp_path / "home"


def ack(prompt, turn):
    m = re.search(r"(?i)answer with only this token: ([A-Z]+-[0-9A-F]+)", prompt)
    return m.group(1) if m else "fine"


@pytest.mark.model("CM-103")
def test_the_meter_counts_this_chat_and_today_and_says_it_is_an_estimate(tmp_path, home):
    s = Session(FakeBackend([ack] * 20), Ledger(tmp_path / "l.jsonl"), limits=Limits(check_every=99,
                recall_chars=10_000), usage=True)
    s.turn("x" * 1000)
    m = s.meter()
    assert m["chat_room"] == 5000 and m["chat_turns"] >= 1 and 0 < m["fill"] <= 100
    assert m["today_turns"] >= 1 and m["today_chars"] >= 1000 and not m["calibrated"]
    line = meter_line(m, sent=1200, budget=400_000)
    assert "an estimate, uncalibrated limits" in line and "This run: 1,200 of 400,000" in line
    saved = json.loads((home / "usage.json").read_text(encoding="utf-8"))
    assert saved["turns"] == m["today_turns"]


@pytest.mark.model("CM-103")
def test_only_real_runs_count_and_a_new_day_starts_at_zero(tmp_path, home):
    s = Session(FakeBackend([ack] * 5), Ledger(tmp_path / "l.jsonl"), limits=Limits(check_every=99))
    s.turn("hello")
    assert not (home / "usage.json").exists()                    # a session not made by a runner counts nothing
    home.mkdir(parents=True, exist_ok=True)
    (home / "usage.json").write_text(json.dumps({"date": "2001-01-01", "turns": 99, "chars": 9}), encoding="utf-8")
    assert usage_today()["turns"] == 0


@pytest.mark.model("CM-103")
def test_chat_usage_command(tmp_path):
    from test_human_use import FakeRunner
    from copuppet.chat import run
    out = []
    feed = iter(["/usage", "/quit"])
    run(FakeRunner([]), out=out.append, read=lambda p: next(feed))
    assert any("No chat yet. Today from this PC: 0 turns" in x for x in out)
