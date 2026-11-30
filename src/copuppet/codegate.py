"""Code actions, Python (#95; docs/model.md, Code actions; CM-44): the gate and the runner.

A Python code action is a PURE FUNCTION. Copilot writes it; copuppet checks it with `ast` (never by running it),
passes the inputs it read through Policy on stdin, runs it as `python -I -S` in its own process (a job object on
Windows: one process, memory, CPU time, kill on close; a wall clock everywhere), with an empty environment and a
temporary working folder, and returns the printed output. The gate is triage, not a sandbox (prior art: every
in-process Python sandbox has been escaped), so it allows only what a pure computation needs and the process
around it holds nothing worth taking: the script never sees a path, a file handle, the network or the environment.
"""
from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import tempfile

# module -> names a script may use from it (as module.name or from module import name); nothing else
MODULES = {
    "json": {"loads", "dumps", "JSONDecodeError"},
    "csv": {"reader", "DictReader", "Error"},
    "re": {"compile", "search", "match", "fullmatch", "findall", "finditer", "sub", "subn", "split", "escape",
           "IGNORECASE", "MULTILINE", "DOTALL", "VERBOSE", "ASCII", "I", "M", "S", "X", "A", "error"},
    "statistics": {"mean", "median", "median_low", "median_high", "mode", "multimode", "stdev", "pstdev",
                   "variance", "pvariance", "quantiles", "fmean", "geometric_mean", "harmonic_mean"},
    "math": {"ceil", "floor", "trunc", "sqrt", "isqrt", "log", "log2", "log10", "exp", "pow", "fabs", "fsum",
             "gcd", "lcm", "comb", "perm", "factorial", "isclose", "isfinite", "isinf", "isnan", "prod", "dist",
             "pi", "e", "inf", "nan", "tau", "copysign", "remainder", "hypot", "degrees", "radians",
             "sin", "cos", "tan", "asin", "acos", "atan", "atan2"},
    "collections": {"Counter", "defaultdict", "OrderedDict", "deque", "namedtuple", "ChainMap"},
    "itertools": {"accumulate", "chain", "combinations", "combinations_with_replacement", "compress", "count",
                  "cycle", "dropwhile", "filterfalse", "groupby", "islice", "pairwise", "permutations", "product",
                  "repeat", "starmap", "takewhile", "tee", "zip_longest", "batched"},
    "functools": {"reduce", "partial", "cmp_to_key", "lru_cache", "cache"},
    "datetime": {"date", "datetime", "time", "timedelta", "timezone"},
    "textwrap": {"wrap", "fill", "dedent", "indent", "shorten"},
    "difflib": {"unified_diff", "ndiff", "context_diff", "SequenceMatcher", "get_close_matches"},
}
# builtins that reach classes, frames, files, code or the interpreter
FORBIDDEN_NAMES = {"type", "object", "super", "vars", "dir", "getattr", "setattr", "delattr", "hasattr", "globals",
                   "locals", "eval", "exec", "compile", "open", "input", "breakpoint", "help", "exit", "quit",
                   "memoryview", "classmethod", "staticmethod", "property", "format", "license", "credits",
                   "copyright", "id", "callable", "issubclass"}
# attributes that reach formatting traversal, classes or frames, even without a leading underscore
FORBIDDEN_ATTRS = {"format", "format_map", "mro", "register"}
FORBIDDEN_ATTR_PREFIXES = ("_", "f_", "gi_", "cr_", "ag_", "tb_", "co_")
NODES = {
    "Module", "Expr", "Assign", "AugAssign", "AnnAssign", "For", "While", "If", "Break", "Continue", "Pass",
    "FunctionDef", "Return", "Lambda", "Import", "ImportFrom", "alias", "Name", "Load", "Store", "Del", "Delete",
    "Constant", "List", "Tuple", "Dict", "Set", "ListComp", "SetComp", "DictComp", "GeneratorExp", "comprehension",
    "BinOp", "UnaryOp", "BoolOp", "Compare", "IfExp", "Call", "keyword", "Attribute", "Subscript", "Slice",
    "JoinedStr", "FormattedValue", "Try", "ExceptHandler", "Raise", "Assert", "arguments", "arg", "Starred",
    "NamedExpr", "And", "Or", "Add", "Sub", "Mult", "Div", "FloorDiv", "Mod", "Pow", "LShift", "RShift", "BitOr",
    "BitXor", "BitAnd", "MatMult", "UAdd", "USub", "Not", "Invert", "Eq", "NotEq", "Lt", "LtE", "Gt", "GtE", "Is",
    "IsNot", "In", "NotIn",
}
MAX_CODE = 20_000
TIMEOUT_S = 30
MEMORY_MB = 512
OUTPUT_CHARS = 20_000


