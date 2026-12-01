"""The Windows installer, wizard and doctor (#136): checks change nothing, fixes need a yes, per-app keys for serve,
the Chatbox import link, an uninstall that removes only its own things, and install.ps1 itself."""
import base64
import http.client
import json
import os
import subprocess
import threading
import urllib.parse
from pathlib import Path

import pytest

import copuppet.install as I
import copuppet.provider as P
import copuppet.skin
from copuppet.provider import ClientTokens

ROOT = Path(__file__).resolve().parents[1]
windows = pytest.mark.skipif(os.name != "nt", reason="install.ps1 is for Windows (CI runs it on windows-latest)")


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setattr(copuppet.skin, "HOME", home)
    monkeypatch.setattr(copuppet.skin, "CONFIG", home / "config.yaml")
    monkeypatch.setattr(copuppet.skin, "SKINS", home / "skins")
    monkeypatch.setattr(P, "CLIENTS_FILE", home / "serve-clients.json")
    monkeypatch.setattr(I, "STATE", tmp_path / "local" / "install-state.json")
    monkeypatch.setattr(I, "START_MENU", tmp_path / "startmenu" / "copuppet")
    monkeypatch.delenv("COPUPPET_SKIN", raising=False)
    monkeypatch.setattr(ClientTokens.__init__, "__defaults__", (home / "serve-clients.json",))
    return tmp_path


def by_id(rep):
    return {c.id: c for c in rep.checks}


# ---------- doctor ----------
@pytest.mark.model("CM-71")
def test_doctor_reports_what_is_missing_why_and_the_fix_and_changes_nothing(isolated, monkeypatch):
    before = sorted(p for p in isolated.rglob("*"))
    rep = I.diagnose(online=False)
    c = by_id(rep)
    assert c["skin"].state == I.FAIL and "copuppet setup" in c["skin"].fix and c["skin"].why
    assert c["python"].state == I.OK and c["frontend"].detail.startswith("none")
    assert rep.code() == 2 and "Something blocks copuppet" in I.render(rep)
    after = sorted(p for p in isolated.rglob("*") if p.name != ".write-test")
    assert [p for p in after if p not in before] in ([], [isolated / "home"])        # at most the empty home


@pytest.mark.model("CM-71")
def test_doctor_json_has_stable_ids_and_the_exit_code(capsys):
    code = I.doctor(type("A", (), {"json": True, "offline": True})())
    data = json.loads(capsys.readouterr().out)
    ids = [c["id"] for c in data["checks"]]
    assert {"python", "copuppet", "playwright", "edge", "edge-policy", "home", "lock", "skin", "frontend"} <= set(ids)
    assert data["status"] == code and all({"id", "title", "why", "state", "detail", "fix"} <= set(c) for c in data["checks"])


@pytest.mark.model("CM-71")
def test_a_stale_profile_lock_is_reported_and_a_live_one_is_not(isolated):
    lock = isolated / "home" / "edge-profile" / "copuppet.lock"
    lock.parent.mkdir(parents=True)
    lock.write_text("999999 0\n", encoding="utf-8")
    assert by_id(I.diagnose(online=False))["lock"].state == I.WARN
    lock.write_text(f"{os.getpid()} 0\n", encoding="utf-8")
    assert by_id(I.diagnose(online=False))["lock"].state == I.OK


@pytest.mark.model("CM-71")
def test_chatbox_needs_the_app_its_key_and_calibration(isolated, monkeypatch):
    copuppet.skin.write_config({"frontend": "chatbox"})
    monkeypatch.setattr(I, "chatbox_installed", lambda: "")
    c = by_id(I.diagnose(online=False))
    assert c["chatbox"].state == I.FAIL and I.CHATBOX_SITE in c["chatbox"].fix
    assert c["chatbox-token"].state == I.FAIL and c["calibration"].state == I.FAIL
    ClientTokens().register("chatbox")
    monkeypatch.setattr(I, "chatbox_installed", lambda: r"C:\Users\x\AppData\Local\Programs\chatbox")
    c = by_id(I.diagnose(online=False))
    assert c["chatbox"].state == I.OK and c["chatbox-token"].state == I.OK and "chatbox" in c["clients"].detail


# ---------- per-app keys for serve (decision D1) ----------
@pytest.mark.model("CM-72")
def test_an_app_key_is_stable_hashed_and_revocable(isolated):
    t = ClientTokens()
    tok = t.register("chatbox")
    assert tok.startswith("cpc-") and t.matches(tok) == "chatbox" and t.matches("cpc-other") == ""
    assert tok not in (isolated / "home" / "serve-clients.json").read_text(encoding="utf-8")   # only a hash kept
    tok2 = t.register("chatbox")
    assert t.matches(tok) == "" and t.matches(tok2) == "chatbox"                              # a new key replaces
    assert t.revoke("chatbox") and t.matches(tok2) == "" and not t.revoke("chatbox")


