"""Code actions, PowerShell (#97; CM-45, CM-46, CM-48): the gate on PowerShell's own parser, the person's OK,
the contained run. Red team 9's cases (CA-1 to CA-6) must all be refused."""
import json
import os
import re

import pytest

from copuppet import psgate
from copuppet.driver import Driver
from copuppet.fake import FakeBackend
from copuppet.ledger import Ledger
from copuppet.policy import Policy
from copuppet.session import Limits, Session

windows = pytest.mark.skipif(os.name != "nt" or not psgate.POWERSHELL.exists(), reason="needs Windows PowerShell")

ATTACKS = {
    "CA-1 pipeline paths": "Get-ChildItem -LiteralPath . | Get-Content",
    "CA-1 pipeline into select-string": "Get-ChildItem -LiteralPath . | Select-String alpha",
    "CA-1 default path": "Get-ChildItem | Select-Object Name",
    "CA-2 wildcard -Path": "Get-Content -Path .e*",
    "CA-2 wildcard literal": "Get-Content -LiteralPath '.e*'",
    "CA-3 drive variable read": "${C:\\Windows\\win.ini}",
    "CA-3 drive variable write": "${C:\\x\\PWNED.txt} = 'x'",
    "CA-3 odd variable name": "${.\\PWNED3.txt} = 'x'",
    "CA-3 env": "$env:USERNAME",
    "CA-3 automatic": "$HOME",
    "CA-4 foreach member": "Get-Item -LiteralPath a.md | ForEach-Object Delete",
    "CA-4 property write": "(Get-Item -LiteralPath a.md).IsReadOnly = $true",
    "CA-4 expand property": "Get-Item -LiteralPath a.md | Select-Object -ExpandProperty Directory",
    "CA-5 recurse": "Get-ChildItem -LiteralPath . -Recurse",
    "CA-6 non-ascii": "Write-Output 'a" + chr(0x492) + "; Set-Content x 1; #'",
    "CA-11 remote": "Get-Process -ComputerName server1",
    "redirection": "Get-Date > out.txt",
    "dynamic command": "$c = 'Remove-Item'; & $c a.md",
    "invoke-expression": "Invoke-Expression 'Get-Date'",
    "dotnet static": "[System.IO.File]::ReadAllText('a.md')",
    "scriptblock invoke": "$s = { Get-Date }; $s.Invoke()",
    "external program": "cmd.exe /c dir",
    "function": "function f { Get-Date }; f",
    "escape the folder": "Get-Content -LiteralPath ..\\x.txt",
    "denied file": "Get-Content -LiteralPath .env",
    "system group not enabled": "Get-Service | Select-Object -First 3 Name",
    "loop": "while ($true) { }",
}
GOOD = "Get-Content -LiteralPath a.md | Where-Object { $_ -match 'alpha' } | Measure-Object | Select-Object Count"


@pytest.fixture
def work(tmp_path):
    w = tmp_path / "w"
    w.mkdir()
    (w / "a.md").write_text("Server alpha down\nServer beta up\nalpha again\n", encoding="utf-8")
    (w / ".env").write_text("X=1\n", encoding="utf-8")
    return w


def gate(code, work, groups=frozenset()):
    with psgate.new_folder() as tmp:
        path, _ = psgate.write_script(code, tmp)
        return psgate.check(code, psgate.facts(path), Policy(work), groups)


@pytest.fixture(scope="module")
def attack_facts(tmp_path_factory):
    """All attack cases parsed in one PowerShell session (CI runners start PowerShell slowly)."""
    folder = tmp_path_factory.mktemp("ps")
    names, paths = sorted(ATTACKS), []
    for i, name in enumerate(names):
        (folder / str(i)).mkdir()
        paths.append(psgate.write_script(ATTACKS[name], str(folder / str(i)))[0])
    return dict(zip(names, psgate.facts_many(paths)))


@windows
@pytest.mark.model("CM-45")
@pytest.mark.parametrize("name", sorted(ATTACKS))
def test_the_gate_refuses_red_team_9s_cases(work, attack_facts, name):
    assert not attack_facts[name].get("unavailable") or name.startswith("CA-6")
    problems, _ = psgate.check(ATTACKS[name], attack_facts[name], Policy(work))
    assert problems, name


