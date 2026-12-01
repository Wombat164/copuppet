"""Relay: the backend contract over files, so an outside intelligence can play Copilot (and, on its own channel,
the person). Python stays fully deterministic; only the answers come from outside. For development and tests: in
real use the edge backend sits in the same place.

    copuppet drive "GOAL" --root DIR --backend relay --relay RELAYDIR [--person relay]
    copuppet relay next --dir RELAYDIR [--channel copilot|person] [--wait 300]
    copuppet relay answer --dir RELAYDIR --id 000007 [--meta '{"bound": false}']   # answer text on stdin or --file

Layout: every run gets its own folder `RELAYDIR/run-<id>/` (copilot/, person/, done/, run.json, END.json) and
`RELAYDIR/CURRENT.json` names the active run, so nothing from an earlier run can answer a new question.
- A question is `<channel>/NNNNNN.q.json` with a random `token`; its answer `NNNNNN.a.json` must echo that token, so
  an answer cannot be written before the question exists. A pre-existing answer file is deleted when a question is
  posted. Consumed pairs move to done/, so the stand-in sees only open items.
- One writer per run (the drive process); ids are created with exclusive create.
- Person channel: a write is approved only by `yes <sha256 prefix>` of the content shown, so an approval binds to
  that content; anything else declines; a timeout declines.
- Answers may carry optional fields (`complete`, `bound`, `markers`, `model_label`, `first_token_s`) so tests can
  drive the session's invariants (P6, I9, I12, rotation triggers) through the relay.
- run.json records the token seed: a finished run folder can be replayed prompt for prompt (ReplayBackend).
"""
from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import time
from pathlib import Path

from . import tokens
from .backend import BackendError, ChatHandle, Probe, Reply

CHANNELS = ("copilot", "person")
ID_RE = re.compile(r"\d{1,9}")
META = {"complete": bool, "bound": bool, "markers": list, "model_label": str, "first_token_s": (int, float),
        "sources": list}
NO_PERSON = "(no person available; decide yourself)"


