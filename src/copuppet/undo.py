"""Undo a task's changes (#155, red team 18 RT18-14).

Every change a task makes is journalled in its ledger as `change-made`: the file (relative to the work folder), what
happened (edited, created), the backup of the file as it was just before (edits keep one already, RD-4), and the
sha256 of the bytes the change left. `copuppet undo LEDGER` (and "Undo this task" in the app) plans the reverse:
- an edited file whose bytes are still exactly what the change left goes back to its backup;
- a created file whose bytes are unchanged is moved to ~/.copuppet/backups/undone/, never deleted;
- a file changed since, gone, or reached through a link or a second hard link is skipped, with the reason.
The person sees the whole plan, with the text that will change back, and approves it once; each file's hash is
checked again right before it is restored (TOCTOU), and the restore is an atomic replace. The ledger records it.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def journal(policy, op: str, target: Path, backup: Path | None = None) -> None:
    """Called by every change right after it was written; the driver moves the entries into the ledger."""
    try:
        data = Path(target).read_bytes()
    except OSError:
        return
    entries = getattr(policy, "journal", None)
    if entries is None:
        entries = []
        policy.journal = entries
    entries.append({"op": op, "path": str(Path(target).resolve()),
                    "rel": Path(target).resolve().relative_to(policy.root).as_posix(),
                    "backup": str(backup) if backup else None, "sha": digest(data)})


@dataclass
class Step:
    op: str                 # "restore" | "remove" | "skip"
    rel: str
    path: Path
    backup: Path | None
    sha: str
    why: str = ""
    before: str = ""        # the text now (for the card)
    after: str = ""         # the text it goes back to


def changes(ledger_path, step: str | None = None) -> list:
    from .ledger import Ledger
    out = []
    for e in Ledger(ledger_path).read():
        if e.get("kind") == "change-made" and (step is None or e["data"].get("step_id") == step):
            out.append(e["data"])
    return out


def _text(data: bytes) -> str:
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return f"(binary file, {len(data):,} bytes)"


def plan(records: list) -> list:
    """The reverse of the recorded changes, newest first, each checked against the file as it is now."""
    steps, seen = [], set()
    for r in reversed(records):
        path = Path(r["path"])
        if r["path"] in seen:
            continue                     # a later change of the same file comes first; its backup holds this one's
        seen.add(r["path"])
        s = Step("skip", r["rel"], path, Path(r["backup"]) if r.get("backup") else None, r["sha"])
        try:
            if not path.exists():
                s.why = "it is gone"
            elif path.is_symlink() or os.stat(path).st_nlink > 1:
                s.why = "it is reached through a link; copuppet does not write through links"
            else:
                now = path.read_bytes()
                if digest(now) != r["sha"]:
                    s.why = "it changed after the task; your later changes are kept"
                elif r["op"] == "edited":
                    if not s.backup or not s.backup.is_file():
                        s.why = "its backup is missing"
                    else:
                        s.op, s.before, s.after = "restore", _text(now), _text(s.backup.read_bytes())
                else:
                    s.op, s.before = "remove", _text(now)
        except OSError as e:
            s.why = f"it cannot be read ({e.strerror or e})"
        steps.append(s)
    # a file changed several times: the oldest backup holds the original, so the restore uses that one
    for r in records:
        for s in steps:
            if s.op == "restore" and r["path"] == str(s.path) and r.get("backup"):
                s.backup = Path(r["backup"])
                s.after = _text(s.backup.read_bytes())
                break
    return steps


def card_text(steps: list, task: str) -> str:
    from .edits import render_diff, visible
    act = [s for s in steps if s.op != "skip"]
    lines = [f"Undo {task}: {len(act)} file(s) go back to how they were before the task"
             + (f"; {len(steps) - len(act)} skipped" if len(steps) > len(act) else "") + "."]
    for s in steps:
        if s.op == "restore":
            lines.append(f"RESTORE {visible(s.rel)} from its backup:\n" + render_diff(s.rel, s.before, s.after))
        elif s.op == "remove":
            lines.append(f"REMOVE {visible(s.rel)}, which the task created (moved to copuppet's backups, not "
                         "deleted)")
        else:
            lines.append(f"SKIP {visible(s.rel)}: {s.why}")
    return "\n\n".join(lines)


def apply(steps: list, ledger=None) -> list:
    """Each file re-checked right before it is touched; returns one line per file."""
    from .edits import BACKUPS
    done = []
    undone = BACKUPS / "undone" / time.strftime("%Y%m%d-%H%M%S")
    for s in steps:
        if s.op == "skip":
            done.append(f"skipped {s.rel}: {s.why}")
            continue
        try:
            if s.path.is_symlink() or os.stat(s.path).st_nlink > 1 or digest(s.path.read_bytes()) != s.sha:
                done.append(f"skipped {s.rel}: it changed while you were deciding")
                continue
            if s.op == "restore":
                data = s.backup.read_bytes()
                fd, tmp = tempfile.mkstemp(prefix="." + s.path.name + ".", suffix=".copuppet-tmp", dir=s.path.parent)
                with os.fdopen(fd, "wb") as fh:
                    fh.write(data)
                os.replace(tmp, s.path)
                done.append(f"restored {s.rel}")
            else:
                dest = undone / s.rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(s.path), str(dest))
                done.append(f"removed {s.rel} (kept in {dest})")
            if ledger is not None:
                ledger.append("change-undone", rel=s.rel, op=s.op, sha=s.sha[:16])
        except OSError as e:
            done.append(f"skipped {s.rel}: {e.strerror or e}")
    return done


def undo(ledger_path, approve, *, step: str | None = None, out=print) -> int:
    """approve(card text) -> bool; 0 when something was undone, 1 otherwise."""
    from .ledger import Ledger
    records = changes(ledger_path, step)
    if not records:
        out("This task changed no file (or its record has no change journal; tasks from before 0.1.8 have none).")
        return 1
    steps = plan(records)
    if not any(s.op != "skip" for s in steps):
        out("\n".join(f"skipped {s.rel}: {s.why}" for s in steps))
        return 1
    if not approve(card_text(steps, f"step {step}" if step else "this task")):
        out("Nothing was undone.")
        return 1
    for line in apply(steps, Ledger(ledger_path)):
        out(line)
    return 0
