"""copuppet serve: Copilot as a local OpenAI-compatible model for opencode (provider mode rung 1: text only).

The model behind every choice here: docs/model.md, Provider mode and Context management (CM-19 to CM-27), and the
decisions of 2026-11-30. Copilot is still driven only through its UI (C3 as amended); this module only gives that
UI a local API that the person starts and the person's own client calls.

Security (red team 8): loopback only on the literal 127.0.0.1 with exclusive address use; the Host header must be
127.0.0.1:PORT; any Origin is refused; no CORS; a random token, rotated at every start, read by opencode from a file;
socket timeouts, a connection cap and a body cap; the token is checked before the body is read. A challenge or
throttle notice latches the service (non-retryable errors) until the person clears it at the console (I12).
"""
from __future__ import annotations

import hmac
import json
import os
import secrets
import select
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

# the provider service (CM-60); re-exported names keep `from copuppet.serve import ...` working
from . import command
from .provider import (  # noqa: F401
    HOME,
    META_KEY,
    MODEL_ID,
    MODELS,
    Acks,
    Budget,
    Console,
    Pacing,
    ServeError,
    Service,
    egress_key,
    known_limits,
    other_users,
    render,
)

TOKEN_FILE = HOME / "serve-token"
DEFAULT_PORT = 18470
MAX_BODY = 4_000_000
MAX_CONNECTIONS = 8
HEARTBEAT_S = 5.0
PRESEND_WAIT_S = 60.0        # RT-8: a stream answers with its real HTTP status until Copilot work starts, this long


# ---------- HTTP ----------
class LoopbackServer(ThreadingHTTPServer):
    allow_reuse_address = False
    daemon_threads = True
    request_queue_size = MAX_CONNECTIONS

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):            # Windows: nobody else may bind this port meanwhile
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def process_request(self, request, client_address):
        if not self.conn_slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        super().process_request(request, client_address)

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.conn_slots.release()


