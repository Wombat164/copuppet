"""#3: page notices become notes once each; throttle or challenge wording becomes a challenge marker."""
import pytest

from copuppet.backends.edge_common import THROTTLE, classify_notices


@pytest.mark.model("I12")
def test_a_throttle_notice_is_a_challenge_marker_and_a_note():
    seen = set()
    markers, notes = classify_notices([{"role": "alert", "testid": "banner", "text": "Too many requests. Try again later."}], seen)
    assert markers == ["challenge_marker"]
    assert notes and "testid banner" in notes[0] and "Too many requests" in notes[0]


def test_each_notice_is_reported_once():
    seen = set()
    n = [{"role": "alert", "testid": "", "text": "Something went wrong"}]
    assert classify_notices(n, seen)[1] and classify_notices(n, seen) == ([], [])


def test_ordinary_notices_are_noted_but_do_not_stop():
    markers, notes = classify_notices([{"role": "live:assertive", "text": "Response copied"}], set())
    assert markers == [] and len(notes) == 1


def test_throttle_wording_variants():
    for text in ("You've reached your daily limit", "Please verify you are a human", "Are you a robot?",
                 "unusual activity detected", "complete the CAPTCHA",
                 "You've used your daily chat limit. Please try again tomorrow."):
        assert THROTTLE.search(text), text
    assert not THROTTLE.search("Here is the summary you asked for.")


def test_ignored_notices_are_muted_but_never_a_challenge():
    ign = ("use the up or down arrow keys", "too many")
    markers, notes = classify_notices([{"role": "live:assertive", "text": "Use the Up or Down arrow keys to open"}],
                                      set(), ignore=ign)
    assert (markers, notes) == ([], [])
    markers, _ = classify_notices([{"role": "alert", "text": "Too many requests"}], set(), ignore=ign)
    assert markers == ["challenge_marker"]                    # an ignore entry can never mute a challenge


def test_skin_validates_notices_ignore(tmp_path):
    import pytest

    from copuppet.skin import SkinError, load
    base = (tmp_path / "skin.yaml")
    text = ("format: 1\nname: t\nbackends:\n  edge:\n    url: https://example.invalid/\n    selectors:\n"
            "      input: a\n      send: b\n      reply: c\n      busy: d\n    notices_ignore: {ignore}\n")
    base.write_text(text.format(ignore='["hint"]'), encoding="utf-8")
    assert load(str(tmp_path)).backends["edge"]["notices_ignore"] == ["hint"]
    base.write_text(text.format(ignore='"hint"'), encoding="utf-8")
    with pytest.raises(SkinError, match="notices_ignore"):
        load(str(tmp_path))
