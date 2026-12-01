"""The app's local server (CM-55 to CM-58). A wire adapter over the two ports: it holds no policy.

Launch and auth (CM-55): the window opens http://127.0.0.1:PORT/#c=CODE; the page redeems the one-time code (single
use, 30 s) for a session token it keeps in memory only; every API call carries the token in an Authorization header,
comes from the page itself (Sec-Fetch-Site same-origin, Origin absent or exactly ours) to the exact Host. Progress
is one authenticated fetch stream (NDJSON); when it drops for more than 90 s the window counts as closed (CM-58).
Approvals (CM-56) are cards bound to the approval's id and content hash; switches (CM-57) change only on the
settings screen, with a typed confirmation for risky ones, and apply from the next task.
"""
from __future__ import annotations

import dataclasses
import hashlib
import hmac
import json
import os
import secrets
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from pathlib import Path

from ..approvals import Adapter, Decision
from ..ports import AgentRun, ModelService

CODE_TTL_S = 30
STREAM_GONE_S = 90
FIRST_OPEN_S = 60
HEARTBEAT_S = 10
MAX_BODY = 200_000
SWITCHES = {          # name -> (label, risky): risky ones need the name typed to switch on
    "allow_writes": ("Write new files into the folder's _copuppet_out", False),
    "allow_edits": ("Create and edit .md and .txt files in the folder", True),
    "code_python": ("Let Copilot run short Python calculations", False),
    "code_powershell": ("Let Copilot propose read-only PowerShell scripts", True),
    "keep_links": ("Keep links and images in Copilot's replies as they are", True),
}
SWITCH_HELP = {       # name -> (what it allows, what to keep in mind), shown under each switch
    "allow_writes": ("Copilot can create new files, only inside the folder's _copuppet_out; you OK each one.",
                     "Nothing you already have is changed."),
    "allow_edits": ("Copilot can create and change .md and .txt files in the folder; you see every change first.",
                    "A change you allow replaces the file's text (a backup is kept)."),
    "code_python": ("Copilot can run a short Python calculation over files it names; it cannot open files or the "
                    "network itself.", "You read the script's result, not the script."),
    "code_powershell": ("Copilot can propose read-only PowerShell scripts; you see and OK each whole script.",
                        "Scripts read this folder (and only what you allowed of this PC)."),
    "keep_links": ("Links and images in Copilot's replies stay as they are.",
                   "An image or link can send data from this window to another site."),
}


class Card:
    def __init__(self, cid: str, approval_id: str, sha: str):
        self.id, self.approval_id, self.sha = cid, approval_id, sha
        self.done = threading.Event()
        self.allow, self.echo = False, ""


class AppAdapter(Adapter):
    """CM-56: approvals as cards in the window; the decision must echo the card's content hash."""
    name = "app"
    guarantees = frozenset({"approve", "exact", "hidden", "dwell", "trusted"})

    def __init__(self, app: App):
        self.app = app

    def decide(self, approval):
        key = "|".join([approval.kind, approval.run, approval.step, approval.capability,
                        ",".join(approval.paths), approval.sha])
        cid = hmac.new(self.app.card_key, key.encode("utf-8"), hashlib.sha256).hexdigest()[:32]
        card = Card(cid, approval.id, approval.sha)
        with self.app.lock:
            self.app.cards[cid] = card
        self.app.emit({"type": "card", "id": cid, "kind": approval.kind, "paths": list(approval.paths),
                       "text": approval.text, "sha": approval.sha})
        deadline = time.monotonic() + approval.ttl
        while not card.done.wait(0.5):
            if self.app.closing.is_set() or (self.app.run is not None and self.app.run.cancelled) \
                    or time.monotonic() > deadline:
                break
        with self.app.lock:
            self.app.cards.pop(cid, None)
        self.app.emit({"type": "card-closed", "id": cid})
        return Decision(approval.id, card.echo or approval.sha, card.allow and card.done.is_set())


