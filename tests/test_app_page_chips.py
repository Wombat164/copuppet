"""#150: badges carry their meaning in words; colour only adds (WCAG 1.4.1). A found quote is never green (RT18-1)."""
import re
from importlib.resources import files

PAGE = files("copuppet.app").joinpath("page.html").read_text(encoding="utf-8")


def test_every_badge_has_words_and_a_found_quote_is_never_success():
    for m in re.finditer(r'badge\("(\w+)", ([^)]*)\)', PAGE):
        assert m.group(2).strip() and m.group(2).strip() not in ('""', "''"), m.group(0)
    assert '{found: "info", differs: "warning", unknown: "danger"}' in PAGE
    assert '"success" : state === "ask" ? "warning" : "subtle"' in PAGE


def test_badge_colours_exist_in_light_and_dark():
    for kind in ("success", "warning", "danger", "info", "brand", "subtle"):
        assert f".badge.{kind} {{" in PAGE
    assert "prefers-color-scheme: dark" in PAGE
