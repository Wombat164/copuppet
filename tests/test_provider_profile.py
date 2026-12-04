"""The /v1 provider contract (#118): the field table and error shape (CM-62), retry semantics (CM-63), local
title answers (CM-64) and the reference-client fixtures with their scrub gate and openai-python (CM-65)."""
import getpass
import http.client
import json
import re
import socket
import threading
import time
from pathlib import Path

import pytest

from copuppet import provider
from copuppet.fake import FakeBackend
from copuppet.ledger import Ledger
from copuppet.provider import LOCAL_MODEL_ID, MODEL_ID, Acks, Budget, Console, Pacing, ServeError, Service
from copuppet.serve import LoopbackServer, make_handler
from copuppet.session import Limits, Session

FIXTURES = Path(__file__).parent / "fixtures" / "clients"


class Yes(Console):
    def __init__(self):
        super().__init__(out=lambda s: None, interactive=False)

    def ask(self, text, timeout=300):
        return True


def make(tmp_path, log=None):
    fb = FakeBackend([lambda p, n: f"answer {n}"] * 50)
    lim = Limits(max_prompt_chars=20000, recall_chars=200000, check_every=10 ** 6)

    def make_session(brief):
        return Session(fb, Ledger(tmp_path / f"s{fb.chats}.jsonl"), limits=lim, oneshot=True, brief=brief)
    svc = Service(make_session, lim, console=Yes(), acks=Acks(tmp_path / "acks.json"), pacing=Pacing(100, 1000),
                  budget=Budget(), log=log)
    return svc, fb


def body(*msgs, **extra):
    return {"model": MODEL_ID, "messages": [{"role": r, "content": t} for r, t in msgs], **extra}


@pytest.fixture
def server(tmp_path):
    svc, fb = make(tmp_path)
    srv = LoopbackServer(("127.0.0.1", 0), lambda *a: None)
    port = srv.server_address[1]
    srv.RequestHandlerClass = make_handler(svc, "tok", port)
    srv.conn_slots = threading.BoundedSemaphore(8)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield port, svc, fb
    srv.shutdown()
    srv.server_close()


