"""Live red team 16 (2026-12-01) findings, #129: an aborted request must not spend a Copilot turn, and a stop where
no answer started must give the reason and next step that fit what the page showed."""
import http.client
import json
import socket
import threading
import time

import pytest
from test_serve import body, make

from copuppet.backends.edge_common import no_start_reason
from copuppet.serve import LoopbackServer, ServeError, make_handler


# ---------- an aborted request costs no Copilot turn ----------
@pytest.mark.model("CM-63")
def test_a_client_that_left_before_the_send_costs_nothing(tmp_path):
    svc, fb = make(tmp_path)
    with pytest.raises(ServeError) as e:
        svc.complete(body(("user", "hello")), gone=lambda: True)
    assert e.value.status == 499 and fb.sent == [] and svc.cancelled == 1
    assert not svc.pacing.sent and not svc.budget.day                 # neither paced nor charged
    entries = [json.loads(x) for f in tmp_path.glob("s*.jsonl") for x in f.read_text(encoding="utf-8").splitlines()]
    assert any(x["kind"] == "cancelled" for x in entries)
    text, _ = svc.complete(body(("user", "hello")), gone=lambda: False)
    assert text and len(fb.sent) == 1


@pytest.mark.model("CM-63")
def test_a_stream_aborted_while_it_waited_in_the_queue_never_reaches_copilot(tmp_path):
    release = threading.Event()

    def slow(p, n):
        release.wait(20)
        return "first answer"
    svc, fb = make(tmp_path, [slow, lambda p, n: "second answer"])
    srv = LoopbackServer(("127.0.0.1", 0), lambda *a: None)
    port = srv.server_address[1]
    srv.RequestHandlerClass = make_handler(svc, "tok", port)
    srv.conn_slots = threading.BoundedSemaphore(8)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def post(stream):
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
        conn.request("POST", "/v1/chat/completions",
                     body=json.dumps({**body(("user", "q")), "stream": stream}),
                     headers={"Host": f"127.0.0.1:{port}", "Authorization": "Bearer tok",
                              "Content-Type": "application/json"})
        return conn
    try:
        first = post(False)                              # holds the one Copilot worker
        deadline = time.time() + 10
        while not fb.sent and time.time() < deadline:
            time.sleep(0.05)
        second = post(True)                              # waits in the queue behind it
        time.sleep(0.5)
        second.sock.shutdown(socket.SHUT_RDWR)           # the client gives up (opencode's abort)
        second.close()
        time.sleep(0.3)
        release.set()
        assert first.getresponse().status == 200
        deadline = time.time() + 10
        while svc.cancelled == 0 and time.time() < deadline:
            time.sleep(0.05)
        assert svc.cancelled == 1 and len(fb.sent) == 1, fb.sent    # the second prompt never went to Copilot
    finally:
        release.set()
        srv.shutdown()
        srv.server_close()


# ---------- the right reason when no answer starts ----------
def test_a_received_message_without_an_answer_does_not_send_the_person_to_a_probe():
    r = no_start_reason(1, 0, ["Sorry, I can't help with that.\u200b"])
    assert "received the message" in r and "a probe will not help" in r
    assert "Sorry, I can't help with that." in r and "\u200b" not in r


def test_the_other_cases_name_their_own_next_step():
    assert "still in Copilot's editor" in no_start_reason(0, 42, []) and "--probe" in no_start_reason(0, 42, [])
    assert "no message appeared" in no_start_reason(0, 0, [])
    assert "it may have declined" in no_start_reason(None, 0, [])
    long = no_start_reason(1, 0, ["x" * 1000, "second", "third"])
    assert "x" * 161 not in long and "third" not in long
