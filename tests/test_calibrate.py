"""Calibration on the fake backend: budget, throttle stop, recall depth, the store (minimum of 3 samples)."""
import re

import pytest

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
    res = cal(copilot(), budget=10, recall_target=10 ** 9)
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
    from copuppet.backend import NotStarted

    class Refusing(FakeBackend):                         # #157: M365 pastes a 256k prompt and never sends it
        def send(self, chat, prompt, **kw):
            if len(prompt) > 100000:
                raise NotStarted("the message was not sent: it is still in Copilot's editor", sent=False)
            return super().send(chat, prompt, **kw)
    res = Calibrator(Refusing([copilot()] * 200), log=lambda m: None, skin_name="t", pace=(0, 0), budget=40).run()
    assert 64000 <= res.max_prompt_chars <= 100000 and not res.stopped.startswith("backend")
    assert res.recall_chars_passed or res.recall_chars_failed            # it went on to measure recall


def test_the_unanswered_decision_does_not_depend_on_the_wording():
    from copuppet.backend import BackendError

    class Broken(FakeBackend):
        def send(self, chat, prompt, **kw):
            if len(prompt) > 100000:
                raise BackendError("no answer started (old wording, but a different error)")
            return super().send(chat, prompt, **kw)
    res = Calibrator(Broken([copilot()] * 200), log=lambda m: None, skin_name="t", pace=(0, 0), budget=40).run()
    assert res.stopped.startswith("backend error")


def test_serve_says_which_measurements_are_missing_and_setup_asks_about_the_default(tmp_path, monkeypatch):
    import yaml

    import copuppet.calibrate as C
    import copuppet.skin
    from copuppet.provider import calibration_gap, known_limits
    from copuppet.setup import choose_default
    store = tmp_path / "calibration.yaml"
    monkeypatch.setattr(C, "STORE", store)
    store.write_text(yaml.safe_dump({"m365|Auto|headless": [{"method": C.METHOD, "max_prompt_chars": 127960}] * 3}),
                     encoding="utf-8")
    assert known_limits("m365") is None
    assert calibration_gap("m365") == "samples so far: longest prompt 3 of 3, recall 0 of 3"
    monkeypatch.setattr(copuppet.skin, "HOME", tmp_path / "home")
    monkeypatch.setattr(copuppet.skin, "CONFIG", tmp_path / "home" / "config.yaml")
    copuppet.skin.write_config({"skin": "C:/old"})
    said = choose_default("C:/new", ask=lambda q: "n")
    assert "default stays C:/old" in said and "config set skin C:/new" in said
    assert "made the default" in choose_default("C:/new", ask=lambda q: "")
    assert copuppet.skin.read_config()["skin"] == "C:/new"


# ---------- one command, not three ----------
def _store(tmp_path, monkeypatch):
    import copuppet.calibrate as C
    store = tmp_path / "limits.yaml"
    monkeypatch.setattr(C, "STORE", store)
    return store


def test_calibrate_repeats_until_the_limits_are_adopted_then_stops(tmp_path, monkeypatch):
    from copuppet.calibrate import until_calibrated
    from copuppet.provider import known_limits
    _store(tmp_path, monkeypatch)
    lines = []
    full = lambda: known_limits("t", provisional=False) is not None            # noqa: E731
    runs = until_calibrated(FakeBackend([copilot()] * 400), done=full, runs=3,
                            skin_name="t", log=lines.append, pace=(0, 0), filler_chars=6000, max_probe=64000)
    assert len(runs) == 3 and full()
    assert "calibration run 3 of up to 3" in lines
    again = until_calibrated(FakeBackend([copilot()] * 200), done=full, runs=3,
                             skin_name="t", log=lines.append, pace=(0, 0), filler_chars=6000, max_probe=64000)
    assert len(again) == 1                                    # already adopted: one fresh sample, no more


def test_calibrate_does_not_retry_after_a_throttle(tmp_path, monkeypatch):
    from copuppet.calibrate import until_calibrated
    _store(tmp_path, monkeypatch)
    runs = until_calibrated(FakeBackend([copilot(throttle_at=3)] * 200), done=lambda: False, skin_name="t",
                            log=lambda m: None, pace=(0, 0))
    assert len(runs) == 1 and "throttle" in runs[0].stopped


def test_serve_offers_to_calibrate_and_starts_when_the_person_says_yes(tmp_path, monkeypatch):
    import argparse
    from types import SimpleNamespace

    import copuppet.calibrate as C
    import copuppet.provider as P
    import copuppet.runner
    _store(tmp_path, monkeypatch)
    real = C.Calibrator
    monkeypatch.setattr(C, "Calibrator", lambda *a, **kw: real(*a, **{**kw, "pace": (0, 0), "filler_chars": 6000,
                                                                       "max_probe": 64000}))
    monkeypatch.setattr(P, "other_users", list)
    closed = []
    fake = SimpleNamespace(skin=SimpleNamespace(name="t", backends={}), backend=FakeBackend([copilot()] * 400),
                           close=lambda: closed.append(1))
    monkeypatch.setattr(copuppet.runner, "Runner", lambda cfg: fake)
    args = argparse.Namespace(skin=None, display=None, verbose=False, allow_kept_chats=False, keep_text=False)
    asked = []
    with pytest.raises(P.StartError, match="Next: .*calibrate, then start serve again"):
        P.prepare(args, ask=lambda q: asked.append(q) or False)
    assert "recall 0 of 3" in asked[0] and closed                 # declined: nothing sent, the browser closed
    stopped = []
    fake.backend.close = lambda: stopped.append(1)
    runner, limits, _ = P.prepare(args, ask=lambda q: True)
    assert runner is fake and limits.calibrated
    assert stopped                    # live: the browser is reopened by serve's own worker thread, not reused across threads
    _store(tmp_path / "empty", monkeypatch)
    with pytest.raises(P.StartError):                         # nobody to ask (no console): refuse, as before
        P.prepare(args, ask=None)