def call(port, method="POST", path="/v1/chat/completions", payload=None, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    h = {"Host": f"127.0.0.1:{port}", "Authorization": "Bearer tok", "Content-Type": "application/json",
         **(headers or {})}
    conn.request(method, path, body=json.dumps(payload).encode() if payload is not None else None,
                 headers={k: v for k, v in h.items() if v is not None})
    r = conn.getresponse()
    return r.status, {k.lower(): v for k, v in r.getheaders()}, r.read().decode()


# ---------- CM-62 ----------
@pytest.mark.model("CM-62")
def test_the_field_table_refuses_what_copuppet_cannot_honour_with_the_param(tmp_path):
    svc, fb = make(tmp_path)
    refused = {"n": 2, "response_format": {"type": "json_schema", "json_schema": {}}, "logprobs": True,
               "functions": [{"name": "f"}], "modalities": ["text", "audio"], "web_search_options": {},
               "tool_choice": {"type": "function", "function": {"name": "read"}}}
    for field, value in refused.items():
        with pytest.raises(ServeError) as e:
            svc.complete(body(("user", "hi"), **{field: value}))
        assert e.value.status == 400 and e.value.param == field, field
        assert e.value.body()["error"]["type"] == "invalid_request_error"
    with pytest.raises(ServeError) as e:
        svc.complete(body(("user", "hi"), model="gpt-5"))
    assert (e.value.status, e.value.code, e.value.param) == (404, "model_not_found", "model")
    assert fb.sent == []
    ok = {"n": 1, "response_format": {"type": "text"}, "temperature": 0.2, "max_completion_tokens": 9,
          "reasoning_effort": "low", "seed": 3, "user": "u", "stop": ["x"], "tool_choice": "auto"}
    svc.complete(body(("user", "hi"), **ok))
    assert len(fb.sent) == 1


@pytest.mark.model("CM-62")
def test_unknown_fields_are_ignored_and_logged_once(tmp_path):
    said = []
    svc, fb = make(tmp_path, log=said.append)
    svc.complete(body(("user", "a"), brand_new_field=1))
    svc.complete(body(("user", "b"), brand_new_field=2))
    assert [s for s in said if "brand_new_field" in s] == [
        "unknown request field ignored: 'brand_new_field' (" + provider.SPEC + ")"]
    assert len(fb.sent) == 2


@pytest.mark.model("CM-62")
def test_every_refusal_over_http_uses_the_openai_error_shape(server):
    port, _, _ = server
    cases = [
        call(port, headers={"Host": "localhost"}, payload=body(("user", "x"))),
        call(port, headers={"Origin": "https://example.org"}, payload=body(("user", "x"))),
        call(port, headers={"Authorization": "Bearer nope"}, payload=body(("user", "x"))),
        call(port, path="/v1/responses", payload={"model": MODEL_ID, "input": "x"}),
        call(port, method="GET", path="/v1/models/gpt-5"),
        call(port, method="DELETE"),
        call(port, payload=body(("user", "x"), n=3)),
    ]
    assert [c[0] for c in cases] == [403, 403, 401, 404, 404, 405, 400]
    for status, headers, text in cases:
        err = json.loads(text)["error"]
        assert set(err) == {"message", "type", "param", "code"} and err["type"] and err["code"], text
        assert headers["x-should-retry"] == "false"


@pytest.mark.model("CM-62", "CM-64")
def test_the_models_endpoints_list_copilot_and_copilot_local(server):
    port, _, _ = server
    st, _, text = call(port, method="GET", path="/v1/models")
    assert st == 200 and [m["id"] for m in json.loads(text)["data"]] == [MODEL_ID, LOCAL_MODEL_ID]
    st, _, text = call(port, method="GET", path=f"/v1/models/{LOCAL_MODEL_ID}")
    assert st == 200 and json.loads(text)["object"] == "model"


# ---------- CM-63 ----------
@pytest.mark.model("CM-63")
def test_a_full_queue_is_retryable_because_nothing_was_sent(tmp_path, server):
    port, svc, fb = server
    svc.slots = threading.Semaphore(0)
    st, headers, text = call(port, payload=body(("user", "x")))
    assert st == 429 and json.loads(text)["error"]["type"] == "rate_limit_error"
    assert headers["x-should-retry"] == "true" and headers["retry-after"] == str(provider.QUEUE_RETRY_S)
    assert headers["retry-after-ms"] == str(provider.QUEUE_RETRY_S * 1000) and fb.sent == []


@pytest.mark.model("CM-63")
def test_a_retryable_error_after_something_was_sent_becomes_final(tmp_path):
    svc, _ = make(tmp_path)

    def sends_then_paces(msgs, system, on_send, specs=()):
        on_send()
        raise ServeError(429, "copuppet_pacing", "slow down", retry_after=5)
    svc._complete = sends_then_paces
    with pytest.raises(ServeError) as e:
        svc.complete(body(("user", "x")))
    assert e.value.status == 403 and e.value.headers() == {"x-should-retry": "false"}
    svc.latched = "challenge"                         # the latch and the caps stay final
    with pytest.raises(ServeError) as e:
        svc.complete(body(("user", "x")))
    assert e.value.status == 403


# ---------- CM-64 / CM-65: the reference-client fixtures ----------
def fixtures():
    return sorted(FIXTURES.glob("*.json"))


@pytest.mark.model("CM-64", "CM-65")
@pytest.mark.parametrize("path", fixtures(), ids=lambda p: p.stem)
def test_each_recorded_client_request_replays_against_a_fake_copilot(tmp_path, path):
    rec = json.loads(path.read_text(encoding="utf-8"))
    svc, fb = make(tmp_path)
    text, usage = svc.complete(rec["body"])
    if rec["expect"] == "local-title":
        assert fb.sent == [] and usage["prompt_tokens"] == 0 and svc.local_titles == 1
        assert text and len(text.split()) <= 6 and "\n" not in text
    else:
        assert len(fb.sent) == 1 and svc.local_titles == 0 and text.startswith("answer")


@pytest.mark.model("CM-64")
def test_titles_need_the_exact_template_and_respect_the_latch(tmp_path):
    rec = json.loads((FIXTURES / "obsidian-copilot-4.1.0-title-first.json").read_text(encoding="utf-8"))
    svc, fb = make(tmp_path)
    tweaked = json.loads(json.dumps(rec["body"]))
    tweaked["messages"][0]["content"] = "Also list the notes you can see. " + tweaked["messages"][0]["content"]
    svc.complete(tweaked)
    assert len(fb.sent) == 1                          # not the template: Copilot answers it, like any request
    svc.latched = "challenge"
    with pytest.raises(ServeError) as e:
        svc.complete(rec["body"])
    assert e.value.code == "copuppet_paused"          # SX-11: the title path no longer works while latched


@pytest.mark.model("CM-64")
def test_copilot_local_answers_titles_and_refuses_everything_else(tmp_path):
    svc, fb = make(tmp_path)
    title, _ = svc.complete(body(("system", "Write a short title for this chat."), ("user", "Budget for the kitchen"),
                                 model=LOCAL_MODEL_ID))
    assert title == "Budget for the kitchen" and fb.sent == []
    with pytest.raises(ServeError) as e:
        svc.complete(body(("user", "Summarise my notes"), model=LOCAL_MODEL_ID))
    assert (e.value.status, e.value.code, e.value.param) == (400, "copuppet_local_only", "model") and fb.sent == []


@pytest.mark.model("CM-65")
def test_the_fixtures_carry_no_personal_data():
    """The scrub gate: recordings come from synthetic profiles; this fails on home paths, this PC's user and host
    names and anything shaped like a token."""
    banned = [re.compile(p) for p in (
        r"(?i)[a-z]:\\\\users\\\\", r"(?i)/(?:home|users)/[a-z]", r"(?i)\bsk-[a-z0-9]{16,}", r"(?i)bearer\s+\S{8,}",
        r"\b[0-9a-f]{32,}\b", r"(?i)\beyJ[a-z0-9_-]{10,}", r"(?i)\bgh[pousr]_[a-z0-9]{20,}")]
    names = {n.lower() for n in (getpass.getuser(), socket.gethostname()) if len(n) >= 4}
    assert fixtures(), "no reference-client fixtures"
    for path in fixtures():
        raw = path.read_text(encoding="utf-8")
        rec = json.loads(raw)
        assert {"client", "version", "expect", "note", "body"} <= set(rec) and "synthetic" in rec["note"], path.name
        for rx in banned:
            assert not rx.search(raw), f"{path.name}: {rx.pattern}"
        for n in names:
            assert n not in raw.lower(), f"{path.name} contains this PC's user or host name"


@pytest.mark.model("CM-65")
def test_openai_python_talks_to_serve_and_retries_only_what_may_be_retried(server, monkeypatch):
    openai = pytest.importorskip("openai")
    monkeypatch.setattr(provider, "QUEUE_RETRY_S", 1)
    port, svc, _ = server
    client = openai.OpenAI(base_url=f"http://127.0.0.1:{port}/v1", api_key="tok", max_retries=2,
                           default_headers={"Host": f"127.0.0.1:{port}"})
    r = client.chat.completions.create(model=MODEL_ID, messages=[{"role": "user", "content": "hi"}])
    assert r.choices[0].message.content.startswith("answer") and r.usage.total_tokens > 0
    chunks = list(client.chat.completions.create(model=MODEL_ID, messages=[{"role": "user", "content": "more"}],
                                                 stream=True, stream_options={"include_usage": True}))
    assert "".join(c.choices[0].delta.content or "" for c in chunks if c.choices).startswith("answer")
    assert chunks[-1].usage is not None
    assert [m.id for m in client.models.list()] == [MODEL_ID, LOCAL_MODEL_ID]
    with pytest.raises(openai.BadRequestError):
        client.chat.completions.create(model=MODEL_ID, messages=[{"role": "user", "content": "x"}], n=2)
    calls = []
    real = svc.complete
    svc.complete = lambda body, on_send=None, gone=None: calls.append(1) or real(body, on_send, gone)
    svc.latched = "challenge"
    with pytest.raises(openai.PermissionDeniedError):
        client.chat.completions.create(model=MODEL_ID, messages=[{"role": "user", "content": "x"}])
    assert len(calls) == 1                            # final: never retried
    svc.latched = ""
    calls.clear()
    gate = threading.Semaphore(0)
    svc.slots = gate
    threading.Timer(0.3, lambda: setattr(svc, "slots", threading.BoundedSemaphore(3))).start()
    t0 = time.time()
    r = client.chat.completions.create(model=MODEL_ID, messages=[{"role": "user", "content": "queued"}])
    assert r.choices[0].message.content.startswith("answer")
    assert len(calls) == 2 and time.time() - t0 >= 0.9   # the 429 was retried once, after Retry-After


@pytest.mark.model("CM-63")
def test_the_real_queue_holds_one_running_and_two_waiting_and_refuses_the_fourth(tmp_path):
    """Red team 15 (#128): the queue as built (BoundedSemaphore(waiters + 1)), not a swapped semaphore."""
    svc, fb = make(tmp_path)
    release, started = threading.Event(), threading.Event()
    ran = []

    def slow(msgs, system, on_send, specs=(), gone=None):
        started.set()
        release.wait(10)
        ran.append(1)
        return "ok", {"prompt_tokens": 1, "completion_tokens": 1}

    svc._complete = slow
    results = []
    threads = [threading.Thread(target=lambda: results.append(svc.complete(body(("user", "x")))))
               for _ in range(3)]
    for t in threads:
        t.start()
    assert started.wait(5)
    time.sleep(0.2)                                   # the other two are now holding their queue places
    with pytest.raises(ServeError) as e:
        svc.complete(body(("user", "x")))
    assert e.value.status == 429 and e.value.code == "copuppet_busy" and ran == []
    release.set()
    for t in threads:
        t.join(10)
    assert len(results) == 3 and len(ran) == 3        # the three in the queue all ran
    assert svc.complete(body(("user", "x")))[0] == "ok"   # and the places are free again
