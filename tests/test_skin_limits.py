"""#28 skin limits and the skin hash in the ledger; #29 limits keyed by account kind and locale; #30 throttle
wording beyond English."""
import json
from pathlib import Path

import pytest

from copuppet.backends.edge_common import classify_notices
from copuppet.calibrate import Result, measured, save
from copuppet.skin import SkinError, load

EXAMPLE = (Path(__file__).resolve().parents[1] / "config.example" / "skin.yaml").read_text(encoding="utf-8")


def skin(tmp_path, text):
    (tmp_path / "skin.yaml").write_text(text, encoding="utf-8")
    return str(tmp_path)


@pytest.mark.parametrize("bad", ['"javascript:alert(1)"', '"js=document.body"', '"_react=App"', '"<script>x</script>"'])
def test_script_in_a_selector_is_refused(tmp_path, bad):
    text = EXAMPLE.replace('input: "REPLACE: the prompt box"', f"input: {bad}")
    with pytest.raises(SkinError, match="never script"):
        load(skin(tmp_path, text))


def test_account_kind_is_validated(tmp_path):
    with pytest.raises(SkinError, match="account_kind"):
        load(skin(tmp_path, EXAMPLE.replace("account_kind: personal", "account_kind: other")))


@pytest.mark.parametrize("text", ["Te veel verzoeken. Probeer het later opnieuw.", "Trop de requetes, reessayez plus tard",
                                  "Zu viele Anfragen. Bitte spaeter erneut.", "Limite atteinte", "kein Roboter?"])
def test_throttle_wording_beyond_english(text):
    assert classify_notices([{"role": "alert", "text": text}], set())[0] == ["challenge_marker"]


def test_the_skins_own_throttle_phrase(tmp_path):
    import re
    extra = re.compile("(?i)" + re.escape("Even geduld, u heeft het maximum bereikt"))
    m, _ = classify_notices([{"role": "alert", "text": "Even geduld, u heeft het maximum bereikt."}], set(), extra=extra)
    assert m == ["challenge_marker"]


def test_limits_keyed_by_account_and_locale_with_legacy_samples(tmp_path):
    store = tmp_path / "limits.yaml"
    base = {"skin": "s", "model_label": "Auto", "display": "headless", "date": "2026-11-29"}
    for i in range(3):                                     # three work-account samples in Dutch
        save(Result(key={**base, "account": "work", "locale": "nl-BE"}, max_prompt_chars=100_000,
                    recall_chars_passed=300_000), store)
    assert measured({**base, "account": "work", "locale": "nl-BE"}, store)["max_prompt_chars"] == 100_000
    assert measured({**base, "account": "personal", "locale": "nl-BE"}, store) == {}
    assert measured({**base, "account": "work", "locale": "en-US"}, store) == {}
    legacy = tmp_path / "legacy.yaml"                      # samples written before #29 match any account and locale
    for i in range(3):
        save(Result(key=base, max_prompt_chars=90_000, recall_chars_passed=200_000), legacy)
    assert measured({**base, "account": "work", "locale": "nl-BE"}, legacy)["max_prompt_chars"] == 90_000


def test_every_run_ledger_records_the_skin_hash(tmp_path, monkeypatch):
    from copuppet import runner as runner_mod
    from copuppet.runner import RunConfig, Runner
    monkeypatch.setattr(runner_mod, "RUNS", tmp_path / "runs")
    s = skin(tmp_path / "sk", EXAMPLE) if (tmp_path / "sk").mkdir() is None else None
    r = Runner(RunConfig(skin=s))
    led = r.ledger("test")
    entry = next(e for e in led.read() if e["kind"] == "skin")
    assert entry["data"]["name"] == "example" and len(entry["data"]["sha256"]) == 16
    assert json.dumps(entry)                               # serialisable
