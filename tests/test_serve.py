"""copuppet serve (provider mode rung 1) on the fake backend: transcript mapping, opencode's extra requests, limits,
the latch, egress acknowledgement, and the HTTP guards (docs/model.md, Provider mode; CM-19 to CM-27)."""
import http.client
import json
import socket
import threading

import pytest

from copuppet.fake import FakeBackend
from copuppet.ledger import Ledger
from copuppet.serve import (MODEL_ID, Acks, Budget, Console, LoopbackServer, Pacing, ServeError, Service,
                            context_tokens, make_handler, opencode_config)
from copuppet.session import Limits, Session

SYSTEM = "You are an AI agent running in OpenCode.\nInstructions from: C:\\Users\\me\\AGENTS.md\nbe brief\n<env>cwd</env>"
TITLE_SYSTEM = "You name conversations so the user can find them later in a list of past sessions."
TEMPLATE = "\n".join(["## Objective", "- x", "## Requirements", "- (none)", "## Decisions", "- (none)", "## Work State",
                      "### Completed", "- (none)", "## Next Move", "1. (none)", "## Relevant Files", "- (none)",
                      "## Important Context", "- (none)"])


class Yes(Console):
    def __init__(self, answer=True):
        super().__init__(out=lambda s: self.said.append(s), interactive=False)
        self.said, self.answer, self.asked = [], answer, 0

    def ask(self, text, timeout=300):
        self.asked += 1
        return self.answer


def make(tmp_path, script=None, *, limits=None, console=None, pacing=None, budget=None):
    fb = FakeBackend(script or [lambda p, n: f"answer {n}"] * 50)
    lim = limits or Limits(max_prompt_chars=20000, recall_chars=200000, check_every=10 ** 6)

    def make_session(brief):
        return Session(fb, Ledger(tmp_path / f"s{fb.chats}.jsonl"), limits=lim, oneshot=True, brief=brief)
    svc = Service(make_session, lim, console=console or Yes(), acks=Acks(tmp_path / "acks.json"),
                  pacing=pacing or Pacing(100, 1000), budget=budget or Budget())
    return svc, fb


def body(*msgs):
    return {"model": MODEL_ID, "messages": [{"role": r, "content": t} for r, t in msgs]}


# ---------- CM-19: the transcript maps onto one chat; only the new tail is sent ----------
@pytest.mark.model("CM-19")
def test_a_continued_transcript_sends_only_the_new_message_in_the_same_chat(tmp_path):
    svc, fb = make(tmp_path)
    a1, _ = svc.complete(body(("system", SYSTEM), ("user", "first")))
    a2, _ = svc.complete(body(("system", SYSTEM), ("user", "first"), ("assistant", a1), ("user", "second")))
    assert fb.chats == 1 and fb.sent[-1] == (1, "second") and a2
    assert "be brief" in fb.sent[0][1] and "first" in fb.sent[0][1]          # the fresh chat got the whole transcript


@pytest.mark.model("CM-19")
def test_an_edited_history_starts_a_fresh_chat_with_the_whole_transcript(tmp_path):
    svc, fb = make(tmp_path)
    a1, _ = svc.complete(body(("system", SYSTEM), ("user", "first")))
    svc.complete(body(("system", SYSTEM), ("user", "first"), ("assistant", a1 + " (edited)"), ("user", "second")))
    assert fb.chats == 2 and "(edited)" in fb.sent[-1][1] and "second" in fb.sent[-1][1]


# ---------- CM-25: titles never reach Copilot ----------
@pytest.mark.model("CM-25")
def test_title_requests_are_answered_locally(tmp_path):
    svc, fb = make(tmp_path)
    title, usage = svc.complete(body(("system", TITLE_SYSTEM),
                                     ("user", "Here is the first message:\n<message>\nFix the login page bug now please today\n</message>")))
    assert title == "Fix the login page bug now" and fb.sent == [] and usage["prompt_tokens"] == 0


# ---------- CM-22: too long for a fresh chat ----------
@pytest.mark.model("CM-22")
def test_a_transcript_longer_than_one_prompt_is_context_length_exceeded(tmp_path):
    svc, fb = make(tmp_path, limits=Limits(max_prompt_chars=500, recall_chars=200000, check_every=10 ** 6))
    with pytest.raises(ServeError) as e:
        svc.complete(body(("system", SYSTEM), ("user", "x" * 600)))
    assert e.value.status == 400 and e.value.code == "context_length_exceeded" and fb.sent == []


# ---------- CM-24: opencode's compaction template ----------
@pytest.mark.model("CM-24")
def test_a_summary_missing_sections_is_asked_again_once(tmp_path):
    replies = iter(["answer", "## Objective only", TEMPLATE])
    svc, fb = make(tmp_path, [lambda p, n: next(replies)] * 5)
    a1, _ = svc.complete(body(("user", "hello")))
    text, _ = svc.complete(body(("user", "hello"), ("assistant", a1),
                                ("user", "You MUST summarize the conversation above into a structured summary")))
    assert text == TEMPLATE and fb.chats == 1 and "missing these sections" in fb.sent[-1][1]


@pytest.mark.model("CM-24")
def test_a_summary_that_stays_wrong_is_a_clear_error(tmp_path):
    svc, _ = make(tmp_path, [lambda p, n: "## Objective only"] * 5)
    with pytest.raises(ServeError) as e:
        svc.complete(body(("user", "You MUST summarize the conversation above into a structured summary")))
    assert e.value.code == "copuppet_summary" and svc.conv is None


