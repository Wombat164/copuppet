"""The fixed action catalog for driver mode. Each action is a plain Python function over the Policy; Copilot can
only name these, with arguments that pass the protocol's schema check first.

Effects: read (no change), write-local (inside the output folder, needs the person's confirmation), external (none
built in). `set_plan` stores the plan in Python (P1); `ask_user` and `finish` carry Copilot text that is shown to the
person labelled as Copilot output, never as instructions.
"""
from __future__ import annotations

import fnmatch
import hashlib

CATALOG = {
    "set_plan": {"args": {"steps": "list"}, "required": ["steps"], "effect": "read"},
    "list_dir": {"args": {"path": "str"}, "required": [], "effect": "read"},
    "read_file": {"args": {"path": "str", "start_line": "int", "max_lines": "int"}, "required": ["path"],
                  "effect": "read"},
    "search_text": {"args": {"query": "str", "path": "str", "glob": "str"}, "required": ["query"], "effect": "read"},
    "write_file": {"args": {"path": "str", "text": "str"}, "required": ["path", "text"], "effect": "write-local"},
    "create_file": {"args": {"path": "str", "text": "str"}, "required": ["path", "text"], "effect": "edit-text"},
    "replace_in_file": {"args": {"path": "str", "search": "str", "replace": "str"},
                        "required": ["path", "search", "replace"], "effect": "edit-text"},
    "ask_user": {"args": {"question": "str"}, "required": ["question"], "effect": "read"},
    # CM-40 (#48): offered only when the person's rules and memory are on; handled by the Driver, not run()
    "remember": {"args": {"text": "str"}, "required": ["text"], "effect": "read", "personal": True},
    # Code actions (#95, CM-44): offered only when the person enabled the language for the run (--code python)
    "run_python": {"args": {"code": "str", "inputs": "list"}, "required": ["code"], "effect": "read",
                   "code": "python"},
    # CM-45 (#97): PowerShell, run only after the person's OK on a one-line summary
    "run_powershell": {"args": {"code": "str"}, "required": ["code"], "effect": "read", "code": "powershell"},
    # CM-47 (#96): the script sets FILES = {path: new text}; copuppet shows the diff and writes after a yes
    "edit_with_python": {"args": {"code": "str", "inputs": "list"}, "required": ["code"], "effect": "edit-text",
                         "code": "python"},
    "recall": {"args": {"topic": "str"}, "required": ["topic"], "effect": "read", "personal": True},
    "finish": {"args": {"answer": "str"}, "required": ["answer"], "effect": "read"},
    # #151: skills and documents; handled by the Driver (they need the session, labels and the worker)
    "use_skill": {"args": {"name": "str", "part": "str"}, "required": ["name"], "effect": "read", "skill": True},
    "read_document": {"args": {"path": "str", "part": "int", "select": "str"}, "required": ["path"],
                      "effect": "read", "docs": "read"},
    "write_document": {"args": {"path": "str", "content": "dict", "part": "int", "final": "bool",
                                "based_on": "str"}, "required": ["path", "content"],
                       "effect": "write-document", "docs": "write"},
    # #151 S10 (CM-85): Word, Excel or PowerPoint on this PC, after a trusted person's OK; the result is a new file
    "convert_with_office": {"args": {"path": "str", "to": "str"}, "required": ["path", "to"],
                            "effect": "write-document", "docs": "office"},
}
TEXT_EXTS = {".txt", ".md", ".csv", ".json", ".yaml", ".yml", ".log", ".ini", ".toml", ".xml", ".html", ".py", ".ps1",
             ".js", ".ts", ".sql", ".cfg", ".tsv"}


def _clip(text: str, limit: int) -> str:
    data = text.encode("utf-8")
    if len(data) <= limit:
        return text
    return data[:limit].decode("utf-8", "ignore") + f"\n[... clipped at {limit} bytes]"


