"""Relay: the backend contract over files, so any outside intelligence can play Copilot (and, on a second channel,
the person). Python stays fully deterministic; only the answers come from outside.

    copuppet drive "GOAL" --root DIR --backend relay --relay RELAYDIR [--person relay]
    copuppet relay next --dir RELAYDIR [--wait 300]      # print the oldest unanswered item (blocks until one exists)
    copuppet relay answer --dir RELAYDIR --id 0007       # the answer text on stdin (or --file)

Each item is `NNNN-<channel>.q.json` ({id, channel, chat_id, chat_turn, text}); its answer is `NNNN-<channel>.a.json`
({id, text}). Channels: `copilot` (prompts for the Copilot stand-in; chat_turn 1 means a NEW chat with no memory of
earlier ones) and `person` (write confirmations and Copilot's questions, for the human stand-in). When the run ends,
Python writes `END.json` and `relay next` reports it. Writes are atomic (temp file, then rename).

Used for development and tests: a subagent emulates Copilot and the person, so the deterministic harness is
exercised end to end without a browser. The emulator must act only through these two commands.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

from .backend import BackendError, ChatHandle, Probe, Reply


def _write(path: Path, data: dict) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=1)
        fh.flush()
        os.fsync(fh.fileno())
    tmp.replace(path)


class Relay:
    """The file queue, shared by the backend (Python side) and the CLI (the emulator's side)."""

    def __init__(self, directory: str | Path):
        self.dir = Path(directory).expanduser().resolve()
        self.dir.mkdir(parents=True, exist_ok=True)

    def _next_id(self) -> str:
        ids = [int(p.name[:4]) for p in self.dir.glob("[0-9][0-9][0-9][0-9]-*.q.json")]
        return f"{max(ids, default=0) + 1:04d}"

    def post(self, channel: str, text: str, **meta) -> str:
        if (self.dir / "END.json").exists():
            (self.dir / "END.json").unlink()                    # a new run reuses the folder
        qid = self._next_id()
        _write(self.dir / f"{qid}-{channel}.q.json", {"id": qid, "channel": channel, "text": text, **meta})
        return qid

    def wait(self, qid: str, channel: str, timeout: float) -> str:
        path = self.dir / f"{qid}-{channel}.a.json"
        deadline = time.time() + timeout
        while time.time() < deadline:
            if path.exists():
                return json.loads(path.read_text(encoding="utf-8"))["text"]
            time.sleep(0.2)
        raise BackendError(f"no answer to relay item {qid} ({channel}) within {timeout:g}s")

    def pending(self) -> list[dict]:
        out = []
        for q in sorted(self.dir.glob("[0-9][0-9][0-9][0-9]-*.q.json")):
            if not q.with_name(q.name.replace(".q.json", ".a.json")).exists():
                out.append(json.loads(q.read_text(encoding="utf-8")))
        return out

    def answer(self, qid: str, text: str) -> str:
        qs = list(self.dir.glob(f"{qid}-*.q.json"))
        if not qs:
            raise BackendError(f"no relay item {qid}")
        a = qs[0].with_name(qs[0].name.replace(".q.json", ".a.json"))
        if a.exists():
            raise BackendError(f"relay item {qid} is already answered")
        _write(a, {"id": qid, "text": text})
        return a.name

    def end(self, status: str) -> None:
        _write(self.dir / "END.json", {"status": status})

    def ended(self) -> str:
        p = self.dir / "END.json"
        return json.loads(p.read_text(encoding="utf-8"))["status"] if p.exists() else ""


def _code_blocks(text: str) -> list[str]:
    if "```" not in text:
        return []
    parts = text.split("```")
    return [p.split("\n", 1)[1] if "\n" in p else p for p in parts[1::2]]


class RelayBackend:
    """Backend contract over the relay; temporary chats and sign-in are always true, the model label is fixed."""
    name = "relay"

    def __init__(self, config: dict):
        if not config.get("dir"):
            raise BackendError("the relay backend needs a folder; pass --relay DIR")
        self.relay = Relay(config["dir"])
        self.timeout = float(config.get("reply_seconds", 600))
        self.model_label = str(config.get("model_label", "relay"))
        self.chats = 0
        self.turn = 0
        self.mode_used = "relay"

    def ready(self) -> list[str]:
        return []

    def probe(self) -> Probe:
        return Probe(temporary=True, signed_in=True, model_label=self.model_label, markers=[],
                     reply_count=self.turn, url=f"relay://{self.relay.dir}")

    def new_chat(self, *, temporary: bool = True) -> ChatHandle:
        self.chats += 1
        self.turn = 0
        return ChatHandle(chat_id=self.chats, started_at=time.time(), temporary=temporary,
                          model_label=self.model_label)

    def send(self, chat: ChatHandle, prompt: str, *, timeout: float | None = None) -> Reply:
        if chat.chat_id != self.chats:
            raise BackendError(f"chat #{chat.chat_id} is no longer the open chat (relay)")
        self.turn += 1
        t0 = time.time()
        qid = self.relay.post("copilot", prompt, chat_id=chat.chat_id, chat_turn=self.turn)
        text = self.relay.wait(qid, "copilot", timeout or self.timeout).strip()
        return Reply(text=text, backend=self.name, complete=bool(text), seconds=round(time.time() - t0, 2),
                     code_blocks=_code_blocks(text), model_label=self.model_label, markers=[])

    def ask(self, prompt: str, *, timeout: float | None = None) -> Reply:
        return self.send(self.new_chat(), prompt, timeout=timeout)

    def close(self) -> None:
        pass


def person(relay: Relay, timeout: float = 600):
    """confirm/ask callables that put the person's part on the relay's `person` channel."""
    def confirm(message: str) -> bool:
        qid = relay.post("person", message + "\nAnswer yes or no.", kind="confirm")
        return relay.wait(qid, "person", timeout).strip().lower() in ("y", "yes")

    def ask(question: str) -> str:
        qid = relay.post("person", question, kind="question")
        return relay.wait(qid, "person", timeout)
    return confirm, ask


def render(item: dict) -> str:
    """What `relay next` prints for the emulator."""
    if item["channel"] == "copilot":
        head = (f"id {item['id']} | channel copilot | chat {item['chat_id']} | message {item['chat_turn']} in this chat"
                + (" (NEW chat: you remember nothing from earlier chats)" if item["chat_turn"] == 1 else ""))
    else:
        head = f"id {item['id']} | channel person | kind {item.get('kind', '')}"
    return head + "\n----- text -----\n" + item["text"] + "\n----- end -----"
