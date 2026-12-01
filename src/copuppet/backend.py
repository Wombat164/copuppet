"""The contract every Copilot surface implements (model v2, docs/model.md). The driver depends on this, never on a
concrete backend."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol


@dataclass(frozen=True)
class Probe:
    """What the page proves right now. Unknown is False: P5, fail closed."""
    temporary: bool
    signed_in: bool
    model_label: str
    markers: list[str]
    reply_count: int
    url: str


@dataclass(frozen=True)
class ChatHandle:
    chat_id: int
    started_at: float
    temporary: bool
    model_label: str


@dataclass(frozen=True)
class Reply:
    """What a backend read back. `complete` False means the driver must not act on it (I1)."""
    text: str
    backend: str
    complete: bool
    seconds: float
    notes: list[str] = field(default_factory=list)
    code_blocks: list[str] = field(default_factory=list)
    prompt_chars_accepted: int = 0
    type_s: float = 0.0
    first_token_s: float = 0.0
    gen_s: float = 0.0
    markers: list[str] = field(default_factory=list)
    model_label: str = ""
    bound: bool = True          # I11: exactly this turn's reply (identity marks intact)
    suspect: bool = False       # answered since the last passed recall check, which then failed
    sources: list[str] = field(default_factory=list)   # #132: web sources cited on the reply, names and titles


class BackendError(RuntimeError):
    """The backend could not do its job, with a reason a person can act on."""


class NotStarted(BackendError):
    """No answer started after a submit. `sent` is True when the message reached the chat, False when it stayed
    in the editor, None when that cannot be seen. Callers decide by this type, never by the message's wording
    (calibration broke when the wording changed in #129)."""

    def __init__(self, reason: str, sent: bool | None = None):
        super().__init__(reason)
        self.sent = sent


class Backend(Protocol):
    name: str

    def ready(self) -> list[str]:
        """Problems that would stop the backend from working, each with a next step; empty when ready."""

    def probe(self) -> Probe:
        """The current, proven page state."""

    def new_chat(self, *, temporary: bool = True) -> ChatHandle:
        """Start a fresh chat; fails closed when a temporary chat was asked for and cannot be proven."""

    def send(self, chat: ChatHandle, prompt: str, *, timeout: float | None = None) -> Reply:
        """One turn in an existing chat. Asserts the chat's preconditions (I7, I9) before typing."""

    def ask(self, prompt: str, *, timeout: float | None = None) -> Reply:
        """Convenience: one prompt in a new temporary chat."""

    def close(self) -> None:
        """Release the window or browser; never sign the user out."""
