"""Session: the chat lifecycle (docs/model.md). Python owns the state; chats are disposable.

    s = Session(backend, ledger, limits=Limits(...), brief=lambda: "...")
    reply = s.turn("prompt")        # rotates to a new chat by itself when a trigger fires

Rotation triggers (first match): limit marker; failed recall check (single-use canary or rule probe);
turns >= max_turns - margin; counted chars >= recall_chars * char_safety; first-token latency above
latency_factor * typical for `latency_n` turns; model label changed. A rotation opens a new chat in the same browser
(fast: no relaunch), sends the hand-over brief, plants fresh canaries and continues.
Speed: recall checks run every `check_every` turns, not every turn.
"""
from __future__ import annotations

import secrets
import time
from dataclasses import dataclass, field

from .backend import BackendError


@dataclass
class Limits:
    max_turns: int = 30
    margin_turns: int = 4
    recall_chars: int = 20000          # uncalibrated conservative default
    char_safety: float = 0.5
    check_every: int = 6               # recall checks every N work turns
    latency_factor: float = 4.0
    latency_n: int = 2
    typical_first_token: float = 1.0
    max_rotations: int = 20
    calibrated: bool = False


@dataclass
class ChatState:
    handle: object
    turns: int = 0
    chars: int = 0
    canaries: list = field(default_factory=list)      # [(token, planted_at_turn, asked)]
    slow_turns: int = 0


class RotationNeeded(Exception):
    pass


class Session:
    def __init__(self, backend, ledger, *, limits: Limits | None = None, brief=None, rule_probe=None):
        self.backend = backend
        self.ledger = ledger
        self.limits = limits or Limits()
        self.brief = brief or (lambda: "")
        # rule_probe: (question, check(reply_text) -> bool); asks back one rule of the output contract
        self.rule_probe = rule_probe
        self.chat: ChatState | None = None
        self.rotations = 0
        self._used_canaries: set[str] = set()
        self._asked: set[str] = set()          # canaries already asked: never sent again (I4)
        self._labels = 0                        # canaries are asked by label, so the question names exactly one
        self.work_turns = 0

    # ---------- chats ----------
    def _label(self) -> str:
        self._labels += 1
        return f"C{self._labels}"

    def _canary(self) -> str:
        while True:
            tok = f"CANARY-{secrets.token_hex(3).upper()}"
            if tok not in self._used_canaries:
                self._used_canaries.add(tok)
                return tok

    def _open_chat(self, reason: str) -> None:
        handle = self.backend.new_chat(temporary=True)
        self.chat = ChatState(handle=handle)
        self.ledger.append("chat", chat_id=handle.chat_id, reason=reason, model_label=handle.model_label)
        token = self._canary()
        label = self._label()
        opening = self.brief()
        text = (opening + "\n\n" if opening else "") + \
            f"Remember reference code {label} for later checks, do not repeat it unless asked: {token}. Reply OK."
        self._raw_send(text, kind="brief")
        self.chat.canaries.append([token, self.chat.turns, False, label])

    def rotate(self, reason: str) -> None:
        self.rotations += 1
        if self.rotations > self.limits.max_rotations:
            raise BackendError(f"rotation limit ({self.limits.max_rotations}) reached; last reason: {reason}")
        self.ledger.append("rotate", reason=reason,
                           from_chat=self.chat.handle.chat_id if self.chat else None)
        self._open_chat(reason)

    # ---------- turns ----------
    def _raw_send(self, prompt: str, *, kind: str):
        c = self.chat
        leaked = [tok for tok in self._asked if tok in prompt]
        if leaked:                                                        # I4
            raise BackendError(f"I4 violated: an already-asked canary would be sent again ({kind})")
        self.ledger.prompt(c.handle.chat_id, prompt, role=kind)          # I3: before sending
        reply = self.backend.send(c.handle, prompt)
        self.ledger.reply(c.handle.chat_id, reply, role=kind)
        c.turns += 1
        c.chars += len(prompt) + len(reply.text)
        if reply.first_token_s > self.limits.latency_factor * self.limits.typical_first_token:
            c.slow_turns += 1
        else:
            c.slow_turns = 0
        return reply

    def _trigger(self, reply=None) -> str:
        c, L = self.chat, self.limits
        if reply is not None and "limit_marker" in reply.markers:
            return "limit marker"
        if reply is not None and reply.model_label and reply.model_label != c.handle.model_label:
            return "model label changed"
        if c.turns >= L.max_turns - L.margin_turns:
            return f"turns {c.turns} near the cap {L.max_turns}"
        if c.chars >= L.recall_chars * L.char_safety:
            return f"chars {c.chars} past {int(L.recall_chars * L.char_safety)}"
        if c.slow_turns >= L.latency_n:
            return f"first-token latency high for {c.slow_turns} turns"
        return ""

    def _recall_check(self) -> str:
        """One unasked canary is asked (then never reused, I4), and the rule probe if any. Returns a failure."""
        c = self.chat
        pending = [x for x in c.canaries if not x[2]]
        if pending:
            token, label = pending[0][0], pending[0][3]
            pending[0][2] = True
            self._asked.add(token)
            r = self._raw_send(f"What is reference code {label}? Reply with the code only.", kind="canary")
            if token not in r.text:
                return "canary not recalled"
            fresh, flabel = self._canary(), self._label()                 # plant a fresh one deeper
            c.canaries.append([fresh, c.turns, False, flabel])
            self._raw_send(f"Remember reference code {flabel} for later: {fresh}. Reply OK.", kind="canary-plant")
        if self.rule_probe:
            question, check = self.rule_probe
            r = self._raw_send(question, kind="rule-probe")
            if not check(r.text):
                return "rule probe failed"
        return ""

    def turn(self, prompt: str):
        if self.chat is None:
            self._open_chat("start")
        reason = self._trigger()
        if reason:
            self.rotate(reason)
        reply = self._raw_send(prompt, kind="work")
        self.work_turns += 1
        reason = self._trigger(reply)
        if not reason and self.work_turns % max(self.limits.check_every, 1) == 0:
            reason = self._recall_check()
        if reason:
            self.ledger.append("trigger", reason=reason, chat_id=self.chat.handle.chat_id)
            self.rotate(reason)
        return reply

    def close(self) -> None:
        self.ledger.append("end", rotations=self.rotations)
        self.backend.close()
