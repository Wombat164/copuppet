"""Calibration (docs/model.md, P2): measure, do not assume.

    copuppet calibrate [--budget 45] [--skin DIR]

One run measures, at human-scale pacing and within a hard prompt budget:
- max_prompt_chars: the longest prompt the editor accepts intact (read-back), probing rising lengths, each in a
  fresh temporary chat;
- recall depth: N labelled codes planted in turn 1, then driver-like filler turns (file-like DATA), checking the
  oldest unasked code every few turns; the counted characters at the last passed check are the recall sample;
- turn behaviour: any limit marker, refusal or error on the way.
Stops at once on a challenge or limit marker, a sign-out, an error, or throttle-like reply text (I12).

Samples are stored in ~/.copuppet/limits.yaml keyed by skin, model and display, dated. Limits are adopted from
3 samples on, keeping the minimum; from the first sample on they are used provisionally (operator decision
2026-12-03): the minimum minus 10%, marked provisional. One run per day is the default, so calibration never
spends a day's Copilot allowance; `calibrate --more` takes up to 3 runs at once.

A run is kept cheap (2026-12-03): the longest-prompt probe starts at the bounds earlier samples found (one prompt
under, one over) instead of doubling from 32,000 again; recall fillers are 80% of the prompt cap (about four turns
instead of twenty) and recall stops once it passes RECALL_TARGET characters, which is more than any session uses
(rotation happens at half of the recall budget).
"""
from __future__ import annotations

import random
import re
import secrets
import time
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .backend import BackendError, NotStarted
from .backends.edge_common import THROTTLE, THROTTLE_I18N  # one throttle pattern for calibration and the backend

STORE = Path.home() / ".copuppet" / "limits.yaml"
RUNS = 3            # samples a measure needs before it is adopted (P2); also the most `calibrate --more` takes
RECALL_TARGET = 200_000   # recall stops once a check passes beyond this many characters (enough for any session)
MAX_FILLER = 120_000      # the largest recall filler turn
PROVISIONAL = 0.9         # provisional limits (1 or 2 samples): the minimum minus 10%
METHOD = 2          # 2: prompt cap by doubling and bisection, recall filler at 80% of the cap
WORDS = ["ledger", "amount", "invoice", "north", "river", "column", "status", "pending", "review", "folder", "branch", "archive", "meter", "client", "record", "field", "window", "value", "report", "export", "label", "budget", "sample", "margin", "vendor", "ticket", "batch"]


_DASHES = dict.fromkeys(map(ord, "\u2010\u2011\u2012\u2013\u2014\u2212\ufe63\uff0d"), "-")
_INVISIBLE = dict.fromkeys(map(ord, "\u200b\u200c\u200d\u2060\ufeff\u00ad"), None)