class App:
    def __init__(self, runner, *, port: int = 0, ledger=None, out=print):
        self.runner = runner
        self.model = ModelService(runner)
        self.out = out
        self.ledger = ledger
        self.port = port
        self.code = secrets.token_urlsafe(16)
        self.code_at = time.monotonic()
        self.token = ""
        self.card_key = secrets.token_bytes(32)
        self.lock = threading.Lock()
        self.events: list = []
        self.cond = threading.Condition(self.lock)
        self.cards: dict = {}
        self.questions: dict = {}
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="copuppet-app")
        self.busy = ""                       # "chat" or "task" while Copilot works
        self.run: AgentRun | None = None
        self.conversation = None
        self.closing = threading.Event()
        self.stream_open = 0
        self.stream_left = time.monotonic()
        self.started = time.monotonic()
        self.switches = self._load_switches()

    # ---------- events ----------
    def emit(self, event: dict) -> None:
        with self.cond:
            event["seq"] = len(self.events)
            self.events.append(event)
            self.cond.notify_all()

    # ---------- auth (CM-55) ----------
    def redeem(self, code: str) -> str:
        with self.lock:
            fresh = time.monotonic() - self.code_at <= CODE_TTL_S
            if not self.code or not fresh or not hmac.compare_digest(code.encode(), self.code.encode()):
                self.code = ""                       # single use: a wrong or late try also burns it
                return ""
            self.code = ""
            self.token = secrets.token_urlsafe(32)
            return self.token

    def authorised(self, header: str) -> bool:
        given = header[7:] if header.startswith("Bearer ") else ""
        return bool(self.token) and hmac.compare_digest(given.encode(), self.token.encode())

    # ---------- switches (CM-57) ----------
    def _load_switches(self) -> dict:
        from ..skin import read_config
        saved = (read_config().get("app") or {}).get("switches") or {}
        return {k: bool(saved.get(k, False)) for k in SWITCHES}          # everything off by default

    def set_switch(self, name: str, on: bool, typed: str) -> str:
        if name not in SWITCHES:
            return f"unknown switch {name!r}"
        if on and SWITCHES[name][1] and typed.strip() != name:
            return f"type {name} to switch this on"
        from ..skin import read_config, write_config
        self.switches[name] = on
        cfg = read_config()
        cfg.setdefault("app", {})["switches"] = dict(self.switches)
        write_config(cfg)
        if self.ledger is not None:
            self.ledger.append("switch", name=name, on=on)
        return ""

    def task_config(self, folder: str):
        s = self.switches
        code = tuple(x for x, k in (("python", "code_python"), ("powershell", "code_powershell")) if s[k])
        return dataclasses.replace(self.runner.cfg, root=folder, allow_writes=s["allow_writes"],
                                   allow_edits=s["allow_edits"], code=code, keep_links=s["keep_links"])

    # ---------- work (on the one worker thread) ----------
    def chat(self, text: str, new: bool) -> str:
        with self.lock:
            if self.busy:
                return f"copuppet is busy with a {self.busy}; wait for it to finish"
            self.busy = "chat"

        def go():
            try:
                self.runner.cfg = dataclasses.replace(self.runner.cfg, keep_links=self.switches["keep_links"])
                if new or self.conversation is None:
                    self.conversation = self.model.chat()
                r = self.conversation.say(text)
                self.emit({"type": "reply", "text": r.text, "web": "web_citation" in (r.markers or []),
                           "sources": list(getattr(r, "sources", None) or [])})
            except Exception as e:                      # noqa: BLE001 - shown to the person, with the reason
                self.emit({"type": "error", "text": f"{type(e).__name__}: {e}"[:500]})
            finally:
                with self.lock:
                    self.busy = ""
                self.emit({"type": "idle"})
        self.worker.submit(go)
        return ""

    def task(self, goal: str, folder: str) -> str:
        if not goal.strip():
            return "say what Copilot should do in the folder"
        if not folder or not Path(folder).is_dir():
            return "pick an existing folder first"
        with self.lock:
            if self.busy:
                return f"copuppet is busy with a {self.busy}; one task at a time"
            self.busy = "task"
        cfg = self.task_config(folder)

        def ask(question: str) -> str:
            qid = secrets.token_hex(8)
            box = {"done": threading.Event(), "answer": ""}
            with self.lock:
                self.questions[qid] = box
            self.emit({"type": "question", "id": qid, "text": question})
            while not box["done"].wait(0.5):
                if self.closing.is_set() or (self.run is not None and self.run.cancelled):
                    break
            with self.lock:
                self.questions.pop(qid, None)
            return box["answer"] or "(the person did not answer; decide yourself)"

        def show(kind: str, text: str):
            self.emit({"type": "copilot", "kind": kind, "text": text[:2000]})

        def progress(done: int, total: int, text: str, info: dict | None = None):
            self.emit({"type": "step", "n": done, "of": total, "text": text[:300], **({"info": info} if info else {})})
        progress.wants_info = True

        def go():
            try:
                self.runner.cfg = cfg
                self.run = AgentRun(self.runner, [AppAdapter(self)], ask=ask, show=show, progress=progress)
                res = self.run.run(goal)
                self.emit({"type": "task-end", "status": res.status, "reason": res.reason, "answer": res.answer,
                           "steps": res.steps})
            except Exception as e:                      # noqa: BLE001
                self.emit({"type": "error", "text": f"{type(e).__name__}: {e}"[:500]})
            finally:
                with self.lock:
                    self.busy = ""
                self.emit({"type": "idle"})
        self.worker.submit(go)
        return ""

    def decide(self, cid: str, sha: str, allow: bool) -> int:
        with self.lock:
            card = self.cards.get(cid)
            if card is None or card.done.is_set():
                return 409                               # unknown, decided or expired: one decision per card
            card.echo, card.allow = str(sha), bool(allow)
            card.done.set()
        return 200

    def answer(self, qid: str, text: str) -> int:
        with self.lock:
            box = self.questions.get(qid)
            if box is None or box["done"].is_set():
                return 409
            box["answer"] = text[:4000]
            box["done"].set()
        return 200

    def cancel(self) -> None:
        if self.run is not None:
            self.run.cancel()

    def close(self) -> None:
        """CM-58: the window is gone: pending cards and questions are declined, the run ends on the record."""
        self.closing.set()
        self.cancel()
        with self.lock:
            for c in self.cards.values():
                c.done.set()
            for q in self.questions.values():
                q["done"].set()

    def history(self) -> list:
        from ..runner import RUNS
        out = []
        for p in sorted(RUNS.glob("*-drive.jsonl"), key=lambda x: x.stat().st_mtime, reverse=True)[:30]:
            goal, status = "", "running or stopped"
            try:
                for line in p.read_text(encoding="utf-8").splitlines():
                    e = json.loads(line)
                    if e.get("kind") == "task" and not goal:
                        goal = str(e["data"].get("goal", ""))[:200]
                    elif e.get("kind") == "task-end":
                        status = str(e["data"].get("status", ""))
            except (OSError, ValueError):
                continue
            out.append({"ledger": p.name, "goal": goal, "status": status})
        return out


