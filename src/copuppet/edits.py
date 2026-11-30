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
import re
import shutil
import tempfile
import time
from pathlib import Path

from .policy import INSTRUCTION_FILES

BACKUPS = Path.home() / ".copuppet" / "backups"
_INVISIBLE = re.compile("[" + "".join(chr(c) for c in (*range(9), *range(11, 32), 127)) +
                        "".join(chr(c) for c in range(0x80, 0xA0)) +
                        "".join(chr(c) for c in (0x061C, 0x200B, 0x200C, 0x200D, 0x200E, 0x200F, 0x2060, 0xFEFF,
                                                 *range(0x202A, 0x202F), *range(0x2066, 0x206A))) + "]")
MAX_EDIT_CHARS = 20_000


def visible(text: str) -> str:
    """Control, zero-width and bidirectional characters shown as <U+XXXX>, so the person sees what they approve."""
    return _INVISIBLE.sub(lambda m: f"<U+{ord(m.group()):04X}>", text)


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def render_diff(rel: str, before: str, after: str, limit: int = 120) -> str:
    lines = list(difflib.unified_diff(before.splitlines(), after.splitlines(), f"a/{rel}", f"b/{rel}",
                                      lineterm="", n=2))
    shown = [visible(x) for x in lines[:limit]]
    if len(lines) > limit:
        shown.append(f"... {len(lines) - limit} more diff lines")
    return "\n".join(shown)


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
    msg = (_warning(target) + f"Copilot asks to CREATE {name} ({len(text)} characters, sha256 {sha(text)}):\n"
           + render_diff(name, "", text))
    if not confirm(msg):
        return {"ok": False, "observation": "the person declined creating this file"}
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("x", encoding="utf-8", newline="") as fh:      # never overwrite, even if created meanwhile
        fh.write(text)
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
    msg = (_warning(target) + f"Copilot asks to EDIT {name} (sha256 {sha(before)} -> {sha(after)}):\n"
           + render_diff(name, before, after))
    if not confirm(msg):
        return {"ok": False, "observation": "the person declined this edit"}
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
    return {"ok": True, "observation": f"edited {name} (sha256 {sha(before)} -> {sha(after)}; backup kept: "
                                       f"{backup.parent.name}/{backup.name})"}