def make_handler(service: Service, token: str, port: int, desk=None):
    """desk (#182, CM-97): documents from copuppet's Open WebUI filter and their approval pages; None turns the
    /copuppet/ routes off."""
    host_ok = f"127.0.0.1:{port}"
    origin_ok = f"http://{host_ok}"

    class Handler(BaseHTTPRequestHandler):
        server_version = "copuppet"
        sys_version = ""
        timeout = 30                                           # socket timeout: a slow client cannot hold a thread

        def log_message(self, *a):
            pass

        def _send_json(self, status: int, body: dict, headers: dict | None = None) -> None:
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _error(self, e: ServeError) -> None:
            """CM-62: every refusal in OpenAI's error shape; CM-63: with its retry headers."""
            self._send_json(e.status, e.body(), e.headers())

        def _guard(self) -> bool:
            self.client = ""
            if self.headers.get("Host", "") != host_ok:
                self._error(ServeError(403, "copuppet_host", "wrong Host"))
                return False
            if self.headers.get("Origin") is not None:            # browsers send Origin; opencode does not
                self._error(ServeError(403, "copuppet_origin", "requests from web pages are refused"))
                return False
            auth = self.headers.get("Authorization", "")
            given = auth[7:] if auth.startswith("Bearer ") else ""
            own = bool(token) and hmac.compare_digest(given.encode(), token.encode())
            client = "" if own else service.clients.matches(given)
            if not own and not client:                                    # or a GUI app's own token (D1)
                self._error(ServeError(401, "copuppet_token", "missing or wrong token; opencode reads it "
                                                "from ~/.copuppet/serve-token, rotated at every start"))
                return False
            self.client = client or "serve"
            return True

        # ---------- the approval page (CM-97): the person's browser, never Open WebUI ----------
        def _page_guard(self, need_origin: bool) -> str | None:
            """The page's own requests: right Host, same origin, and the token only the opened address holds."""
            if desk is None or self.headers.get("Host", "") != host_ok:
                self._error(ServeError(403, "copuppet_host", "wrong Host"))
                return None
            origin = self.headers.get("Origin")
            if (origin is not None and origin != origin_ok) or (need_origin and origin != origin_ok):
                self._error(ServeError(403, "copuppet_origin", "requests from other pages are refused"))
                return None
            if self.headers.get("Sec-Fetch-Site", "same-origin") != "same-origin":
                self._error(ServeError(403, "copuppet_origin", "requests from other pages are refused"))
                return None
            return self.headers.get("X-Copuppet-Approval", "")

        def _page(self) -> None:
            from .openwebui import APPROVE_PAGE
            data = APPROVE_PAGE.encode("utf-8")
            self.send_response(200)
            for k, v in (("Content-Type", "text/html; charset=utf-8"), ("Cache-Control", "no-store"),
                         ("X-Content-Type-Options", "nosniff"), ("X-Frame-Options", "DENY"),
                         ("Referrer-Policy", "no-referrer"), ("Content-Length", str(len(data)))):
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def _read_body(self, cap: int) -> bytes | None:
            try:
                n = int(self.headers.get("Content-Length", ""))
            except ValueError:
                self._error(ServeError(411, "length_required", "Content-Length required"))
                return None
            if n < 0 or n > cap:
                self._error(ServeError(413, "too_large", f"body over {cap} bytes"))
                return None
            return self.rfile.read(n)

        def _copuppet_get(self, path: str) -> None:
            parts = path.split("/")                      # ["", "copuppet", kind, id, sub?]
            if len(parts) == 4 and parts[2] == "approve":
                if self.headers.get("Host", "") != host_ok or desk is None:
                    return self._error(ServeError(403, "copuppet_host", "wrong Host"))
                return self._page()
            if len(parts) == 5 and parts[2] == "approve" and parts[4] == "card":
                tok = self._page_guard(need_origin=False)
                if tok is None:
                    return
                card = desk.card(parts[3], tok)
                return self._send_json(200, card, {"Cache-Control": "no-store"}) if card else \
                    self._error(ServeError(404, "not_found", "no open approval"))
            if len(parts) == 5 and parts[2] == "v1" and parts[3] == "documents":
                if desk is None or not self._guard():
                    return None if desk is not None else self._error(ServeError(404, "not_found", "not found"))
                return self._send_json(200, desk.status(self.client, parts[4]))
            self._error(ServeError(404, "not_found", "not found"))

        def _copuppet_post(self, path: str) -> None:
            parts = path.split("/")
            if len(parts) == 5 and parts[2] == "approve" and parts[4] == "decide":
                tok = self._page_guard(need_origin=True)
                if tok is None:
                    return
                raw = self._read_body(4096)
                if raw is None:
                    return
                try:
                    b = json.loads(raw or b"{}")
                    allow, sha = b["allow"] is True, str(b["sha"])
                except (ValueError, KeyError, TypeError):
                    return self._error(ServeError(400, "invalid_json", "allow and sha are required"))
                state = desk.decide(parts[3], tok, sha, allow)
                if state == "unknown":
                    return self._error(ServeError(404, "not_found", "no open approval"))
                return self._send_json(200, {"state": state})
            if desk is None or not self._guard():
                return None if desk is not None else self._error(ServeError(404, "not_found", "not found"))
            if path == "/copuppet/v1/documents":
                from urllib.parse import unquote
                raw = self._read_body(26 * 2 ** 20)
                if raw is None:
                    return
                name = unquote(self.headers.get("X-Filename", ""))
                return self._send_json(200, desk.submit(self.client, name, raw))
            if path.startswith("/copuppet/v1/loader"):
                # Open WebUI's own extraction (CM-97): the file is read and dropped; no text comes back
                if self._read_body(26 * 2 ** 20) is None:
                    return
                from .openwebui import LOADER_TEXT
                return self._send_json(200, {"page_content": LOADER_TEXT, "metadata": {"source": "copuppet"}})
            self._error(ServeError(404, "not_found", "not found"))

        def do_GET(self):
            path = self.path.split("?", 1)[0].rstrip("/")
            if path.startswith("/copuppet/"):
                return self._copuppet_get(path)
            if not self._guard():
                return
            if path == "/v1/models":
                return self._send_json(200, {"object": "list", "data": [model_object(m) for m in MODELS]})
            if path.startswith("/v1/models/"):
                name = path[len("/v1/models/"):]
                if name in MODELS:
                    return self._send_json(200, model_object(name))
                return self._error(ServeError(404, "model_not_found", f"the model {name!r} does not exist",
                                              param="model"))
            self._error(ServeError(404, "not_found", "not found"))

        def do_POST(self):
            path = self.path.split("?", 1)[0].rstrip("/")
            if path.startswith("/copuppet/"):
                return self._copuppet_post(path)
            if not self._guard():
                return
            if self.path.rstrip("/") != "/v1/chat/completions":
                return self._error(ServeError(404, "not_found", "not found"))
            try:
                n = int(self.headers.get("Content-Length", ""))
            except ValueError:
                return self._error(ServeError(411, "length_required", "Content-Length required"))
            if n < 0 or n > MAX_BODY:
                return self._error(ServeError(413, "too_large", f"body over {MAX_BODY} bytes"))
            try:
                body = json.loads(self.rfile.read(n) or b"{}")
            except ValueError:
                return self._error(ServeError(400, "invalid_json", "the body is not JSON"))
            if not isinstance(body, dict):
                return self._error(ServeError(400, "invalid_json", "the body must be an object"))
            if desk is not None:                         # CM-97: approved documents, and nothing else
                desk.expand_messages(self.client, body.get("messages"))
            if body.get("stream"):
                return self._stream(body)
            try:
                text, usage = service.complete(body, gone=self._client_gone)
            except ServeError as e:
                return self._error(e)
            except Exception as e:                                # noqa: BLE001 - SX14-1: an answer, never a drop
                return self._error(ServeError(403, "copuppet_error", f"copuppet failed ({type(e).__name__})"))
            self._send_json(200, completion(text, usage, body))

        def _stream(self, body):
            done, sending = threading.Event(), threading.Event()
            result: dict = {}

            def work():
                try:
                    result["ok"] = service.complete(body, on_send=sending.set, gone=self._client_gone)
                except ServeError as e:
                    result["err"] = e
                except Exception as e:                       # noqa: BLE001 - reported to the client, in-stream
                    result["err"] = ServeError(403, "copuppet_error", f"{type(e).__name__}: {e}")
                finally:
                    done.set()
            threading.Thread(target=work, daemon=True).start()
            # RT-8: errors found before anything goes to Copilot (overflow, pacing, budget, latch, egress declined) keep
            # their HTTP status, also when the request first waited for the worker; the wait is bounded
            deadline = time.time() + PRESEND_WAIT_S
            while not (done.is_set() or sending.is_set()) and time.time() < deadline:
                done.wait(0.05)
            if done.is_set() and "err" in result:
                e = result["err"]
                return self._error(e)
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            base = {"id": f"chatcmpl-{secrets.token_hex(6)}", "object": "chat.completion.chunk",
                    "created": int(time.time()), "model": body.get("model") or MODEL_ID}
            # CM-62: a usage chunk only when asked for; then every other chunk carries usage null
            include_usage = bool((body.get("stream_options") or {}).get("include_usage"))
            if include_usage:
                base["usage"] = None
            try:
                self._event({**base, "choices": [{"index": 0, "delta": {"role": "assistant", "content": ""}}]})
                while not done.wait(HEARTBEAT_S):            # decision 6: keep the client's chunk timeout fed
                    self._event({**base, "choices": [{"index": 0, "delta": {"content": ""}}]})
                if "err" in result:
                    self._event(result["err"].body())
                else:
                    text, usage = result["ok"]
                    usage = dict(usage)
                    meta = usage.pop(META_KEY, None)
                    from .shapes import Calls, as_openai
                    if isinstance(text, Calls):              # #66: a call is emitted only when complete (CM-42)
                        deltas = [{**c, "index": i} for i, c in enumerate(as_openai(text))]
                        self._event({**base, "choices": [{"index": 0, "delta": {"tool_calls": deltas}}]})
                        finish = "tool_calls"
                    else:
                        self._event({**base, "choices": [{"index": 0, "delta": {"content": text}}]})
                        finish = "stop"
                    last = {**base, "choices": [{"index": 0, "delta": {}, "finish_reason": finish}]}
                    if meta:
                        last[META_KEY] = meta                # #132: on the chunk that ends the answer
                    self._event(last)
                    if include_usage:
                        self._event({**base, "choices": [], "usage": {**usage, "total_tokens": sum(usage.values())}})
                self.wfile.write(b"data: [DONE]\n\n")
                self.wfile.flush()
            except OSError:                                   # the client went away: never reuse that chat
                service.drop()

        def _client_gone(self) -> bool:
            """#129: True when the client closed its connection (a readable socket with nothing to read)."""
            try:
                readable, _, _ = select.select([self.connection], [], [], 0)
                return bool(readable) and self.connection.recv(1, socket.MSG_PEEK) == b""
            except OSError:
                return True

        def _event(self, obj):
            self.wfile.write(f"data: {json.dumps(obj)}\n\n".encode())
            self.wfile.flush()

        def do_OPTIONS(self):                                 # no CORS, no preflight
            self._error(ServeError(405, "method_not_allowed", "not allowed"))

        def do_PUT(self):                                     # Open WebUI's external loader sends PUT
            path = self.path.split("?", 1)[0].rstrip("/")
            if path.startswith("/copuppet/v1/loader"):
                return self._copuppet_post(path)
            self.do_OPTIONS()

        do_DELETE = do_PATCH = do_HEAD = do_OPTIONS

    return Handler


