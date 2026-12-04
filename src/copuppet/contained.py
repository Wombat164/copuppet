"""Contained child processes (#151 S0): a Windows job object (kill on close, one process, memory and CPU-time
caps) around a suspended process, and POSIX limits for tests and CI. Shared by the Python code action (codegate),
the PowerShell code action (psgate) and the document worker (docgate). Moved from codegate without behaviour
change."""
from __future__ import annotations

import sys
from pathlib import Path


def interpreter() -> str:
    """The Python to start a contained worker with. In a virtual environment on Windows (uv's tool install, the
    installer's default) sys.executable is a launcher that starts the real Python as a second process, which the
    one-process job refuses ("uv trampoline failed to spawn Python child process", os error 1816; live #138,
    2026-12-04). The base interpreter runs the worker itself; workers get their library folders explicitly and run
    with -I -S, so they never needed the environment's site-packages."""
    base = getattr(sys, "_base_executable", "") or ""
    if base and base != sys.executable and Path(base).is_file():
        return base
    return sys.executable


def posix_limits(cpu_s: float = 30, memory_mb: int = 512, threads: bool = False):
    """A preexec_fn for POSIX: CPU time, address space and no child processes. On Linux RLIMIT_NPROC counts
    threads too, so a worker whose library needs a thread pool (Typst, S5) passes threads=True: the limit is left
    off and the worker's audit hooks still refuse every child process."""
    def apply():                                     # pragma: no cover - POSIX only
        import resource
        resource.setrlimit(resource.RLIMIT_CPU, (int(cpu_s), int(cpu_s)))
        resource.setrlimit(resource.RLIMIT_AS, (memory_mb * 2 ** 20, memory_mb * 2 ** 20))
        if not threads and hasattr(resource, "RLIMIT_NPROC"):
            resource.setrlimit(resource.RLIMIT_NPROC, (0, 0))
    return apply


def contain(proc, memory_mb: int = 512, cpu_s: float = 30, processes: int = 1):
    """Windows: put the suspended process in a job object (kill on close, one process, memory and CPU-time caps),
    then resume it. If any step fails the process is killed: a code action never runs uncontained."""
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)

    class BASIC(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD)]

    class IO(ctypes.Structure):
        _fields_ = [(n, ctypes.c_uint64) for n in ("r", "w", "o", "rt", "wt", "ot")]

    class EXTENDED(ctypes.Structure):
        _fields_ = [("Basic", BASIC), ("Io", IO), ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                    ("PeakJobMemoryUsed", ctypes.c_size_t)]
    k32.CreateJobObjectW.restype = wintypes.HANDLE
    job = k32.CreateJobObjectW(None, None)
    info = EXTENDED()
    # KILL_ON_JOB_CLOSE | ACTIVE_PROCESS | PROCESS_MEMORY | PROCESS_TIME
    info.Basic.LimitFlags = 0x2000 | 0x0008 | 0x0100 | 0x0002
    info.Basic.ActiveProcessLimit = processes
    info.Basic.PerProcessUserTimeLimit = int(cpu_s * 10_000_000)
    info.ProcessMemoryLimit = memory_mb * 2 ** 20
    ok = (job and k32.SetInformationJobObject(wintypes.HANDLE(job), 9, ctypes.byref(info), ctypes.sizeof(info))
          and k32.AssignProcessToJobObject(wintypes.HANDLE(job), wintypes.HANDLE(int(proc._handle))))
    if not ok:
        proc.kill()
        if job:
            k32.CloseHandle(wintypes.HANDLE(job))
        raise OSError("could not contain the script in a job object; it was stopped before it ran")
    ntdll = ctypes.WinDLL("ntdll")
    if ntdll.NtResumeProcess(wintypes.HANDLE(int(proc._handle))) != 0:
        proc.kill()
        k32.CloseHandle(wintypes.HANDLE(job))
        raise OSError("could not resume the contained script")
    return job


def close(job) -> None:
    import ctypes
    from ctypes import wintypes
    ctypes.WinDLL("kernel32").CloseHandle(wintypes.HANDLE(job))
