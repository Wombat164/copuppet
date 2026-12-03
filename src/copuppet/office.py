"""Office automation (#151 S10, CM-85): Word, Excel or PowerPoint on this PC, for what the libraries cannot do (a PDF
with Office's own layout, an Excel workbook recalculated with cached values).

Only when Office is installed, PowerShell runs in FullLanguage mode, the person switched it on and a trusted person
approved the card. The script is copuppet's shipped `skills/office/convert.ps1`, checked against the manifest
before every run; it sees only `in.<ext>` and `out.<ext>` in a fresh temporary folder. Macros are force-disabled
before anything opens, alerts are off, the file opens read-only without updating links, and Office is closed and
released in a `finally`.

Office started through COM is a child of the COM launcher, not of PowerShell, so the job object does not contain
it. The only stop is this module's watchdog: after the wall clock it kills PowerShell, then ends the Office process
id the script printed, and only after checking its image name and that it started after the script did. Without a
known id it kills nothing and says so.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

TIMEOUT_S = 120
MAX_OUT = 25 * 2 ** 20
# input suffix -> (app, image name, ProgID); macro and legacy formats are never opened (.docm, .xls, ...)
APPS = {"docx": ("word", "WINWORD.EXE", "Word.Application"),
        "xlsx": ("excel", "EXCEL.EXE", "Excel.Application"),
        "pptx": ("powerpoint", "POWERPNT.EXE", "PowerPoint.Application")}
NAMES = {"word": "Word", "excel": "Excel", "powerpoint": "PowerPoint"}
TARGETS = {"pdf": {"docx", "xlsx", "pptx"}, "recalculated": {"xlsx"}}
SCRIPT_REL = "office/convert.ps1"
PID_LINE = re.compile(r"^COPUPPET-OFFICE-PID (\d+|none)\s*$", re.M)
VERSION_LINE = re.compile(r"^COPUPPET-OFFICE-VERSION (\S+)\s*$", re.M)

_CACHE: dict = {}


def installed() -> dict:
    """{app: True} for each Office app registered for automation on this PC (a registry read; nothing starts)."""
    if "apps" in _CACHE:
        return _CACHE["apps"]
    found = {}
    if sys.platform == "win32":
        import winreg
        for app, _, progid in APPS.values():
            try:
                winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, progid + r"\CLSID"))
                found[app] = True
            except OSError:
                pass
    _CACHE["apps"] = found
    return found


def language_mode() -> str:
    """PowerShell's language mode here; ConstrainedLanguage (AppLocker, WDAC) blocks New-Object -ComObject."""
    if "mode" in _CACHE:
        return _CACHE["mode"]
    from .psgate import POWERSHELL, _env, _encoded
    mode = ""
    if sys.platform == "win32" and POWERSHELL.exists():
        tmp = os.environ.get("TEMP") or str(Path.home())
        try:
            r = subprocess.run([str(POWERSHELL), "-NoProfile", "-NonInteractive", "-EncodedCommand",
                                _encoded("$ExecutionContext.SessionState.LanguageMode")], capture_output=True,
                               timeout=30, env=_env(tmp), cwd=tmp)
            mode = r.stdout.decode("utf-8", "replace").strip().splitlines()[-1] if r.stdout.strip() else ""
        except (OSError, subprocess.SubprocessError, IndexError):
            mode = ""
    _CACHE["mode"] = mode
    return mode


def unavailable(fmt: str = "", to: str = "") -> str:
    """'' when Office can do this here, else why (in words a person can act on)."""
    if sys.platform != "win32":
        return "Office automation works only on Windows"
    if fmt and fmt not in APPS:
        return "Office converts .docx, .xlsx and .pptx files only"
    if to and to not in TARGETS:
        return "to must be pdf or recalculated"
    if fmt and to and fmt not in TARGETS[to]:
        return "only Excel workbooks (.xlsx) can be recalculated"
    apps = installed()
    if not apps:
        return "Microsoft Office is not installed on this PC"
    if fmt and APPS[fmt][0] not in apps:
        return f"{NAMES[APPS[fmt][0]]} is not installed on this PC"
    mode = language_mode()
    if mode != "FullLanguage":
        return (f"this PC limits PowerShell ({mode or 'it did not answer'}), so Office automation is not available")
    from .skills import verify
    if verify():
        return "copuppet's files differ from the release; reinstall copuppet"
    return ""


def running(image: str) -> bool:
    """Whether a process with this image name runs for this user (tasklist; no extra dependency)."""
    if sys.platform != "win32":
        return False
    try:
        r = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {image}", "/FO", "CSV", "/NH"], capture_output=True,
                           timeout=20)
    except (OSError, subprocess.SubprocessError):
        return False
    return image.lower() in r.stdout.decode("utf-8", "replace").lower()


