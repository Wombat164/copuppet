import pytest

from copuppet.cli import main
from copuppet.skin import SkinError, load

GOOD = """format: 1
name: t
backends:
  edge:
    url: https://example.org/
    selectors: {input: a, send: b, reply: c, busy: d}
  winapp:
    window: {title_re: Copilot}
"""


def write(tmp_path, text):
    (tmp_path / "skin.yaml").write_text(text, encoding="utf-8")
    return tmp_path


def test_good_skin_loads(tmp_path):
    s = load(write(tmp_path, GOOD))
    assert s.name == "t" and sorted(s.backends) == ["edge", "winapp"]


@pytest.mark.parametrize("text,needle", [
    ("format: 2\n", "format"),
    ("format: 1\nbackends: {teams: {}}\n", "unknown backend"),
    ("format: 1\nbackends: {edge: {url: x, selectors: {input: a}}}\n", "selectors missing"),
    ("format: 1\nbackends: {winapp: {}}\n", "missing"),
    ("format: [1\n", "not valid YAML"),
])
def test_bad_skins_say_what_is_wrong(tmp_path, text, needle):
    with pytest.raises(SkinError, match=needle):
        load(write(tmp_path, text))


def test_no_skin_is_an_error_not_a_default(monkeypatch, tmp_path):
    import copuppet.skin as skin_mod
    monkeypatch.delenv("COPUPPET_SKIN", raising=False)
    monkeypatch.setattr(skin_mod, "CONFIG", tmp_path / "config.yaml")     # an empty home: no default, no skins
    monkeypatch.setattr(skin_mod, "SKINS", tmp_path / "skins")
    with pytest.raises(SkinError, match="no skin found"):
        load()


def test_check_reports_scaffold_backends_as_not_ready(tmp_path, capsys):
    rc = main(["check", "--skin", str(write(tmp_path, GOOD))])
    out = capsys.readouterr().out
    assert rc == 1 and "not implemented yet" in out


def test_example_skin_is_well_formed():
    from pathlib import Path
    assert load(Path(__file__).resolve().parents[1] / "config.example").name == "example"


def test_signin_setting_is_validated(tmp_path):
    base = GOOD.replace("    selectors: {input: a, send: b, reply: c, busy: d}\n",
                        "    selectors: {input: a, send: b, reply: c, busy: d}\n    signin: {SIGNIN}\n")
    assert load(write(tmp_path, base.replace("{SIGNIN}", "{click_button: true, button: x}"))).backend("edge")["signin"]
    with pytest.raises(SkinError, match="true or false"):
        load(write(tmp_path, base.replace("{SIGNIN}", "{click_button: maybe}")))
    with pytest.raises(SkinError, match="must name the element"):
        load(write(tmp_path, base.replace("{SIGNIN}", "{click_button: true}")))


def test_dismiss_rules_need_when_and_click(tmp_path):
    base = GOOD.replace("    selectors: {input: a, send: b, reply: c, busy: d}\n",
                        "    selectors: {input: a, send: b, reply: c, busy: d}\n    dismiss: RULES\n")
    assert load(write(tmp_path, base.replace("RULES", "[{when: x, click: y}]"))).backend("edge")["dismiss"]
    with pytest.raises(SkinError, match="needs both"):
        load(write(tmp_path, base.replace("RULES", "[{when: x}]")))