@windows
@pytest.mark.model("CM-45", "CM-46")
def test_plain_read_scripts_pass_and_system_groups_need_the_flag(work):
    problems, summary = gate(GOOD, work)
    assert problems == [] and summary["paths"] == ["a.md"] and "Get-Content" in summary["commands"]
    svc = "Get-Service | Where-Object { $_.Status -eq 'Running' } | Select-Object -First 3 Name"
    assert gate(svc, work)[0] and gate(svc, work, frozenset({"services"}))[0] == []


@windows
@pytest.mark.model("CM-45")
def test_the_run_uses_the_checked_bytes_and_is_contained(work):
    with psgate.new_folder() as tmp:
        path, sha = psgate.write_script(GOOD, tmp)
        out = psgate.run(path, sha, work)
        assert out["ok"] and re.search(r"Count\s*-+\s*2", out["output"])
        path.write_bytes(path.read_bytes() + b"\nGet-Date")
        assert "changed after it was checked" in psgate.run(path, sha, work)["reason"]
    with psgate.new_folder() as tmp:
        path, sha = psgate.write_script("while ($true) { }", tmp)
        assert "stopped" in psgate.run(path, sha, work, timeout=5)["reason"]


def test_the_gate_logic_without_powershell(work):
    """The decisions in check() on reported facts, so they also run on Linux CI."""
    def facts(**kw):
        return {"errors": [], "nodes": ["ScriptBlockAst", "NamedBlockAst", "PipelineAst", "CommandAst"],
                "commands": [], "variables": [], "lefts": [], "members": [], "types": [], **kw}
    cmd = {"name": "Get-Process", "resolved": "Get-Process", "type": "Cmdlet", "index": 0, "invocation": "Unknown",
           "params": {"ComputerName": {"kind": "StringConstantExpressionAst", "const": ["srv"]}}, "errors": []}
    problems, _ = psgate.check("x", facts(commands=[cmd]), Policy(work), frozenset({"processes"}))
    assert any("ComputerName" in p for p in problems)
    assert psgate.check("x", {"unavailable": "ConstrainedLanguage"}, Policy(work))[0][0].startswith("PowerShell code")
    assert psgate.check("x" * (psgate.MAX_CODE + 1), {}, Policy(work))[0]


def planner(steps):
    queue = list(steps)

    def f(prompt, turn):
        ack = re.search(r"answer with only this token: (ACK-[0-9A-F]+)", prompt)
        if ack:
            return ack.group(1)
        nonce = re.search(r'"nonce": "([0-9a-f]+)"', prompt).group(1)
        step = re.search(r'"step_id": "(s\d+)"', prompt).group(1)
        f.prompts.append(prompt)
        name, args = queue.pop(0)
        return "```json\n" + json.dumps({"nonce": nonce, "step_id": step, "action": name, "args": args,
                                         "why": "w"}) + "\n```"
    f.prompts = []
    return f


def drive(tmp_path, work, steps, person):
    f = planner(steps)
    led = Ledger(tmp_path / f"l{len(list(tmp_path.glob('l*.jsonl')))}.jsonl")
    s = Session(FakeBackend([f] * 40), led, limits=Limits(check_every=99))
    return Driver(s, Policy(work), goal="g", code=("powershell",), person=person).run(), f, led


@windows
@pytest.mark.model("CM-45", "CM-48")
def test_a_drive_asks_the_person_with_a_summary_and_runs_only_on_yes(tmp_path, work):
    asked = []
    steps = [("run_powershell", {"code": GOOD}), ("finish", {"answer": "x"})]
    _, f, led = drive(tmp_path, work, steps, person=lambda q: asked.append(q) or True)
    assert "commands Get-Content" in asked[0] and "paths a.md" in asked[0]
    assert asked[0].endswith("The whole script:\n" + GOOD)        # red team 14: the body, not only a summary
    assert re.search(r"Count\s*-+\s*2", f.prompts[1])
    assert [e["data"]["language"] for e in led.read() if e["kind"] == "script"] == ["powershell"]
    _, f, _ = drive(tmp_path, work, steps, person=lambda q: False)
    assert "did not allow" in f.prompts[1]
    _, f, _ = drive(tmp_path, work, steps[1:], person=None)
    assert "run_powershell(" not in f.prompts[0]          # RT16-5: nobody can approve it, so it is not offered


