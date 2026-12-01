"""The contained document worker (#151): standard library only until the format module is imported.

Runs in its own process (`python -I -S`, a job object on Windows), started by docgate. It reads one JSON header
line and then the document's bytes on stdin; it never receives a path and never opens the person's files. Before
any third-party parser sees a byte it checks the archive with zipfile (entry count, sizes, ratios, names,
encryption, macros, DTDs, external relationships). Guards installed with sys.addaudithook (which cannot be removed)
refuse network, child processes, the registry and writes outside its temporary folder; a refusal exits with code 3
and the event's name. The result is one JSON document on stdout.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import sys
import zipfile

GUARD_EXIT = 3
REFUSE_EXIT = 4
BLOCKED = ("socket.", "urllib.Request", "http.client.connect", "subprocess.Popen", "os.system", "os.exec",
           "os.spawn", "os.posix_spawn", "os.startfile", "os.fork", "winreg.", "webbrowser.open", "ftplib.",
           "smtplib.", "poplib.", "imaplib.", "nntplib.", "telnetlib.")
AFTER_IMPORT = ("ctypes.dlopen", "ctypes.dlsym", "ctypes.call_function")
WRITE_FLAGS = getattr(os, "O_WRONLY", 1) | getattr(os, "O_RDWR", 2) | getattr(os, "O_CREAT", 64) \
    | getattr(os, "O_APPEND", 8) | getattr(os, "O_TRUNC", 512)

# limits (bound in docs/model-rules.yaml; the parent repeats the size limit before starting the worker)
ZIP_ENTRIES = 3000
ZIP_TOTAL = 250 * 2 ** 20
ZIP_ENTRY = 60 * 2 ** 20
ZIP_RATIO = 100
ZIP_ENTRY_RATIO = 300
MAIN_PART = {"docx": "word/document.xml", "xlsx": "xl/workbook.xml", "pptx": "ppt/presentation.xml"}
MACRO = re.compile(rb"macroEnabled|vbaProject|ms-office\.vbaProject", re.I)
EXTERNAL = re.compile(rb'<Relationship\b[^>]*\bTargetMode="External"[^>]*>', re.I)
REL_TYPE = re.compile(rb'Type="[^"]*/([A-Za-z]+)"')


class Refused(Exception):
    """The document is refused before parsing, with the reason the person and Copilot see."""


class Guard(Exception):
    pass


_state = {"after_import": False, "read": (), "write": ""}


def _under(path: str, roots) -> bool:
    try:
        p = os.path.normcase(os.path.abspath(path))
    except (TypeError, ValueError):
        return False
    return any(p == r or p.startswith(r + os.sep) for r in roots)


def _hook(event: str, args) -> None:
    if event.startswith(BLOCKED) or (_state["after_import"] and event.startswith(AFTER_IMPORT)):
        raise Guard(event)
    if event == "open" and args and isinstance(args[0], (str, bytes, os.PathLike)):
        path = os.fsdecode(args[0])
        mode = args[1] if len(args) > 1 else None
        flags = args[2] if len(args) > 2 else 0
        writing = (isinstance(mode, str) and any(c in mode for c in "wax+")) or \
                  (mode is None and isinstance(flags, int) and flags & WRITE_FLAGS)
        if writing and not _under(path, (_state["write"],)):
            raise Guard(f"open for writing {os.path.basename(path)}")
        if not writing and _state["read"] and not _under(path, _state["read"]):
            raise Guard(f"open {os.path.basename(path)}")


def install_guards(read_dirs, write_dir: str) -> None:
    """From here on: no network, no child process, no registry, writes only below write_dir, reads only below
    read_dirs (the standard library, the library folders the parent named, and write_dir)."""
    roots = [os.path.normcase(os.path.abspath(d)) for d in [*read_dirs, write_dir] if d]
    _state["read"] = tuple(roots)
    _state["write"] = os.path.normcase(os.path.abspath(write_dir))
    sys.addaudithook(_hook)


# ---------- precheck (standard library only) ----------
def precheck_zip(data: bytes, fmt: str) -> dict:
    """Refuse archives built to exhaust memory or to hide macros or remote parts; count what is never opened."""
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise Refused(f"the file is not a valid {fmt} file (its zip structure is damaged)") from None
    infos = z.infolist()
    if len(infos) > ZIP_ENTRIES:
        raise Refused(f"the file holds {len(infos)} parts (more than {ZIP_ENTRIES}); it was not opened")
    total = sum(i.file_size for i in infos)
    packed = sum(i.compress_size for i in infos) or 1
    if total > ZIP_TOTAL or total / packed > ZIP_RATIO:
        raise Refused(f"the file unpacks to {total // 2 ** 20} MB (it may be built to exhaust memory); it was not "
                      "opened")
    names = set()
    counts = {"external": {}, "nested": 0}
    for i in infos:
        n = i.filename
        if n.startswith(("/", "\\")) or ".." in n.split("/") or "\\" in n or ":" in n or n in names:
            raise Refused(f"the file has a part with an unsafe name ({n[:60]!r}); it was not opened")
        names.add(n)
        if i.flag_bits & 0x1:
            raise Refused("the file is encrypted; save an unprotected copy")
        if i.file_size > ZIP_ENTRY or (i.file_size > 2 ** 20 and i.file_size / max(i.compress_size, 1) > ZIP_ENTRY_RATIO):
            raise Refused(f"a part of the file unpacks to {i.file_size // 2 ** 20} MB; it was not opened")
        if n.lower().endswith("vbaproject.bin"):
            raise Refused("the file contains macros; copuppet does not open macro files (save a copy without macros)")
        if n.startswith("embeddings/") or "/embeddings/" in n:
            counts["nested"] += 1
    if "[Content_Types].xml" not in names:
        raise Refused(f"the file is not a {fmt} file ([Content_Types].xml is missing)")
    ct = z.read("[Content_Types].xml")
    if MACRO.search(ct):
        raise Refused("the file contains macros; copuppet does not open macro files (save a copy without macros)")
    if MAIN_PART.get(fmt) and MAIN_PART[fmt] not in names:
        raise Refused(f"the file is not a {fmt} file ({MAIN_PART[fmt]} is missing)")
    for i in infos:
        n = i.filename.lower()
        if not (n.endswith(".xml") or n.endswith(".rels")):
            continue
        with z.open(i) as f:
            head = f.read(4096)
        if b"<!DOCTYPE" in head or b"<!ENTITY" in head:
            raise Refused("the file declares XML entities (Office never writes them); it was not opened")
        if n.endswith(".rels"):
            for rel in EXTERNAL.findall(z.read(i)):
                m = REL_TYPE.search(rel)
                kind = m.group(1).decode("ascii", "replace") if m else "other"
                counts["external"][kind] = counts["external"].get(kind, 0) + 1
    return counts


# ---------- entry point ----------
def main() -> int:
    raw = sys.stdin.buffer.read()
    head, _, data = raw.partition(b"\n")
    try:
        h = json.loads(head)
    except ValueError:
        print("bad header", file=sys.stderr)
        return 2
    lib_dirs = [d for d in h.get("lib_dirs") or [] if isinstance(d, str)]
    sys.path[:0] = lib_dirs                               # -I -S: no site-packages unless the parent names them
    install_guards([*lib_dirs, sys.base_prefix, sys.base_exec_prefix, sys.prefix], os.getcwd())
    try:
        fmt, op = h["fmt"], h["op"]
        if not re.fullmatch(r"[a-z]{2,8}", fmt) or op not in ("read",):
            raise Refused("unknown document operation")
        pre = precheck_zip(data, fmt) if fmt in MAIN_PART else {}
        here = os.path.dirname(os.path.abspath(__file__))
        mod_path = os.path.join(here, fmt, f"{op}.py")
        with open(mod_path, "rb") as f:
            if hashlib.sha256(f.read().replace(b"\r\n", b"\n")).hexdigest() != h.get("module_sha"):
                raise Refused("copuppet's document code differs from the release; reinstall copuppet")
        mod = __import__(f"copuppet.skills.{fmt}.{op}", fromlist=[op])
        _state["after_import"] = True
        result = mod.run(data, h.get("options") or {})
        result.setdefault("counts", {}).update(pre)
        sys.stdout.write(json.dumps(result))
        return 0
    except Guard as e:
        print(f"guard: {e}", file=sys.stderr)
        return GUARD_EXIT
    except Refused as e:
        print(str(e), file=sys.stderr)
        return REFUSE_EXIT


if __name__ == "__main__":
    sys.exit(main())
