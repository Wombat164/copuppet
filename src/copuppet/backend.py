"""The contract every Copilot surface implements. The driver depends on this, never on a concrete backend."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol


@dataclass(frozen=True)
class Reply:
    """What a backend read back. `complete` is False when the backend stopped waiting (timeout, a UI it did not
    recognise); the driver must treat an incomplete reply as a failure to retry or report, never as an answer."""
    text: str
    backend: str
    complete: bool
    seconds: float
    notes: list[str] = field(default_factory=list)


class BackendError(RuntimeError):
    """The backend could not do its job, with a reason a person can act on (not signed in, window not found,
    a selector from the skin matched nothing)."""


class Backend(Protocol):
    name: str

    def ready(self) -> list[str]:
        """Problems that would stop `ask` from working, each with a next step; empty when ready."""

    def ask(self, prompt: str, *, timeout: float = 120.0) -> Reply:
        """Send one prompt through the UI and read the reply as text."""

    def close(self) -> None:
        """Release the window or browser; never sign the user out."""
