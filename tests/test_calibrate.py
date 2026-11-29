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
    res = cal(copilot(forget_after_chars=60000), budget=60, filler_chars=6000, max_probe=128000)
    assert res.max_prompt_chars > 120000 and "lower bound" in res.max_prompt_note and not res.stopped
    assert res.recall_chars_failed and 40000 < res.recall_chars_passed <= 60000 < res.recall_chars_failed
    assert res.checks[-1]["passed"] is False


def test_prompt_cap_is_found_by_doubling_then_bisecting():
    cap = 50000

    def f(prompt, turn):
        if len(prompt) > cap:
            return "That message is too long."
        return copilot()(prompt, turn)
    res = cal(f, budget=60, max_probe=256000, precision=0.1)
    lo, hi = res.max_prompt_chars, cap
    assert lo <= hi and (hi - lo) / hi <= 0.15 and res.prompts < 15
    assert "between" in res.max_prompt_note


def test_recall_filler_follows_the_measured_cap():
    seen = []

    def f(prompt, turn):
        if prompt.startswith("File part") and not prompt.startswith("File part 0"):
            seen.append(len(prompt))
        return copilot()(prompt, turn)
    cal(f, budget=14, max_probe=40000)
    assert seen and 20000 <= max(seen) <= 26000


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
        save(Result(key=key, max_prompt_chars=mp, recall_chars_passed=rc), store)  # current method
    assert measured(key, store) == {"max_prompt_chars": 20000, "recall_chars": 28000}
    assert measured({**key, "model_label": "Other"}, store) == {}


def test_a_submit_that_never_starts_counts_as_unanswered():
    from copuppet.backend import BackendError

    class Refusing(FakeBackend):
        def send(self, chat, prompt, **kw):
            if len(prompt) > 100000:
                raise BackendError("no answer started after submitting; next: re-run tools/discover_edge.py --probe")
            return super().send(chat, prompt, **kw)
    res = Calibrator(Refusing([copilot()] * 200), log=lambda m: None, skin_name="t", pace=(0, 0), budget=40).run()
    assert 64000 <= res.max_prompt_chars <= 100000 and not res.stopped.startswith("backend")
