"""Web-backed replies say so where the person reads them (#132, CM-68 follow-up): the sources Copilot cited, as names
and titles only, on the reply, in serve's text and completion object, in MCP, the CLI, the app and the ledger."""
import http.client
import json
import threading

import pytest
from test_serve import body, make

from copuppet.backend import Reply
from copuppet.backends.edge_common import MAX_SOURCES, parse_sources
from copuppet.ledger import Ledger
from copuppet.serve import LoopbackServer, completion, make_handler
from copuppet.trifecta import sources_line, web_of

WEB = Reply(text="The index closed higher.", backend="fake", complete=True, seconds=0.1,
            markers=["web_citation"], sources=["yahoo - Markets today", "federalreserve.gov - Rates"])


# ---------- reading the chips ----------
@pytest.mark.model("CM-68")
def test_sources_are_names_and_titles_without_links_or_hidden_characters():
    got = parse_sources(["Citation: yahoo - Markets today", "Citation: yahoo - Markets today",
                         "Citation: evil\u200b.example - see https://evil.example/x?d=secret now",
                         "Citation: www.track.example/p?q=1 - Title\x07", "", "Citation:  - "])
    assert got == ["yahoo - Markets today", "evil.example - see now", "Title"]
    assert all("http" not in s and "www." not in s and "\u200b" not in s for s in got)
    many = parse_sources([f"Citation: s{i} - t" for i in range(30)])
    assert len(many) == MAX_SOURCES
    assert len(parse_sources(["Citation: " + "x" * 500])[0]) <= 120


def test_the_line_names_the_sources_or_says_none_were_named():
    assert sources_line(["a - b", "c"]) == "[web sources: a - b; c]"
    assert sources_line([]) == "[web sources: not named]"
    assert web_of(WEB) == {"web": True, "sources": WEB.sources}
    assert web_of(Reply(text="x", backend="f", complete=True, seconds=0)) is None


# ---------- serve ----------
def web_fake(fb, sources=("yahoo - Markets today",)):
    def cited(p, n):
        fb.markers, fb.sources = ["web_citation"], list(sources)
        return "The index closed higher."

    def plain(p, n):
        fb.markers, fb.sources = [], []
        return "No web here."
    return cited, plain


@pytest.mark.model("CM-68")
def test_serve_adds_the_line_and_the_field_and_the_echo_keeps_the_same_chat(tmp_path):
    svc, fb = make(tmp_path)
    cited, plain = web_fake(fb)
    fb.script = [cited, plain]
    text, usage = svc.complete(body(("user", "markets?")))
    assert text.endswith("\n\n[web sources: yahoo - Markets today]")
    out = completion(text, usage, body(("user", "markets?")))
    assert out["copuppet"] == {"web": True, "sources": ["yahoo - Markets today"]} and "copuppet" not in out["usage"]
    text2, usage2 = svc.complete(body(("user", "markets?"), ("assistant", text), ("user", "and now?")))
    assert fb.chats == 1 and text2 == "No web here." and "copuppet" not in completion(text2, usage2, body())
    assert "web sources" not in fb.sent[-1][1]                      # only the new message went to Copilot


def test_serve_without_the_line_still_sets_the_field(tmp_path):
    svc, fb = make(tmp_path)
    svc.sources_line = False
    cited, _ = web_fake(fb, sources=())
    fb.script = [cited]
    text, usage = svc.complete(body(("user", "markets?")))
    assert text == "The index closed higher." and usage["copuppet"] == {"web": True, "sources": []}


def test_the_stream_carries_the_field_on_its_last_chunk(tmp_path):
    svc, fb = make(tmp_path)
    cited, _ = web_fake(fb)
    fb.script = [cited]
    srv = LoopbackServer(("127.0.0.1", 0), lambda *a: None)
    port = srv.server_address[1]
    srv.RequestHandlerClass = make_handler(svc, "tok", port)
    srv.conn_slots = threading.BoundedSemaphore(8)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
        conn.request("POST", "/v1/chat/completions", body=json.dumps({**body(("user", "m?")), "stream": True}),
                     headers={"Host": f"127.0.0.1:{port}", "Authorization": "Bearer tok",
                              "Content-Type": "application/json"})
        lines = [x[6:] for x in conn.getresponse().read().decode().split("\n") if x.startswith("data: {")]
        chunks = [json.loads(x) for x in lines]
        text = "".join(c["choices"][0]["delta"].get("content", "") for c in chunks if c.get("choices"))
        last = next(c for c in chunks if c.get("choices") and c["choices"][0].get("finish_reason"))
        assert text.endswith("[web sources: yahoo - Markets today]")
        assert last["copuppet"] == {"web": True, "sources": ["yahoo - Markets today"]}
        assert all("copuppet" not in c for c in chunks if c is not last)
    finally:
        srv.shutdown()
        srv.server_close()


