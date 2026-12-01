"""The app (#113; CM-55 to CM-58): launch and auth, bound approval cards, switches, lifecycle."""
import http.client
import json
import queue
import re
import threading
import time

import pytest

import copuppet.skin
from copuppet.app import server as S
from copuppet.app.launch import edge_args
from copuppet.approvals import Broker
from copuppet.driver import Driver
from copuppet.fake import FakeBackend
from copuppet.ledger import Ledger
from copuppet.policy import Policy
from copuppet.runner import RunConfig
from copuppet.session import Limits, Session


class FakeRunner:
    """What the app needs from Runner, on the fake backend."""

    def __init__(self, tmp, script):
        self.cfg = RunConfig()
        self.tmp = tmp
        self.backend = FakeBackend(script)

    def ledger(self, kind):
        return Ledger(self.tmp / f"{kind}-{time.monotonic_ns()}.jsonl")

    def session(self, *, reset=False, brief=""):
        return Session(self.backend, self.ledger("session"), limits=Limits(check_every=99), oneshot=True)

    def driver(self, goal="", *, ask=None, show=None, resume=None, progress=None, cancelled=None, approvers=None,
               confirm=None, person_ask=None):
        led = self.ledger("drive")
        s = Session(self.backend, led, limits=Limits(check_every=99))
        effects = ("read",) + (("edit-text",) if self.cfg.allow_edits else ())
        broker = Broker(approvers or [], ledger=led, run="r", cancelled=cancelled)
        return Driver(s, Policy(self.cfg.root, effects=effects), goal=goal, ask=ask, show=show, progress=progress,
                      cancelled=cancelled, approvals=broker)

    def close(self):
        pass


@pytest.fixture(autouse=True)
def config_home(tmp_path, monkeypatch):
    monkeypatch.setattr(copuppet.skin, "HOME", tmp_path / "home")
    monkeypatch.setattr(copuppet.skin, "CONFIG", tmp_path / "home" / "config.yaml")


def planner(steps):
    queue_ = list(steps)

    def f(prompt, turn):
        ack = re.search(r"answer with only this token: (ACK-[0-9A-F]+)", prompt)
        if ack:
            return ack.group(1)
        nonce = re.search(r'"nonce": "([0-9a-f]+)"', prompt).group(1)
        step = re.search(r'"step_id": "(s\d+)"', prompt).group(1)
        name, args = queue_.pop(0) if queue_ else ("finish", {"answer": "done"})
        return "```json\n" + json.dumps({"nonce": nonce, "step_id": step, "action": name, "args": args,
                                         "why": "w"}) + "\n```"
    return f


@pytest.fixture
def running(tmp_path):
    made = {}

    def start(script):
        app = S.App(FakeRunner(tmp_path, script), out=lambda s: None)
        srv = S.serve(app)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        made.update(app=app, srv=srv)
        return app
    yield start
    if made:
        made["app"].close()
        made["srv"].shutdown()
        made["srv"].server_close()


def call(app, method, path, body=None, *, token=None, site="same-origin", host=None, origin=None):
    conn = http.client.HTTPConnection("127.0.0.1", app.port, timeout=10)
    h = {"Host": host or f"127.0.0.1:{app.port}"}
    if site:
        h["Sec-Fetch-Site"] = site
    if token:
        h["Authorization"] = "Bearer " + token
    if origin:
        h["Origin"] = origin
    data = json.dumps(body).encode() if body is not None else None
    if data is not None:
        h["Content-Type"] = "application/json"
    conn.request(method, path, body=data, headers=h)
    r = conn.getresponse()
    return r.status, dict(r.getheaders()), r.read().decode()


def session(app):
    st, _, body = call(app, "POST", "/api/session", {"code": app.code})
    assert st == 200
    return json.loads(body)["token"]


def events(app, token):
    """Read the authenticated stream in the background into a queue."""
    q = queue.Queue()
    conn = http.client.HTTPConnection("127.0.0.1", app.port, timeout=30)
    conn.request("GET", "/api/stream", headers={"Host": f"127.0.0.1:{app.port}", "Sec-Fetch-Site": "same-origin",
                                                "Authorization": "Bearer " + token})
    r = conn.getresponse()

    def pump():
        try:
            for line in r:
                q.put(json.loads(line))
        except Exception:  # noqa: BLE001
            pass
    threading.Thread(target=pump, daemon=True).start()
    return q


def wait_for(q, kind, seconds=15):
    end = time.time() + seconds
    while time.time() < end:
        try:
            ev = q.get(timeout=0.5)
        except queue.Empty:
            continue
        if ev["type"] == kind:
            return ev
    raise AssertionError(f"no {kind} event")


