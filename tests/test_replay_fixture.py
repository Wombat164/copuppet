"""Replay regression: a live relay run (fresh haiku stand-in per chat, early rotations) recorded as a fixture.

Any change to what the deterministic side sends (briefs, contract text, observations, canaries, rotation timing)
makes the replay diverge at an exact character; re-record deliberately when such a change is intended:
see tests/fixtures/pantry/README.md.
"""
import json
import shutil
from pathlib import Path

import pytest

from copuppet import tokens
from copuppet.driver import Driver
from copuppet.ledger import Ledger
from copuppet.policy import Policy
from copuppet.relay import ReplayBackend
from copuppet.session import Limits, Session

FIX = Path(__file__).parent / "fixtures" / "pantry"


@pytest.mark.skipif(not (FIX / "run" / "run.json").exists(), reason="fixture not recorded")
def test_pantry_run_replays_exactly(tmp_path):
    meta = json.loads((FIX / "recorded.json").read_text(encoding="utf-8"))
    work = tmp_path / "work"
    shutil.copytree(FIX / "work", work)
    rb = ReplayBackend(FIX / "run")
    confirm, ask = rb.person()
    try:
        s = Session(rb, Ledger(tmp_path / "l.jsonl"),
                    limits=Limits(max_turns=meta["max_chat_turns"], margin_turns=0))
        res = Driver(s, Policy(work, effects=("read", "write-local")), goal=meta["goal"],
                     max_steps=meta["max_steps"], confirm=confirm, ask=ask).run()
    finally:
        tokens.seed(None)
    assert (res.status, res.steps) == (meta["status"], meta["steps"])
    assert res.answer == meta["answer"]
    assert s.rotations == meta["rotations"]
    for rel, text in meta["written"].items():
        assert (work / "_copuppet_out" / rel).read_text(encoding="utf-8") == text
    assert not rb.items and not rb.people                    # every recorded answer was used