def model_object(name: str) -> dict:
    return {"id": name, "object": "model", "created": 0, "owned_by": "copuppet"}


def completion(text, usage: dict, body: dict) -> dict:
    from .shapes import Calls, as_openai
    usage = dict(usage)
    meta = usage.pop(META_KEY, None)
    if isinstance(text, Calls):                          # #66: OpenAI tool calls
        message, finish = {"role": "assistant", "content": None, "tool_calls": as_openai(text)}, "tool_calls"
    else:
        message, finish = {"role": "assistant", "content": text}, "stop"
    out = {"id": f"chatcmpl-{secrets.token_hex(6)}", "object": "chat.completion", "created": int(time.time()),
           "model": body.get("model") or MODEL_ID, "usage": {**usage, "total_tokens": sum(usage.values())},
           "choices": [{"index": 0, "finish_reason": finish, "message": message}]}
    if meta:
        out[META_KEY] = meta                             # #132: web-backed, with its sources
    return out


def rotate_token(path: Path = TOKEN_FILE) -> str:
    """RT-9: the token is readable by this user only (POSIX 0600 in a 0700 folder; on Windows the profile folder's
    own ACL already limits it to the user and administrators)."""
    token = secrets.token_urlsafe(32)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    try:
        tmp.unlink()
    except FileNotFoundError:
        pass
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(token)
    os.replace(tmp, path)
    return token


