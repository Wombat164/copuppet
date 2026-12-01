"""The backend conformance suite (#116; CM-59): one set of obligations, run against every backend through a small
"world" that can change the page state. Obligations are declared per backend kind, never skipped:

- every backend: the contract shapes, a stale chat handle is refused, a changed model label is refused (I9);
- backends with page state (fake, edge): signed out or no longer temporary refuses the send (I7), a challenge
  marker refuses it (I12);
- backends that read a page (edge): reply binding (I8, I10, I11), code blocks read from the DOM, and the web
  citation marker (CM-68).

The Edge backend runs for real (headless Edge via Playwright, a throwaway profile) against tests/fixtures/edge/
sim.html, a stand-in built from Copilot's recorded DOM behaviour with generic selectors (no skin is involved).
In CI the Edge world must run: a missing browser or Playwright fails the build there.
"""
import functools
import http.server
import os
import threading
import time
from pathlib import Path

import pytest

from copuppet.backend import BackendError, ChatHandle, Probe, Reply
from copuppet.fake import FakeBackend
from copuppet.relay import Relay, RelayBackend, ReplayBackend

SIM = Path(__file__).parent / "fixtures" / "edge"
SELECTORS = {
    "input": "#editor", "send": "#send", "busy": "#stop:not(.hidden)", "done": ".done-mark", "reply": ".reply",
    "user_message": ".umsg", "temporary_chat": "#temp", "temporary_on": "#temp[aria-pressed='true']",
    "signed_in": "#account:not(.hidden)", "model": "#model", "code": ".code", "code_text": ".code-text",
    "challenge_marker": "#challenge:not(.hidden)", "web_citation": "[data-last] [aria-label^='Citation:']",
}


# ---------- worlds ----------
class FakeWorld:
    kinds = frozenset({"common", "state"})

    def __init__(self, tmp):
        self.backend = FakeBackend([])

    def script(self, texts):
        self.backend.script.extend(texts)

    def signed_out(self):
        self.backend.signed_in = False

    def not_temporary(self):
        self.backend.temporary = False

    def model(self, label):
        self.backend.model_label = label

    def challenge(self):
        self.backend.markers = ["challenge_marker"]

    def close(self):
        self.backend.close()


class RelayWorld:
    """A relay with a stand-in thread that answers from the script (and can change the model label, I9)."""
    kinds = frozenset({"common"})

    def __init__(self, tmp):
        self.relay = Relay.start(tmp / "relay", seed=3)
        self.backend = RelayBackend({"_relay": self.relay, "reply_seconds": 10})
        self.queue, self.label = [], None
        self.stop = threading.Event()
        threading.Thread(target=self._answer, daemon=True).start()

    def _answer(self):
        side = Relay.attach(self.relay.run.parent)
        while not self.stop.is_set():
            for item in side.pending("copilot"):
                if self.queue:
                    meta = {"model_label": self.label} if self.label else None
                    try:
                        side.answer(item["id"], self.queue.pop(0), meta)
                    except BackendError:
                        pass
            time.sleep(0.03)

    def script(self, texts):
        self.queue.extend(texts)

    def model(self, label):
        # the relay learns a new label from an answer (as Copilot's page shows it after a reply)
        self.label = label
        chat = ChatHandle(chat_id=self.backend.chats, started_at=0, temporary=True,
                          model_label=self.backend.model_label)
        self.queue.append("this answer comes from the new model")
        self.backend.send(chat, "trigger the label change")

    def close(self):
        self.stop.set()


class EdgeWorld:
    kinds = frozenset({"common", "state", "dom"})

    def __init__(self, tmp, port):
        from copuppet.backends.edge import EdgeBackend
        self.backend = EdgeBackend({
            "url": f"http://127.0.0.1:{port}/sim.html", "hosts": [f"127.0.0.1:{port}"], "selectors": SELECTORS,
            "profile_dir": str(tmp / "edge-profile"), "display": "headless", "input_mode": "auto",
            "timeouts": {"reply_seconds": 15, "start_seconds": 2, "settle_seconds": 0.5, "rerender_seconds": 1},
        })

    def _js(self, code, arg=None):
        return self.backend.page.evaluate(code, arg)

    def script(self, texts):
        self._js("t => window.sim.queue.push(...t)", list(texts))

    def flags(self, **f):
        self._js("f => Object.assign(window.sim.flags, f)", f)

    def submits(self):
        return self._js("() => window.sim.submits")

    def signed_out(self):
        self._js("() => document.getElementById('account').classList.add('hidden')")

    def not_temporary(self):
        self._js("() => document.getElementById('temp').setAttribute('aria-pressed', 'false')")

    def model(self, label):
        self._js("l => { document.getElementById('model').textContent = l; }", label)

    def challenge(self):
        self._js("() => document.getElementById('challenge').classList.remove('hidden')")

    def close(self):
        self.backend.close()


