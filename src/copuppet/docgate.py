"""Documents through the contained worker (#151): the only way copuppet parses PDF, Word, Excel and PowerPoint files.

The parent checks the size and the file's first bytes, finds the library folders the worker may import from, and
starts `python -I -S skills/worker.py` in an empty temporary folder with an environment of SYSTEMROOT only, suspended
until it is in a job object (one process, memory and CPU-time caps, killed with the job), as the Python code action
does. The document goes in on stdin as bytes after one header line; the worker never receives a path. Every failure
comes back as a DocError whose text says why and what to do next.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from .contained import close, contain, interpreter, posix_limits

FORMATS = {".docx": "docx", ".pdf": "pdf", ".xlsx": "xlsx", ".pptx": "pptx"}
LEGACY = {".doc", ".docm", ".dot", ".dotm", ".xls", ".xlsm", ".xlsb", ".ppt", ".pptm", ".potm"}
NAMES = {"docx": "Word", "pdf": "PDF", "xlsx": "Excel", "pptx": "PowerPoint"}
# the only third-party top-level modules the worker may import for a format (plus the standard library)
MODULES = {"docx": ["docx", "lxml", "typing_extensions"], "pdf": ["pypdf", "typing_extensions"],
           "xlsx": ["openpyxl", "et_xmlfile", "defusedxml"], "pptx": ["pptx", "lxml", "PIL", "xlsxwriter",
                                                                      "typing_extensions"]}
WRITE_MODULES = {"pdf": ["typst"]}         # S5: PDF is built by Typst, read by pypdf
THREADED = {"pdf"}                         # write ops whose library starts threads (POSIX limits differ)
OPTIONAL = {"typing_extensions"}            # needed on older Pythons only
MAX_DOC_BYTES = 25 * 2 ** 20
MEMORY_MB = 768
CPU_S = 45
WALL_S = 60
STDOUT_MAX = 4 * 2 ** 20
STDOUT_MAX_WRITE = 16 * 2 ** 20        # a built file comes back as base64
WORKER = Path(__file__).resolve().parent / "skills" / "worker.py"


class DocError(Exception):
    """Why a document could not be read, with the next step."""


def fmt_of(path) -> str:
    """The format for a file name, or a DocError that says why not."""
    suffix = Path(str(path)).suffix.lower()
    if suffix in LEGACY:
        raise DocError(f"{Path(str(path)).name} is an older or macro-enabled Office format; copuppet reads .docx, "
                       ".xlsx, .pptx and .pdf only. Next: save a copy in the newer format (without macros).")
    if suffix not in FORMATS:
        raise DocError(f"{Path(str(path)).name} is not a document copuppet reads (.pdf, .docx, .xlsx, .pptx)")
    return FORMATS[suffix]


def check_bytes(name: str, fmt: str, data: bytes) -> None:
    if len(data) > MAX_DOC_BYTES:
        raise DocError(f"{name} is {len(data) // 2 ** 20} MB; copuppet reads documents up to "
                       f"{MAX_DOC_BYTES // 2 ** 20} MB. Next: split it or export the part you need.")
    if fmt == "pdf" and b"%PDF-" not in data[:1024]:
        raise DocError(f"{name} does not start like a PDF file; it was not opened")
    if fmt != "pdf" and not data.startswith(b"PK\x03\x04"):
        raise DocError(f"{name} is not a {NAMES[fmt]} file (it is not a zip package); it was not opened")


def modules(fmt: str, op: str = "read") -> list:
    return WRITE_MODULES.get(fmt, MODULES[fmt]) if op == "write" else MODULES[fmt]


def available(fmt: str, op: str = "read") -> str:
    """'' when the libraries for this format can be imported, else the reason with the next step."""
    missing = [m for m in modules(fmt, op) if importlib.util.find_spec(m) is None and m not in OPTIONAL]
    if missing:
        verb = "making" if op == "write" else "reading"
        return (f"{verb} {NAMES[fmt]} files needs copuppet's document libraries ({', '.join(missing)} missing). "
                'Next: run install.ps1 again, or pip install --user "copuppet[docs]".')
    return ""


def lib_dirs(fmt: str, op: str = "read") -> list:
    """The folders the worker may import from: where copuppet itself and this format's libraries live."""
    dirs = [str(Path(__file__).resolve().parent.parent)]
    for name in modules(fmt, op):
        spec = importlib.util.find_spec(name)
        if spec is None:
            continue
        loc = spec.submodule_search_locations
        base = Path(list(loc)[0]).parent if loc else Path(spec.origin).parent
        if str(base) not in dirs:
            dirs.append(str(base))
    return dirs


def run(op: str, fmt: str, payload: bytes, options: dict | None = None, *, name: str = "the document") -> dict:
    """One operation in a fresh contained worker. Returns the worker's JSON result or raises DocError."""
    from .skills import module_sha, verify
    problem = verify() or available(fmt, op)
    if problem:
        raise DocError(problem)
    header = {"op": op, "fmt": fmt, "lib_dirs": lib_dirs(fmt, op), "module_sha": module_sha(fmt, op),
              "modules": ["copuppet", *modules(fmt, op)], "options": options or {}}
    with tempfile.TemporaryDirectory(prefix="copuppet-doc-") as tmp:
        env = {"SYSTEMROOT": os.environ.get("SYSTEMROOT", "")} if os.name == "nt" else {}
        pool = op == "write" and fmt in THREADED                  # Typst builds with a small thread pool
        if pool:
            env["RAYON_NUM_THREADS"] = "2"
        flags = 0x00000004 | 0x08000000 if os.name == "nt" else 0          # CREATE_SUSPENDED | CREATE_NO_WINDOW
        try:
            proc = subprocess.Popen([interpreter(), "-I", "-S", "-B", "-X", "utf8", str(WORKER)], cwd=tmp, env=env,
                                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                    creationflags=flags,
                                    preexec_fn=None if os.name == "nt" else posix_limits(CPU_S, MEMORY_MB, threads=pool))
        except OSError as e:
            raise DocError(f"could not start the document reader ({e}). Next: show copuppet doctor to IT.") from None
        job = contain(proc, memory_mb=MEMORY_MB, cpu_s=CPU_S) if os.name == "nt" else None
        try:
            out, err = proc.communicate(json.dumps(header).encode("utf-8") + b"\n" + payload, timeout=WALL_S)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
            raise DocError(f"reading {name} took longer than {WALL_S} s and was stopped. Next: ask for a smaller "
                           "part (select).") from None
        finally:
            if job:
                close(job)
    last = (err.decode("utf-8", "replace").strip().splitlines() or ["no error text"])[-1][:300]
    if proc.returncode == 3:
        raise DocError(f"{name} made the reader try something it must not do ({last.removeprefix('guard: ')}); it "
                       "was stopped. Do not trust this file.")
    if proc.returncode == 4:
        raise DocError(f"{name}: {last}")
    if proc.returncode != 0:
        if "MemoryError" in last or proc.returncode in (0xC0000017, -9, 137):
            raise DocError(f"{name} needs more memory than copuppet allows ({MEMORY_MB} MB); it was stopped.")
        raise DocError(f"{name} could not be read ({last}). Next: open it in Office and save a copy.")
    if len(out) > (STDOUT_MAX_WRITE if op == "write" else STDOUT_MAX):
        raise DocError(f"{name} gave more text than copuppet takes at once; ask for a smaller part (select).")
    try:
        return json.loads(out)
    except ValueError:
        raise DocError(f"{name}: the reader's answer was not valid") from None


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
