"""The app's approval card in a real browser (#135, CM-56 page side): headless Edge loads the app's own page from the
app's own server. Allow stays disabled until the content was scrolled to its end and was on screen for 700 ms; a
synthetic click never decides; Deny has the focus, unless the person is typing; a card on a hidden screen never
counts as seen. In CI the browser must run (as in the backend suite, CM-59)."""
import os
import threading
import time

import pytest

from copuppet.app import server as S
from test_app import FakeRunner, config_home, planner  # noqa: F401  (config_home is an autouse fixture)

LONG = "".join(f"line {i:03d} of the new file\n" for i in range(200))


@pytest.fixture(scope="module")
def browser():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        if os.environ.get("CI"):
            pytest.fail("the app's page rules must be tested in a browser in CI (CM-56)")
        pytest.skip("Playwright is not installed (pip install copuppet[edge])")
    pw = sync_playwright().start()
    try:
        b = pw.chromium.launch(channel="msedge", headless=True)
    except Exception as e:  # noqa: BLE001
        pw.stop()
        if os.environ.get("CI"):
            pytest.fail(f"Edge did not start in CI: {e}")
        pytest.skip(f"Edge did not start: {e}")
    yield b
    b.close()
    pw.stop()


@pytest.fixture
def app_page(browser, tmp_path):
    work = tmp_path / "w"
    work.mkdir()
    app = S.App(FakeRunner(tmp_path, [planner([("create_file", {"path": "a.md", "text": LONG})])] * 20),
                out=lambda s: None)
    app.switches["allow_edits"] = True
    srv = S.serve(app)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    ctx = browser.new_context(viewport={"width": 900, "height": 900})
    page = ctx.new_page()
    page.goto(f"http://127.0.0.1:{app.port}/#c={app.code}")
    page.wait_for_function("() => !!window.fetch && document.readyState === 'complete'")
    page.wait_for_timeout(300)                           # the page redeems its code and opens its stream
    ready(page, app)
    yield app, page, work
    ctx.close()
    app.close()
    srv.shutdown()
    srv.server_close()


def ready(page, app, timeout=15000):
    """#208: twice in 100 CI runs the nav never appeared and a click waited 30 s with no clue why. The page blanks
    itself on a connection error (CM-55), so when the nav is missing, say what the page shows instead and what the
    app's side says."""
    try:
        page.wait_for_selector("nav button[data-screen=task]", state="visible", timeout=timeout)
        page.wait_for_function("() => typeof token === 'string' && token.length > 0", timeout=timeout)
    except Exception as e:  # noqa: BLE001
        try:
            body = page.inner_text("body")[:300]
        except Exception:  # noqa: BLE001
            body = "(page unreadable)"
        raise AssertionError(f"the app page is not ready ({type(e).__name__}); it shows: {body!r}; "
                             f"app: closing={app.closing.is_set()} stream_open={app.stream_open} "
                             f"code_used={not app.code}") from None


def start_task(page, work, *, screen="task"):
    page.click("nav button[data-screen=task]")
    page.evaluate("f => { folder = f; }", str(work))      # the folder dialog is native; the rest is the page's own
    page.fill("#task-goal", "make a.md")
    page.click("#task-form button[type=submit]")
    if screen != "task":
        page.click(f"nav button[data-screen={screen}]")
    page.wait_for_selector(".card pre", state="attached", timeout=15000)


def allow_disabled(page):
    return page.evaluate("() => document.querySelector('.card button.primary').disabled")


def scroll_to_end(page):
    page.evaluate("() => { const p = document.querySelector('.card pre'); p.scrollTop = p.scrollHeight; }")


@pytest.mark.model("CM-56")
def test_allow_waits_for_the_end_and_700_ms_and_deny_has_the_focus(app_page):
    app, page, work = app_page
    start_task(page, work)
    assert page.evaluate("() => document.activeElement.textContent") == "Deny"
    page.wait_for_timeout(1200)
    assert allow_disabled(page), "Allow before the content was scrolled to its end"
    scroll_to_end(page)
    page.wait_for_timeout(300)
    assert allow_disabled(page), "Allow before 700 ms at the end"
    page.wait_for_function("() => !document.querySelector('.card button.primary').disabled", timeout=3000)