def test_an_unacknowledged_brief_is_retried_once_and_the_stop_names_the_reply():
    from copuppet.calibrate import has_token
    assert has_token("Sure: **ack\u2011ab12\u200b**", "ACK-AB12") and not has_token("ACK-AB13", "ACK-AB12")
    prose = copilot()

    def chatty(prompt, turn):                        # answers every brief with prose, everything else as asked
        return "Got it, I will remember those." if "To confirm" in prompt else prose(prompt, turn)
    res = cal(chatty, budget=60, max_probe=64000)
    assert "not acknowledged twice" in res.stopped and "Got it" in res.stopped
    briefs = {"n": 0}

    def second_time(prompt, turn):                   # prose once, then the token: the retry carries on
        if "To confirm" in prompt:
            briefs["n"] += 1
            if briefs["n"] == 1:
                return "Got it."
        return prose(prompt, turn)
    res = cal(second_time, budget=60, filler_chars=6000, max_probe=64000)
    assert not res.stopped or "budget" in res.stopped
    assert res.recall_chars_passed and res.checks[0]["event"] == "brief not acknowledged"


def test_a_measure_with_its_three_samples_is_not_measured_again(tmp_path, monkeypatch):
    from copuppet.calibrate import adopted, until_calibrated
    from copuppet.provider import known_limits
    _store(tmp_path, monkeypatch)
    sent = []
    prose = copilot()

    def watch(prompt, turn):
        sent.append(len(prompt))
        return prose(prompt, turn)
    lines = []
    until_calibrated(FakeBackend([watch] * 400), done=lambda: known_limits("t", provisional=False) is not None,
                     skin_name="t",
                     log=lines.append, pace=(0, 0), filler_chars=6000, max_probe=64000, runs=3)
    assert adopted("t")["max_prompt_chars"]
    sent.clear()
    lines.clear()
    until_calibrated(FakeBackend([watch] * 200), done=lambda: True, skin_name="t", log=lines.append, pace=(0, 0),
                     filler_chars=6000, runs=1)
    assert max(sent) < 32000 and any("not measured again" in m for m in lines)
    sent.clear()
    until_calibrated(FakeBackend([watch] * 200), done=lambda: True, skin_name="t", log=lines.append, pace=(0, 0),
                     filler_chars=6000, max_probe=64000, runs=1, full=True)
    assert max(sent) >= 32000                                  # --full measures it again


def test_a_daily_limit_stops_calibration_at_once():
    def limited(prompt, turn):
        return "You've used your daily chat limit. Please try again tomorrow."
    res = cal(limited, budget=30)
    assert "throttle" in res.stopped and res.prompts == 1


def test_a_limit_notice_without_an_answer_is_a_stop_not_an_unanswered_prompt():
    from copuppet.backend import NotStarted

    class Limited(FakeBackend):
        def send(self, chat, prompt, **kw):
            raise NotStarted('no answer started. The page showed (Copilot\'s text): "You\'ve used your daily chat '
                             'limit. Please try again tomorrow."', True)
    res = Calibrator(Limited([]), log=lambda m: None, skin_name="t", pace=(0, 0)).run()
    assert "usage limit" in res.stopped and res.prompts == 1 and res.max_prompt_chars is None


def test_a_run_measured_under_a_limit_is_kept_but_not_counted(tmp_path, monkeypatch):
    import yaml

    from copuppet.calibrate import adopted
    store = _store(tmp_path, monkeypatch)
    key = {"skin": "t", "model_label": "Auto", "display": "headless", "date": "2026-12-02"}
    for cap in (127960, 127960, 127960):
        save(Result(key=dict(key), max_prompt_chars=cap, recall_chars_passed=302545), store)
    low = Result(key=dict(key), max_prompt_chars=7960)                         # live: under a daily chat limit
    save(low, store)
    assert low.suspect == ["max_prompt_chars"] and adopted("t")["max_prompt_chars"] == 127960
    stopped = Result(key=dict(key), max_prompt_chars=120000, recall_chars_passed=300000,
                     stopped="throttle-like reply after prompt 4")
    save(stopped, store)
    assert stopped.suspect == ["max_prompt_chars", "recall_chars"]
    last = yaml.safe_load(store.read_text(encoding="utf-8"))["t|Auto|headless"][-2]
    assert last["max_prompt_suspect"] == 7960 and last["max_prompt_chars"] is None