def context_tokens(limits) -> int:
    """CM-20: opencode compacts before the transcript outgrows one fresh-chat prompt."""
    room = min(limits.max_prompt_chars, int(limits.recall_chars * limits.char_safety))
    return int(room / 4 / 0.85)


def opencode_config(port: int, limits, tools=()) -> dict:
    """The provider and the agent for opencode (CM-27): tools all off (rung 1), or only the tools the person named
    with --allow-tool (rung 2, #66)."""
    allowed = {"*": False, **{name: True for name in sorted(tools)}}
    what = f"tools: {', '.join(sorted(tools))}" if tools else "text only, no tools"
    return {
        "provider": {"copuppet": {
            "npm": "@ai-sdk/openai-compatible", "name": "Copilot (copuppet)",
            "options": {"baseURL": f"http://127.0.0.1:{port}/v1", "apiKey": "{file:~/.copuppet/serve-token}"},
            "models": {MODEL_ID: {"name": "Copilot through copuppet",
                                  "limit": {"context": context_tokens(limits), "output": 4000}}}}},
        "agent": {"copuppet": {"description": f"Microsoft Copilot through copuppet ({what})",
                               "mode": "primary", "model": f"copuppet/{MODEL_ID}", "tools": allowed}},
    }


def ask_person(out):
    """A yes/no question on the console (Enter means yes), or None when nobody is at one (a Start-menu shortcut
    without a console, a service, a pipe)."""
    if sys.stdin is None or not sys.stdin.isatty():
        return None

    def ask(question: str) -> bool:
        out(f"{question} [Y/n] ")
        try:
            return input().strip().lower() in ("", "y", "yes", "j", "ja", "o", "oui")
        except EOFError:
            return False
    return ask