# ---------- CM-21: usage from what the chat holds ----------
@pytest.mark.model("CM-21")
def test_usage_reports_what_the_chat_holds_never_zero(tmp_path):
    svc, _ = make(tmp_path)
    a1, u1 = svc.complete(body(("user", "x" * 400)))
    _, u2 = svc.complete(body(("user", "x" * 400), ("assistant", a1), ("user", "y" * 400)))
    assert u1["prompt_tokens"] > 0 and u2["prompt_tokens"] > u1["prompt_tokens"]


# ---------- CM-26: the client's instructions go out only after the person's OK ----------
@pytest.mark.model("CM-26")
def test_instruction_files_need_a_one_time_ok(tmp_path):
    svc, fb = make(tmp_path, console=Yes(False))
    with pytest.raises(ServeError) as e:
        svc.complete(body(("system", SYSTEM), ("user", "hi")))
    assert e.value.code == "copuppet_egress_declined" and fb.sent == []
    yes = Yes(True)
    svc2, fb2 = make(tmp_path, console=yes)
    svc2.complete(body(("system", SYSTEM), ("user", "hi")))
    svc2.drop()
    svc2.complete(body(("system", SYSTEM), ("user", "again")))
    assert yes.asked == 1 and fb2.chats == 2                                 # remembered for the same sources


# ---------- decisions 5 and 7: the latch and pacing ----------
@pytest.mark.model("I12")
def test_a_challenge_latches_until_cleared_at_the_console(tmp_path):
    svc, fb = make(tmp_path)
    svc.complete(body(("user", "hi")))
    fb.markers = ["challenge_marker"]
    with pytest.raises(ServeError) as e:
        svc.complete(body(("user", "again")))
    sent = len(fb.sent)
    fb.markers = []
    with pytest.raises(ServeError) as e2:
        svc.complete(body(("user", "third")))
    assert e.value.code == e2.value.code == "copuppet_paused" and e.value.status == 403 and len(fb.sent) == sent
    svc.clear()
    assert svc.complete(body(("user", "fourth")))[0]


def test_pacing_refuses_with_a_non_retryable_error():
    p = Pacing(per_minute=2, per_day=5, clock=lambda: 1000.0)
    p.take()
    p.take()
    with pytest.raises(ServeError) as e:
        p.take()
    assert e.value.status == 403 and e.value.code == "copuppet_pacing"


def test_budget_per_conversation_and_day():
    b = Budget(per_conversation=100, per_day=150, clock=lambda: 0.0)
    b.charge(0, 90)
    with pytest.raises(ServeError):
        b.charge(90, 20)
    with pytest.raises(ServeError):
        b.charge(0, 70)


# ---------- CM-20 and CM-27: the printed opencode config ----------
@pytest.mark.model("CM-20", "CM-27")
def test_the_printed_config_bounds_the_context_and_turns_tools_off():
    lim = Limits(max_prompt_chars=115164, recall_chars=377998)
    cfg = opencode_config(18470, lim)
    model = cfg["provider"]["copuppet"]["models"][MODEL_ID]
    assert model["limit"]["context"] == context_tokens(lim) == int(min(115164, 188999) / 4 / 0.85)
    assert cfg["agent"]["copuppet"]["tools"] == {"*": False}
    assert cfg["provider"]["copuppet"]["options"]["apiKey"] == "{file:~/.copuppet/serve-token}"


# ---------- HTTP: loopback, token, Host, Origin, sizes, streaming ----------
@pytest.fixture
def server(tmp_path):
    svc, fb = make(tmp_path)
    srv = LoopbackServer(("127.0.0.1", 0), lambda *a: None)
    port = srv.server_address[1]
    srv.RequestHandlerClass = make_handler(svc, "tok", port)
    srv.conn_slots = threading.BoundedSemaphore(8)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield port, fb
    srv.shutdown()
    srv.server_close()


def call(port, method="POST", path="/v1/chat/completions", payload=None, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    data = json.dumps(payload).encode() if payload is not None else None
    h = {"Host": f"127.0.0.1:{port}", "Authorization": "Bearer tok", "Content-Type": "application/json"}
    h.update(headers or {})
    h = {k: v for k, v in h.items() if v is not None}
    conn.request(method, path, body=data, headers=h)
    r = conn.getresponse()
    return r.status, r.read().decode()


def test_http_answers_and_guards(server):
    port, fb = server
    st, text = call(port, payload=body(("user", "hi")))
    assert st == 200 and json.loads(text)["choices"][0]["message"]["content"]
    assert call(port, payload=body(("user", "hi")), headers={"Authorization": None})[0] == 401
    assert call(port, payload=body(("user", "hi")), headers={"Host": "localhost"})[0] == 403
    assert call(port, payload=body(("user", "hi")), headers={"Origin": "https://evil.example"})[0] == 403
    assert call(port, method="OPTIONS")[0] == 405
    st, text = call(port, method="GET", path="/v1/models")
    assert st == 200 and json.loads(text)["data"][0]["id"] == MODEL_ID


def test_streaming_sends_content_usage_and_done(server):
    port, _ = server
    st, text = call(port, payload={**body(("user", "hi")), "stream": True})
    events = [json.loads(ln[6:]) for ln in text.splitlines() if ln.startswith("data: {")]
    assert st == 200 and text.rstrip().endswith("data: [DONE]")
    assert any(e["choices"] and e["choices"][0]["delta"].get("content") for e in events)
    assert events[-1]["usage"]["prompt_tokens"] > 0


def test_streaming_keeps_the_http_status_of_early_errors(server):
    port, _ = server
    st, text = call(port, payload={**body(("user", "x" * 30000)), "stream": True})
    assert st == 400 and json.loads(text)["error"]["code"] == "context_length_exceeded"


def test_a_second_process_cannot_bind_the_same_port(server):
    port, _ = server
    s = socket.socket()
    try:
        with pytest.raises(OSError):
            s.bind(("127.0.0.1", port))
    finally:
        s.close()
