"""Create and edit markdown or text files in the work folder, after the person's approval (#43).

- `create_file(path, text)`: a NEW file; never overwrites.
- `replace_in_file(path, search, replace)`: exact text, exactly one match, else refused with the reason (a weak
  model's edit must not land somewhere else: model v4, coding profile).
The person approves the diff Python renders from the result, with control and bidirectional characters made
visible, never Copilot's own text. The original is copied to a backup folder first and both hashes go into the
observation (and so into the ledger). Only `.md` and `.txt`; agent instruction files carry a warning.
"""
from __future__ import annotations

import difflib
import hashlib
import os
import shutil
import tempfile
import time
from pathlib import Path

from .approvals import ask
from .policy import INSTRUCTION_FILES

BACKUPS = Path.home() / ".copuppet" / "backups"
MAX_EDIT_CHARS = 20_000



def visible(text: str) -> str:
    """Every character a person cannot see shown as <U+XXXX>, so the person sees what they approve (AP-7)."""
    from .policy import hidden_char
    return "".join(f"<U+{ord(c):04X}>" if hidden_char(c) else c for c in text)


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def render_diff(rel: str, before: str, after: str) -> str:
    """The whole diff (AP-7: a person never approves lines they were not shown); edits are bounded by
    MAX_EDIT_CHARS, so the diff is too."""
    from .policy import marked

    def split(text):
        # SX14-5: splitlines() also breaks on \r, \x0b, \x0c, \x1c-\x1e, \x85, U+2028 and U+2029 and so hid them;
        # split on newlines only; a file that consistently uses CRLF is shown without marking every line end
        if text.count("\r\n") == text.count("\n") == text.count("\r"):
            return text.split("\r\n") if text else []
        return text.split("\n") if text else []
    lines = difflib.unified_diff(split(before), split(after), f"a/{visible(rel)}", f"b/{visible(rel)}",
                                 lineterm="", n=2)
    return "\n".join(marked(x) for x in lines)


def _why(outcome) -> str:
    """CM-61: a refusal that was not the person's decline says why."""
    reason = getattr(outcome, "reason", "declined")
    return "" if reason == "declined" else f" (not approved: {reason})"


def _warning(path: Path) -> str:
    if path.name.lower() in INSTRUCTION_FILES:
        return (f"WARNING: {path.name} is read by other AI agents as instructions; an edit here can steer them.\n")
    return ""


def _backup(policy, path: Path) -> Path:
    """RD-4 (CM-38): every change keeps its own backup of the file as it was just before; none is overwritten, so
    the first one of a run holds the original."""
    stamp = getattr(policy, "_backup_stamp", None) or time.strftime("%Y%m%d-%H%M%S")
    policy._backup_stamp = stamp
    n = getattr(policy, "_backup_n", 0) + 1
    policy._backup_n = n
    rel = path.relative_to(policy.root)
    dest = BACKUPS / stamp / f"{n:03d}" / rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    with path.open("rb") as src, dest.open("xb") as out:                # never overwrite a backup
        shutil.copyfileobj(src, out)
    return dest


def create_file(policy, rel: str, text: str, confirm) -> dict:
    policy.allow_effect("edit-text")
    target = policy.resolve_edit(rel)
    if target.exists():
        return {"ok": False, "observation": f"{rel} already exists; use replace_in_file to change it"}
    if len(text) > MAX_EDIT_CHARS:
        return {"ok": False, "observation": f"the text is longer than {MAX_EDIT_CHARS} characters; split the work"}
    name = target.relative_to(policy.root).as_posix()
    msg = (_warning(target) + f"Copilot asks to CREATE {visible(name)} ({len(text)} characters, sha256 {sha(text)}):\n"
           + render_diff(name, "", text))
    ok = ask(confirm, "edit", msg, paths=[name], capability="edit-text")
    if not ok:
        return {"ok": False, "observation": "the person declined creating this file" + _why(ok)}
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("x", encoding="utf-8", newline="") as fh:      # never overwrite, even if created meanwhile
        fh.write(text)
    from .undo import journal
    journal(policy, "created", target)                                # #155: undo knows what this left
    return {"ok": True, "observation": f"created {name} (sha256 {sha(text)})"}