def _edge_available() -> str:
    try:
        import playwright  # noqa: F401
    except ImportError:
        return "Playwright is not installed (pip install copuppet[edge])"
    return ""


@pytest.fixture(scope="module")
def sim_server():
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(SIM))
    handler.log_message = lambda *a: None
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv.server_address[1]
    srv.shutdown()
    srv.server_close()


@pytest.fixture(scope="module")
def edge_world(sim_server, tmp_path_factory):
    why = _edge_available()
    if why:
        if os.environ.get("CI"):
            pytest.fail(f"the Edge backend must pass the suite in CI (CM-59): {why}")
        pytest.skip(why)
    w = EdgeWorld(tmp_path_factory.mktemp("edge"), sim_server)
    yield w
    w.close()


@pytest.fixture(params=["fake", "relay", "edge"])
def world(request, tmp_path):
    if request.param == "edge":
        return request.getfixturevalue("edge_world")
    w = {"fake": FakeWorld, "relay": RelayWorld}[request.param](tmp_path)
    request.addfinalizer(w.close)
    return w


def needs(world, kind):
    """Obligations are declared per backend kind: a world without the kind has no such state to test."""
    return kind in world.kinds


# ---------- every backend ----------
@pytest.mark.model("CM-59")
def test_the_contract_shapes(world):
    b = world.backend
    c1 = b.new_chat(temporary=True)
    world.script(["first answer"])
    assert isinstance(c1, ChatHandle) and c1.temporary and c1.model_label
    p = b.probe()
    assert isinstance(p, Probe) and isinstance(p.markers, list) and p.model_label == c1.model_label
    r = b.send(c1, "hello")
    assert isinstance(r, Reply) and r.complete and r.bound and r.text.startswith("first answer")
    c2 = b.new_chat(temporary=True)
    assert c2.chat_id == c1.chat_id + 1


@pytest.mark.model("CM-59")
def test_a_stale_chat_handle_is_refused(world):
    b = world.backend
    old = b.new_chat(temporary=True)
    b.new_chat(temporary=True)
    world.script(["never"])
    with pytest.raises(BackendError, match="no longer the open chat"):
        b.send(old, "into the old chat")


@pytest.mark.model("CM-59", "I9")
def test_a_changed_model_label_is_refused(world):
    b = world.backend
    chat = b.new_chat(temporary=True)
    world.model("Another model")
    world.script(["never"])
    with pytest.raises(BackendError, match="model"):
        b.send(chat, "hello")


# ---------- backends with page state ----------
@pytest.mark.model("CM-59", "I7")
@pytest.mark.parametrize("change", ["signed_out", "not_temporary"])
def test_signed_out_or_no_longer_temporary_refuses_the_send(world, change):
    if not needs(world, "state"):
        assert world.kinds == {"common"}                   # the relay stand-in has no page state to lose
        return
    b = world.backend
    chat = b.new_chat(temporary=True)
    getattr(world, change)()
    world.script(["never"])
    with pytest.raises(BackendError):
        b.send(chat, "hello")


@pytest.mark.model("CM-59", "I12")
def test_a_challenge_marker_refuses_the_send(world):
    if not needs(world, "state"):
        assert world.kinds == {"common"}
        return
    b = world.backend
    chat = b.new_chat(temporary=True)
    world.challenge()
    world.script(["never"])
    with pytest.raises(BackendError, match="challenge"):
        b.send(chat, "hello")


# ---------- backends that read a page ----------
@pytest.mark.model("CM-59", "I8")
def test_one_answer_rendered_as_two_nodes_is_joined_in_page_order(edge_world):
    b = edge_world.backend
    chat = b.new_chat(temporary=True)
    edge_world.script(["The first half of the answer and then the second half of it."])
    edge_world.flags(split=True)
    r = b.send(chat, "split please")
    assert r.complete and r.bound
    assert "The first half" in r.text and "second half of it." in r.text
    assert r.text.index("The first half") < r.text.index("second half")


@pytest.mark.model("CM-59", "I10")
def test_a_submit_that_sent_nothing_is_resubmitted_once(edge_world):
    b = edge_world.backend
    chat = b.new_chat(temporary=True)
    edge_world.script(["after the resubmit"])
    edge_world.flags(drop=True)
    r = b.send(chat, "dropped at first")
    assert r.text.startswith("after the resubmit") and edge_world.submits() == 2
    assert any("resubmitted once" in n for n in r.notes)


