"""Calibration on the fake backend: budget, throttle stop, recall depth, the store (minimum of 3 samples)."""
import re

from copuppet.calibrate import Calibrator, Result, measured, save
from copuppet.fake import FakeBackend


def copilot(forget_after_chars=None, throttle_at=None):
    state = {"chars": 0, "codes": {}, "n": 0}

    def f(prompt, turn):
        state["n"] += 1
        if throttle_at and state["n"] >= throttle_at:
            return "You've sent too many messages. Please try again later."
        if "reference code C1 is" in prompt:                       # a new recall chat
            state["chars"], state["codes"] = 0, {}
        state["chars"] += len(prompt)
        for lab, tok in re.findall(r"reference code (C\d+) is (CANARY-[0-9A-F]+)", prompt):
            state["codes"][lab] = tok
        q = re.search(r"What is reference code (C\d+)\?", prompt)
        if q:
            if forget_after_chars and state["chars"] > forget_after_chars:
                return "I don't recall that code."
            return state["codes"].get(q.group(1), "?")
        tok = re.search(r"(?i)answer with only this token: ([A-Z]+-[0-9A-F]+)", prompt)
        return tok.group(1) if tok else "?"
    return f


def cal(script, **kw):
    kw.setdefault("pace", (0, 0))
    return Calibrator(FakeBackend([script] * 200), log=lambda m: None, skin_name="t", **kw).run()


def test_measures_prompt_length_and_recall_depth():
    res = cal(copilot(forget_after_chars=30000), budget=60, filler_chars=3000)
    assert 31000 < res.max_prompt_chars <= 32000 and not res.stopped
    assert res.recall_chars_failed and 20000 < res.recall_chars_passed <= 30000 < res.recall_chars_failed
    assert res.checks[-1]["passed"] is False


def test_budget_is_a_hard_cap():
    res = cal(copilot(), budget=10)
    assert res.prompts == 10 and "budget" in res.stopped


def test_throttle_text_stops_at_once():
    res = cal(copilot(throttle_at=3), budget=60)
    assert "throttle" in res.stopped and res.prompts == 3


def test_store_adopts_the_minimum_only_from_three_samples(tmp_path):
    store = tmp_path / "limits.yaml"
    key = {"skin": "t", "model_label": "Auto", "display": "headless", "date": "2026-11-29"}
    for i, (mp, rc) in enumerate([(32000, 30000), (20000, 28000), (32000, 35000)]):
        assert measured(key, store) == {} or i == 3
        save(Result(key=key, max_prompt_chars=mp, recall_chars_passed=rc), store)
    assert measured(key, store) == {"max_prompt_chars": 20000, "recall_chars": 28000}
    assert measured({**key, "model_label": "Other"}, store) == {}