@pytest.mark.model("CM-72")
def test_serve_accepts_its_own_token_or_an_app_key_and_nothing_else(isolated):
    from copuppet.fake import FakeBackend
    from copuppet.ledger import Ledger
    from copuppet.serve import LoopbackServer, make_handler
    from copuppet.session import Limits, Session
    lim = Limits(max_prompt_chars=20000, recall_chars=200000, check_every=10 ** 6)
    fb = FakeBackend(["ok"] * 5)
    svc = P.Service(lambda b: Session(fb, Ledger(isolated / "s.jsonl"), limits=lim, oneshot=True, brief=b), lim,
                    acks=P.Acks(isolated / "a.json"))
    key = svc.clients.register("chatbox")
    srv = LoopbackServer(("127.0.0.1", 0), lambda *a: None)
    port = srv.server_address[1]
    srv.RequestHandlerClass = make_handler(svc, "serve-own", port)
    srv.conn_slots = threading.BoundedSemaphore(8)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        def get(tok):
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
            conn.request("GET", "/v1/models", headers={"Host": f"127.0.0.1:{port}", "Authorization": f"Bearer {tok}"})
            return conn.getresponse().status
        assert get("serve-own") == 200 and get(key) == 200 and get("cpc-guess") == 401 and get("") == 401
        svc.clients.revoke("chatbox")
        assert get(key) == 401
    finally:
        srv.shutdown()
        srv.server_close()


@pytest.mark.model("CM-71")
def test_the_chatbox_link_carries_the_provider_and_round_trips():
    link = I.chatbox_link("cpc-secret", port=18470)
    assert link.startswith("chatbox://provider/import?config=")
    raw = urllib.parse.parse_qs(urllib.parse.urlsplit(link).query)["config"][0]
    cfg = json.loads(base64.b64decode(raw))
    assert cfg["type"] == "openai" and cfg["settings"]["apiHost"] == "http://127.0.0.1:18470"
    assert [m["modelId"] for m in cfg["settings"]["models"]] == ["copilot", "copilot-local"]
    assert cfg["settings"]["apiKey"] == "cpc-secret"


# ---------- the wizard ----------
@pytest.mark.model("CM-71")
def test_a_dry_run_changes_nothing(isolated, capsys):
    args = type("A", (), {"dry_run": True, "change": False, "uninstall": False, "revoke": None})()
    rc = I.install(args, ask=lambda q: "y", out=print)
    assert rc == 1 and "dry run" in capsys.readouterr().out
    assert not copuppet.skin.CONFIG.exists() and not I.STATE.exists()


@pytest.mark.model("CM-71")
def test_uninstall_removes_only_its_own_items_inside_its_folder(isolated, monkeypatch):
    I.START_MENU.mkdir(parents=True)
    (I.START_MENU / I.MARKER).write_text("x", encoding="utf-8")
    mine = I.START_MENU / "copuppet.lnk"
    mine.write_text("lnk", encoding="utf-8")
    outside = isolated / "elsewhere.lnk"
    outside.write_text("keep", encoding="utf-8")
    ClientTokens().register("chatbox")
    I._remember("shortcut", str(mine))
    I._remember("shortcut", str(outside))                 # an edited state file must not reach outside
    I._remember("client", "chatbox")
    said = []
    assert I.uninstall(ask=lambda q: "y", out=said.append) == 0
    assert not mine.exists() and outside.exists() and not I.START_MENU.exists()
    assert ClientTokens().names() == {} and not I.STATE.exists()
    assert any("left alone" in s for s in said)


# ---------- install.ps1 ----------
@pytest.mark.model("CM-71")
def test_install_ps1_is_ascii_and_pins_uv_by_hash():
    text = (ROOT / "install.ps1").read_bytes()
    assert all(b < 128 for b in text), "install.ps1 must be ASCII only (PowerShell 5.1 reads it as ANSI)"
    s = text.decode()
    assert s.count("Sha256 = ") == 2 and "Get-FileHash -Algorithm SHA256" in s
    for bad in ("iex", "Invoke-Expression", "Set-ExecutionPolicy", "RunOnce", "CurrentVersion\\Run", "schtasks",
                "Register-ScheduledTask"):
        assert bad.lower() not in s.lower(), bad


@windows
def test_install_ps1_parses_and_its_self_test_runs():
    ps = str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" /
             "powershell.exe")
    script = str(ROOT / "install.ps1")
    parse = ("$e = $null; [void][System.Management.Automation.Language.Parser]::ParseFile($env:CP_SCRIPT, "
             "[ref]$null, [ref]$e); $e.Count")
    out = subprocess.run([ps, "-NoProfile", "-NonInteractive", "-Command", parse], capture_output=True, text=True,
                         env=dict(os.environ, CP_SCRIPT=script), timeout=120, check=False)
    assert out.stdout.strip() == "0", out.stdout + out.stderr
    out = subprocess.run([ps, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", script,
                          "-SelfTest"], capture_output=True, text=True, timeout=120, check=False)
    assert out.returncode == 0 and "self-test: language FullLanguage" in out.stdout, out.stdout + out.stderr


