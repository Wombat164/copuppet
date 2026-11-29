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