def pick_folder() -> str:
    """A native folder dialog in a separate Python process (tkinter, standard library)."""
    code = ("import tkinter as t, tkinter.filedialog as f\nr = t.Tk(); r.withdraw(); r.attributes('-topmost', True)\n"
            "print(f.askdirectory(title='Pick the folder Copilot may work on') or '')")
    try:
        out = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, timeout=600,
                             check=False)
        return out.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def page(nonce: str) -> bytes:
    html = files("copuppet.app").joinpath("page.html").read_text(encoding="utf-8")
    return html.replace("{{NONCE}}", nonce).encode("utf-8")


def make_handler(app: App):
    host_ok = lambda: f"127.0.0.1:{app.port}"

    class Handler(BaseHTTPRequestHandler):
        server_version = "copuppet-app"
        sys_version = ""
        timeout = 30

        def log_message(self, *a):
            pass

        def _json(self, status: int, body: dict) -> None:
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def _deny(self, why: str) -> None:
            self._json(403, {"error": why})

        def _same_origin(self, allow_none: bool = False) -> bool:
            if self.headers.get("Host", "") != host_ok():
                self._deny("wrong Host")
                return False
            origin = self.headers.get("Origin")
            if origin is not None and origin != f"http://{host_ok()}":
                self._deny("wrong Origin")
                return False
            site = self.headers.get("Sec-Fetch-Site", "")
            if site != "same-origin" and not (allow_none and site == "none"):
                self._deny("not from the app's own page")
                return False
            return True

        def _api(self) -> bool:
            if not self._same_origin():
                return False
            if not app.authorised(self.headers.get("Authorization", "")):
                self._json(401, {"error": "this window lost its session; reopen it from copuppet"})
                return False
            return True

        def _body(self) -> dict | None:
            try:
                n = int(self.headers.get("Content-Length", ""))
            except ValueError:
                self._json(411, {"error": "Content-Length required"})
                return None
            if n < 0 or n > MAX_BODY:
                self._json(413, {"error": "too large"})
                return None
            try:
                data = json.loads(self.rfile.read(n) or b"{}")
            except ValueError:
                self._json(400, {"error": "not JSON"})
                return None
            return data if isinstance(data, dict) else None

        def do_GET(self):
            path = self.path.split("?")[0]
            if path == "/":
                if not self._same_origin(allow_none=True):
                    return
                nonce = secrets.token_urlsafe(16)
                data = page(nonce)
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Security-Policy",
                                 f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'; "
                                 "connect-src 'self'; img-src 'self' data:; frame-ancestors 'none'; "
                                 "base-uri 'none'; form-action 'none'")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Referrer-Policy", "no-referrer")
                self.end_headers()
                self.wfile.write(data)
                return
            if not self._api():
                return
            if path == "/api/state":
                return self._json(200, {"switches": app.switches, "labels": {k: v[0] for k, v in SWITCHES.items()},
                                        "help": SWITCH_HELP,
                                        "risky": [k for k, v in SWITCHES.items() if v[1]], "busy": app.busy})
            if path == "/api/history":
                return self._json(200, {"runs": app.history()})
            if path == "/api/stream":
                return self._stream()
            self._json(404, {"error": "not found"})

        def _stream(self):
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            with app.lock:
                app.stream_open += 1
            seq = 0
            try:
                while not app.closing.is_set():
                    with app.cond:
                        if seq >= len(app.events):
                            app.cond.wait(HEARTBEAT_S)
                        batch = app.events[seq:]
                    for e in batch:
                        self.wfile.write((json.dumps(e) + "\n").encode())
                    if not batch:
                        self.wfile.write(b'{"type": "beat"}\n')
                    self.wfile.flush()
                    seq += len(batch)
            except OSError:
                pass
            finally:
                with app.lock:
                    app.stream_open -= 1
                    app.stream_left = time.monotonic()

        def do_POST(self):
            path = self.path.split("?")[0]
            if path == "/api/session":
                if not self._same_origin():
                    return
                body = self._body()
                if body is None:
                    return
                token = app.redeem(str(body.get("code", "")))
                if not token:
                    return self._json(401, {"error": "this launch link was used or has expired; start copuppet "
                                                     "app again"})
                return self._json(200, {"token": token})
            if not self._api():
                return
            body = self._body()
            if body is None:
                return
            if path == "/api/chat":
                why = app.chat(str(body.get("text", ""))[:20000], bool(body.get("new")))
            elif path == "/api/task":
                why = app.task(str(body.get("goal", ""))[:4000], str(body.get("folder", "")))
            elif path == "/api/decide":
                return self._json(app.decide(str(body.get("id", "")), str(body.get("sha", "")),
                                             body.get("allow") is True), {})
            elif path == "/api/answer":
                return self._json(app.answer(str(body.get("id", "")), str(body.get("text", ""))), {})
            elif path == "/api/cancel":
                app.cancel()
                why = ""
            elif path == "/api/switch":
                if app.busy == "task":
                    why = "switches change between tasks, not during one"
                else:
                    why = app.set_switch(str(body.get("name", "")), body.get("on") is True, str(body.get("typed", "")))
            elif path == "/api/pick-folder":
                return self._json(200, {"folder": pick_folder()})
            else:
                return self._json(404, {"error": "not found"})
            self._json(409 if why else 200, {"error": why} if why else {})

        def do_PUT(self):
            self._json(405, {"error": "not allowed"})

        do_DELETE = do_PATCH = do_OPTIONS = do_HEAD = do_PUT

    return Handler