# ---------- the watchdog's process checks (ctypes; Windows only) ----------
def _process(pid: int):
    """(image name, creation time as epoch seconds) of a live process, or None."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.restype = wintypes.HANDLE
    h = k32.OpenProcess(0x1000, False, pid)              # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return None
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(len(buf))
        if not k32.QueryFullProcessImageNameW(wintypes.HANDLE(h), 0, buf, ctypes.byref(size)):
            return None
        times = [wintypes.FILETIME() for _ in range(4)]
        if not k32.GetProcessTimes(wintypes.HANDLE(h), *[ctypes.byref(t) for t in times]):
            return None
        ft = times[0]
        created = ((ft.dwHighDateTime << 32) | ft.dwLowDateTime) / 1e7 - 11644473600
        return Path(buf.value).name, created
    finally:
        k32.CloseHandle(wintypes.HANDLE(h))


def _terminate(pid: int) -> bool:
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.restype = wintypes.HANDLE
    h = k32.OpenProcess(0x0001, False, pid)              # PROCESS_TERMINATE
    if not h:
        return False
    try:
        return bool(k32.TerminateProcess(wintypes.HANDLE(h), 1))
    finally:
        k32.CloseHandle(wintypes.HANDLE(h))


def end_office(pid, image: str, started: float, *, process=None, terminate=None) -> str:
    """The watchdog's second step: end the recorded Office process, and only that one. Returns what happened."""
    process, terminate = process or _process, terminate or _terminate
    if pid is None:
        return "unknown"
    info = process(pid)
    if info is None:
        return "gone"
    name, created = info
    if name.lower() != image.lower() or created < started - 1:
        return "not ours"                               # a reused id, or the person's own Office: never touched
    return "killed" if terminate(pid) else "could not end it"


def _wait_gone(pid, image: str, started: float, seconds: float = 10) -> None:
    end = time.monotonic() + seconds
    while pid is not None and time.monotonic() < end:
        info = _process(pid)
        if info is None or info[0].lower() != image.lower() or info[1] < started - 1:
            return
        time.sleep(0.25)


def _script() -> tuple[Path, str]:
    from .skills import HERE, MANIFEST
    import json
    want = json.loads(MANIFEST.read_text(encoding="utf-8"))["files"].get(SCRIPT_REL, "")
    return HERE / SCRIPT_REL, want


def convert(data: bytes, fmt: str, to: str, *, timeout: float = TIMEOUT_S, runner=None) -> dict:
    """Run the shipped script on these bytes. {"ok", "data", "reason", "pid", "ended", "seconds", "version"}.
    `runner(args, cwd, env, timeout)` -> (stdout, stderr, returncode, timed_out) is replaced in tests."""
    from .psgate import AMSI, POLICY_REFUSED, POWERSHELL, _env
    from .skills import file_sha
    app, image, _ = APPS[fmt]
    src, want = _script()
    res = {"ok": False, "data": b"", "reason": "", "pid": None, "ended": "", "seconds": 0.0, "version": ""}
    if not want or not src.is_file() or file_sha(src.read_bytes()) != want:
        res["reason"] = "copuppet's Office script differs from the release; it did not run (reinstall copuppet)"
        return res
    import tempfile
    with tempfile.TemporaryDirectory(prefix="copuppet-office-", ignore_cleanup_errors=True) as tmp:
        folder = Path(tmp)
        script = folder / "convert.ps1"
        shutil.copyfile(src, script)
        if file_sha(script.read_bytes()) != want:              # the exact bytes that run
            res["reason"] = "the Office script changed while it was copied; it did not run"
            return res
        (folder / f"in.{fmt}").write_bytes(data)
        args = [str(POWERSHELL), "-NoProfile", "-NonInteractive", "-File", str(script), "-App", app, "-To", to,
                "-Folder", str(folder)]
        started = time.time()
        out, err, code, timed_out = (runner or _run)(args, folder, _env(str(folder)), timeout)
        res["seconds"] = round(time.time() - started, 1)
        m = PID_LINE.search(out)
        res["pid"] = int(m.group(1)) if m and m.group(1) != "none" else None
        v = VERSION_LINE.search(out)
        res["version"] = v.group(1) if v else ""
        if timed_out:
            res["ended"] = end_office(res["pid"], image, started)
        else:
            _wait_gone(res["pid"], image, started)      # Office holds its diagnostics log a moment after Quit()
        if timed_out:
            res["reason"] = (f"{NAMES[app]} took longer than {timeout:g} s and was stopped"
                             + ("" if res["ended"] == "killed" else
                                f"; an invisible {NAMES[app]} may still be running: close it in Task Manager"))
            return res
        if "COPUPPET-OFFICE-REFUSED" in out:
            res["reason"] = "PowerPoint is open; close it first (copuppet never touches your open presentations)"
            return res
        if AMSI.search(err):
            res["reason"] = "Windows' antivirus (AMSI) blocked copuppet's Office script"
            return res
        if POLICY_REFUSED.search(err):
            res["reason"] = ("PowerShell's execution policy on this PC does not allow script files, so Office "
                             "automation is not available; copuppet never bypasses it")
            return res
        target = folder / ("out.pdf" if to == "pdf" else "out.xlsx")
        if code != 0 or "COPUPPET-OFFICE-DONE" not in out or not target.is_file():
            first = next((ln.strip() for ln in err.splitlines() if ln.strip()), f"exit {code}")
            res["reason"] = f"{NAMES[app]} could not convert the file: {first[:240]}"
            return res
        if target.stat().st_size > MAX_OUT:
            res["reason"] = f"the result is larger than {MAX_OUT // 2 ** 20} MB"
            return res
        res.update(ok=True, data=target.read_bytes())
        return res


def _run(args, cwd: Path, env: dict, timeout: float):
    """PowerShell under a job object (as psgate.run); on the wall clock it is killed and its output kept."""
    from .contained import close as _close, contain as _contain
    proc = subprocess.Popen(args, cwd=str(cwd), env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, creationflags=0x00000004 if sys.platform == "win32" else 0)
    job = _contain(proc, memory_mb=1024, cpu_s=timeout, processes=1)
    timed_out = False
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        proc.kill()
        out, err = proc.communicate()
    finally:
        _close(job)
    return out.decode("utf-8", "replace"), err.decode("utf-8", "replace"), proc.returncode, timed_out


def out_name(stem: str, to: str) -> str:
    return f"{stem}.pdf" if to == "pdf" else f"{stem}-recalculated.xlsx"