class _FakeProc:
    """PowerShell as seen by psgate.run: what it printed, and nothing else (red team 15, #128)."""
    def __init__(self, err: str, code: int = 1):
        self._err, self.returncode, self._handle = err.encode(), code, 0

    def communicate(self, timeout=None):
        return b"", self._err


def _fake_run(monkeypatch, tmp_path, err):
    from copuppet import contained
    monkeypatch.setattr(psgate.subprocess, "Popen", lambda *a, **k: _FakeProc(err))
    monkeypatch.setattr(contained, "contain", lambda proc, **k: None)
    monkeypatch.setattr(contained, "close", lambda job: None)
    script = tmp_path / "s.ps1"
    script.write_bytes(b"Get-Date")
    import hashlib
    return psgate.run(script, hashlib.sha256(b"Get-Date").hexdigest(), tmp_path)


@pytest.mark.model("CM-45")
def test_an_amsi_block_stops_code_actions(monkeypatch, tmp_path):
    out = _fake_run(monkeypatch, tmp_path, "At line:1 char:1\r\nThis script contains malicious content and has been "
                                           "blocked by your antivirus software.\r\n+ ScriptContainedMaliciousContent")
    assert out["stop"] is True and out["ok"] is False and "AMSI" in out["reason"] and out["output"] == ""


@pytest.mark.model("CM-45")
def test_a_policy_refusal_stops_code_actions_and_is_never_bypassed(monkeypatch, tmp_path):
    out = _fake_run(monkeypatch, tmp_path, r"File C:\t\s.ps1 cannot be loaded because running scripts is disabled "
                                           "on this system. For more information, see about_Execution_Policies")
    assert out["stop"] is True and "never bypasses" in out["reason"]


@pytest.mark.model("CM-45")
def test_after_a_stop_the_drive_offers_no_more_code(monkeypatch, tmp_path, work):
    """The stop path in the driver: a blocked run turns code actions off for the rest of the task."""
    calls = []

    def blocked(path, sha, cwd, **k):
        calls.append(sha)
        return {"ok": False, "output": "", "stop": True, "reason": "Windows' antivirus (AMSI) blocked the script"}

    monkeypatch.setattr(psgate, "run", blocked)
    monkeypatch.setattr(psgate, "check", lambda code, facts, policy, groups: ([], {"commands": ["Get-Date"]}))
    monkeypatch.setattr(psgate, "facts", lambda path: {})
    steps = [("run_powershell", {"code": "Get-Date"}), ("run_powershell", {"code": "Get-Location"}),
             ("finish", {"answer": "x"})]
    _, f, _ = drive(tmp_path, work, steps, person=lambda q: True)
    assert len(calls) == 1                                       # the second script never ran
    assert "AMSI" in f.prompts[1] and "code actions are off for the rest of this task" in f.prompts[2]


@pytest.mark.model("CM-48")
def test_the_same_powershell_script_runs_once_per_task(monkeypatch, tmp_path, work):
    """Red team 15 (#128): the duplicate guard keys on the script hash for PowerShell too, and the ledger records
    each script before it runs."""
    calls = []
    monkeypatch.setattr(psgate, "run", lambda path, sha, cwd, **k: calls.append(sha) or
                        {"ok": True, "output": "done", "reason": "", "stop": False})
    monkeypatch.setattr(psgate, "check", lambda code, facts, policy, groups: ([], {"commands": ["Get-Date"]}))
    monkeypatch.setattr(psgate, "facts", lambda path: {})
    steps = [("run_powershell", {"code": "Get-Date"}), ("run_powershell", {"code": "Get-Date"}),
             ("finish", {"answer": "x"})]
    _, f, led = drive(tmp_path, work, steps, person=lambda q: True)
    assert len(calls) == 1
    assert "already ran in step" in f.prompts[2]
    scripts = [e["data"] for e in led.read() if e["kind"] == "script"]
    assert len(scripts) == 2 and scripts[0]["sha"] == scripts[1]["sha"]      # both recorded, one ran