def watchdog(app: App, server) -> None:
    """CM-58: the window is closed when its stream was gone for STREAM_GONE_S, or never came within FIRST_OPEN_S."""
    ever = False
    while not app.closing.is_set():
        time.sleep(1)
        with app.lock:
            open_now, left = app.stream_open, app.stream_left
        ever = ever or open_now > 0
        gone = (ever and open_now == 0 and time.monotonic() - left > STREAM_GONE_S) or \
               (not ever and time.monotonic() - app.started > FIRST_OPEN_S)
        if gone:
            app.out("copuppet app: the window is closed; stopping")
            app.close()
            threading.Thread(target=server.shutdown, daemon=True).start()
            return


def serve(app: App) -> ThreadingHTTPServer:
    srv = ThreadingHTTPServer(("127.0.0.1", app.port), lambda *a: None)
    srv.daemon_threads = True
    app.port = srv.server_address[1]
    srv.RequestHandlerClass = make_handler(app)
    return srv


def user_lock(home: Path) -> Path | None:
    """CM-58: one app per user: a lock file with the process id; a stale one (process gone) is taken over."""
    home.mkdir(parents=True, exist_ok=True)
    lock = home / "app.lock"
    if lock.exists():
        try:
            pid = int(lock.read_text(encoding="utf-8").split()[0])
        except (OSError, ValueError, IndexError):
            pid = 0
        if pid and _alive(pid):
            return None
    lock.write_text(f"{os.getpid()} {int(time.time())}\n", encoding="utf-8")
    return lock


def _alive(pid: int) -> bool:
    if sys.platform == "win32":
        import ctypes
        h = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)        # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        code = ctypes.c_ulong()
        ctypes.windll.kernel32.GetExitCodeProcess(h, ctypes.byref(code))
        ctypes.windll.kernel32.CloseHandle(h)
        return code.value == 259                                              # STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True