# ---------- CM-55: launch and auth ----------
@pytest.mark.model("CM-55")
def test_the_page_is_served_only_to_its_own_window_with_a_nonce_csp(running):
    app = running([])
    st, h, body = call(app, "GET", "/", site="none")
    csp = h["Content-Security-Policy"]
    nonce = re.search(r"'nonce-([^']+)'", csp).group(1)
    assert st == 200 and f'nonce="{nonce}"' in body and "{{NONCE}}" not in body
    assert "frame-ancestors 'none'" in csp and "default-src 'none'" in csp and "https://" not in csp
    assert call(app, "GET", "/", site="cross-site")[0] == 403
    assert call(app, "GET", "/", site="none", host=f"localhost:{app.port}")[0] == 403


@pytest.mark.model("CM-55")
def test_the_launch_code_works_once_and_expires(running):
    app = running([])
    code = app.code
    assert call(app, "POST", "/api/session", {"code": "wrong"})[0] == 401
    assert call(app, "POST", "/api/session", {"code": code})[0] == 401     # a wrong try burns it
    app2_code = app.code = "fresh-code"
    app.code_at = time.monotonic() - S.CODE_TTL_S - 1
    assert call(app, "POST", "/api/session", {"code": app2_code})[0] == 401  # too late
    app.code, app.code_at = "c2", time.monotonic()
    token = session(app)
    assert token and call(app, "POST", "/api/session", {"code": "c2"})[0] == 401   # single use


@pytest.mark.model("CM-55")
def test_the_api_wants_the_token_its_own_page_and_the_exact_host(running):
    app = running([])
    token = session(app)
    assert call(app, "GET", "/api/state", token=token)[0] == 200
    assert call(app, "GET", "/api/state")[0] == 401
    assert call(app, "GET", "/api/state", token="nope")[0] == 401
    assert call(app, "GET", "/api/state", token=token, site=None)[0] == 403          # a local program, not the page
    assert call(app, "GET", "/api/state", token=token, site="cross-site")[0] == 403
    assert call(app, "GET", "/api/state", token=token, origin="http://evil.example")[0] == 403
    assert call(app, "GET", "/api/state", token=token, host="127.0.0.1")[0] == 403


def test_edge_starts_with_its_own_throwaway_profile_in_app_mode(tmp_path):
    args = edge_args("msedge.exe", "http://127.0.0.1:1/#c=x", tmp_path / "p")
    assert "--app=http://127.0.0.1:1/#c=x" in args and f"--user-data-dir={tmp_path / 'p'}" in args


# ---------- chat ----------
@pytest.mark.model("CM-55")
def test_chat_answers_arrive_on_the_stream_with_the_web_flag(running):
    app = running(["Hello from Copilot. ![x](https://evil.example/p.png?d=1)"])
    token = session(app)
    q = events(app, token)
    assert call(app, "POST", "/api/chat", {"text": "hi", "new": True}, token=token)[0] == 200
    ev = wait_for(q, "reply")
    assert ev["text"].startswith("Hello from Copilot.") and "evil.example/p.png?d" not in ev["text"]
    assert ev["web"] is False


# ---------- CM-56: bound approval cards ----------
@pytest.mark.model("CM-56", "CM-61")
def test_a_folder_task_asks_with_a_card_that_must_echo_its_hash(running, tmp_path):
    work = tmp_path / "w"
    work.mkdir()
    app = running([planner([("create_file", {"path": "a.md", "text": "hi\u200b"})])] * 20)
    app.switches["allow_edits"] = True
    token = session(app)
    q = events(app, token)
    assert call(app, "POST", "/api/task", {"goal": "make a.md", "folder": str(work)}, token=token)[0] == 200
    card = wait_for(q, "card")
    assert card["kind"] == "edit" and "<U+200B>" in card["text"] and card["paths"] == ["a.md"]
    assert call(app, "POST", "/api/decide", {"id": card["id"], "sha": card["sha"], "allow": True}, token=token)[0] == 200
    assert call(app, "POST", "/api/decide", {"id": card["id"], "sha": card["sha"], "allow": True}, token=token)[0] == 409
    end = wait_for(q, "task-end")
    assert end["status"] == "finished" and (work / "a.md").read_text(encoding="utf-8") == "hi\u200b"


