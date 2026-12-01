"""FakeBackend: the backend contract without a browser, for testing the lifecycle, the driver loop and the
invariants offline. Replies come from a script: a list of strings, Reply objects, or callables(prompt, turn) -> str.
State flags (temporary, signed_in, model_label, markers) can be changed by the test between turns.
"""
from __future__ import annotations

import time

from .backend import BackendError, ChatHandle, Probe, Reply


class FakeBackend:
    name = "fake"

    def __init__(self, script=None, *, model_label: str = "Auto"):
        self.script = list(script or [])
        self.temporary = True
        self.signed_in = True
        self.model_label = model_label
        self.markers: list[str] = []
        self.sources: list[str] = []          # #132: web sources on the next replies
        self.sent: list[tuple[int, str]] = []      # (chat_id, prompt) in order, for assertions
        self.chats = 0
        self.replies_in_chat = 0
        self.closed = False

    def ready(self) -> list[str]:
        return []

    def probe(self) -> Probe:
        return Probe(temporary=self.temporary, signed_in=self.signed_in, model_label=self.model_label,
                     markers=list(self.markers), reply_count=self.replies_in_chat, url="fake://")

    def new_chat(self, *, temporary: bool = True) -> ChatHandle:
        if temporary and not self.temporary:
            raise BackendError("temporary chat could not be proven (fake)")
        self.chats += 1
        self.replies_in_chat = 0
        return ChatHandle(chat_id=self.chats, started_at=time.time(), temporary=temporary,
                          model_label=self.model_label)

    def send(self, chat: ChatHandle, prompt: str, *, timeout: float | None = None) -> Reply:
        if not self.signed_in:
            raise BackendError("signed out mid-run (fake)")
        if chat.temporary and not self.temporary:
            raise BackendError("the chat is no longer temporary (fake)")
        if self.model_label != chat.model_label:
            raise BackendError("the model changed under the chat (fake)")
        if chat.chat_id != self.chats:
            raise BackendError(f"chat #{chat.chat_id} is no longer the open chat (fake)")
        if "challenge_marker" in self.markers:             # I12, as the Edge backend's precondition (suite CM-59)
            raise BackendError("a challenge or throttle marker is visible; refusing to send (I12, fake)")
        self.sent.append((chat.chat_id, prompt))
        if not self.script:
            raise BackendError("fake script exhausted")
        item = self.script.pop(0)
        turn = len(self.sent)
        if callable(item):
            item = item(prompt, turn)
        if isinstance(item, Reply):
            self.replies_in_chat += 1
            return item
        text = str(item)
        code = []
        if "```" in text:                          # a fenced block in the script stands for a rendered code block
            parts = text.split("```")
            code = [p.split("\n", 1)[1] if "\n" in p else p for p in parts[1::2]]
        self.replies_in_chat += 1
        return Reply(text=text, backend=self.name, complete=True, seconds=0.0, code_blocks=code,
                     model_label=self.model_label, markers=list(self.markers), sources=list(self.sources))

    def ask(self, prompt: str, *, timeout: float | None = None) -> Reply:
        return self.send(self.new_chat(), prompt, timeout=timeout)

    def close(self) -> None:
        self.closed = True