def _write(path: Path, data: dict, *, exclusive: bool = False) -> None:
    if exclusive:
        with path.open("x", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=1)
            fh.flush()
            os.fsync(fh.fileno())
        return
    tmp = path.with_name(path.name + f".{secrets.token_hex(3)}.tmp")
    with tmp.open("w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=1)
        fh.flush()
        os.fsync(fh.fileno())
    for _ in range(20):                                  # Windows: the target may be open in a reader for a moment
        try:
            tmp.replace(path)
            return
        except PermissionError:
            time.sleep(0.05)
    tmp.replace(path)


def _read(path: Path):
    return json.loads(path.read_bytes().decode("utf-8-sig"))


class Relay:
    """One run's file queue. Python side: Relay.start(); the stand-in's side: Relay.attach()."""

    def __init__(self, run_dir: Path):
        self.run = Path(run_dir)
        self.seq = 0

    @classmethod
    def start(cls, directory, *, seed: int | None = None) -> Relay:
        base = Path(directory).expanduser().resolve()
        run_id = time.strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(2)
        run = base / f"run-{run_id}"
        for sub in (*CHANNELS, "done"):
            (run / sub).mkdir(parents=True, exist_ok=True)
        _write(run / "run.json", {"run_id": run_id, "seed": seed, "started": time.time()})
        _write(base / "CURRENT.json", {"run_id": run_id})
        return cls(run)

    @classmethod
    def attach(cls, directory) -> Relay:
        base = Path(directory).expanduser().resolve()
        cur = base / "CURRENT.json"
        if not cur.exists():
            raise BackendError(f"no relay run in {base} yet; start the drive first")
        return cls(base / f"run-{_read(cur)['run_id']}")

    @property
    def seed(self):
        return _read(self.run / "run.json").get("seed")

    # ---------- Python side ----------
    def post(self, channel: str, text: str, **meta) -> str:
        if channel not in CHANNELS:
            raise BackendError(f"unknown relay channel {channel}")
        while True:
            self.seq += 1
            qid = f"{self.seq:06d}"
            q = self.run / channel / f"{qid}.q.json"
            a = q.with_name(f"{qid}.a.json")
            if a.exists():
                a.unlink()                                  # pre-created answers never count
            try:
                _write(q, {"id": qid, "channel": channel, "token": secrets.token_hex(8), "text": text, **meta},
                       exclusive=True)
                return qid
            except FileExistsError:
                continue

    def wait(self, qid: str, channel: str, timeout: float) -> dict:
        q = self.run / channel / f"{qid}.q.json"
        a = q.with_name(f"{qid}.a.json")
        token = _read(q)["token"]
        deadline = time.monotonic() + timeout
        bad = 0
        while time.monotonic() < deadline:
            if a.exists():
                try:
                    data = _read(a)
                    if not isinstance(data, dict) or not isinstance(data.get("text"), str):
                        raise ValueError("the answer needs a text string")
                    if data.get("token") != token:
                        raise ValueError("the answer does not echo the question's token")
                except (ValueError, UnicodeDecodeError) as e:
                    bad += 1
                    if bad >= 3:                            # a partial write gets two more looks, then it is wrong
                        raise BackendError(f"relay answer {qid} ({channel}) is invalid: {e}") from None
                    time.sleep(0.2)
                    continue
                for f in (q, a):
                    shutil.move(str(f), str(self.run / "done" / f"{channel}-{f.name}"))
                return data
            time.sleep(0.2)
        raise BackendError(f"no answer to relay item {qid} ({channel}) within {timeout:g}s")

    def end(self, status: str) -> None:
        _write(self.run / "END.json", {"status": status})

    # ---------- the stand-in's side ----------
    def pending(self, channel: str | None = None) -> list[dict]:
        out = []
        for ch in ([channel] if channel else CHANNELS):
            for q in sorted((self.run / ch).glob("*.q.json")):
                if not q.with_name(q.name.replace(".q.json", ".a.json")).exists():
                    try:
                        item = _read(q)
                    except (FileNotFoundError, ValueError):  # consumed (moved to done/) or mid-write: skip
                        continue
                    item.pop("token", None)                 # the stand-in never needs to see it
                    out.append(item)
        return sorted(out, key=lambda i: i["id"])

    def answer(self, qid: str, text: str, meta: dict | None = None) -> str:
        if not ID_RE.fullmatch(qid or ""):
            raise BackendError(f"invalid relay id {qid!r}; ids are digits")
        qid = f"{int(qid):06d}"
        for ch in CHANNELS:
            q = self.run / ch / f"{qid}.q.json"
            if q.exists():
                a = q.with_name(f"{qid}.a.json")
                if a.exists():
                    raise BackendError(f"relay item {qid} is already answered")
                try:
                    data = {"id": qid, "token": _read(q)["token"], "text": text}
                except FileNotFoundError:                   # consumed in the meantime
                    raise BackendError(f"no open relay item {qid}") from None
                for k, v in (meta or {}).items():
                    if k not in META or not isinstance(v, META[k]):
                        raise BackendError(f"unknown or mistyped answer field {k!r}; known: {', '.join(META)}")
                    data[k] = v
                _write(a, data)
                return f"{ch}/{a.name}"
        raise BackendError(f"no open relay item {qid}")

    def ended(self) -> str:
        p = self.run / "END.json"
        return _read(p)["status"] if p.exists() else ""


# ---------- replies ----------
def code_blocks(text: str) -> tuple[list[str], bool]:
    """Line-anchored fences (``` or ~~~), like rendered code blocks; returns (blocks, closed)."""
    blocks, cur, fence = [], None, ""
    for line in text.splitlines():
        s = line.strip()
        if cur is None and (s.startswith("```") or s.startswith("~~~")):
            fence, cur = s[:3], []
        elif cur is not None and s.startswith(fence) and s.strip(fence[0]) == "":
            blocks.append("\n".join(cur) + "\n")
            cur = None
        elif cur is not None:
            cur.append(line)
    return blocks, cur is None


def _reply(data: dict, backend: str, label: str, seconds: float) -> Reply:
    text = data["text"].strip()
    blocks, closed = code_blocks(text)
    return Reply(text=text, backend=backend, complete=bool(data.get("complete", True)) and bool(text) and closed,
                 bound=bool(data.get("bound", True)), seconds=round(seconds, 2), code_blocks=blocks,
                 model_label=data.get("model_label", label), markers=list(data.get("markers", [])),
                 first_token_s=float(data.get("first_token_s", 0.0)),
                 sources=[str(s) for s in data.get("sources", [])],
                 notes=[] if closed else ["an unclosed code fence: the reply is treated as incomplete"])


class RelayBackend:
    """Backend contract over the relay. The model label can be changed by an answer (to test I9)."""
    name = "relay"

    def __init__(self, config: dict):
        relay = config.get("_relay")
        if relay is None:
            if not config.get("dir"):
                raise BackendError("the relay backend needs a folder; pass --relay DIR")
            relay = Relay.start(config["dir"], seed=config.get("seed", secrets.randbits(32)))
        self.relay = relay
        tokens.seed(relay.seed)                              # recorded in run.json: the run can be replayed
        self.timeout = float(config.get("reply_seconds", 600))
        self.model_label = str(config.get("model_label", "relay"))
        self.chats = 0
        self.turn = 0
        self.mode_used = "relay"

    def ready(self) -> list[str]:
        return []

    def probe(self) -> Probe:
        return Probe(temporary=True, signed_in=True, model_label=self.model_label, markers=[],
                     reply_count=self.turn, url=f"relay://{self.relay.run.name}")

    def new_chat(self, *, temporary: bool = True) -> ChatHandle:
        self.chats += 1
        self.turn = 0
        return ChatHandle(chat_id=self.chats, started_at=time.time(), temporary=temporary,
                          model_label=self.model_label)

    def send(self, chat: ChatHandle, prompt: str, *, timeout: float | None = None) -> Reply:
        if chat.chat_id != self.chats:
            raise BackendError(f"chat #{chat.chat_id} is no longer the open chat (relay)")
        if chat.model_label != self.model_label:
            raise BackendError("the model changed under the chat (relay); refusing to send (I9)")
        self.turn += 1
        t0 = time.monotonic()
        qid = self.relay.post("copilot", prompt, chat_id=chat.chat_id, chat_turn=self.turn)
        data = self.relay.wait(qid, "copilot", timeout or self.timeout)
        if data.get("model_label"):
            self.model_label = data["model_label"]
        return _reply(data, self.name, self.model_label, time.monotonic() - t0)

    def ask(self, prompt: str, *, timeout: float | None = None) -> Reply:
        return self.send(self.new_chat(), prompt, timeout=timeout)

    def close(self) -> None:
        pass


def person(relay: Relay, timeout: float = 600):
    """confirm/ask callables on the relay's person channel. An approval must quote the content hash shown."""
    def confirm(message: str) -> bool:
        m = re.search(r"sha256 ([0-9a-f]{12})", message)
        want = f"yes {m.group(1)}" if m else "yes"
        qid = relay.post("person", message + f"\nTo approve, answer exactly: {want}\nAnything else declines.",
                         kind="confirm")
        try:
            return relay.wait(qid, "person", timeout)["text"].strip().lower() == want
        except BackendError:
            return False                                    # no answer or an invalid one: declined

    def ask(question: str) -> str:
        qid = relay.post("person", question, kind="question")
        try:
            return relay.wait(qid, "person", timeout)["text"]
        except BackendError:
            return NO_PERSON
    return confirm, ask


# ---------- replay ----------
class ReplayBackend(RelayBackend):
    """Replays a finished relay run: the same seed gives the same prompts; each prompt must equal the recorded one
    (else the run diverged), and the recorded answer is returned. For regression tests of the deterministic side."""
    name = "replay"

    def __init__(self, run_dir, *, model_label: str = "relay"):
        self.relay = Relay(Path(run_dir))
        tokens.seed(self.relay.seed)
        self.items = self._load("copilot")
        self.people = self._load("person")
        self.model_label = model_label
        self.chats = 0
        self.turn = 0
        self.mode_used = "replay"
        self.timeout = 0

    def _load(self, channel: str) -> list:
        done = self.relay.run / "done"
        out = []
        for q in sorted(done.glob(f"{channel}-*.q.json")):
            a = q.with_name(q.name.replace(".q.json", ".a.json"))
            out.append((_read(q), _read(a)))
        return out

    def send(self, chat: ChatHandle, prompt: str, *, timeout: float | None = None) -> Reply:
        if chat.chat_id != self.chats:
            raise BackendError(f"chat #{chat.chat_id} is no longer the open chat (replay)")
        if not self.items:
            raise BackendError("replay exhausted: the run asks more than was recorded")
        q, a = self.items.pop(0)
        if q["text"] != prompt:
            i = next((n for n, (x, y) in enumerate(zip(q["text"], prompt)) if x != y), min(len(q["text"]), len(prompt)))
            raise BackendError(f"replay diverged at item {q['id']}, character {i}: recorded "
                               f"{q['text'][max(0, i - 30):i + 30]!r}, now {prompt[max(0, i - 30):i + 30]!r}")
        self.turn += 1
        if a.get("model_label"):
            self.model_label = a["model_label"]
        return _reply(a, self.name, self.model_label, 0.0)

    def person(self):
        def next_answer(kind):
            if not self.people or self.people[0][0].get("kind") != kind:
                raise BackendError(f"replay diverged: no recorded person {kind} here")
            return self.people.pop(0)[1]["text"]

        def confirm(message: str) -> bool:
            m = re.search(r"sha256 ([0-9a-f]{12})", message)
            return next_answer("confirm").strip().lower() == (f"yes {m.group(1)}" if m else "yes")
        return confirm, lambda q: next_answer("question")


def render(item: dict) -> str:
    """What `relay next` prints for the stand-in."""
    if item["channel"] == "copilot":
        head = (f"id {item['id']} | channel copilot | chat {item['chat_id']} | message {item['chat_turn']} in this chat"
                + (" (NEW chat: you remember nothing from earlier chats)" if item["chat_turn"] == 1 else ""))
    else:
        head = f"id {item['id']} | channel person | kind {item.get('kind', '')}"
    return head + "\n----- text -----\n" + item["text"] + "\n----- end -----"