@pytest.mark.model("CM-56")
def test_a_synthetic_click_never_decides_and_a_real_one_does(app_page):
    app, page, work = app_page
    start_task(page, work)
    scroll_to_end(page)
    page.wait_for_function("() => !document.querySelector('.card button.primary').disabled", timeout=3000)
    page.evaluate("() => { document.querySelector('.card button.primary').click();"
                  " document.querySelector('.card button.primary').dispatchEvent(new MouseEvent('click')); }")
    page.wait_for_timeout(500)
    assert not allow_disabled(page) and not (work / "a.md").exists()
    page.click(".card button.primary")                   # a real (trusted) click
    for _ in range(50):
        if (work / "a.md").exists():
            break
        time.sleep(0.2)
    assert (work / "a.md").read_text(encoding="utf-8") == LONG


@pytest.mark.model("CM-56")
def test_a_card_never_takes_the_focus_while_the_person_types(app_page):
    app, page, work = app_page
    page.click("nav button[data-screen=task]")
    page.evaluate("f => { folder = f; }", str(work))
    page.fill("#task-goal", "make a.md")
    page.click("#task-form button[type=submit]")
    page.focus("#task-goal")
    page.keyboard.type("still typing")
    page.wait_for_selector(".card pre", state="attached", timeout=15000)
    assert page.evaluate("() => document.activeElement.id") == "task-goal"


@pytest.mark.model("CM-56")
def test_a_card_on_a_hidden_screen_does_not_count_as_seen(app_page):
    app, page, work = app_page
    start_task(page, work, screen="chat")                # the card arrives while the person is on the chat screen
    page.evaluate("() => { const p = document.querySelector('.card pre'); p.scrollTop = p.scrollHeight; }")
    page.wait_for_timeout(1500)
    assert allow_disabled(page), "Allow while the card was never on screen"
    assert page.get_attribute("nav button[data-screen=task] .counter", "aria-label") == "1 waiting for your OK"
    page.click("nav button[data-screen=task]")
    page.wait_for_timeout(200)
    assert allow_disabled(page), "Allow at once when the hidden card appears"
    scroll_to_end(page)
    page.wait_for_function("() => !document.querySelector('.card button.primary').disabled", timeout=3000)
    page.click(".card button.plain")                     # Deny
    page.wait_for_function("() => document.querySelector('nav button[data-screen=task]').textContent"
                           " === 'Work on a folder'", timeout=3000)


# ---------- the redesign: keys like a terminal prompt, decisions stay in the transcript ----------
@pytest.mark.model("CM-56")
def test_key_1_allows_only_once_allow_is_open_and_the_card_stays_as_a_line(app_page):
    app, page, work = app_page
    start_task(page, work)
    page.focus(".card button.plain")
    page.keyboard.press("1")                              # too early: Allow is not open yet
    page.wait_for_timeout(300)
    assert not (work / "a.md").exists() and allow_disabled(page)
    scroll_to_end(page)
    page.wait_for_function("() => !document.querySelector('.card button.primary').disabled", timeout=3000)
    page.focus(".card button.plain")
    page.keyboard.press("1")
    page.wait_for_selector(".decided", timeout=15000)
    assert "You allowed" in page.text_content(".decided")
    for _ in range(50):
        if (work / "a.md").exists():
            break
        time.sleep(0.2)
    assert (work / "a.md").read_text(encoding="utf-8") == LONG


def test_a_risky_switch_is_confirmed_in_the_page_not_in_a_browser_dialog(app_page):
    app, page, work = app_page
    dialogs = []
    page.on("dialog", lambda d: (dialogs.append(d.message), d.dismiss()))
    app.switches["keep_links"] = False
    page.click("nav button[data-screen=settings]")
    page.wait_for_selector("#sw-keep_links")
    page.click("#sw-keep_links")
    page.fill(".switch form input", "wrong")
    page.click(".switch form button[type=submit]")
    page.wait_for_timeout(300)
    assert app.switches["keep_links"] is False and "keep_links" in page.text_content(".switch .err:not([hidden])")
    page.fill(".switch form input", "keep_links")
    page.click(".switch form button[type=submit]")
    page.wait_for_timeout(300)
    assert app.switches["keep_links"] is True and dialogs == []
