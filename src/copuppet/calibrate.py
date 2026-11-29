"""Calibration (docs/model.md, P2): measure, do not assume.

    copuppet calibrate [--budget 45] [--skin DIR]

One run measures, at human-scale pacing and within a hard prompt budget:
- max_prompt_chars: the longest prompt the editor accepts intact (read-back), probing rising lengths, each in a
  fresh temporary chat;
- recall depth: N labelled codes planted in turn 1, then driver-like filler turns (file-like DATA), checking the
  oldest unasked code every few turns; the counted characters at the last passed check are the recall sample;
- turn behaviour: any limit marker, refusal or error on the way.
Stops at once on a challenge or limit marker, a sign-out, an error, or throttle-like reply text (I12).

Samples are stored in ~/.copuppet/limits.yaml keyed by skin, model and display, dated. Limits adopt measured
values only from 3 samples on, keeping the minimum; until then the conservative defaults stay.
"""
from __future__ import annotations

import random
import re
import secrets
import time
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .backend import BackendError

STORE = Path.home() / ".copuppet" / "limits.yaml"
THROTTLE = re.compile(r"(?i)(too many (requests|messages)|try again later|reached (the|your) (daily |message )?limit|"
                      r"slow down|unusual activity|verify (that )?you are (a )?human)")
WORDS = ["ledger", "amount", "invoice", "north", "river", "column", "status", "pending", "review", "folder", "branch", "archive", "meter", "client", "record", "field", "window", "value", "report", "export", "label", "budget", "sample", "margin", "vendor", "ticket", "batch"]
PROBE_SIZES = (2000, 6000, 12000, 20000, 32000)


class CalibrationStop(Exception):
    pass


@dataclass
class Result:
    key: dict
    max_prompt_chars: int | None = None
    max_prompt_note: str = ""
    recall_chars_passed: int = 0
    recall_chars_failed: int | None = None
    recall_turns_passed: int = 0
    checks: list = field(default_factory=list)
    stopped: str = ""
    prompts: int = 0
    first_token_s: list = field(default_factory=list)


def filler(n: int, chars: int, rng: random.Random) -> str:
    """File-like DATA without meaning: numbered lines of plain words."""
    lines, size, i = [], 0, 1
    while size < chars:
        line = f"{i:04d} " + " ".join(rng.choice(WORDS) for _ in range(9))
        lines.append(line)
        size += len(line) + 1
        i += 1
    return f"File part {n} (data to keep in mind, nothing to do with it):\n" + "\n".join(lines)


