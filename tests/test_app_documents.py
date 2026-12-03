"""#151 S6 (CM-86): documents in the app. Attachments go into copuppet's own folder under a random name and are read
on this PC; nothing is sent before the document-send card in the window; a task reads @attached/<name> only with the
same card; produced files download through single-use tickets after a hash re-check."""
import http.client
import json
import re
import time

import pytest

pytest.importorskip("docx")

import copuppet.skin
from copuppet.app import server as S
from copuppet.approvals import Broker
from copuppet.driver import Driver
from copuppet.policy import Policy
from copuppet.session import Limits, Session
from test_app import FakeRunner, call, events, planner, session, wait_for  # noqa: F401  (config_home is autouse)
from test_app import config_home  # noqa: F401
from test_documents_write import REPORT
from test_skills_docs import make_docx


def acker(prompt, turn):
    m = re.search(r"(?i)answer with only this token: ([A-Z]+-[0-9A-F]+)", prompt)
    return m.group(1) if m else "ok"


class DocRunner(FakeRunner):
    def driver(self, goal="", *, ask=None, show=None, resume=None, progress=None, cancelled=None, approvers=None,
               confirm=None, person_ask=None):
        led = self.ledger("drive")
        s = Session(self.backend, led, limits=Limits(check_every=99))
        effects = ("read",) + (("write-document",) if "write" in self.cfg.docs else ())
        broker = Broker(approvers or [], ledger=led, run="r", cancelled=cancelled)
        return Driver(s, Policy(self.cfg.root, effects=effects), goal=goal, ask=ask, show=show, progress=progress,
                      cancelled=cancelled, approvals=broker, docs=self.cfg.docs, attached=self.cfg.attach)


@pytest.fixture
def app(tmp_path):
    made = {}

    def start(script):
        a = S.App(DocRunner(tmp_path, script), out=lambda s: None)
        srv = S.serve(a)
        import threading
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        made.update(app=a, srv=srv)
        return a
    yield start
    if made:
        made["app"].close()
        made["srv"].shutdown()
        made["srv"].server_close()


def upload(a, token, name, data, *, length=None):
    conn = http.client.HTTPConnection("127.0.0.1", a.port, timeout=30)
    h = {"Host": f"127.0.0.1:{a.port}", "Sec-Fetch-Site": "same-origin", "Authorization": "Bearer " + token,
         "Content-Type": "application/octet-stream", "X-Copuppet-Name": name,
         "Content-Length": str(len(data) if length is None else length)}
    conn.putrequest("POST", "/api/attach", skip_host=True, skip_accept_encoding=True)
    for k, v in h.items():
        conn.putheader(k, v)
    conn.endheaders()
    if length is None:
        conn.send(data)
    r = conn.getresponse()
    return r.status, json.loads(r.read() or b"{}")


def get(a, path, site="same-origin"):
    conn = http.client.HTTPConnection("127.0.0.1", a.port, timeout=10)
    conn.request("GET", path, headers={"Host": f"127.0.0.1:{a.port}", "Sec-Fetch-Site": site})
    r = conn.getresponse()
    return r.status, dict(r.getheaders()), r.read()


def allow(a, token, card):
    return call(a, "POST", "/api/decide", {"id": card["id"], "sha": card["sha"], "allow": True}, token=token)[0]


@pytest.mark.model("CM-86")
def test_an_attachment_is_stored_under_a_random_name_and_summarised_without_sending(app, tmp_path):
    a = app([acker])
    t = session(a)
    st, d = upload(a, t, "Plan%20..%2F2027.docx", make_docx("We spend 1200 on travel."))
    assert st == 200 and d["format"] == "docx" and d["label"] == "private" and d["lines"] == 2
    stored = list(a.attach_dir.iterdir())
    assert len(stored) == 1 and stored[0].name.startswith(d["id"]) and "Plan" not in stored[0].name
    assert d["name"] == "Plan ..2027.docx" and a.runner.backend.sent == []        # nothing went to Copilot
    assert upload(a, t, "x.exe", b"MZ")[0] == 415
    assert upload(a, t, "big.pdf", b"", length=S.MAX_ATTACH + 1)[0] == 413


@pytest.mark.model("CM-86")
def test_chat_sends_the_document_only_after_the_card_in_the_chat(app):
    a = app([acker] * 20)
    t = session(a)
    q = events(a, t)
    _, d = upload(a, t, "plan.docx", make_docx("We spend 1200 on travel."))
    assert call(a, "POST", "/api/attach-send", {"id": d["id"], "select": ""}, token=t)[0] == 200
    card = wait_for(q, "card")
    assert card["where"] == "chat" and card["kind"] == "document-send"
    assert "[s1.p2 | H: Budget 2027, para 2] We spend 1200 on travel." in card["text"]
    assert not any("1200" in p for _, p in a.runner.backend.sent)
    assert allow(a, t, card) == 200
    ev = wait_for(q, "attached")
    assert ev["name"] == "plan.docx" and ev["cite"] == "s1"
    assert any("We spend 1200 on travel." in p for _, p in a.runner.backend.sent)