def check_python(code: str) -> list[str]:
    """CM-44: why this script may not run, or [] when it may. Allowlists only: node types, modules and their
    names, attribute names; a module may only appear as `module.name`, never as a value."""
    if len(code) > MAX_CODE:
        return [f"the script is longer than {MAX_CODE} characters"]
    try:
        tree = ast.parse(code)
    except SyntaxError as e:
        return [f"syntax error on line {e.lineno}: {e.msg}"]
    problems, modules = [], {}
    parents = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[child] = node
    for node in ast.walk(tree):
        kind = type(node).__name__
        if kind not in NODES:
            problems.append(f"line {getattr(node, 'lineno', '?')}: {kind} is not allowed in a code action")
            continue
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.name not in MODULES:
                    problems.append(f"line {node.lineno}: module {a.name!r} is not allowed "
                                    f"(allowed: {', '.join(sorted(MODULES))})")
                modules[a.asname or a.name] = a.name
        elif isinstance(node, ast.ImportFrom):
            if node.level or node.module not in MODULES:
                problems.append(f"line {node.lineno}: module {node.module!r} is not allowed")
            else:
                for a in node.names:
                    if a.name not in MODULES[node.module]:
                        problems.append(f"line {node.lineno}: {node.module}.{a.name} is not allowed")
        if isinstance(node, (ast.Name, ast.arg, ast.alias, ast.FunctionDef)):
            name = {ast.Name: lambda n: n.id, ast.arg: lambda n: n.arg, ast.alias: lambda n: n.asname or n.name,
                    ast.FunctionDef: lambda n: n.name}[type(node)](node)
            if name.startswith("_"):
                problems.append(f"line {getattr(node, 'lineno', '?')}: names starting with '_' are not allowed")
            if isinstance(node, ast.Name) and name in FORBIDDEN_NAMES:
                problems.append(f"line {node.lineno}: {name} is not allowed in a code action")
        if isinstance(node, ast.Attribute):
            if node.attr.startswith(FORBIDDEN_ATTR_PREFIXES) or node.attr in FORBIDDEN_ATTRS:
                problems.append(f"line {node.lineno}: the attribute {node.attr!r} is not allowed")
        if isinstance(node, ast.FunctionDef) and node.decorator_list:
            problems.append(f"line {node.lineno}: decorators are not allowed")
    for node in ast.walk(tree):                     # a module only as `module.name`, never as a value (CA-7)
        if isinstance(node, ast.Name) and node.id in modules:
            parent = parents.get(node)
            if not (isinstance(parent, ast.Attribute) and parent.value is node):
                problems.append(f"line {node.lineno}: use {node.id}.<name>; the module itself cannot be a value")
            elif parent.attr not in MODULES[modules[node.id]]:
                problems.append(f"line {node.lineno}: {modules[node.id]}.{parent.attr} is not allowed")
    return sorted(set(problems), key=problems.index)


PRELUDE = ("import json as _j, sys as _s\n"
           "INPUTS = _j.loads(_s.stdin.read())\n"
           "del _j, _s\n")


def run_python(code: str, inputs: dict, *, timeout: float = TIMEOUT_S, collect_files: bool = False) -> dict:
    """Run a script that passed check_python. Returns {"ok", "output", "reason", "files"}. The prelude (not gated,
    not reachable by the script: its names start with '_') puts the inputs in INPUTS. With collect_files (CM-47),
    an epilogue prints the script's FILES after a random marker the script cannot read (it has no access to its
    own source), so printed text can never pose as file contents."""
    import secrets
    tag = secrets.token_hex(8)
    epilogue = ("\nimport json as _j3\n"
                f"print('\\n<<<COPUPPET FILES {tag}>>>')\n"
                "print(_j3.dumps(globals().get('FILES')))\n") if collect_files else ""
    with tempfile.TemporaryDirectory(prefix="copuppet-code-") as tmp:
        script = os.path.join(tmp, "action.py")
        with open(script, "w", encoding="utf-8") as f:
            f.write(PRELUDE + code + "\n" + epilogue)
        env = {"SYSTEMROOT": os.environ.get("SYSTEMROOT", "")} if os.name == "nt" else {}
        flags = 0x00000004 if os.name == "nt" else 0                       # CREATE_SUSPENDED until in the job
        try:
            proc = subprocess.Popen([sys.executable, "-I", "-S", "-X", "utf8", script], cwd=tmp, env=env,
                                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                    creationflags=flags, preexec_fn=None if os.name == "nt" else _posix_limits)
        except OSError as e:
            return {"ok": False, "output": "", "reason": f"could not start Python ({e})"}
        job = _contain(proc) if os.name == "nt" else None
        try:
            out, err = proc.communicate(json.dumps(inputs).encode("utf-8"), timeout=timeout)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
            return {"ok": False, "output": "", "reason": f"the script ran longer than {timeout:g} s and was stopped"}
        finally:
            if job:
                _close(job)
        text = out.decode("utf-8", "replace")
        files = None
        if collect_files and proc.returncode == 0:
            marker = f"<<<COPUPPET FILES {tag}>>>"
            if marker in text:
                text, _, rest = text.rpartition(marker)
                text = text.rstrip("\r\n")
                try:
                    files = json.loads(rest.strip() or "null")
                except ValueError:
                    files = None
        if proc.returncode != 0:
            last = err.decode("utf-8", "replace").strip().splitlines()[-1:] or ["no error text"]
            return {"ok": False, "output": text[:OUTPUT_CHARS],
                    "reason": f"the script failed (exit {proc.returncode}): {last[0][:300]}"}
        if len(text) > OUTPUT_CHARS:
            text = text[:OUTPUT_CHARS] + f"\n[... output clipped at {OUTPUT_CHARS} characters]"
        return {"ok": True, "output": text, "reason": "", "files": files}


def _posix_limits():                                 # pragma: no cover - POSIX only
    import resource
    resource.setrlimit(resource.RLIMIT_CPU, (TIMEOUT_S, TIMEOUT_S))
    resource.setrlimit(resource.RLIMIT_AS, (MEMORY_MB * 2 ** 20, MEMORY_MB * 2 ** 20))
    resource.setrlimit(resource.RLIMIT_NPROC, (0, 0)) if hasattr(resource, "RLIMIT_NPROC") else None


def _contain(proc, memory_mb: int = MEMORY_MB, cpu_s: float = TIMEOUT_S, processes: int = 1):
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


def _close(job) -> None:
    import ctypes
    from ctypes import wintypes
    ctypes.WinDLL("kernel32").CloseHandle(wintypes.HANDLE(job))