@pytest.mark.model("CM-59", "I10")
def test_a_sent_prompt_without_an_answer_is_never_resubmitted(edge_world):
    b = edge_world.backend
    chat = b.new_chat(temporary=True)
    edge_world.flags(userOnly=True)
    from copuppet.backend import NotStarted
    with pytest.raises(NotStarted, match="received the message but started no answer") as e:
        b.send(chat, "sent but unanswered")
    assert edge_world.submits() == 1                         # proof of a send: never typed in twice
    assert "probe will not help" in str(e.value) and e.value.sent is True   # #129: the next step fits


@pytest.mark.model("CM-59", "I11")
def test_a_node_before_this_turns_message_makes_the_reply_unbound(edge_world):
    b = edge_world.backend
    chat = b.new_chat(temporary=True)
    edge_world.script(["mine"])
    edge_world.flags(stray=True)
    r = b.send(chat, "with a stray node")
    assert r.bound is False


@pytest.mark.model("CM-59", "I10")
def test_a_message_that_stays_in_the_editor_is_a_typed_not_started(edge_world):
    from copuppet.backend import NotStarted
    b = edge_world.backend
    chat = b.new_chat(temporary=True)
    edge_world.flags(stuck=True)
    try:
        with pytest.raises(NotStarted) as e:
            b.send(chat, "this one stays in the editor")
        assert e.value.sent is False and "still in Copilot's editor" in str(e.value)
    finally:
        edge_world.flags(stuck=False)


@pytest.mark.model("CM-59", "I11")
def test_two_new_user_messages_make_the_reply_unbound(edge_world):
    b = edge_world.backend
    chat = b.new_chat(temporary=True)
    edge_world.script(["once or twice"])
    edge_world.flags(doubleSend=True)
    r = b.send(chat, "sent twice")
    assert r.bound is False and any("2 new user messages" in n for n in r.notes)


@pytest.mark.model("CM-59", "I11")
def test_rerendered_and_virtualised_earlier_answers_do_not_break_binding(edge_world):
    b = edge_world.backend
    chat = b.new_chat(temporary=True)
    edge_world.script(["one", "two", "three"])
    b.send(chat, "first")
    b.send(chat, "second")
    edge_world.flags(rerender=True)
    r = b.send(chat, "third")
    assert r.bound and r.text.startswith("three")
    edge_world.script(["four"])
    edge_world.flags(virtualise=True)
    r = b.send(chat, "fourth")
    assert r.bound and r.text.startswith("four")


@pytest.mark.model("CM-59", "I1")
def test_code_blocks_are_read_from_the_dom_with_their_lines(edge_world):
    b = edge_world.backend
    chat = b.new_chat(temporary=True)
    edge_world.script(['Here:\n```json\n{"a": 1,\n "b": 2}\n```\nDone.'])
    r = b.send(chat, "code please")
    assert r.code_blocks == ['{"a": 1,\n "b": 2}']


@pytest.mark.model("CM-59", "CM-68")
def test_a_web_backed_answer_carries_the_citation_marker(edge_world):
    b = edge_world.backend
    chat = b.new_chat(temporary=True)
    edge_world.script(["The index closed higher."])
    edge_world.flags(citation=True)
    r = b.send(chat, "market close?")
    assert "web_citation" in r.markers
    assert r.sources == ["example - Example source"]                    # #132: read from the chip
    assert r.text == "The index closed higher."                         # the chip's text is not in the answer
    assert edge_world._js("() => [...document.querySelectorAll('[aria-label^=\"Citation:\"]')]"
                          ".every(e => e.style.display !== 'none' && !e.hasAttribute('data-copuppet-cite'))")
    edge_world.script(["No web here."])
    r = b.send(chat, "plain")
    assert "web_citation" not in r.markers and r.sources == []   # scoped to the last answer only


@pytest.mark.model("CM-59")
def test_without_the_done_marker_the_answer_completes_once_its_text_is_stable(edge_world):
    b = edge_world.backend
    chat = b.new_chat(temporary=True)
    edge_world.script(["stable text"])
    edge_world.flags(noDone=True)
    r = b.send(chat, "no done marker")
    assert r.complete and r.text.startswith("stable text")


# ---------- replay ----------
@pytest.mark.model("CM-59")
def test_a_relay_run_replays_and_a_diverging_prompt_is_refused(tmp_path):
    w = RelayWorld(tmp_path)
    try:
        chat = w.backend.new_chat()
        w.script(["recorded one", "recorded two"])
        assert w.backend.send(chat, "p1").text == "recorded one"
        assert w.backend.send(chat, "p2").text == "recorded two"
    finally:
        w.close()
    replay = ReplayBackend(w.relay.run)
    chat = replay.new_chat()
    assert replay.send(chat, "p1").text == "recorded one"
    with pytest.raises(BackendError, match="diverged"):
        replay.send(chat, "something else")