def replace_in_file(policy, rel: str, search: str, replace: str, confirm) -> dict:
    policy.allow_effect("edit-text")
    target = policy.resolve_edit(rel)
    if not target.is_file():
        return {"ok": False, "observation": f"{rel} does not exist; use create_file for a new file"}
    if not search:
        return {"ok": False, "observation": "search must be the exact existing text to replace"}
    if len(replace) > MAX_EDIT_CHARS:
        return {"ok": False, "observation": f"the replacement is longer than {MAX_EDIT_CHARS} characters"}
    raw = target.read_bytes()
    try:
        before = raw.decode("utf-8")
    except UnicodeDecodeError:
        return {"ok": False, "observation": f"{rel} is not UTF-8 text; it cannot be edited"}
    count = before.count(search)
    if count != 1:
        where = "not found" if count == 0 else f"found {count} times"
        return {"ok": False, "observation": f"the search text was {where} in {rel}; it must match exactly once "
                                            "(copy it exactly from the file, with enough context to be unique)"}
    after = before.replace(search, replace, 1)
    name = target.relative_to(policy.root).as_posix()
    msg = (_warning(target) + f"Copilot asks to EDIT {visible(name)} (sha256 {sha(before)} -> {sha(after)}):\n"
           + render_diff(name, before, after))
    ok = ask(confirm, "edit", msg, paths=[name], capability="edit-text")
    if not ok:
        return {"ok": False, "observation": "the person declined this edit" + _why(ok)}
    if target.read_bytes() != raw:                                    # changed while the person was deciding
        return {"ok": False, "observation": f"{rel} changed meanwhile; read it again and retry"}
    if target.is_symlink() or os.stat(target).st_nlink > 1:            # RD-1: never write through a link
        return {"ok": False, "observation": f"{rel} is linked to another file; copuppet does not edit it"}
    backup = _backup(policy, target)
    # RD-1 (I6): a fresh temporary file with a random name, created exclusively, next to the target
    fd, tmp = tempfile.mkstemp(prefix="." + target.name + ".", suffix=".copuppet-tmp", dir=target.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
            fh.write(after)
        os.replace(tmp, target)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    from .undo import journal
    journal(policy, "edited", target, backup)
    return {"ok": True, "observation": f"edited {name} (sha256 {sha(before)} -> {sha(after)}; backup kept: "
                                       f"{backup.parent.name}/{backup.name})"}


MAX_FILES = 20                     # CM-47: files one code action may return


def _write(target: Path, text: str) -> None:
    """RD-1 (I6): a fresh temporary file with a random name, created exclusively, next to the target."""
    fd, tmp = tempfile.mkstemp(prefix="." + target.name + ".", suffix=".copuppet-tmp", dir=target.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
        os.replace(tmp, target)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def apply_files(policy, files, confirm) -> dict:
    """CM-47 (#96): file contents a code action returned as data. Every path goes through resolve_edit (work
    folder, .md/.txt, no dot paths, not the AGENTS.md copuppet reads); the person sees the counts and every
    rendered diff in ONE approval; nothing is written unless all files are valid and the person says yes; each
    original is checked unchanged since it was read, backed up, and replaced atomically. No script touches disk."""
    policy.allow_effect("edit-text")
    if not isinstance(files, dict) or not files:
        return {"ok": False, "observation": "FILES must be a non-empty dict of path -> new text; nothing was written"}
    if len(files) > MAX_FILES:
        return {"ok": False, "observation": f"at most {MAX_FILES} files per script; nothing was written"}
    plan, problems = [], []
    for rel, text in files.items():
        if not isinstance(rel, str) or not isinstance(text, str):
            problems.append(f"{rel!r}: path and text must be strings")
            continue
        if len(text) > MAX_EDIT_CHARS:
            problems.append(f"{rel}: longer than {MAX_EDIT_CHARS} characters")
            continue
        try:
            target = policy.resolve_edit(rel)
        except PermissionError as e:
            problems.append(f"{rel}: {e}")
            continue
        raw = target.read_bytes() if target.exists() else None
        if raw is not None:
            if not target.is_file() or target.is_symlink() or os.stat(target).st_nlink > 1:
                problems.append(f"{rel}: not a plain file copuppet may edit")
                continue
            try:
                before = raw.decode("utf-8")
            except UnicodeDecodeError:
                problems.append(f"{rel}: not UTF-8 text")
                continue
        else:
            before = ""
        if raw is not None and before == text:
            continue                                            # unchanged: not shown, not written
        plan.append((rel, target, raw, before, text))
    if problems:
        return {"ok": False, "observation": "nothing was written:\n- " + "\n- ".join(problems[:10])}
    if not plan:
        return {"ok": True, "observation": "the script changed no file"}
    names = {target: target.relative_to(policy.root).as_posix() for _, target, _, _, _ in plan}
    created = sum(1 for p_ in plan if p_[2] is None)
    msg = [f"A Python script from Copilot asks to change {len(plan)} file(s): {created} new, "
           f"{len(plan) - created} edited."]
    for rel, target, raw, before, text in plan:
        msg.append(_warning(target) + ("CREATE " if raw is None else "EDIT ") + visible(names[target])
                   + f" (sha256 {sha(before)} -> {sha(text)}):\n" + render_diff(names[target], before, text))
    ok = ask(confirm, "edit", "\n\n".join(msg), paths=sorted(names.values()), capability="edit-text")
    if not ok:
        return {"ok": False, "observation": "the person declined these changes; nothing was written" + _why(ok)}
    from .undo import journal
    done = []
    for rel, target, raw, before, text in plan:                 # re-check everything before writing anything
        now = target.read_bytes() if target.exists() else None
        if now != raw:
            return {"ok": False, "observation": f"{rel} changed while the person was deciding; nothing was "
                                                "written; read it again and retry"}
    for rel, target, raw, before, text in plan:
        if raw is None:
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("x", encoding="utf-8", newline="") as fh:     # never overwrite, even if created meanwhile
                fh.write(text)
            journal(policy, "created", target)
            done.append(f"created {names[target]}")
        else:
            backup = _backup(policy, target)
            _write(target, text)
            journal(policy, "edited", target, backup)
            done.append(f"edited {names[target]} (backup {backup.parent.name}/{backup.name})")
    return {"ok": True, "observation": "; ".join(done)}