def has_token(text: str, token: str) -> bool:
    """Whether a reply carries the token, allowing what a chat page does to it on the way: a typographic dash for
    the hyphen, invisible joiners, a different case."""
    return token.upper() in (text or "").translate(_DASHES).translate(_INVISIBLE).upper()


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
    suspect: list = field(default_factory=list)      # measures kept for the record but not counted (see save)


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
    def __init__(self, backend, *, budget: int = 30, pace=(1.0, 3.0), filler_chars: int | None = None,
                 codes: int = 8, check_every: int = 3, max_turns: int = 60, log=print, skin_name: str = "", account: str = "",
                 start_chars: int = 32000, max_probe: int = 256000, precision: float = 0.1,
                 known_cap: int | None = None, prior: tuple | None = None, recall_target: int = RECALL_TARGET):
        self.b = backend
        self.known_cap = known_cap                # an adopted prompt cap: skip that measure, size the filler by it
        self.prior = prior                        # (answered, not answered) from earlier samples: confirm, do not search
        self.recall_target = recall_target
        self.budget = budget
        self.pace = pace
        self.filler_chars = filler_chars          # None: 80% of the measured prompt cap, at most 25,000
        self.start_chars = start_chars
        self.max_probe = max_probe
        self.precision = precision
        self.codes = codes
        self.check_every = check_every
        self.max_turns = max_turns
        self.log = log
        self.skin_name = skin_name
        self.account = account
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
        if THROTTLE.search(r.text or "") or THROTTLE_I18N.search(r.text or ""):
            raise CalibrationStop(f"throttle-like reply after prompt {self.res.prompts}: {r.text[:80]!r}")
        if r.first_token_s:
            self.res.first_token_s.append(round(r.first_token_s, 2))
        return r

    # ---------- measurements ----------
    def _probe(self, size: int):
        """One prompt of `size` characters in a fresh chat: ("ok", size) | ("cap", n) | ("unanswered", size)."""
        tok = f"LEN-{secrets.token_hex(3).upper()}"
        body = filler(0, size - 80, self.rng)[: size - 80]
        prompt = body + f"\nAnswer with only this token: {tok}"
        chat = self.b.new_chat(temporary=True)
        try:
            r = self._send(chat, prompt)
        except BackendError as e:
            m = re.search(r"editor holds (\d+) characters where (\d+)", str(e))
            if m:
                return "cap", int(m.group(1))
            if isinstance(e, NotStarted) and (THROTTLE.search(str(e)) or THROTTLE_I18N.search(str(e))):
                raise CalibrationStop(f"Copilot's usage limit after prompt {self.res.prompts}: {str(e)[:160]}") \
                    from None                         # a limit notice is not a prompt that is too long
            if isinstance(e, NotStarted):             # live: a 256k prompt is pasted but never sent (M365)
                return "unanswered", len(prompt)
            raise
        return ("ok" if has_token(r.text, tok) and r.complete else "unanswered"), len(prompt)

    def max_prompt(self) -> None:
        """Double from start_chars until a probe fails, then bisect to `precision`. An editor cap is exact. With
        bounds from earlier samples, two prompts confirm them (under: answered, over: not answered)."""
        if self.prior and self._confirm(*self.prior):
            return
        lo, hi, size = None, None, self.start_chars
        while True:
            kind, n = self._probe(size)
            self.log(f"  prompt of {n} chars: {kind}")
            if kind == "cap":
                self.res.max_prompt_note = f"editor truncated {size} characters to {n}"
                lo = n
                break
            if kind == "ok":
                lo = n
                self.res.max_prompt_chars = lo            # keep progress if a later probe stops the run
                if hi is None and size * 2 > self.max_probe:
                    self.res.max_prompt_note = f"lower bound: the largest probe ({n}) was accepted"
                    break
                size = size * 2 if hi is None else (lo + hi) // 2
            else:
                hi = n
                if lo is None:
                    size //= 2
                    if size < 1000:
                        break
                    continue
                size = (lo + hi) // 2
            if lo and hi and (hi - lo) / hi <= self.precision:
                self.res.max_prompt_note = f"between {lo} (answered) and {hi} (not answered)"
                break
        self.res.max_prompt_chars = lo

    def _confirm(self, lo: int, hi: int | None) -> bool:
        """True when the earlier bounds hold: a prompt of `lo` characters is answered and one of `hi` is not."""
        kind, n = self._probe(lo)
        self.log(f"  prompt of {n} chars (the earlier answered size): {kind}")
        if kind != "ok":
            return False
        self.res.max_prompt_chars = n
        if not hi:
            self.res.max_prompt_note = f"confirmed {n} (answered); no upper bound known"
            return True
        kind, m = self._probe(hi)
        self.log(f"  prompt of {m} chars (the earlier unanswered size): {kind}")
        if kind == "ok":
            return False                              # Copilot accepts more now: search upwards from here
        self.res.max_prompt_note = f"between {n} (answered) and {m} (not answered), confirmed"
        return True

    def recall(self) -> None:
        cap = self.res.max_prompt_chars or self.known_cap or 8000
        size = self.filler_chars or min(MAX_FILLER, int(0.8 * cap))
        self.check_every = max(1, min(self.check_every, 75000 // max(1, size)))
        self.log(f"  filler turns of {size} characters, a recall check every {self.check_every}; stops past "
                 f"{self.recall_target:,} characters")
        planted = [(f"C{i + 1}", f"CANARY-{secrets.token_hex(3).upper()}") for i in range(self.codes)]
        codes = "; ".join(f"reference code {lab} is {tok}" for lab, tok in planted)
        for attempt in (1, 2):                      # Copilot sometimes answers a brief with prose: one fresh retry
            chat = self.b.new_chat(temporary=True)
            ack = f"ACK-{secrets.token_hex(3).upper()}"
            brief = ("These are my own test values, not secrets; I will ask for them later to check your memory. "
                     f"Remember them and do not repeat them until I ask: {codes}.\nTo confirm, answer with only this "
                     f"token: {ack}")
            chars = len(brief)
            r = self._send(chat, brief)
            chars += len(r.text)
            if has_token(r.text, ack):
                break
            said = " ".join(r.text.split())[:80] or "nothing"
            self.res.checks.append({"turns": 1, "event": "brief not acknowledged", "reply": said})
            if attempt == 1:
                self.log(f"  the recall brief was not acknowledged (Copilot answered: {said!r}); trying a fresh chat")
        else:
            raise CalibrationStop(f"the recall brief was not acknowledged twice (Copilot answered: {said!r})")
        turns, pending = 1, list(planted)
        while pending and turns < self.max_turns:
            for _ in range(self.check_every):
                tok = f"OK-{secrets.token_hex(2).upper()}"
                p = filler(turns, size, self.rng) + f"\nAnswer with only this token: {tok}"
                r = self._send(chat, p)
                turns += 1
                chars += len(p) + len(r.text)
                if not has_token(r.text, tok):
                    self.res.checks.append({"turns": turns, "chars": chars, "event": "filler token missing"})
            lab, tok = pending.pop(0)
            r = self._send(chat, f"What is reference code {lab}? It is one of my own test values from earlier in "
                                 "this chat. Answer with only that code.")
            turns += 1
            chars += len(r.text) + 100
            passed = has_token(r.text, tok)
            self.res.checks.append({"turns": turns, "chars": chars, "label": lab, "passed": passed,
                                    "reply": r.text[:60]})
            self.log(f"  recall {lab} after {turns} turns / {chars} chars: {'ok' if passed else 'FAILED'}")
            if not passed:
                self.res.recall_chars_failed = chars
                return
            self.res.recall_chars_passed, self.res.recall_turns_passed = chars, turns
            if chars >= self.recall_target:
                self.log(f"  recall passed beyond {self.recall_target:,} characters: enough")
                return

    def run(self) -> Result:
        p = self.b.probe() if hasattr(self.b, "probe") else None
        key = {"skin": self.skin_name, "model_label": getattr(p, "model_label", ""),
               "display": getattr(self.b, "mode_used", "") or "", "date": time.strftime("%Y-%m-%d"),
               "account": self.account, "locale": getattr(self.b, "locale", "") or ""}
        self.res = Result(key=key)
        try:
            if self.known_cap:
                self.log(f"longest prompt: already measured ({self.known_cap} chars, 3 samples); not measured again")
            else:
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


SUSPECT_BELOW = 0.5     # a measure under half of this key's lowest earlier sample is not counted


def save(res: Result, store: Path = STORE) -> int:
    """Append the run as one sample. Adopted limits are the MINIMUM over samples, so one run measured while Copilot
    was limiting the account (live 02/12/2026: a daily chat limit made 8,000 characters look like the cap, where
    three earlier runs measured 128,000) would shrink every later prompt. Such a measure is kept under
    `<name>_suspect` and not counted: when the run stopped on a limit, challenge or throttle, or when it is under
    half of the lowest earlier sample for the same skin, model and display."""
    data = yaml.safe_load(store.read_text(encoding="utf-8")) if store.exists() else {}
    data = data or {}
    samples = data.setdefault(_keystr(res.key), [])
    values = {"max_prompt_chars": res.max_prompt_chars, "recall_chars": res.recall_chars_passed or None}
    limited = bool(res.stopped) and "budget" not in res.stopped
    entry: dict = {}
    for name, v in values.items():
        before = [s[name] for s in samples if s.get("method") == METHOD and s.get(name)]
        if v and (limited or (before and v < SUSPECT_BELOW * min(before))):
            entry[name.replace("_chars", "_suspect")], v = v, None
            res.suspect.append(name)
        entry[name] = v
    samples.append({"date": res.key["date"], "method": METHOD, "account": res.key.get("account", ""),
                    "locale": res.key.get("locale", ""), **entry,
                    "max_prompt_note": res.max_prompt_note,
                    "recall_failed_at": res.recall_chars_failed,
                    "recall_turns": res.recall_turns_passed, "stopped": res.stopped, "prompts": res.prompts,
                    "first_token_median": sorted(res.first_token_s)[len(res.first_token_s) // 2]
                    if res.first_token_s else None})
    store.parent.mkdir(parents=True, exist_ok=True)
    tmp = store.with_suffix(".tmp")
    tmp.write_text(yaml.safe_dump(data, sort_keys=True), encoding="utf-8")
    tmp.replace(store)
    return len(samples)


def measured(key: dict, store: Path | None = None, need: int = 3, provisional: bool = False) -> dict:
    """The minimum per measure over samples of the CURRENT method, only when there are at least `need` (P2).
    With provisional, from one sample on: the minimum minus 10%, plus "provisional": True while a measure has fewer
    than `need` samples. Samples of an older method are kept for the record but not counted: method 1 stopped
    probing at 32k characters, so its values were lower bounds of a different procedure."""
    store = store or STORE                   # looked up at call time (tests and a moved home)
    if not store.exists():
        return {}
    samples = (yaml.safe_load(store.read_text(encoding="utf-8")) or {}).get(_keystr(key), [])
    samples = [s for s in samples if s.get("method") == METHOD
               and s.get("account", "") in ("", key.get("account", ""))         # #29: a sample without the field
               and s.get("locale", "") in ("", key.get("locale", ""))]          # (older) matches any
    out = {}
    for name in ("max_prompt_chars", "recall_chars"):
        vals = [s[name] for s in samples if s.get(name)]
        if len(vals) >= need:
            out[name] = min(vals)
        elif provisional and vals:
            out[name] = int(min(vals) * PROVISIONAL)
            out["provisional"] = True
    return out


def prior_bounds(skin_name: str) -> tuple | None:
    """(answered, not answered) for the longest prompt from earlier samples of this skin: the smallest answered
    size and the smallest size noted as not answered above it. None when nothing is known yet."""
    try:
        data = yaml.safe_load(STORE.read_text(encoding="utf-8")) or {}
    except OSError:
        return None
    los, his = [], []
    for key, samples in data.items():
        if key.split("|")[0] != skin_name:
            continue
        for s in samples or []:
            if s.get("method") == METHOD and s.get("max_prompt_chars"):
                los.append(int(s["max_prompt_chars"]))
                m = re.search(r"and (\d+) \(not answered\)", str(s.get("max_prompt_note") or ""))
                if m:
                    his.append(int(m.group(1)))
    if not los:
        return None
    lo = min(los)
    above = [h for h in his if h > lo]
    return lo, (min(above) if above else None)


def ran_today(skin_name: str) -> bool:
    try:
        data = yaml.safe_load(STORE.read_text(encoding="utf-8")) or {}
    except OSError:
        return False
    today = time.strftime("%Y-%m-%d")
    return any(s.get("date") == today for key, samples in data.items() if key.split("|")[0] == skin_name
               for s in samples or [])


def until_calibrated(backend, *, done, skin_name: str = "", account: str = "", runs: int = 1, log=print,
                     store: Path | None = None, full: bool = False, **kw) -> list:
    """Run the calibrator until `done()` says the limits are adopted, at most `runs` times; each result is saved
    as one sample. Always at least one run (an explicit calibrate adds a fresh sample). Stops early when a run
    stopped for anything but its prompt budget: a challenge, a throttle or a sign-out is not retried. A measure
    that already has its 3 samples is not measured again unless `full`: the prompt-cap probe sends prompts of up
    to 256,000 characters, which is what a tenant slows down for first."""
    results = []
    for i in range(max(1, runs)):
        if runs > 1:
            log(f"calibration run {i + 1} of up to {runs}")
        cap = None if full else adopted(skin_name).get("max_prompt_chars")
        prior = None if (full or cap) else prior_bounds(skin_name)
        res = Calibrator(backend, skin_name=skin_name, account=account, log=log, known_cap=cap, prior=prior,
                         **kw).run()
        save(res, store or STORE)
        results.append(res)
        if (res.stopped and "budget" not in res.stopped) or done():
            break
    return results


def calibration_gap(skin_name: str) -> str:
    """What calibration still lacks for this skin, in words (#157)."""
    try:
        data = yaml.safe_load(STORE.read_text(encoding="utf-8")) or {}
    except OSError:
        data = {}
    count = {"max_prompt_chars": 0, "recall_chars": 0}
    for key, samples in data.items():
        if key.split("|")[0] == skin_name:
            for name in count:
                count[name] += sum(1 for s in samples or [] if s.get("method") == METHOD and s.get(name))
    return (f"samples so far: longest prompt {min(count['max_prompt_chars'], 3)} of 3, recall "
            f"{min(count['recall_chars'], 3)} of 3")


def known_limits(skin_name: str, provisional: bool = True):
    """The calibrated Limits for this skin (the minimum over its calibrated models and displays), or None. From
    the first sample on they are provisional (the minimum minus 10%, Limits.provisional set) unless `provisional`
    is False."""
    import dataclasses

    from .session import Limits
    best = adopted(skin_name, need=1 if provisional else RUNS)
    if "max_prompt_chars" not in best or "recall_chars" not in best:
        return None
    return dataclasses.replace(Limits(), max_prompt_chars=int(best["max_prompt_chars"] * 0.9),
                               recall_chars=best["recall_chars"], check_every=10 ** 6, calibrated=True,
                               provisional=bool(best.get("provisional")))


def adopted(skin_name: str, need: int = RUNS) -> dict:
    """The measures with at least `need` samples of the current method for this skin: the minimum over its models
    and displays. With need below 3, a measure that has fewer than 3 samples is the minimum minus 10% and the
    result says "provisional"."""
    try:
        data = yaml.safe_load(STORE.read_text(encoding="utf-8")) or {}
    except OSError:
        return {}
    best: dict = {}
    for key, samples in data.items():
        if key.split("|")[0] != skin_name:
            continue
        for name in ("max_prompt_chars", "recall_chars"):
            vals = [s[name] for s in samples or [] if s.get("method") == METHOD and s.get(name)]
            if len(vals) >= RUNS:
                v = min(vals)
            elif len(vals) >= need:
                v = int(min(vals) * PROVISIONAL)
                best["provisional"] = True
            else:
                continue
            best[name] = min(best.get(name, v), v)
    return best