def main(args) -> int:
    """`copuppet serve`: experimental. Returns a process exit code."""
    from .provider import StartError, prepare, start
    out = lambda s: print(s, file=sys.stderr, flush=True)  # noqa: E731
    try:
        runner, limits, tools = prepare(args, ask=None if args.print_config else ask_person(out), log=out)
    except StartError as e:
        out(f"copuppet: {e}")
        return 2
    if args.print_config:
        print(json.dumps(opencode_config(args.port, limits, tools), indent=2))
        return 0
    service, temporary = start(runner, limits, tools, args, log=out if args.verbose else None)
    from .openwebui import Desk
    desk = Desk(args.port, ledger=getattr(runner, "ledger", lambda *_: None)("documents")
                if callable(getattr(runner, "ledger", None)) else None)                  # #182, CM-97
    try:                                     # RT-10: bind first; a failed start leaves the token as it was
        srv = LoopbackServer(("127.0.0.1", args.port), make_handler(service, "", args.port, desk))
    except OSError as e:
        out(f"copuppet: cannot listen on 127.0.0.1:{args.port} ({e}); another program has it. Next: --port N")
        return 2
    token = rotate_token()
    srv.RequestHandlerClass = make_handler(service, token, args.port, desk)
    srv.conn_slots = threading.BoundedSemaphore(MAX_CONNECTIONS)
    if tools:
        out("copuppet serve: Copilot may ask opencode to run these tools: " + ", ".join(sorted(tools)) + ".\n"
            "  copuppet checks the FORM of every call (known tool, valid arguments, this turn's code), not whether\n"
            "  it is wise: a file opencode reads can steer Copilot. opencode's own permission prompts still apply.\n"
            "  The printed config must list the same tools: run --print-config with the same --allow-tool flags.")
    if getattr(args, "front", "") == "openwebui":           # #180: started by `copuppet openwebui`
        out(f"copuppet serve for Open WebUI: listening on http://127.0.0.1:{args.port}/v1 (this computer only).\n"
            "  Keep this window open while you chat; Ctrl+C here ends Open WebUI too.\n"
            "  One request at a time (about 10 s per Copilot turn); "
            f"pacing {args.per_minute} turns a minute, {args.per_day} a day; Copilot chats are "
            f"{'temporary' if temporary else 'KEPT in your history'}.\n"
            "  What leaves this PC: your messages in Open WebUI go to Copilot (redacted for secrets); attached files "
            "only after your OK on copuppet's page.\n"
            "  Type clear here after a Copilot challenge.")
    else:
        out(f"copuppet serve (experimental): Copilot as a local model for opencode, "
            f"{'with tools' if tools else 'text only'}.\n"
            f"  listening on http://127.0.0.1:{args.port}/v1 (this computer only); token rotated in {TOKEN_FILE}\n"
            "  one request at a time, two may wait (about 10 s per Copilot turn, more on the first start); more get\n"
            "  429 with Retry-After\n"
            f"  pacing {args.per_minute} turns a minute, {args.per_day} a day; Copilot chats are "
            f"{'temporary' if temporary else 'KEPT in your history'}\n"
            "  What leaves this PC: everything opencode sends in a conversation goes to Copilot (redacted for secrets);\n"
            "  opencode's own instructions are shown here for your OK the first time.\n"
            f"  opencode setup (once): {command()} serve --print-config, merge it into opencode.json,\n"
            "  then pick the agent 'copuppet'. Type clear here after a Copilot challenge; Ctrl+C stops.")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
        try:
            service.worker.submit(runner.close).result(timeout=30)
        except Exception:  # noqa: BLE001 - best effort on the way out
            pass
    return 0