@pytest.mark.model("CM-86")
def test_a_declined_document_is_never_sent(app):
    a = app([acker] * 10)
    t = session(a)
    q = events(a, t)
    _, d = upload(a, t, "plan.docx", make_docx("secret numbers 4711"))
    call(a, "POST", "/api/attach-send", {"id": d["id"]}, token=t)
    card = wait_for(q, "card")
    call(a, "POST", "/api/decide", {"id": card["id"], "sha": card["sha"], "allow": False}, token=t)
    err = wait_for(q, "error")
    assert "did not allow plan.docx" in err["text"] and not any("4711" in p for _, p in a.runner.backend.sent)


@pytest.mark.model("CM-86")
def test_a_task_reads_an_attachment_with_the_card_even_with_folder_reading_off(app, tmp_path):
    folder = tmp_path / "work"
    folder.mkdir()
    a = app([planner([("read_document", {"path": "@attached/plan.docx"})])] * 20)
    t = session(a)
    q = events(a, t)
    _, d = upload(a, t, "plan.docx", make_docx("We spend 1200 on travel."))
    assert call(a, "POST", "/api/attach-task", {"id": d["id"]}, token=t)[0] == 200
    assert call(a, "POST", "/api/task", {"goal": "summarise", "folder": str(folder)}, token=t)[0] == 200
    card = wait_for(q, "card")
    assert card["where"] == "task" and card["kind"] == "document-send" and "@attached/plan.docx" in card["paths"]
    allow(a, t, card)
    assert wait_for(q, "task-end")["status"] == "finished"
    assert any("We spend 1200 on travel." in p for _, p in a.runner.backend.sent)
    assert a.attachments[d["id"]]["for"] is None                         # one task per attachment


@pytest.mark.model("CM-86")
def test_produced_files_download_once_through_a_ticket_after_a_hash_check(app, tmp_path):
    folder = tmp_path / "work"
    folder.mkdir()
    a = app([planner([("write_document", {"path": "trip.docx", "content": REPORT})])] * 20)
    t = session(a)
    q = events(a, t)
    assert a.set_switch("docs_write", True, "") == ""
    call(a, "POST", "/api/task", {"goal": "write it", "folder": str(folder)}, token=t)
    allow(a, t, wait_for(q, "card"))
    f = wait_for(q, "file")
    assert f["name"] == "trip.docx" and f["format"] == "docx"
    st, _, body = call(a, "POST", "/api/file-ticket", {"id": f["id"]}, token=t)
    ticket = json.loads(body)["ticket"]
    st, h, data = get(a, "/download/" + ticket)
    assert st == 200 and h["Content-Type"] == "application/octet-stream" and h["X-Content-Type-Options"] == "nosniff"
    assert h["Content-Disposition"].startswith('attachment; filename="trip.docx"')
    assert "sandbox" in h["Content-Security-Policy"] and h["Cache-Control"] == "no-store"
    assert data == (folder / "_copuppet_out" / "trip.docx").read_bytes()
    assert get(a, "/download/" + ticket)[0] == 410                          # single use
    assert get(a, "/download/" + ticket, site="cross-site")[0] == 403
    (folder / "_copuppet_out" / "trip.docx").write_bytes(b"changed")
    ticket = json.loads(call(a, "POST", "/api/file-ticket", {"id": f["id"]}, token=t)[2])["ticket"]
    st, _, body = get(a, "/download/" + ticket)
    assert st == 410 and b"changed after you approved it" in body
    assert call(a, "POST", "/api/file-ticket", {"id": "nope"}, token=t)[0] == 404


@pytest.mark.model("CM-86")
def test_attachments_do_not_outlive_the_window(tmp_path):
    old = copuppet.skin.HOME / "attachments" / "0123abcd"
    old.mkdir(parents=True)
    (old / "x.pdf").write_bytes(b"%PDF")
    a = S.App(DocRunner(tmp_path, [acker]), out=lambda s: None)
    assert not old.exists()                                               # swept at start
    a.attach_dir.mkdir(parents=True)
    (a.attach_dir / "y.pdf").write_bytes(b"%PDF")
    a.close()
    assert not a.attach_dir.exists()


def test_the_page_never_lets_a_dropped_file_navigate_and_builds_names_as_text():
    from importlib.resources import files
    page = files("copuppet.app").joinpath("page.html").read_text(encoding="utf-8")
    for ev in ("dragover", "drop", "dragenter"):
        assert re.search(r'document\.addEventListener\("' + ev + r'", \(e\) => \{\s*e\.preventDefault\(\)', page)
    assert "innerHTML" not in page and "/api/attach" in page and "X-Copuppet-Name" in page
