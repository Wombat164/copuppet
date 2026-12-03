"""Structured approvals (CM-61).

Every consequential action asks the person through one broker. The broker builds an Approval (kind, run, step,
capability, paths, the text copuppet rendered, its sha256, an expiry), hands it to the first front end (adapter)
whose declared guarantees cover the kind, and executes only on an allow for this approval id and this hash, given
in time. Anything else (a decline, a cancel, a timeout, a mismatched id or hash, an adapter error, an adapter that
cannot give the guarantees) is a refusal, recorded in the ledger with its reason.

Guarantees an adapter can declare:
- approve: it can return a decision at all.
- exact: it shows the whole text exactly as copuppet rendered it (no client re-rendering, no truncation).
- hidden: it keeps copuppet's hidden-character marks visible (no Markdown or HTML rendering of the text).
- dwell: it holds the allow control back for a short time after showing the text (for the app's kinds,
  CM-57; no kind requires it yet).
- trusted: the decision comes from a person, not from a program that may answer for them (an MCP or ACP client
  may answer itself; a terminal on a TTY or the app window cannot).

Requirements per kind are data (KINDS). Edits need only `approve` because MCP writes go through an elicitation
the client renders and may answer itself (recorded decision, docs/model.md Driver mode); scripts, memory and
project rules need a trusted person.
"""
from __future__ import annotations

import hashlib
import secrets
import time
from dataclasses import dataclass

GUARANTEES = frozenset({"approve", "exact", "hidden", "dwell", "trusted"})
KINDS = {
    "resume": frozenset({"approve"}),
    "write-output": frozenset({"approve"}),
    "edit": frozenset({"approve"}),
    "script": frozenset({"approve", "trusted", "exact", "hidden"}),
    "memory-read": frozenset({"approve", "trusted"}),
    "memory-keep": frozenset({"approve", "trusted"}),
    "project-rules": frozenset({"approve", "trusted"}),
    "mix": frozenset({"approve", "trusted"}),            # CM-69: untrusted and private sources in one session
    "document-send": frozenset({"approve", "exact", "hidden", "trusted"}),   # #151: document text leaves the PC
    "write-document": frozenset({"approve", "exact", "hidden"}),   # #151 S4: a produced file, its whole preview
    "undo": frozenset({"approve", "exact", "hidden"}),             # #155: files go back to their backups
    "skill-trust": frozenset({"approve", "exact", "hidden", "trusted"}),   # #151 S9: a guide of the person's own
    "office": frozenset({"approve", "exact", "hidden", "trusted"}),        # #151 S10: start Office on this PC
}
TTL_S = 600            # an approval not answered in ten minutes is refused
SLEEP_GAP_S = 60       # wall clock and monotonic clock disagreeing by this much means the PC slept meanwhile


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Approval:
    id: str
    kind: str
    run: str
    step: str
    capability: str
    paths: tuple
    text: str                 # rendered by copuppet from the structured action, never model prose
    sha: str                  # sha256 of text
    created_wall: float
    created_mono: float
    ttl: float

    @property
    def short(self) -> str:
        return self.sha[:12]


@dataclass(frozen=True)
class Decision:
    approval_id: str
    sha: str
    allow: bool


class Outcome:
    """The broker's answer: truthy only for an allow that passed every check."""
    def __init__(self, allowed: bool, reason: str, approval: Approval | None = None):
        self.allowed, self.reason, self.approval = allowed, reason, approval

    def __bool__(self) -> bool:
        return self.allowed

    def __repr__(self) -> str:
        return f"Outcome({self.allowed}, {self.reason!r})"


class Adapter:
    """A front end that shows an approval and returns a decision. Holds no policy."""
    name = "none"
    guarantees: frozenset = frozenset()

    def decide(self, approval: Approval) -> Decision:
        return Decision(approval.id, approval.sha, False)


class Question(Adapter):
    """Wraps a yes/no callable (text) -> bool, for front ends that only ask a question: the terminal, the relay,
    an MCP elicitation, tests. The decision is bound to the approval it was asked for."""
    def __init__(self, ask, guarantees, name: str):
        unknown = set(guarantees) - GUARANTEES
        if unknown:
            raise ValueError(f"unknown guarantees: {sorted(unknown)}")
        self.ask, self.guarantees, self.name = ask, frozenset(guarantees), name

    def decide(self, approval: Approval) -> Decision:
        return Decision(approval.id, approval.sha, bool(self.ask(approval.text)))