@pytest.mark.model("CM-56")
def test_a_decision_with_another_hash_writes_nothing(running, tmp_path):
    work = tmp_path / "w"
    work.mkdir()
    app = running([planner([("create_file", {"path": "a.md", "text": "x"})])] * 20)
    app.switches["allow_edits"] = True
    token = session(app)
    q = events(app, token)
    call(app, "POST", "/api/task", {"goal": "g", "folder": str(work)}, token=token)
    card = wait_for(q, "card")
    call(app, "POST", "/api/decide", {"id": card["id"], "sha": "0" * 64, "allow": True}, token=token)
    wait_for(q, "task-end")
    assert not (work / "a.md").exists()


# ---------- CM-57: switches ----------
@pytest.mark.model("CM-57")
def test_switches_start_off_risky_ones_need_their_name_typed_and_are_saved(running, tmp_path):
    app = running([])
    token = session(app)
    st, _, body = call(app, "GET", "/api/state", token=token)
    assert not any(json.loads(body)["switches"].values())
    st, _, body = call(app, "POST", "/api/switch", {"name": "allow_edits", "on": True, "typed": "yes"}, token=token)
    assert st == 409 and "type allow_edits" in json.loads(body)["error"]
    assert call(app, "POST", "/api/switch", {"name": "allow_edits", "on": True, "typed": "allow_edits"},
                token=token)[0] == 200
    assert call(app, "POST", "/api/switch", {"name": "code_python", "on": True}, token=token)[0] == 200
    saved = copuppet.skin.read_config()["app"]["switches"]
    assert saved["allow_edits"] and saved["code_python"] and not saved["code_powershell"]
    cfg = app.task_config(str(tmp_path))
    assert cfg.allow_edits and cfg.code == ("python",) and cfg.root == str(tmp_path)
    app.busy = "task"
    assert call(app, "POST", "/api/switch", {"name": "allow_writes", "on": True}, token=token)[0] == 409


# ---------- CM-58: lifecycle ----------
@pytest.mark.model("CM-58")
def test_closing_declines_pending_cards_and_one_app_per_person(running, tmp_path):
    work = tmp_path / "w"
    work.mkdir()
    app = running([planner([("create_file", {"path": "a.md", "text": "x"})])] * 20)
    app.switches["allow_edits"] = True
    token = session(app)
    q = events(app, token)
    call(app, "POST", "/api/task", {"goal": "g", "folder": str(work)}, token=token)
    wait_for(q, "card")
    app.close()
    end = time.time() + 15
    while (app.busy or app.cards) and time.time() < end:      # the worker sees the close and ends the run
        time.sleep(0.1)
    assert not app.busy and not app.cards and not (work / "a.md").exists()
    home = tmp_path / "lockhome"
    assert S.user_lock(home) is not None and S.user_lock(home) is None     # this process holds it
    (home / "app.lock").write_text("999999 0\n", encoding="utf-8")         # a process that is gone
    assert S.user_lock(home) is not None


@pytest.mark.model("CM-58")
def test_the_window_counts_as_closed_when_its_stream_is_gone(monkeypatch):
    class Srv:
        stopped = False

        def shutdown(self):
            Srv.stopped = True
    runner = FakeRunner.__new__(FakeRunner)
    runner.cfg = RunConfig()
    monkeypatch.setattr(S, "STREAM_GONE_S", 0.5)
    app = S.App(runner, out=lambda s: None)
    app.stream_open, app.stream_left = 0, time.monotonic()
    t = threading.Thread(target=S.watchdog, args=(app, Srv()), daemon=True)
    with app.lock:
        app.stream_open = 1
    t.start()
    time.sleep(1.2)
    with app.lock:
        app.stream_open, app.stream_left = 0, time.monotonic()
    t.join(5)
    assert app.closing.is_set() and Srv.stopped


def test_steps_reach_the_page_with_what_they_did(running, tmp_path):
    work = tmp_path / "w"
    work.mkdir()
    (work / "a.md").write_text("hello", encoding="utf-8")
    app = running([planner([("set_plan", {"steps": ["read a.md", "finish"]}), ("read_file", {"path": "a.md"}),
                            ("read_file", {"path": "../x.md"})])] * 20)
    token = session(app)
    q = events(app, token)
    call(app, "POST", "/api/task", {"goal": "g", "folder": str(work)}, token=token)
    infos = []
    while len(infos) < 3:
        infos.append(wait_for(q, "step")["info"])
    assert infos[0]["action"] == "set_plan" and infos[0]["plan"] == ["read a.md", "finish"]
    assert infos[1] == {**infos[1], "action": "read_file", "target": "a.md", "ok": True, "chars": infos[1]["chars"]}
    assert infos[2]["ok"] is False and "refused" in infos[2]["detail"]
