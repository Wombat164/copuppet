"""The two internal ports (CM-60). Front ends are wire adapters over these and hold no policy.

ModelService: copuppet as a model (ask, a conversation of turns; the /v1 completion lives in provider.Service).
AgentRun: copuppet as an agent (start or resume a drive, progress, approvals through the broker, cancel).

Wire adapters (the terminal in cli.py, mcp_server.py, the Python API in api.py; later the app and ACP) talk to
these ports only: a dependency test fails the build if one imports a module that holds policy (tests/test_approvals.py).
"""
from __future__ import annotations

import threading

from .approvals import Adapter


class Conversation:
    """One chat of the ModelService: redaction, binding, rotation and the ledger happen in the Session."""

    def __init__(self, session):
        self._s = session

    def say(self, text: str):
        from .policy import redact_text
        return self._s.turn(redact_text(text))

    def feed(self, name: str, text: str) -> int:
        return self._s.feed(name, text)

    @property
    def rotations(self) -> int:
        return self._s.rotations


class ModelService:
    def __init__(self, runner):
        self._runner = runner

    def ask(self, prompt: str, *, files=(), timeout: float | None = None):
        return self._runner.ask(prompt, timeout=timeout, files=files)

    def chat(self, brief: str = "") -> Conversation:
        return Conversation(self._runner.session(reset=True, brief=brief))


class AgentRun:
    """One drive. `approvers` are the front end's adapters (CM-61) in preference order; with none, every approval
    is refused with its reason. `cancel()` may be called from another thread: the drive stops before its next
    action and no approval is honoured after it."""

    def __init__(self, runner, approvers=(), *, ask=None, show=None, progress=None,
                 cancel: threading.Event | None = None):
        for a in approvers:
            if not isinstance(a, Adapter):
                raise TypeError("approvers must be approvals.Adapter instances")
        self._runner = runner
        self.approvers = list(approvers)
        self.ask, self.show, self.progress = ask, show, progress
        self._cancel = cancel or threading.Event()

    def cancel(self) -> None:
        self._cancel.set()

    @property
    def cancelled(self) -> bool:
        return self._cancel.is_set()

    def run(self, goal: str = "", *, resume: str | None = None):
        d = self._runner.driver(goal, ask=self.ask, show=self.show, resume=resume, progress=self.progress,
                                cancelled=self._cancel.is_set, approvers=self.approvers)
        return d.run()
