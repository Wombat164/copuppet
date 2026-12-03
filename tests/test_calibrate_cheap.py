"""Calibration that spares Copilot's daily allowance (2026-12-03): provisional limits from the first sample (the
minimum minus 10%), one run per day by default, earlier bounds confirmed with two prompts, recall fillers at 80% of
the prompt cap and recall stopped once it passes RECALL_TARGET."""
import pytest

import copuppet.calibrate as C
from copuppet.calibrate import Calibrator, Result, known_limits, save, until_calibrated
from copuppet.fake import FakeBackend
from test_calibrate import copilot


@pytest.fixture
def store(tmp_path, monkeypatch):
    s = tmp_path / "limits.yaml"
    monkeypatch.setattr(C, "STORE", s)
    return s


def capped(limit):
    inner = copilot()

    def f(prompt, turn):
        return "Sorry, that message is too long." if len(prompt) > limit else inner(prompt, turn)
    return f


@pytest.mark.model("CM-99")
def test_limits_are_provisional_from_the_first_sample_and_adopted_at_three(store):
    key = {"skin": "t", "model_label": "Auto", "display": "headless", "date": "2026-12-03"}
    assert known_limits("t") is None
    save(Result(key=key, max_prompt_chars=100_000, recall_chars_passed=300_000), store)
    lim = known_limits("t")
    assert lim.provisional and lim.max_prompt_chars == int(int(100_000 * 0.9) * 0.9)
    assert lim.recall_chars == 270_000 and known_limits("t", provisional=False) is None
    for _ in range(2):
        save(Result(key=key, max_prompt_chars=100_000, recall_chars_passed=300_000), store)
    lim = known_limits("t")
    assert not lim.provisional and lim.max_prompt_chars == 90_000 and lim.recall_chars == 300_000


@pytest.mark.model("CM-99")
def test_recall_stops_once_it_passes_the_target_with_big_fillers(store):
    lines = []
    res = Calibrator(FakeBackend([copilot()] * 50), log=lines.append, skin_name="t", pace=(0, 0),
                     known_cap=100_000, recall_target=150_000).run()
    assert res.recall_chars_passed >= 150_000 and res.prompts <= 8
    assert any("filler turns of 80000 characters" in m for m in lines)
    assert any("enough" in m for m in lines)


@pytest.mark.model("CM-99")
def test_earlier_bounds_are_confirmed_with_two_prompts(store):
    key = {"skin": "t", "model_label": "Auto", "display": "", "date": "2026-12-02"}
    save(Result(key=key, max_prompt_chars=60_000, max_prompt_note="between 60000 (answered) and 66000 "
                "(not answered)", recall_chars_passed=200_000), store)
    assert C.prior_bounds("t") == (60_000, 66_000)
    sizes = []
    inner = capped(64_000)

    def watch(prompt, turn):
        sizes.append(len(prompt))
        return inner(prompt, turn)
    res = Calibrator(FakeBackend([watch] * 50), log=lambda m: None, skin_name="t", pace=(0, 0),
                     prior=C.prior_bounds("t"), recall_target=10_000).run()
    assert 59_000 < sizes[0] <= 60_000 and 65_000 < sizes[1] <= 66_000      # under, then over: two prompts
    assert res.max_prompt_chars == sizes[0] and "confirmed" in res.max_prompt_note
    assert max(sizes[2:]) < 59_000                          # recall: no more cap probes


@pytest.mark.model("CM-99")
def test_one_run_by_default_and_the_day_is_remembered(store):
    runs = until_calibrated(FakeBackend([copilot()] * 400), done=lambda: False, skin_name="t", log=lambda m: None,
                            pace=(0, 0), filler_chars=6000, max_probe=64000)
    assert len(runs) == 1 and C.ran_today("t") and known_limits("t").provisional


@pytest.mark.model("CM-99")
def test_a_session_runs_on_provisional_limits_and_the_ledger_says_so(store, tmp_path):
    from copuppet.runner import RunConfig, Runner
    key = {"skin": "t", "model_label": "fake-model", "display": "", "date": "2026-12-03"}
    save(Result(key=key, max_prompt_chars=50_000, recall_chars_passed=100_000), store)
    r = Runner.__new__(Runner)
    r.skin = type("S", (), {"name": "t", "backends": {}})()
    r._backend = None
    got = r._adopt("fake-model", "")
    assert got == {"max_prompt_chars": int(45_000 * 0.9), "recall_chars": 90_000, "provisional": True}
