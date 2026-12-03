"""#149 page side: approval diffs in a real browser. Changed words are marked inside changed lines; split and unified
views show the same lines; only unchanged diff context folds, never plain text or a change; big lines fall back to
plain lines (RT18-12); everything is added as text."""
import threading

import pytest

from copuppet.app import server as S
from test_app import FakeRunner, config_home, planner  # noqa: F401  (autouse)
from test_app_page import browser  # noqa: F401  (module fixture: headless Edge)


@pytest.fixture
def page(browser, tmp_path):  # noqa: F811
    work = tmp_path / "w"
    work.mkdir()
    (work / "a.md").write_text("intro\nThe budget is 1200 euro for travel.\nend\n", encoding="utf-8")
    steps = [("replace_in_file", {"path": "a.md", "search": "The budget is 1200 euro for travel.",
                                  "replace": "The budget is 1500 euro for travel and hotels."})]
    app = S.App(FakeRunner(tmp_path, [planner(steps)] * 20), out=lambda s: None)
    app.switches["allow_edits"] = True
    app.runner.cfg = app.runner.cfg.__class__(allow_edits=True)
    srv = S.serve(app)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    ctx = browser.new_context(viewport={"width": 1100, "height": 900})
    pg = ctx.new_page()
    pg.goto(f"http://127.0.0.1:{app.port}/#c={app.code}")
    pg.wait_for_function("() => document.readyState === 'complete'")
    pg.wait_for_timeout(300)
    yield app, pg, work
    ctx.close()
    app.close()
    srv.shutdown()
    srv.server_close()


@pytest.mark.model("CM-56")
def test_changed_words_are_marked_and_split_shows_the_same_lines(page):
    app, pg, work = page
    pg.click("nav button[data-screen=task]")
    pg.evaluate("f => { folder = f; }", str(work))
    pg.fill("#task-goal", "fix a.md")
    pg.click("#task-form button[type=submit]")
    pg.wait_for_selector(".card pre", state="attached", timeout=15000)
    words = pg.evaluate("() => [...document.querySelectorAll('.card pre .l .w')].map(x => x.textContent)")
    assert "1200" in words and "1500" in words and "hotels" in " ".join(words)
    assert "budget" not in " ".join(words)                    # unchanged words are not marked
    pg.click(".card .views button:has-text('Split')")
    assert pg.evaluate("() => document.querySelectorAll('.card pre.split .row2').length") >= 3
    assert pg.evaluate("() => document.querySelector('.card .views button:last-child').getAttribute('aria-pressed')") == "true"
    assert pg.evaluate("() => document.querySelector('.card button.primary').disabled")   # CM-56 unchanged


def test_only_diff_context_folds_and_big_lines_stay_plain(page):
    _app, pg, _work = page
    ctx = "\n".join(f" same line {i}" for i in range(20))
    diff = "--- a/x\n+++ b/x\n@@ -1,22 +1,22 @@\n-old\n+new\n" + ctx + "\n-old2\n+new2"
    assert pg.evaluate("t => changeView(t).pre.querySelectorAll('button.fold').length", diff) == 1
    plain = "\n".join(f"document line {i}" for i in range(50))
    assert pg.evaluate("t => changeView(t).pre.querySelectorAll('button.fold').length", plain) == 0
    assert pg.evaluate("() => wordDiff('x'.repeat(3000), 'y') === null")
    assert pg.evaluate("() => JSON.stringify(wordDiff('a b c', 'a x c'))") == '[[["a ",false],["b",true],[" c",false]],[["a ",false],["x",true],[" c",false]]]'
    assert pg.evaluate("t => changeView(t).pre.querySelector('.l.file .cnt').textContent", diff) == "+2−2"
    shown = pg.evaluate("""t => { const v = changeView(t); document.body.appendChild(v.pre);
        v.pre.querySelector('button.fold').click(); const n = v.pre.querySelectorAll('.l').length; v.pre.remove(); return n; }""", diff)
    assert shown == 2 + 2 + 2 + 20 + 1                       # file lines, hunk, 4 changed lines, all context once open
