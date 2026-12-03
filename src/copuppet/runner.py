"""One way to build a backend, session and policy, shared by the CLI and the MCP server.

Run settings come from the person who starts copuppet (command-line flags), never from a caller's tool arguments:
the work folder, whether writes are allowed, display and skin are fixed when the runner is made.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path

from .backend import BackendError
from .backends import make
from .driver import Driver
from .ledger import Ledger
from .policy import Policy
from .session import Limits, Session
from .skin import SkinError, load, resolve

RUNS = Path.home() / ".copuppet" / "runs"


@dataclass
class RunConfig:
    skin: str | None = None
    backend: str = "edge"
    display: str | None = None
    verbose: bool = False
    root: str | None = None              # work folder for driver mode; None means drive is unavailable
    allow_writes: bool = False
    code: tuple = ()                     # code action languages for drives (#95 python, #97 powershell)
    system_read: tuple = ()              # CM-46: system read groups for PowerShell code actions
    allow_edits: bool = False            # create and edit .md/.txt in the work folder, each change approved (#43)
    keep_text: bool = False              # ledger keeps prompt/reply text (off: hashes and sizes only)
    max_steps: int = 25
    max_seconds: float = 900
    max_chat_turns: int | None = None
    allow_kept_chats: bool = False       # #19: accept a Copilot without temporary chats (chats stay in history)
    personal: bool = True                # #47: send ~/.copuppet/AGENTS.md and Always memory in every chat
    keep_links: bool = False             # CM-68: do not neutralise links and images in Copilot's replies
    allow_web: bool = False              # CM-68: run even when the skin shows Copilot's web search switched on
    docs: tuple = ()                     # #151: document work in drives ("read", "write")
    attach: tuple = ()                   # #151 S6: (name, path) documents the person attached to this task


def check_resumable(path: Path, runs: Path | None = None) -> None:
    """RD-5 (CM-33): only a drive ledger in copuppet's runs folder, every line intact, is opened for resume; nothing
    is changed before these checks pass."""
    import json
    runs = (runs or RUNS).resolve()
    real = path.resolve()
    if runs not in real.parents or not real.name.endswith("-drive.jsonl"):
        raise PermissionError(f"{path} is not a drive ledger in {runs} (*-drive.jsonl); next: give one from there")
    for i, line in enumerate(real.read_text(encoding="utf-8").splitlines(), 1):
        if line.strip():
            try:
                json.loads(line)
            except ValueError:
                raise PermissionError(f"line {i} of {path} is damaged; it cannot be resumed; next: start a new "
                                      "drive") from None


class Runner:
    """Owns at most one backend (one Edge profile) and makes sessions and drivers on it. Not thread-safe by
    design: callers serialise (the MCP server runs every call on one worker thread)."""

    def __init__(self, cfg: RunConfig):
        self.cfg = cfg
        try:
            path, self.skin_source = resolve(cfg.skin)     # where the skin came from (#22)
        except SkinError:
            path, self.skin_source = None, ""             # load() raises the same, actionable error
        self.skin = load(str(path) if path else cfg.skin)
        conf = self.skin.backends.setdefault(cfg.backend, {})
        if cfg.verbose:
            conf["_verbose"] = True
        if cfg.display:
            conf["display"] = cfg.display
        self._backend = None
        self._session = None
        self.notices: list = []                         # things the person should see (chat prints them)
        from .rules import Personal
        self.personal = Personal(notice=self._notice) if cfg.personal else None

    def _notice(self, text: str) -> None:
        import sys
        self.notices.append(text)
        print(f"copuppet: {text}", file=sys.stderr)

    def memory_needs_ok(self) -> bool:
        """CM-31: True when Always memory would go into a kept chat and the person has not answered for this run."""
        from .rules import always_lines
        if self.personal is None or self.personal.memory_ok is not None or self.temporary():
            return False
        try:
            return bool(always_lines(self.personal.memory_path.read_text(encoding="utf-8")))
        except OSError:
            return False

    @property
    def backend(self):
        if self._backend is None:
            self._backend = make(self.cfg.backend, self.skin)
        return self._backend

    def ledger(self, kind: str) -> Ledger:
        import hashlib
        RUNS.mkdir(parents=True, exist_ok=True)
        led = Ledger(RUNS / f"{time.strftime('%Y%m%d-%H%M%S')}-{kind}.jsonl", keep_text=self.cfg.keep_text)
        try:                                                        # #28: which skin drove this run
            data = (Path(self.skin.path) / "skin.yaml").read_bytes()
            led.append("skin", name=self.skin.name, sha256=hashlib.sha256(data).hexdigest()[:16],
                       source=getattr(self, "skin_source", ""))
        except (OSError, AttributeError, TypeError):
            pass
        return led

    def ask(self, prompt: str, timeout: float | None = None, files=()):
        """One question on the safe path (#26): a one-shot Session (ledger, redaction, binding, P6: an unusable reply
        is retried once in a fresh chat, then raises), the calibrated limits; files are fed first."""
        from .policy import redact_text
        self._session = None                  # ask opens its own chat: a session's handle would be stale
        s = Session(self.backend, self.ledger("ask"), **self._reply_rules(), usage=True, limits=Limits(), adopt=self._adopt, oneshot=not files,
                    temporary=self.temporary())
        for name, text in files:
            s.feed(name, text)
        return s.turn(redact_text(prompt))

    def limits(self) -> Limits:
        """The Limits a new session would start with (calibrated values need the model, known after a chat)."""
        return Limits()

    def temporary(self) -> bool:
        """#19: chats are temporary unless the skin says the surface has none; then the run must allow kept chats."""
        edge = (getattr(self.skin, "backends", {}) or {}).get("edge", {}) or {}
        if str(edge.get("temporary") or "required") != "unavailable":
            return True
        if not self.cfg.allow_kept_chats:
            raise BackendError("this Copilot has no temporary chat, so every chat stays in your Copilot history. "
                               "To accept that for this run: --allow-kept-chats (or Copilot(allow_kept_chats=True))")
        return False

    def _adopt(self, model_label: str, display: str) -> dict:
        """Calibrated limits for this skin, model and display: adopted at 3 samples (P2), provisional (the minimum
        minus 10%) from the first sample on."""
        from .calibrate import measured
        edge = (getattr(self.skin, "backends", {}) or {}).get("edge", {}) or {}
        got = measured({"skin": getattr(self.skin, "name", ""), "model_label": model_label, "display": display,
                        "account": edge.get("account_kind", ""), "locale": getattr(self._backend, "locale", "") or ""},
                       provisional=True)
        out = {}
        if "max_prompt_chars" in got:
            out["max_prompt_chars"] = int(got["max_prompt_chars"] * 0.9)       # a margin below the measured cap
        if "recall_chars" in got:
            out["recall_chars"] = got["recall_chars"]
        if out and got.get("provisional"):
            out["provisional"] = True
        return out

    def _reply_rules(self) -> dict:
        """CM-68: the person's opt-outs for every Session this runner makes."""
        return {"keep_links": self.cfg.keep_links, "allow_web": self.cfg.allow_web}

    def session(self, *, reset: bool = False, brief: str = "") -> Session:
        if reset or self._session is None:
            if self.personal is not None:
                self.personal.project = None          # a chat has no work folder: no project rules (CM-41)
            self._session = Session(self.backend, self.ledger("session"), **self._reply_rules(), usage=True, limits=Limits(), temporary=self.temporary(),
                                    brief=(lambda: brief) if brief else None, adopt=self._adopt,
                                    personal=self.personal)
        return self._session

    def policy(self) -> Policy:
        if not self.cfg.root:
            raise PermissionError("driver mode needs a work folder; start copuppet with --root DIR")
        effects = ("read",) + (("write-local",) if self.cfg.allow_writes else ()) + \
            (("edit-text",) if self.cfg.allow_edits else ()) + \
            (("write-document",) if {"write", "office"} & set(self.cfg.docs or ()) else ())   # #151 S4, S10
        from .skin import read_config
        labels = read_config().get("labels") or {}                     # CM-69: the person's folder labels
        return Policy(Path(self.cfg.root), effects=effects,
                      labels={k: list(v or []) for k, v in labels.items() if k in ("private", "untrusted")}
                      if isinstance(labels, dict) else {})

    def driver(self, goal: str = "", *, confirm=None, ask=None, show=None, resume: str | None = None,
               progress=None, cancelled=None, person_ask=None, approvers=None) -> Driver:
        """A new drive, or with resume=LEDGER the stopped drive recorded there (#7, CM-33): the ledger is
        continued, the goal comes from it, and nothing whose intent is recorded runs again (I2). person_ask is
        a real person at a terminal: approves the project AGENTS.md (CM-41), memory proposals and recalls (CM-40); None (MCP, no terminal) means none of these happen.
        approvers (CM-61): the front end's approval adapters, replacing confirm and person_ask."""
        from .approvals import Broker, legacy
        self._session = None                  # the drive opens its own chats
        policy = self.policy()
        limits = Limits(max_turns=self.cfg.max_chat_turns, margin_turns=0) if self.cfg.max_chat_turns else Limits()
        if resume:
            path = Path(resume).expanduser()
            if not path.is_file():
                raise PermissionError(f"no ledger at {path}; next: give a drive ledger from {RUNS}")
            check_resumable(path)                  # RD-5: before Ledger(), which repairs a torn last line
            led = Ledger(path, keep_text=self.cfg.keep_text)
        else:
            led = self.ledger("drive")
        broker = Broker(legacy(confirm, person_ask) if approvers is None else approvers, ledger=led,
                        run=led.path.stem, cancelled=cancelled)
        if self.personal is not None:
            from .rules import ProjectRules
            ask_rules = ((lambda q: bool(broker.request("project-rules", q, paths=["AGENTS.md"], step="start")))
                         if broker.can("project-rules") else None)
            self.personal.project = ProjectRules(policy.root, ask=ask_rules)
        s = Session(self.backend, led, **self._reply_rules(), usage=True, limits=limits, adopt=self._adopt, temporary=self.temporary(),
                    personal=self.personal)
        return Driver(s, policy, goal=goal, max_steps=self.cfg.max_steps, max_seconds=self.cfg.max_seconds,
                      confirm=confirm, ask=ask, show=show, resume=bool(resume), progress=progress,
                      cancelled=cancelled, code=self.cfg.code, system_groups=self.cfg.system_read, docs=self.cfg.docs,
                      approvals=broker, attached=self.cfg.attach)

    def close(self) -> None:
        if self._backend is not None:
            try:
                self._backend.close()
            finally:
                self._backend = None              # the next call starts a fresh browser
                self._session = None