# ---------- MCP, ledger, API, app ----------
def test_mcp_replies_carry_the_line_and_the_fields():
    from copuppet.mcp_server import _reply_dict
    d = _reply_dict(WEB)
    assert d["web"] is True and d["sources"] == WEB.sources
    assert d["copilot_output"].endswith("[web sources: yahoo - Markets today; federalreserve.gov - Rates]")
    plain = _reply_dict(Reply(text="x", backend="f", complete=True, seconds=0))
    assert plain["web"] is False and plain["copilot_output"] == "x"


def test_the_ledger_and_the_api_keep_the_sources(tmp_path):
    from copuppet.api import Answer
    led = Ledger(tmp_path / "l.jsonl")
    led.reply(1, WEB)
    rec = [json.loads(x) for x in (tmp_path / "l.jsonl").read_text(encoding="utf-8").splitlines()][-1]["data"]
    assert rec["sources"] == WEB.sources
    a = Answer(WEB)
    assert a.web and a.sources == WEB.sources and str(a) == WEB.text


def test_the_app_reply_event_lists_the_sources(tmp_path, monkeypatch):
    from test_app import FakeRunner

    import copuppet.skin
    from copuppet.app import server as S
    monkeypatch.setattr(copuppet.skin, "HOME", tmp_path / "home")
    monkeypatch.setattr(copuppet.skin, "CONFIG", tmp_path / "home" / "config.yaml")
    runner = FakeRunner(tmp_path, [WEB])
    app = S.App(runner, out=lambda s: None)
    got = []
    app.emit = got.append
    app.chat("markets?", new=True)
    for _ in range(100):
        if any(e["type"] == "reply" for e in got):
            break
        threading.Event().wait(0.05)
    ev = next(e for e in got if e["type"] == "reply")
    assert ev["web"] is True and ev["sources"] == WEB.sources
    app.close()


# ---------- skins that cannot see web answers (found live on Microsoft 365 Copilot) ----------
def test_an_em_dash_between_source_and_title_becomes_a_hyphen():
    assert parse_sources(["Citation: europa " + chr(0x2014) + " Monetary policy decisions"]) == \
        ["europa - Monetary policy decisions"]


def test_setup_writes_the_citation_hint():
    from copuppet.setup import SEEDS, skin_yaml
    sel = {"input": "#i", "reply": "[data-testid='markdown-reply']", "web_citation": SEEDS["web_citation"][0]}
    assert "web_citation" in skin_yaml("s", "https://x", sel, temporary="", account_kind="")


def test_doctor_warns_when_the_skin_cannot_see_web_answers_and_the_wizard_adds_it(tmp_path):
    import yaml

    import copuppet.install as inst
    from copuppet.setup import skin_yaml
    d = tmp_path / "skin"
    d.mkdir()
    (d / "skin.yaml").write_text(skin_yaml("s", "https://x", {"input": "#i", "reply": ".r"}, temporary="",
                                           account_kind=""), encoding="utf-8")
    c = inst.web_check(d)
    assert c.state == inst.WARN and "web_citation" in c.fix
    assert inst.add_web_citation(d) and inst.web_check(d).state == inst.OK
    text = (d / "skin.yaml").read_text(encoding="utf-8")
    assert text.startswith(inst.SETUP_HEAD) and yaml.safe_load(text)["backends"]["edge"]["selectors"]["reply"] == ".r"
    own = tmp_path / "own"
    own.mkdir()
    (own / "skin.yaml").write_text("# my own skin, with comments\nformat: 1\nname: o\nbackends: {edge: {}}\n",
                                   encoding="utf-8")
    assert inst.add_web_citation(own) is False and "my own skin" in (own / "skin.yaml").read_text(encoding="utf-8")
