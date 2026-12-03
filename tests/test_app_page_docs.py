"""#151 S6 page side (CM-86): in a real browser, attaching a document shows what was found on this PC first; the
text goes to Copilot only after the card in the chat, which follows CM-56 (scroll to the end, 700 ms, a real click)."""
import threading

import pytest

pytest.importorskip("docx")

from copuppet.app import server as S
from test_app import config_home  # noqa: F401  (autouse)
from test_app_documents import DocRunner, acker
from test_app_page import browser  # noqa: F401  (module fixture: headless Edge)
from test_skills_docs import make_docx


@pytest.mark.model("CM-86")
def test_attach_shows_the_panel_then_the_card_then_sends(browser, tmp_path):  # noqa: F811
    doc = tmp_path / "plan.docx"
    doc.write_bytes(make_docx("We spend 1200 on travel. " * 40))
    app = S.App(DocRunner(tmp_path, [acker] * 20), out=lambda s: None)
    srv = S.serve(app)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    ctx = browser.new_context(viewport={"width": 900, "height": 900})
    page = ctx.new_page()
    try:
        page.goto(f"http://127.0.0.1:{app.port}/#c={app.code}")
        page.wait_for_function("() => document.readyState === 'complete'")
        page.wait_for_timeout(300)
        page.set_input_files("#chat-file", str(doc))
        page.wait_for_selector("#chat-log .doc h4", timeout=15000)
        assert page.inner_text("#chat-log .doc h4") == "plan.docx"
        assert "Treated as private." in page.inner_text("#chat-log .doc")
        assert app.runner.backend.sent == []                         # the panel sent nothing
        page.click("#chat-log .doc button.primary")
        page.wait_for_selector("#chat-log .card pre", timeout=15000)
        assert page.evaluate("() => document.querySelector('#chat-log .card button.primary').disabled")
        page.evaluate("() => { const p = document.querySelector('#chat-log .card pre'); p.scrollTop = p.scrollHeight; }")
        page.wait_for_timeout(900)
        page.click("#chat-log .card button.primary")
        page.wait_for_selector("text=Sent plan.docx to Copilot", timeout=15000)
        assert any("We spend 1200 on travel." in p for _, p in app.runner.backend.sent)
        assert page.url.startswith(f"http://127.0.0.1:{app.port}/")
    finally:
        ctx.close()
        app.close()
        srv.shutdown()
        srv.server_close()
