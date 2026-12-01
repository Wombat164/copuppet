"""Code actions, PowerShell (#97; docs/model.md, Code actions; CM-45, CM-46): the gate and the runner.

A PowerShell code action runs only after the person's OK on a one-line summary. Before that, a strict gate
rejects what it can (red team 9, CA-1 to CA-13): PowerShell itself parses the EXACT file that will run (UTF-8 with
BOM, `ParseFile`, the same powershell.exe) and reports facts (node types, commands with their statically bound
parameters, variables, members, types); Python decides against allowlists. The gate is triage, not a boundary
(Microsoft: execution policy and language modes outside App Control are defence in depth): the person's OK is the
control, the job object and the empty environment limit the damage, and execution policy is always respected.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

POWERSHELL = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" / \
    "powershell.exe"                                    # absolute: never a planted powershell.exe from PATH or cwd
MAX_CODE = 8_000
TIMEOUT_S = 60
OUTPUT_CHARS = 20_000

NODES = {"ScriptBlockAst", "NamedBlockAst", "StatementBlockAst", "PipelineAst", "CommandAst", "CommandExpressionAst",
         "CommandParameterAst", "StringConstantExpressionAst", "ExpandableStringExpressionAst",
         "ConstantExpressionAst", "VariableExpressionAst", "AssignmentStatementAst", "ArrayLiteralAst",
         "ArrayExpressionAst", "HashtableAst", "ScriptBlockExpressionAst", "ParenExpressionAst",
         "SubExpressionAst", "BinaryExpressionAst", "UnaryExpressionAst", "IndexExpressionAst",
         "MemberExpressionAst", "InvokeMemberExpressionAst", "TypeExpressionAst", "ConvertExpressionAst",
         "TypeConstraintAst", "IfStatementAst", "ForEachStatementAst"}
# cmdlets any script may use (none takes a path)
COMMANDS = {"Select-Object", "Where-Object", "ForEach-Object", "Sort-Object", "Group-Object", "Measure-Object",
            "Format-Table", "Format-List", "Out-String", "ConvertTo-Json", "ConvertFrom-Json", "ConvertFrom-Csv",
            "ConvertTo-Csv", "Write-Output", "Get-Date", "Compare-Object", "Get-Unique", "Select-Xml"}
# cmdlets that read the work folder: first in their pipeline, -LiteralPath literals only (CA-1, CA-2)
PATH_COMMANDS = {"Get-Content", "Get-ChildItem", "Get-Item", "Import-Csv", "Select-String", "Test-Path"}
# CM-46: system read groups, opt-in per run, local only
GROUPS = {"services": {"Get-Service"}, "processes": {"Get-Process"}, "eventlog": {"Get-WinEvent"},
          "hotfixes": {"Get-HotFix"}, "network": {"Get-NetIPAddress", "Get-NetAdapter", "Get-NetIPConfiguration"}}
FORBIDDEN_PARAMS = {"ComputerName", "CimSession", "Session", "Credential", "Recurse", "Depth", "Stream", "Path",
                    "ExpandProperty", "MemberName", "FilePath", "Module", "FileVersionInfo", "IncludeUserName"}
VARIABLES = {"_", "psitem", "true", "false", "null"}
PROPERTIES = {p.lower() for p in (
    "Name", "Length", "Count", "LastWriteTime", "CreationTime", "Extension", "BaseName", "Status", "DisplayName",
    "ServiceName", "StartType", "Id", "ProcessName", "CPU", "WorkingSet", "WS", "TimeCreated", "LevelDisplayName",
    "Message", "ProviderName", "HotFixID", "InstalledOn", "Description", "IPAddress", "InterfaceAlias", "Line",
    "LineNumber", "Matches", "Value", "Groups", "Keys", "Values", "Key", "Hour", "Day", "Month", "Year", "Date",
    "Days", "TotalDays", "TotalHours", "Sum", "Average", "Maximum", "Minimum", "Group", "Index", "Success")}
METHODS = {m.lower() for m in ("ToLower", "ToUpper", "Trim", "TrimStart", "TrimEnd", "Split", "Replace", "Contains",
                               "StartsWith", "EndsWith", "Substring", "IndexOf", "ToString", "PadLeft", "PadRight",
                               "AddDays", "AddHours", "ToShortDateString")}
STATIC = {("math", m) for m in ("round", "floor", "ceiling", "max", "min", "abs")} | \
    {("string", m) for m in ("join", "isnullorempty", "isnullorwhitespace")} | {("regex", m) for m in ("escape",)}
TYPES = {"int", "long", "double", "decimal", "string", "bool", "datetime", "timespan", "array", "hashtable",
         "pscustomobject", "math", "char", "regex", "system.int32", "system.string", "system.math"}

FACTS = r"""
function Get-CopuppetFacts([string]$path) {
$ErrorActionPreference = 'Stop'
if ($ExecutionContext.SessionState.LanguageMode -ne 'FullLanguage') {
  @{ unavailable = "PowerShell runs in $($ExecutionContext.SessionState.LanguageMode) mode on this PC" } | ConvertTo-Json -Compress; return }
$tokens = $null; $errors = $null
$ast = [System.Management.Automation.Language.Parser]::ParseFile($path, [ref]$tokens, [ref]$errors)
$L = 'System.Management.Automation.Language.'
$nodes = @{}
foreach ($n in $ast.FindAll({ $true }, $true)) { $nodes[$n.GetType().Name] = 1 }
$cmds = @(foreach ($c in $ast.FindAll({ param($n) $n -is [System.Management.Automation.Language.CommandAst] }, $true)) {
  $first = $c.CommandElements[0]; $name = $null; $resolved = $null; $ctype = $null
  if ($first -is [System.Management.Automation.Language.StringConstantExpressionAst] -and "$($first.StringConstantType)" -eq 'BareWord') { $name = $first.Value }
  if ($name) { $ci = Get-Command -Name $name -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($ci) { $ctype = "$($ci.CommandType)"; $resolved = if ($ctype -eq 'Alias') { $ci.ResolvedCommandName } else { $ci.Name } } }
  $index = 0; if ($c.Parent -is [System.Management.Automation.Language.PipelineAst]) { $index = $c.Parent.PipelineElements.IndexOf($c) }
  $params = @{}; $berr = @()
  try { $b = [System.Management.Automation.Language.StaticParameterBinder]::BindCommand($c, $true)
    $berr = @($b.BindingExceptions.Keys)
    foreach ($k in $b.BoundParameters.Keys) { $v = $b.BoundParameters[$k].Value; $const = $null; $kind = 'Switch'
      if ($v) { $kind = $v.GetType().Name }
      if ($v -is [System.Management.Automation.Language.StringConstantExpressionAst]) { $const = @($v.Value) }
      elseif ($v -is [System.Management.Automation.Language.ArrayLiteralAst]) {
        $ok = $true; foreach ($e in $v.Elements) { if ($e -isnot [System.Management.Automation.Language.StringConstantExpressionAst]) { $ok = $false } }
        if ($ok) { $const = @($v.Elements | ForEach-Object { $_.Value }) } }
      $params[$k] = @{ kind = $kind; const = $const } } }
  catch { $berr = @("binder: $($_.Exception.Message)") }
  @{ name = $name; resolved = $resolved; type = $ctype; index = $index; invocation = "$($c.InvocationOperator)"; params = $params; errors = $berr } })
$vars = @(foreach ($v in $ast.FindAll({ param($n) $n -is [System.Management.Automation.Language.VariableExpressionAst] }, $true)) {
  $p = $v.Parent
  $assigned = ($p -is [System.Management.Automation.Language.AssignmentStatementAst] -and $p.Left -eq $v) -or ($p -is [System.Management.Automation.Language.ForEachStatementAst] -and $p.Variable -eq $v)
  @{ name = $v.VariablePath.UserPath; unqualified = $v.VariablePath.IsUnqualified; splatted = $v.Splatted; assigned = $assigned } })
$lefts = @(foreach ($a in $ast.FindAll({ param($n) $n -is [System.Management.Automation.Language.AssignmentStatementAst] }, $true)) { $a.Left.GetType().Name })
$members = @(foreach ($m in $ast.FindAll({ param($n) $n -is [System.Management.Automation.Language.MemberExpressionAst] }, $true)) {
  $mn = $null; if ($m.Member -is [System.Management.Automation.Language.StringConstantExpressionAst]) { $mn = $m.Member.Value }
  $tn = $null; if ($m.Expression -is [System.Management.Automation.Language.TypeExpressionAst]) { $tn = $m.Expression.TypeName.FullName }
  @{ name = $mn; static = $m.Static; call = ($m -is [System.Management.Automation.Language.InvokeMemberExpressionAst]); type = $tn } })
$types = @(foreach ($t in $ast.FindAll({ param($n) $n -is [System.Management.Automation.Language.TypeExpressionAst] -or $n -is [System.Management.Automation.Language.TypeConstraintAst] }, $true)) { $t.TypeName.FullName })
@{ errors = @($errors | ForEach-Object { $_.Message }); nodes = @($nodes.Keys); commands = $cmds; variables = $vars;
   lefts = $lefts; members = $members; types = $types } | ConvertTo-Json -Depth 8 -Compress
}
"""


def _encoded(script: str) -> str:
    return base64.b64encode(script.encode("utf-16-le")).decode("ascii")


def _env(tmp: str) -> dict:
    """An allowlisted environment: no tokens, no inherited execution-policy override (PSExecutionPolicyPreference)."""
    keep = {k: os.environ[k] for k in ("SystemRoot", "windir", "SystemDrive", "ProgramFiles", "ProgramData",
                                       "PATHEXT", "COMPUTERNAME", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE")
            if k in os.environ}
    keep.update({"TEMP": tmp, "TMP": tmp, "Path": str(POWERSHELL.parent) + ";" + os.path.join(
        os.environ.get("SystemRoot", r"C:\Windows"), "System32")})
    return keep


def write_script(code: str, folder: str) -> tuple[Path, str]:
    """CA-6: the exact bytes that are parsed and run: UTF-8 with BOM; returns the path and their sha256."""
    path = Path(folder) / "action.ps1"
    data = b"\xef\xbb\xbf" + code.encode("utf-8")
    path.write_bytes(data)
    return path, hashlib.sha256(data).hexdigest()


def facts(path: Path) -> dict:
    return facts_many([path])[0]


def facts_many(paths) -> list[dict]:
    """The facts of several files from ONE PowerShell session (one start-up: about 0.5 s locally, far more on CI
    runners). Each file is parsed on its own by the same function; one JSON line per file, in order."""
    paths = [Path(x) for x in paths]
    calls = "\n".join("Get-CopuppetFacts '" + str(x).replace("'", "''") + "'" for x in paths)
    tmp = str(paths[0].parent)
    r = subprocess.run([str(POWERSHELL), "-NoProfile", "-NonInteractive", "-EncodedCommand",
                        _encoded(FACTS + "\n" + calls)], capture_output=True, timeout=60 + 5 * len(paths),
                       env=_env(tmp), cwd=tmp)
    lines = [ln for ln in r.stdout.decode("utf-8", "replace").splitlines() if ln.startswith("{")]
    if len(lines) != len(paths):
        why = r.stderr.decode("utf-8", "replace").strip()[-200:] or "no answer"
        return [{"unavailable": f"the PowerShell parser gave no usable answer: {why}"}] * len(paths)
    out = []
    for ln in lines:
        try:
            out.append(json.loads(ln))
        except ValueError:
            out.append({"unavailable": "the PowerShell parser gave no usable answer"})
    return out


def check(code: str, facts_of, policy, groups=frozenset()) -> tuple[list[str], dict]:
    """CM-45: (problems, summary). `facts_of` is facts(path) (a stub in tests); `policy` resolves literal paths."""
    problems = []
    if len(code) > MAX_CODE:
        return [f"the script is longer than {MAX_CODE} characters"], {}
    if any(ord(ch) > 127 for ch in code):
        return ["the script contains non-ASCII characters; write it in plain ASCII (CA-6)"], {}
    f = facts_of
    if f.get("unavailable"):
        return [f"PowerShell code actions are not available here: {f['unavailable']}"], {}
    problems += [f"parse error: {e}" for e in (f.get("errors") or [])[:3]]
    for n in sorted(set(f.get("nodes") or []) - NODES):
        problems.append(f"{n} is not allowed in a code action")
    allowed = COMMANDS | PATH_COMMANDS | set().union(*[GROUPS[g] for g in groups if g in GROUPS] or [set()])
    used, paths = [], []
    for c in f.get("commands") or []:
        name = c.get("resolved")
        if not c.get("name") or c.get("invocation") not in ("Unknown", "", None):
            problems.append("commands must be written as plain names (no & or . with strings or variables)")
            continue
        if c.get("type") not in ("Cmdlet",) or name not in allowed:
            hint = next((g for g, s in GROUPS.items() if name in s), None)
            problems.append(f"{c['name']} is not allowed" + (f" (needs --system-read {hint})" if hint else ""))
            continue
        if c.get("errors"):
            problems.append(f"{name}: its parameters could not be bound statically ({c['errors'][0]})")
        used.append(name)
        params = c.get("params") or {}
        for p in params:
            if p in FORBIDDEN_PARAMS:
                problems.append(f"{name} -{p} is not allowed")
        if name in PATH_COMMANDS:
            if c.get("index"):
                problems.append(f"{name} must come first in its pipeline (no paths from the pipeline, CA-1)")
            lit = params.get("LiteralPath")
            if not lit or lit.get("const") is None:
                problems.append(f"{name} needs -LiteralPath with literal paths (no variables, CA-1)")
            else:
                for value in lit["const"]:
                    if re.search(r"[*?\[\]]", value):
                        problems.append(f"{name}: wildcards are not allowed in paths ({value!r}, CA-2)")
                        continue
                    try:
                        policy.resolve(value)
                        paths.append(value)
                    except PermissionError as e:
                        problems.append(f"{name}: {value!r} refused by policy: {e}")
    assigned = {v["name"].lower() for v in f.get("variables") or [] if v.get("assigned") and v.get("unqualified")}
    for v in f.get("variables") or []:
        name = (v.get("name") or "").lower()
        if not v.get("unqualified") or v.get("splatted") or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name or "-"):
            problems.append(f"the variable {v.get('name')!r} is not allowed (drive, scope or splat, CA-3)")
        elif name not in VARIABLES and name not in assigned:
            problems.append(f"${v.get('name')} is not set by the script (automatic and environment variables are "
                            "not allowed, CA-3)")
    for left in f.get("lefts") or []:
        if left != "VariableExpressionAst":
            problems.append("assignments may only set plain variables (CA-4)")
    for m in f.get("members") or []:
        name = (m.get("name") or "").lower()
        if not name:
            problems.append("member names must be literal")
        elif m.get("static"):
            if (str(m.get("type") or "").lower().replace("system.", ""), name) not in STATIC:
                problems.append(f"[{m.get('type')}]::{m.get('name')} is not allowed")
        elif m.get("call") and name not in METHODS:
            problems.append(f"the method {m.get('name')}() is not allowed (CA-4)")
        elif not m.get("call") and name not in PROPERTIES:
            problems.append(f"the property {m.get('name')} is not allowed")
    for t in f.get("types") or []:
        if t.lower() not in TYPES:
            problems.append(f"the type [{t}] is not allowed")
    summary = {"commands": sorted(set(used)), "paths": sorted(set(paths)), "groups": sorted(groups)}
    return list(dict.fromkeys(problems)), summary


def summary_line(code: str, sha: str, summary: dict) -> str:
    lines = len(code.splitlines()) or 1
    return (f"PowerShell script from Copilot ({lines} line(s), sha256 {sha[:12]}): commands "
            f"{', '.join(summary.get('commands') or ['none'])}; paths {', '.join(summary.get('paths') or ['none'])}"
            + (f"; system groups {', '.join(summary['groups'])}" if summary.get("groups") else "")
            + ". Run it on this PC")


POLICY_REFUSED = re.compile(r"(?i)running scripts is disabled|not digitally signed|execution polic")
AMSI = re.compile(r"(?i)malicious content|antivirus software|ScriptContainedMaliciousContent")


def run(path: Path, sha: str, cwd: Path, *, timeout: float = TIMEOUT_S) -> dict:
    """Run the approved file with the same powershell.exe, after checking its bytes are the ones parsed (CA-6).
    Execution policy is respected (-File, never Bypass); an AMSI block or a policy refusal is reported, never
    worked around (CM-45)."""
    if hashlib.sha256(path.read_bytes()).hexdigest() != sha:
        return {"ok": False, "output": "", "reason": "the script file changed after it was checked; it did not run",
                "stop": True}
    from .contained import close as _close, contain as _contain
    tmp = str(path.parent)
    try:
        proc = subprocess.Popen([str(POWERSHELL), "-NoProfile", "-NonInteractive", "-File", str(path)], cwd=str(cwd),
                                env=_env(tmp), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, creationflags=0x00000004)
    except OSError as e:
        return {"ok": False, "output": "", "reason": f"could not start PowerShell ({e})", "stop": False}
    job = _contain(proc, memory_mb=1024, cpu_s=timeout, processes=1)
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.communicate()
        return {"ok": False, "output": "", "reason": f"the script ran longer than {timeout:g} s and was stopped",
                "stop": False}
    finally:
        _close(job)
    text, errtext = out.decode("utf-8", "replace"), err.decode("utf-8", "replace")
    if AMSI.search(errtext):
        return {"ok": False, "output": "", "stop": True, "reason": "Windows' antivirus (AMSI) blocked the script; "
                "code actions stop for this run. Scripts may be logged by your organisation."}
    if POLICY_REFUSED.search(errtext):
        return {"ok": False, "output": "", "stop": True, "reason": "PowerShell's execution policy on this PC does not "
                "allow script files; copuppet never bypasses it. To allow your own scripts: Set-ExecutionPolicy "
                "-Scope CurrentUser RemoteSigned (your decision), or use --code python"}
    if len(text) > OUTPUT_CHARS:
        text = text[:OUTPUT_CHARS] + f"\n[... output clipped at {OUTPUT_CHARS} characters]"
    if proc.returncode != 0 or errtext.strip():
        return {"ok": proc.returncode == 0, "output": text, "stop": False,
                "reason": "PowerShell reported: " + errtext.strip().splitlines()[0][:300] if errtext.strip() else
                f"exit {proc.returncode}"}
    return {"ok": True, "output": text, "reason": "", "stop": False}


def new_folder() -> tempfile.TemporaryDirectory:
    return tempfile.TemporaryDirectory(prefix="copuppet-ps-")