def terminal(ask, interactive: bool) -> Adapter:
    """A terminal: a person when stdin is a TTY, nobody otherwise."""
    if not interactive:
        return Adapter()
    return Question(ask, {"approve", "exact", "hidden", "trusted"}, "terminal")


class Broker:
    def __init__(self, adapters=(), *, ledger=None, run: str = "", cancelled=None, ttl: float = TTL_S,
                 clock=time.time, mono=time.monotonic):
        self.adapters = [a for a in adapters if a is not None]
        self.ledger, self.run = ledger, run
        self.cancelled = cancelled or (lambda: False)
        self.ttl, self.clock, self.mono = ttl, clock, mono
        self.closed = False
        self.step = ""                     # set by the driver before each action

    def close(self) -> None:
        """The run ended: no approval is asked or honoured after this."""
        self.closed = True

    def pick(self, kind: str) -> Adapter | None:
        need = KINDS[kind]
        return next((a for a in self.adapters if need <= a.guarantees), None)

    def can(self, kind: str) -> bool:
        return self.pick(kind) is not None

    def request(self, kind: str, text: str, *, paths=(), capability: str = "", step: str | None = None) -> Outcome:
        if kind not in KINDS:
            raise ValueError(f"unknown approval kind {kind!r}")
        from .policy import marked
        text = marked(text)                 # the `hidden` guarantee holds whatever the caller rendered (SX14-2)
        a = Approval(id=secrets.token_hex(8), kind=kind, run=self.run, step=self.step if step is None else step,
                     capability=capability or kind, paths=tuple(str(p) for p in paths), text=text,
                     sha=digest(text), created_wall=self.clock(), created_mono=self.mono(), ttl=self.ttl)
        adapter = self.pick(kind)
        out = self._decide(a, adapter)
        if self.ledger is not None:
            self.ledger.append("approval", id=a.id, approval=kind, step=a.step, capability=a.capability,
                               paths=len(a.paths), sha=a.sha[:16], adapter=adapter.name if adapter else "none",
                               allowed=out.allowed, reason=out.reason)
        return out

    def _decide(self, a: Approval, adapter: Adapter | None) -> Outcome:
        if self.closed:
            return Outcome(False, "closed: the run has ended")
        if self.cancelled():
            return Outcome(False, "cancelled")
        if adapter is None:
            best = max(self.adapters, key=lambda x: len(KINDS[a.kind] & x.guarantees), default=None)
            missing = sorted(KINDS[a.kind] - (best.guarantees if best else frozenset()))
            return Outcome(False, "no front end here can approve this (it needs: " + ", ".join(missing) + ")")
        try:
            d = adapter.decide(a)
        except Exception as e:                  # noqa: BLE001 - any adapter failure is a refusal, with its reason
            return Outcome(False, f"the front end failed: {type(e).__name__}")
        if self.closed:
            return Outcome(False, "closed: the run ended while the person was deciding")
        if self.cancelled():
            return Outcome(False, "cancelled while the person was deciding")
        if not isinstance(d, Decision) or d.approval_id != a.id or d.sha != a.sha or d.sha != digest(a.text):
            return Outcome(False, "the decision does not match this approval")
        wall, mono = self.clock() - a.created_wall, self.mono() - a.created_mono
        if abs(wall - mono) > SLEEP_GAP_S:
            return Outcome(False, "expired: the PC slept while the approval was open; ask again")
        if max(wall, mono) > a.ttl:
            return Outcome(False, "expired: not answered in time; ask again")
        if not d.allow:
            return Outcome(False, "declined", a)
        return Outcome(True, "allowed", a)


def ask(confirm, kind: str, text: str, *, paths=(), capability: str = ""):
    """Ask through a Broker when given one, else through a plain (text) -> bool callable. The Driver always passes
    its Broker; the plain path is for unit tests of edits and actions and carries no id, hash or expiry."""
    if isinstance(confirm, Broker):
        return confirm.request(kind, text, paths=paths, capability=capability)
    return bool(confirm(text))


def legacy(confirm=None, person=None) -> list:
    """Adapters for the old Driver(confirm=, person=) arguments: confirm approves what needs no trusted person,
    person (a person at a terminal) also what does. Order matters: the first adapter that suffices answers."""
    out = []
    if confirm is not None:
        out.append(Question(confirm, {"approve", "exact", "hidden"}, "confirm"))
    if person is not None:
        out.append(Question(person, {"approve", "exact", "hidden", "trusted"}, "person"))
    return out