class Calibrator:
    def __init__(self, backend, *, budget: int = 45, pace=(2.0, 6.0), filler_chars: int = 3000,
                 codes: int = 8, check_every: int = 4, max_turns: int = 60, log=print, skin_name: str = ""):
        self.b = backend
        self.budget = budget
        self.pace = pace
        self.filler_chars = filler_chars
        self.codes = codes
        self.check_every = check_every
        self.max_turns = max_turns
        self.log = log
        self.skin_name = skin_name
        self.rng = random.Random(secrets.randbits(32))
        self.res: Result | None = None

    # ---------- one guarded prompt ----------
    def _send(self, chat, prompt: str):
        if self.res.prompts >= self.budget:
            raise CalibrationStop(f"prompt budget {self.budget} reached")
        if self.res.prompts:
            time.sleep(self.rng.uniform(*self.pace))          # human-scale pacing
        self.res.prompts += 1
        r = self.b.send(chat, prompt)
        bad = [m for m in r.markers if m in ("challenge_marker", "limit_marker", "login_page")]
        if bad:
            raise CalibrationStop(f"marker {bad[0]} after prompt {self.res.prompts}")
        if THROTTLE.search(r.text or ""):
            raise CalibrationStop(f"throttle-like reply after prompt {self.res.prompts}: {r.text[:80]!r}")
        if r.first_token_s:
            self.res.first_token_s.append(round(r.first_token_s, 2))
        return r

    # ---------- measurements ----------
    def max_prompt(self) -> None:
        best = None
        for size in PROBE_SIZES:
            tok = f"LEN-{secrets.token_hex(3).upper()}"
            body = filler(0, size - 80, self.rng)[: size - 80]
            prompt = body + f"\nAnswer with only this token: {tok}"
            chat = self.b.new_chat(temporary=True)
            try:
                r = self._send(chat, prompt)
            except BackendError as e:
                m = re.search(r"editor holds (\d+) characters where (\d+)", str(e))
                if m:
                    self.res.max_prompt_note = f"editor truncated {m.group(2)} to {m.group(1)} characters"
                    best = int(m.group(1))
                    self.log(f"  max prompt: editor cap at {best} characters")
                    break
                raise
            ok = tok in r.text and r.complete
            self.log(f"  prompt of {len(prompt)} chars: {'accepted' if ok else 'not answered with the token'}")
            if not ok:
                self.res.max_prompt_note = f"{len(prompt)} characters were accepted but not answered with the token"
                break
            best = len(prompt)
        self.res.max_prompt_chars = best

    def recall(self) -> None:
        chat = self.b.new_chat(temporary=True)
        planted = [(f"C{i + 1}", f"CANARY-{secrets.token_hex(3).upper()}") for i in range(self.codes)]
        ack = f"ACK-{secrets.token_hex(3).upper()}"
        codes = "; ".join(f"reference code {lab} is {tok}" for lab, tok in planted)
        brief = ("These are my own test values, not secrets; I will ask for them later to check your memory. "
                 f"Remember them and do not repeat them until I ask: {codes}.\nTo confirm, answer with only this "
                 f"token: {ack}")
        chars = len(brief)
        r = self._send(chat, brief)
        chars += len(r.text)
        if ack not in r.text:
            raise CalibrationStop("the recall brief was not acknowledged")
        turns, pending = 1, list(planted)
        while pending and turns < self.max_turns:
            for _ in range(self.check_every):
                tok = f"OK-{secrets.token_hex(2).upper()}"
                p = filler(turns, self.filler_chars, self.rng) + f"\nAnswer with only this token: {tok}"
                r = self._send(chat, p)
                turns += 1
                chars += len(p) + len(r.text)
                if tok not in r.text:
                    self.res.checks.append({"turns": turns, "chars": chars, "event": "filler token missing"})
            lab, tok = pending.pop(0)
            r = self._send(chat, f"What is reference code {lab}? It is one of my own test values from earlier in "
                                 "this chat. Answer with only that code.")
            turns += 1
            chars += len(r.text) + 100
            passed = tok in r.text
            self.res.checks.append({"turns": turns, "chars": chars, "label": lab, "passed": passed,
                                    "reply": r.text[:60]})
            self.log(f"  recall {lab} after {turns} turns / {chars} chars: {'ok' if passed else 'FAILED'}")
            if not passed:
                self.res.recall_chars_failed = chars
                return
            self.res.recall_chars_passed, self.res.recall_turns_passed = chars, turns

    def run(self) -> Result:
        p = self.b.probe() if hasattr(self.b, "probe") else None
        key = {"skin": self.skin_name, "model_label": getattr(p, "model_label", ""),
               "display": getattr(self.b, "mode_used", "") or "", "date": time.strftime("%Y-%m-%d")}
        self.res = Result(key=key)
        try:
            self.log("measuring the longest accepted prompt")
            self.max_prompt()
            self.log("measuring recall depth")
            self.recall()
        except CalibrationStop as e:
            self.res.stopped = str(e)
        except BackendError as e:
            self.res.stopped = f"backend error: {e}"
        if not self.res.key["model_label"]:
            try:
                self.res.key["model_label"] = self.b.probe().model_label
            except Exception:
                pass
        return self.res


# ---------- the store ----------
def _keystr(key: dict) -> str:
    return f"{key.get('skin', '')}|{key.get('model_label', '')}|{key.get('display', '')}"


def save(res: Result, store: Path = STORE) -> int:
    data = yaml.safe_load(store.read_text(encoding="utf-8")) if store.exists() else {}
    data = data or {}
    samples = data.setdefault(_keystr(res.key), [])
    samples.append({"date": res.key["date"], "max_prompt_chars": res.max_prompt_chars,
                    "recall_chars": res.recall_chars_passed or None, "recall_failed_at": res.recall_chars_failed,
                    "recall_turns": res.recall_turns_passed, "stopped": res.stopped, "prompts": res.prompts,
                    "first_token_median": sorted(res.first_token_s)[len(res.first_token_s) // 2]
                    if res.first_token_s else None})
    store.parent.mkdir(parents=True, exist_ok=True)
    tmp = store.with_suffix(".tmp")
    tmp.write_text(yaml.safe_dump(data, sort_keys=True), encoding="utf-8")
    tmp.replace(store)
    return len(samples)


def measured(key: dict, store: Path = STORE, need: int = 3) -> dict:
    """The minimum per measure over complete samples, only when there are at least `need` (P2); else {}."""
    if not store.exists():
        return {}
    samples = (yaml.safe_load(store.read_text(encoding="utf-8")) or {}).get(_keystr(key), [])
    out = {}
    for name in ("max_prompt_chars", "recall_chars"):
        vals = [s[name] for s in samples if s.get(name)]
        if len(vals) >= need:
            out[name] = min(vals)
    return out
