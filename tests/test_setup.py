"""#46 copuppet setup: the parts that need no browser."""
from copuppet.setup import SEEDS, skin_yaml
from copuppet.skin import load


def test_the_written_skin_validates_and_has_no_click_actions(tmp_path):
    sel = {k: v[0] for k, v in SEEDS.items()}
    sel["temporary_on"] = sel["temporary_chat"] + "[aria-pressed='true']"
    (tmp_path / "skin.yaml").write_text(skin_yaml("t", "https://copilot.example/", sel, temporary="required",
                                                  account_kind="personal"), encoding="utf-8")
    s = load(str(tmp_path))
    edge = s.backends["edge"]
    assert edge["signin"]["click_button"] is False and edge["dismiss"] == []
    assert edge["temporary"] == "required" and edge["selectors"]["temporary_on"].endswith("[aria-pressed='true']")


def test_a_skin_without_temporary_chat_says_so(tmp_path):
    sel = {k: v[0] for k, v in SEEDS.items() if k != "temporary_chat"}
    (tmp_path / "skin.yaml").write_text(skin_yaml("t", "https://copilot.example/", sel, temporary="unavailable",
                                                  account_kind="work"), encoding="utf-8")
    assert load(str(tmp_path)).backends["edge"]["temporary"] == "unavailable"


def test_setup_is_reachable_from_the_cli(capsys):
    from copuppet.cli import main
    try:
        main(["setup", "--help"])
    except SystemExit as e:
        assert e.code == 0
    assert "guided skin" in capsys.readouterr().out


def _fake_choice(monkeypatch, cands, picked=""):
    import copuppet.setup as st
    monkeypatch.setattr(st, "candidates", lambda page, key, role="button", limit=5: list(cands))
    monkeypatch.setattr(st, "highlight", lambda page, s: None)
    monkeypatch.setattr(st, "unhighlight", lambda page, s: None)
    monkeypatch.setattr(st, "pick_by_click", lambda page, out, what, seconds=90: picked)
    return st


def test_choose_tries_the_next_guess(monkeypatch):
    st = _fake_choice(monkeypatch, ["#wrong", "#right"])
    answers = iter([False, True])
    assert st.choose(None, "signed_in", "q?", "your account", lambda q: next(answers), print) == "#right"


def test_choose_lets_the_person_click_when_no_guess_is_right(monkeypatch):
    st = _fake_choice(monkeypatch, ["#wrong"], picked="button[aria-label='Account manager']")
    answers = iter([False, True, True])          # not this one; yes I will click; yes that is it
    assert st.choose(None, "signed_in", "q?", "your account", lambda q: next(answers), print) == \
        "button[aria-label='Account manager']"


def test_choose_gives_up_cleanly(monkeypatch):
    st = _fake_choice(monkeypatch, ["#wrong"], picked="")
    answers = iter([False, True])
    assert st.choose(None, "signed_in", "q?", "your account", lambda q: next(answers), print) == ""


def test_branding_is_never_offered_as_the_account(monkeypatch):
    import copuppet.setup as st
    monkeypatch.setattr(st, "first_match", lambda page, sels: sels[0])
    monkeypatch.setattr(st, "SEEDS", {"signed_in": ["a[aria-label='Microsoft 365 Copilot']", "button[aria-label='Account manager']"]})
    monkeypatch.setitem(st.ROLE_NAMES, "signed_in", "x^")          # no role matches in this test
    page = type("P", (), {"get_by_role": lambda self, role, name: type("L", (), {"count": lambda s: 0})()})()
    assert st.candidates(page, "signed_in") == ["button[aria-label='Account manager']"]


def _signin_page(monkeypatch, appears_after: int, signin="button[aria-label='Sign in']"):
    """A Copilot page that shows the model choice only after `appears_after` checks (the person signing in)."""
    from copuppet import setup as st
    calls, clicked = {"n": 0}, []

    def fake_find(page, key, role="button"):
        assert key == "model"
        calls["n"] += 1
        return "button[aria-label='Model']" if calls["n"] > appears_after else ""

    class Loc:
        first = property(lambda self: self)

        def click(self):
            clicked.append(1)

    class Page:
        def locator(self, s):
            return Loc()

    monkeypatch.setattr(st, "find", fake_find)
    monkeypatch.setattr(st, "by_role", lambda page, role, pattern: signin if role == "button" else "")
    return st, Page(), clicked


def test_setup_waits_while_the_person_signs_in(monkeypatch):
    st, page, clicked = _signin_page(monkeypatch, appears_after=5)
    t, said = [0.0], []
    model = st.wait_for_model(page, 600, said.append, sleep=lambda s: t.__setitem__(0, t[0] + s), now=lambda: t[0])
    assert model == "button[aria-label='Model']"
    assert clicked == [1]                                        # the site's own Sign in, pressed once
    assert "Sign in in the Edge window" in said[0] and "10 minutes" in said[0]
    assert said[-1].startswith("Signed in")


def test_setup_does_not_press_sign_in_twice(monkeypatch):
    st, page, clicked = _signin_page(monkeypatch, appears_after=1)
    t = [0.0]
    st.wait_for_model(page, 600, lambda s: None, pressed="already", sleep=lambda s: t.__setitem__(0, t[0] + s),
                      now=lambda: t[0])
    assert clicked == []


def test_a_signed_in_copilot_does_not_wait(monkeypatch):
    st, page, clicked = _signin_page(monkeypatch, appears_after=0)
    said = []
    assert st.wait_for_model(page, 600, said.append, sleep=lambda s: 1 / 0, now=lambda: 0.0)
    assert said == [] and clicked == []


def test_setup_gives_up_at_the_deadline(monkeypatch):
    st, page, _ = _signin_page(monkeypatch, appears_after=10 ** 6)
    t = [0.0]
    assert st.wait_for_model(page, 60, lambda s: None, sleep=lambda s: t.__setitem__(0, t[0] + s),
                             now=lambda: t[0]) == ""
    assert t[0] >= 60


def test_a_setup_question_points_from_edge_to_the_setup_window():
    """Live #138: Edge was in front and looked finished while setup waited for an answer in its own window."""
    from copuppet import setup as st
    seen = []
    ask = st.attended("page", lambda q: seen.append(("asked", q)) or True,
                      show=lambda page, text: seen.append(("banner", text)),
                      clear=lambda page: seen.append(("cleared",)),
                      front=lambda: seen.append(("front",)))
    assert ask("Is the highlighted button the temporary-chat switch?") is True
    kinds = [s[0] for s in seen]
    assert kinds == ["banner", "front", "asked", "cleared"]          # shown and raised before asking, cleared after
    text = seen[0][1]
    assert "temporary-chat switch" in text and "setup window" in text and "Do not type in Copilot yet" in text


def test_the_banner_is_cleared_even_when_the_answer_fails():
    from copuppet import setup as st
    cleared = []

    def boom(q):
        raise KeyboardInterrupt

    ask = st.attended("page", boom, show=lambda p, t: None, clear=lambda p: cleared.append(1), front=lambda: None)
    try:
        ask("q")
    except KeyboardInterrupt:
        pass
    assert cleared == [1]


def test_the_banner_is_text_never_html():
    from copuppet import setup as st
    assert "textContent" in st.BANNER_JS and "innerHTML" not in st.BANNER_JS
    assert "pointer-events:none" in st.BANNER_JS                     # never catches the person's clicks
