"""The Ledger: append-only, hash-chained JSONL, the record Python owns (P1) and the source for hand-over briefs.

Each line: {"seq", "time", "kind", "data", "prev", "hash"}; `hash` = sha256 over the canonical JSON of the other
fields, `prev` = the previous line's hash. `verify()` recomputes the chain, so an edited or dropped line shows.
- I3: prompts are logged before they are sent. I2: a step counts as executed from its `intent` entry on, so a crash
  between intent and result never re-executes it (`executed()` uses an in-memory index, O(1)).
- Every entry is flushed and fsynced. A torn last line (crash mid-write) is set aside on open, not fatal.
- Prompts and replies are stored as length and hash, plus the text only when `keep_text` is set.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path

GENESIS = "0" * 64


def _digest(entry: dict) -> str:
    body = {k: entry[k] for k in ("seq", "time", "kind", "data", "prev")}
    return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def text_hash(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()[:16]


class LedgerError(RuntimeError):
    pass


class Ledger:
    def __init__(self, path: str | Path, *, keep_text: bool = False):
        self.path = Path(path)
        self.keep_text = keep_text
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._seq, self._prev = 0, GENESIS
        self._steps: set[str] = set()
        self.torn_tail = ""
        entries = self._load()
        if entries:
            self._seq, self._prev = entries[-1]["seq"], entries[-1]["hash"]
        for e in entries:
            if e["kind"] in ("intent", "result") and e["data"].get("step_id"):
                self._steps.add(e["data"]["step_id"])

    def _load(self) -> list[dict]:
        if not self.path.exists():
            return []
        raw = self.path.read_text(encoding="utf-8")
        lines = raw.split("\n")
        entries = []
        for i, line in enumerate(lines):
            if not line.strip():
                continue
            try:
                entries.append(json.loads(line))
            except ValueError:
                if i == len(lines) - 1 or all(not x.strip() for x in lines[i + 1:]):
                    # torn last line: keep it aside, truncate the file to the last good entry
                    self.torn_tail = line
                    good = "\n".join(lines[:i]) + ("\n" if i else "")
                    self.path.write_text(good, encoding="utf-8")
                    break
                raise LedgerError(f"ledger line {i + 1} is not JSON and not the last line ({self.path})") from None
        return entries

    def read(self) -> list[dict]:
        if not self.path.exists():
            return []
        with self.path.open(encoding="utf-8") as fh:
            return [json.loads(line) for line in fh if line.strip()]

    def append(self, kind: str, **data) -> dict:
        entry = {"seq": self._seq + 1, "time": round(time.time(), 3), "kind": kind, "data": data,
                 "prev": self._prev}
        entry["hash"] = _digest(entry)
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        self._seq, self._prev = entry["seq"], entry["hash"]
        if kind in ("intent", "result") and data.get("step_id"):
            self._steps.add(data["step_id"])
        return entry

    def prompt(self, chat_id: int, text: str, **extra) -> dict:
        """I3: called BEFORE the prompt is sent."""
        data = {"chat_id": chat_id, "chars": len(text), "sha": text_hash(text), **extra}
        if self.keep_text:
            data["text"] = text
        return self.append("prompt", **data)

    def reply(self, chat_id: int, reply, **extra) -> dict:
        data = {"chat_id": chat_id, "chars": len(reply.text), "sha": text_hash(reply.text),
                "complete": reply.complete, "bound": getattr(reply, "bound", True),
                "code_blocks": len(reply.code_blocks), "type_s": reply.type_s,
                "first_token_s": reply.first_token_s, "gen_s": reply.gen_s, "markers": reply.markers,
                "model_label": reply.model_label, **extra}
        if reply.notes:
            data["notes"] = list(reply.notes)
        if getattr(reply, "sources", None):
            data["sources"] = list(reply.sources)            # #132: the web sources cited on the reply
        if self.keep_text:
            data["text"] = reply.text
            data["code_text"] = list(reply.code_blocks)      # issue #1: keep the raw read-back for diagnosis
        return self.append("reply", **data)

    def executed(self, step_id: str) -> bool:
        """I2: a step counts as executed from its intent entry on (a crash after intent never re-runs it)."""
        return step_id in self._steps

    def verify(self) -> int:
        """Recompute the chain; returns the number of entries, raises LedgerError at the first break."""
        prev = GENESIS
        entries = self.read()
        for i, e in enumerate(entries, 1):
            if e.get("seq") != i or e.get("prev") != prev or e.get("hash") != _digest(e):
                raise LedgerError(f"ledger chain broken at entry {i} ({self.path})")
            prev = e["hash"]
        return len(entries)