def run(action, policy, *, plan: list, confirm, ask, admit=None) -> dict:
    """Execute one validated Action. Returns {"ok", "observation", "done"?, "answer"?}. Never raises for a policy
    refusal: the refusal is the observation, so Copilot can adjust."""
    a = action.args
    if action.name == "set_plan":
        steps = [str(s)[:200] for s in a["steps"]][:20]
        plan[:] = steps
        return {"ok": True, "observation": "plan stored:\n" + "\n".join(f"{i + 1}. {s}" for i, s in enumerate(steps))}
    if action.name == "list_dir":
        d = policy.resolve(a.get("path", "") or ".")
        if not d.is_dir():
            return {"ok": False, "observation": f"not a folder: {a.get('path', '.')}"}
        rows = []
        for p in sorted(d.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower()))[:200]:
            try:
                policy.resolve(p.relative_to(policy.root).as_posix())
            except PermissionError:
                continue                                   # denied entries are not even listed
            rows.append(f"{p.name}/" if p.is_dir() else f"{p.name} ({p.stat().st_size} bytes)")
        return {"ok": True, "observation": "\n".join(rows) or "(empty)"}
    if action.name == "read_file":
        f = policy.resolve(a["path"])
        if admit is not None and not admit(f.relative_to(policy.root).as_posix(), True):     # CM-69
            return {"ok": False, "observation": f"{a['path']} was not read: it is labelled for a different kind "
                                                "of source than this task already holds, and the person did not "
                                                "allow mixing them"}
        if not f.is_file():
            return {"ok": False, "observation": f"not a file: {a['path']}"}
        if f.suffix.lower() not in TEXT_EXTS:
            return {"ok": False, "observation": f"only text files can be read ({f.suffix or 'no extension'})"}
        if f.stat().st_size > policy.max_file_bytes:
            return {"ok": False, "observation": f"the file is larger than {policy.max_file_bytes} bytes"}
        lines = policy.redact_lines(f.read_text(encoding="utf-8", errors="replace")).splitlines()
        start = max(int(a.get("start_line", 1)), 1)
        count = min(max(int(a.get("max_lines", 200)), 1), 2000)
        chunk = lines[start - 1:start - 1 + count]
        body = "\n".join(f"{start + i}: {line}" for i, line in enumerate(chunk))
        more = f"\n[{len(lines)} lines in total]" if start - 1 + count < len(lines) else ""
        return {"ok": True, "observation": _clip(body + more, policy.max_read_bytes)}
    if action.name == "search_text":
        d = policy.resolve(a.get("path", "") or ".")
        pattern = a.get("glob") or "*"
        q = a["query"].lower()
        hits = []
        withheld = set()
        for f in sorted(d.rglob("*")):
            if len(hits) >= 100:
                break
            if not f.is_file() or f.suffix.lower() not in TEXT_EXTS or not fnmatch.fnmatch(f.name, pattern):
                continue
            if f.stat().st_size > policy.max_file_bytes:
                continue
            rel = f.relative_to(policy.root).as_posix()
            try:
                policy.resolve(rel)
            except PermissionError:
                continue
            text = f.read_text(encoding="utf-8", errors="replace")
            if q not in text.lower():
                continue
            if admit is not None and not admit(rel, False):                   # CM-69: never asked per hit
                withheld.add(rel)
                continue
            for n, line in enumerate(policy.redact_lines(text).splitlines(), 1):   # RD-12: redact, then clip
                if q in line.lower():
                    hits.append(f"{rel}:{n}: {line.strip()[:200]}")
                    if len(hits) >= 100:
                        break
        note = (f"\n[matches in {len(withheld)} file(s) withheld: labelled for a different kind of source than "
                "this task already holds; read_file one of them to ask the person]" if withheld else "")
        return {"ok": True, "observation": _clip("\n".join(hits) or "(no matches)", policy.max_read_bytes) + note}
    if action.name == "write_file":
        policy.allow_effect("write-local")
        target = policy.resolve(a["path"], for_write=True)
        if target.exists():
            return {"ok": False, "observation": f"{a['path']} already exists; choose a new name (no overwrites)"}
        text = a["text"]
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]
        from .approvals import ask
        from .edits import render_diff, visible
        name = target.relative_to(policy.output).as_posix()
        from .policy import INSTRUCTION_FILES
        warn = (f"WARNING: {target.name} is read by other AI agents as instructions; a file here can steer them.\n"
                if target.name.lower() in INSTRUCTION_FILES else "")                 # RD-9
        ok = ask(confirm, "write-output", warn + f"Copilot asks to write a NEW file {visible(name)} in the output "
                 f"folder ({len(text)} characters, sha256 {digest}):\n" + render_diff(name, "", text),
                 paths=[name], capability="write-local")
        if not ok:
            return {"ok": False, "observation": "the person declined this write; do not send it again: ask_user "
                                                "what to change, or continue with the next step"}
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("x", encoding="utf-8", newline="") as fh:   # never overwrite; the approved bytes
            fh.write(text)
        from .undo import journal
        journal(policy, "created", target)
        return {"ok": True, "observation": f"wrote {target.relative_to(policy.output).as_posix()}"}
    if action.name == "create_file":
        from .edits import create_file
        return create_file(policy, a["path"], a["text"], confirm)
    if action.name == "replace_in_file":
        from .edits import replace_in_file
        return replace_in_file(policy, a["path"], a["search"], a["replace"], confirm)
    if action.name == "ask_user":
        return {"ok": True, "observation": "the person answered:\n" + ask(a["question"])}
    if action.name == "finish":
        return {"ok": True, "observation": "finished", "done": True, "answer": a["answer"]}
    return {"ok": False, "observation": f"unknown action {action.name}; use only the actions listed in the "
                                        "contract"}