@pytest.mark.model("CM-71")
def test_install_ps1_installs_the_version_of_this_package():
    import re

    from copuppet import __version__
    m = re.search(r'\[string\]\$Version = "([0-9.]+)"', (ROOT / "install.ps1").read_text(encoding="ascii"))
    assert m and m.group(1) == __version__, "bump install.ps1's $Version with the package (RELEASING.md)"


# ---------- found in the Windows Sandbox run of v0.1.6 (#141) ----------
@pytest.mark.model("CM-71")
def test_next_steps_name_the_command_that_works_here(monkeypatch):
    import shutil

    import copuppet
    monkeypatch.setattr(shutil, "which", lambda name: r"C:\x\copuppet.exe" if name == "copuppet" else None)
    assert copuppet.command() == "copuppet"
    text = I._next_steps("app")
    assert "python -m" not in text and "copuppet app" in text and "new terminal" in text
    monkeypatch.setattr(shutil, "which", lambda name: None)
    assert copuppet.command() == "python -m copuppet" and "python -m copuppet doctor" in I._next_steps("none")


@pytest.mark.model("CM-71")
def test_the_lock_check_says_free_or_in_use(isolated):
    assert by_id(I.diagnose(online=False))["lock"].detail == "free"
    lock = isolated / "home" / "edge-profile" / "copuppet.lock"
    lock.parent.mkdir(parents=True)
    lock.write_text(f"{os.getpid()} 0\n", encoding="utf-8")
    assert by_id(I.diagnose(online=False))["lock"].detail == "in use by a running copuppet"


@pytest.mark.model("CM-71")
def test_uninstall_points_to_the_removal_that_fits_the_install(isolated, monkeypatch):
    import sys
    monkeypatch.setattr(I, "INSTALL_ROOT", isolated / "local")
    monkeypatch.setattr(sys, "executable", str(isolated / "local" / "tools" / "copuppet" / "Scripts" / "python.exe"))
    assert "install.ps1 -Uninstall" in I.removal_hint() and "uv tool" not in I.removal_hint()
    monkeypatch.setenv("COPUPPET_INSTALL_PS1", "uninstall")
    assert "install.ps1 -Uninstall" not in I.removal_hint()
    monkeypatch.delenv("COPUPPET_INSTALL_PS1")
    monkeypatch.setattr(sys, "executable", str(isolated / "venv" / "python.exe"))
    assert "pip uninstall copuppet" in I.removal_hint()


@pytest.mark.model("CM-71")
def test_install_ps1_uses_current_uv_settings_and_finds_its_own_bin():
    s = (ROOT / "install.ps1").read_text(encoding="ascii")
    assert "UV_SYSTEM_CERTS" in s and "UV_NATIVE_TLS =" not in s
    assert '$env:PATH = "$Bin;$env:PATH"' in s
    assert "[switch]$Uninstall" in s and "Remove-Item -Recurse" not in s and 'rmdir /s /q' in s


@windows
def test_install_ps1_uninstall_removes_its_folders_and_never_follows_a_link(tmp_path):
    ps = str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" /
             "powershell.exe")
    local = tmp_path / "local app data"                    # a user name with a space
    root = local / "copuppet"
    for d in ("bin", "tools", "python", "cache", "uv"):
        (root / d).mkdir(parents=True)
        (root / d / "f.txt").write_text("x", encoding="utf-8")
    (root / "install.log").write_text("log", encoding="utf-8")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("keep", encoding="utf-8")
    subprocess.run(["cmd", "/c", "mklink", "/J", str(root / "python" / "link"), str(outside)], check=True,
                   capture_output=True)
    out = subprocess.run([ps, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
                          str(ROOT / "install.ps1"), "-Uninstall", "-Yes"], capture_output=True, text=True,
                         env=dict(os.environ, LOCALAPPDATA=str(local)), timeout=120, check=False)
    assert out.returncode == 0, out.stdout + out.stderr
    assert not root.exists() and (outside / "keep.txt").read_text(encoding="utf-8") == "keep"
    assert "copuppet is removed" in out.stdout


@pytest.mark.model("CM-71")
def test_install_ps1_uninstall_needs_no_stdin_and_no_uv(isolated):
    s = (ROOT / "install.ps1").read_text(encoding="ascii")
    block = s[s.index("if ($Uninstall) {"):s.index("New-Item -ItemType Directory -Force $Root")]
    assert "install --uninstall --yes" in block and '"y" |' not in block      # the sandbox run lost a piped answer
    assert "tool uninstall" not in block and "Get-Process" in block and 'ErrorActionPreference = "Continue"' in block
    I.START_MENU.mkdir(parents=True)
    (I.START_MENU / I.MARKER).write_text("x", encoding="utf-8")
    (I.START_MENU / "copuppet.lnk").write_text("lnk", encoding="utf-8")
    I._remember("shortcut", str(I.START_MENU / "copuppet.lnk"))
    args = type("A", (), {"uninstall": True, "yes": True, "revoke": None, "dry_run": False, "change": False})()
    assert I.install(args, ask=lambda q: pytest.fail("asked"), out=lambda s: None) == 0 and not I.START_MENU.exists()
