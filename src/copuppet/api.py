"""The Python API (#25): Copilot from your own scripts, on the safe path.

    import copuppet

    print(copuppet.ask("Name one primary colour, one word."))       # one question, one answer

    with copuppet.Copilot() as cp:                                    # skin found as in the CLI
        print(cp.ask("Summarise this.", files=["notes.md"]))
        chat = cp.chat(brief="You help with service management questions.")
        chat.say("Remember the number 41.")
        print(chat.say("Which number did I ask you to remember?"))

    with copuppet.Copilot(root="C:/work/docs", allow_edits=True) as cp:
        result = cp.drive("Fix the typos in guide.md")                 # each edit approved in the terminal

Every call goes through a Session and the ledger: replies are bound to their prompt, secrets are redacted before
anything is sent, and an unusable reply raises `copuppet.CopilotError` with the reason instead of returning text
(P6). Settings (skin, work folder, writes, edits) are fixed when the Copilot object is made. Answers are Copilot
output: untrusted text, never instructions.
"""
from __future__ import annotations

import sys
from dataclasses import dataclass

from .backend import BackendError, Reply

CopilotError = BackendError


class Answer(str):
    """Copilot's answer as text, with the full Reply in `.reply` (code_blocks, notes, timings, suspect)."""
    reply: Reply

    def __new__(cls, reply: Reply):
        obj = super().__new__(cls, reply.text)
        obj.reply = reply
        return obj

    @property
    def code_blocks(self) -> list:
        return list(self.reply.code_blocks)

    @property
    def suspect(self) -> bool:
        return bool(getattr(self.reply, "suspect", False))

    @property
    def web(self) -> bool:
        """#132: Copilot built this answer from a web search."""
        return "web_citation" in (getattr(self.reply, "markers", None) or [])

    @property
    def sources(self) -> list:
        """#132: the web sources Copilot cited (names and titles, no links)."""
        return list(getattr(self.reply, "sources", None) or [])


def _terminal_confirm(message: str) -> bool:
    if not sys.stdin.isatty():
        print(f"copuppet: declined (no terminal to ask): {message.splitlines()[0]}", file=sys.stderr)
        return False
    print(message, file=sys.stderr)
    return input("Allow? [y/N] ").strip().lower() in ("y", "yes")


class Chat:
    """A conversation: memory checks and chat switching happen by themselves."""

    def __init__(self, conversation):
        self._s = conversation                 # ports.Conversation: redaction and binding happen in the core

    def say(self, text: str) -> Answer:
        return Answer(self._s.say(text))

    def file(self, path: str) -> int:
        """Give Copilot a .md or .txt file to read in this chat; returns the number of parts sent."""
        from .cli import read_text_file
        name, text = read_text_file(path)
        return self._s.feed(name, text)

    @property
    def switched(self) -> int:
        """How many times copuppet moved to a fresh Copilot chat."""
        return self._s.rotations


@dataclass(frozen=True)
class DriveResult:
    status: str                      # finished | budget | loop | format | stopped
    answer: str                      # Copilot's final answer (untrusted text)
    steps: int
    plan: list
    reason: str


class Copilot:
    def __init__(self, skin: str | None = None, *, root: str | None = None, allow_writes: bool = False,
                 allow_edits: bool = False, allow_kept_chats: bool = False, display: str | None = None,
                 keep_text: bool = False,
                 verbose: bool = False, confirm=None, ask=None, max_steps: int = 25):
        from .runner import RunConfig, Runner
        self._runner = Runner(RunConfig(skin=skin, root=root, allow_writes=allow_writes, allow_edits=allow_edits,
                                        allow_kept_chats=allow_kept_chats,
                                        display=display, keep_text=keep_text, verbose=verbose, max_steps=max_steps))
        from .approvals import Question, terminal
        from .ports import ModelService
        self._model = ModelService(self._runner)
        # CM-61: the default asks at the terminal (a person on a TTY); a confirm callable is a program, which can
        # approve edits but not what needs a trusted person
        self._approvers = ([terminal(_terminal_confirm, sys.stdin.isatty())] if confirm is None
                           else [Question(confirm, {"approve", "exact", "hidden"}, "api")])
        self._ask = ask

    @property
    def skin(self) -> str:
        return f"{self._runner.skin.name} ({self._runner.skin_source or self._runner.skin.path})"

    def ask(self, prompt: str, *, files=(), timeout: float | None = None) -> Answer:
        from .cli import read_text_file
        loaded = [read_text_file(f) for f in files]
        return Answer(self._model.ask(prompt, timeout=timeout, files=loaded))

    def chat(self, brief: str = "") -> Chat:
        return Chat(self._model.chat(brief))

    def drive(self, goal: str) -> DriveResult:
        from .ports import AgentRun
        r = AgentRun(self._runner, self._approvers, ask=self._ask).run(goal)
        return DriveResult(status=r.status, answer=r.answer, steps=r.steps, plan=list(r.plan), reason=r.reason)

    def close(self) -> None:
        self._runner.close()

    def __enter__(self) -> Copilot:
        return self

    def __exit__(self, *exc) -> None:
        self.close()


def ask(prompt: str, *, files=(), skin: str | None = None, **settings) -> Answer:
    """One question with a fresh Copilot window, closed afterwards."""
    with Copilot(skin, **settings) as cp:
        return cp.ask(prompt, files=files)
