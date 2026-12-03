"""`copuppet install` (the wizard) and `copuppet doctor` (the report), Windows first (#136).

Decided 2026-12-01 (installer red team 17, decide loop):
- Re-running repairs: every check looks before it acts; a fix runs only after the person's yes; `doctor` never
  changes anything (`--json` for IT, stable check ids, exit code 0 fine / 1 warnings / 2 problems).
- Front ends offered: the copuppet app (recommended), Open WebUI (installed and locked down by the wizard, #180,
  CM-96), Chatbox, none (terminal and MCP). opencode stays a recipe.
- A GUI app gets its own stable token (ClientTokens), listed and revocable; serve's own token still rotates.
- Calibration only when serve is needed (Chatbox).
- User scope only: no admin, no services, no autostart, no policy changes. What the wizard creates is listed in a
  state file; `--uninstall` removes only those, and only under copuppet's own folders.
- Downloads: none happen without being shown first. Chatbox has no verifiable pinned download, so the wizard opens
  its official site and waits; it never fetches the installer itself.
"""
from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
import urllib.parse
import urllib.request
import webbrowser
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import __version__, command

OK, WARN, FAIL = "ok", "warning", "problem"
INSTALL_ROOT = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "copuppet"   # install.ps1
STATE = INSTALL_ROOT / "install-state.json"
START_MENU = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming") / "Microsoft" / "Windows" / \
    "Start Menu" / "Programs" / "copuppet"
MARKER = ".copuppet-created"
FRONT_ENDS = {          # the golden path first (operator, 2026-12-03): a window, copuppet's own app
    "app": "The copuppet app (recommended): a small window (Edge, nothing to install) to chat and let Copilot work "
           "on a folder, with your OK for every change.",
    "openwebui": "Open WebUI: a full chat website on this PC only; copuppet installs it (about 2.7 GB) and locks "
                 "it down. Files you attach there still need your OK in copuppet.",
    "chatbox": "Chatbox: a chat app you install yourself from chatboxai.app; copuppet connects it to Copilot.",
    "none": "Terminal only (for advanced users): copuppet chat, ask and drive in the terminal, or an MCP client.",
}
CHATBOX_SITE = "https://chatboxai.app/"
EDGE_POLICY_KEYS = ("RemoteDebuggingAllowed", "BrowserSignin", "URLBlocklist", "DeveloperToolsAvailability")


@dataclass
class Check:
    id: str
    title: str
    why: str
    state: str = OK
    detail: str = ""
    fix: str = ""                      # what install would do, in one sentence ("" when nothing to fix)


@dataclass
class Report:
    version: str = __version__
    checks: list = field(default_factory=list)

    def add(self, c: Check) -> Check:
        self.checks.append(c)
        return c

    def code(self) -> int:
        states = {c.state for c in self.checks}
        return 2 if FAIL in states else 1 if WARN in states else 0


# ---------- checks (read only) ----------
def _alive(pid: int) -> bool:
    from .app.server import _alive as alive
    return alive(pid)


def edge_policies() -> dict:
    """Edge policies set by the organisation (HKLM, HKCU) that matter for driving Copilot."""
    out = {}
    if sys.platform != "win32":
        return out
    import winreg
    for hive, label in ((winreg.HKEY_LOCAL_MACHINE, "machine"), (winreg.HKEY_CURRENT_USER, "user")):
        try:
            key = winreg.OpenKey(hive, r"Software\Policies\Microsoft\Edge")
        except OSError:
            continue
        with key:
            for name in EDGE_POLICY_KEYS:
                try:
                    out[name] = (winreg.QueryValueEx(key, name)[0], label)
                except OSError:
                    pass
            try:
                sub = winreg.OpenKey(key, "URLBlocklist")
                with sub:
                    i, items = 0, []
                    while True:
                        try:
                            items.append(str(winreg.EnumValue(sub, i)[1]))
                        except OSError:
                            break
                        i += 1
                    if items:
                        out["URLBlocklist"] = (items, label)
            except OSError:
                pass
    return out


def chatbox_installed() -> str:
    """Chatbox's install folder when Windows lists it for this person, else ""."""
    if sys.platform != "win32":
        return ""
    import winreg
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            root = winreg.OpenKey(hive, r"Software\Microsoft\Windows\CurrentVersion\Uninstall")
        except OSError:
            continue
        with root:
            i = 0
            while True:
                try:
                    name = winreg.EnumKey(root, i)
                except OSError:
                    break
                i += 1
                try:
                    with winreg.OpenKey(root, name) as k:
                        display = str(winreg.QueryValueEx(k, "DisplayName")[0])
                        if display.lower().startswith("chatbox"):
                            try:
                                return str(winreg.QueryValueEx(k, "InstallLocation")[0]) or display
                            except OSError:
                                return display
                except OSError:
                    continue
    return ""


def latest_version(timeout: float = 4) -> str:
    try:
        with urllib.request.urlopen("https://pypi.org/pypi/copuppet/json", timeout=timeout) as r:
            return str(json.load(r)["info"]["version"])
    except Exception:  # noqa: BLE001 - offline or blocked: not a problem, just unknown
        return ""


def diagnose(*, online: bool = True) -> Report:
    from .provider import ClientTokens, known_limits
    from .skin import HOME, SkinError, read_config, resolve
    rep = Report()
    v = sys.version_info
    rep.add(Check("python", "Python", "copuppet runs on Python 3.10 or newer.",
                  OK if v >= (3, 10) else FAIL, f"{v.major}.{v.minor}.{v.micro} at {sys.executable}",
                  "" if v >= (3, 10) else "install Python 3.10+ (install.ps1 does this with uv)"))
    c = rep.add(Check("copuppet", "copuppet version", "Newer releases carry fixes; copuppet never updates itself "
                      "without you.", detail=__version__))
    if online:
        from .update import vkey
        newest = latest_version()
        if newest and vkey(newest) > vkey(__version__):
            c.state, c.detail = WARN, f"{__version__} installed, {newest} available"
            c.fix = f"{command()} update (it checks the file, keeps your settings and goes back if a test fails)"
    try:
        import playwright  # noqa: F401
        rep.add(Check("playwright", "Playwright", "It lets copuppet drive Edge.", detail="installed"))
    except ImportError:
        rep.add(Check("playwright", "Playwright", "It lets copuppet drive Edge.", FAIL, "not installed",
                      'pip install --user "copuppet[edge]"'))
    from .app.launch import find_edge
    edge = find_edge()
    rep.add(Check("edge", "Microsoft Edge", "Copilot runs in Edge; copuppet needs no other browser.",
                  OK if edge else FAIL, edge or "not found", "" if edge else "install Microsoft Edge"))
    pol = edge_policies()
    problems = []
    if pol.get("RemoteDebuggingAllowed", (1,))[0] == 0:
        problems.append("RemoteDebuggingAllowed=0 (automation of Edge is blocked)")
    blocked = [u for u in (pol.get("URLBlocklist", ([], ""))[0] or []) if "copilot" in u.lower() or u == "*"]
    if blocked:
        problems.append("URLBlocklist blocks " + ", ".join(blocked[:3]))
    notes = [f"{k}={v[0]} ({v[1]})" for k, v in pol.items() if k in ("BrowserSignin", "DeveloperToolsAvailability")]
    rep.add(Check("edge-policy", "Edge policies", "Your organisation can block automation or Copilot in Edge.",
                  FAIL if problems else WARN if notes else OK,
                  "; ".join(problems + notes) or "no relevant policies",
                  "ask IT: copuppet needs Edge automation and Copilot allowed" if problems else ""))
    writable = True
    try:
        HOME.mkdir(parents=True, exist_ok=True)
        probe = HOME / ".write-test"
        probe.write_text("x", encoding="utf-8")
        probe.unlink()
    except OSError:
        writable = False
    rep.add(Check("home", "copuppet folder", "Settings, ledgers and the Edge profile live here.",
                  OK if writable else FAIL, str(HOME), "" if writable else "make the folder writable"))
    lock = HOME / "edge-profile" / "copuppet.lock"
    stale = False
    if lock.exists():
        try:
            pid = int(lock.read_text(encoding="utf-8").split()[0])
            stale = not _alive(pid)
        except (OSError, ValueError, IndexError):
            stale = True
    rep.add(Check("lock", "Edge profile lock", "Only one copuppet may drive Copilot at a time.",
                  WARN if stale else OK,
                  "a lock left by a process that ended" if stale else
                  ("in use by a running copuppet" if lock.exists() else "free"),
                  "remove the stale lock" if stale else ""))
    try:
        path, _ = resolve(None)
        if not (path / "skin.yaml").is_file():
            raise FileNotFoundError(path)
        rep.add(Check("skin", "Skin", "A skin tells copuppet where Copilot's controls are.", detail=str(path)))
        rep.add(web_check(path))
    except (SkinError, FileNotFoundError, OSError):
        rep.add(Check("skin", "Skin", "A skin tells copuppet where Copilot's controls are.", FAIL,
                      "none set up", "run the guided setup (copuppet setup): sign in once, a few yes/no questions"))
    front = (read_config().get("frontend") or "none")
    rep.add(Check("frontend", "Front end", "How you use copuppet.", detail=f"{front}: {FRONT_ENDS.get(front, '?')}"))
    if front == "chatbox":
        where = chatbox_installed()
        rep.add(Check("chatbox", "Chatbox", "The chat app you chose.", OK if where else FAIL, where or "not installed",
                      "" if where else f"install it from {CHATBOX_SITE}, then run copuppet install again"))
        names = ClientTokens().names()
        rep.add(Check("chatbox-token", "Chatbox key", "Chatbox needs its own key for copuppet serve.",
                      OK if "chatbox" in names else FAIL, f"created {names['chatbox']}" if "chatbox" in names
                      else "missing", "" if "chatbox" in names else "create the key and import it into Chatbox"))
        try:
            skin_name = resolve(None)[0].name
            calibrated = known_limits(skin_name) is not None
        except (SkinError, FileNotFoundError, OSError):
            calibrated = False
        rep.add(Check("calibration", "Calibration", "serve needs Copilot's measured limits (three short runs).",
                      OK if calibrated else FAIL, "measured" if calibrated else "not yet",
                      "" if calibrated else "run copuppet calibrate (it repeats until done, a few minutes per run)"))
    clients = ClientTokens().names()
    if clients:
        rep.add(Check("clients", "App keys for serve", "Each app that talks to serve has its own key.",
                      detail=", ".join(f"{k} ({v})" for k, v in clients.items())))
    document_checks(rep)
    from .deployment import status as deployment_status
    kind, state, todo = deployment_status()
    rep.add(Check("deployment", "Setup record", "What copuppet install has set up, so a new version can offer only "
                  "its new steps.", OK if kind == "ok" else WARN,
                  {"ok": f"set up with copuppet {(state or {}).get('version', '?')}; nothing pending",
                   "missing": "copuppet install has not finished on this PC yet",
                   "pending": "new setup steps: " + ", ".join(s for s, _ in todo)}[kind],
                  "" if kind == "ok" else f"run {command()} install"))
    return rep


# ---------- documents (#151 S8, CM-87): read only; the probes run in the contained worker on built-in samples ----------
DOC_SAMPLES = {"docx": {"blocks": [{"type": "paragraph", "text": "copuppet doctor"}]},
               "xlsx": {"sheets": [{"name": "Doctor", "rows": [["copuppet doctor", 1]]}]},
               "pptx": {"slides": [{"title": "copuppet doctor"}]},
               "pdf": {"blocks": [{"type": "paragraph", "text": "copuppet doctor"}]}}
DOCS_PIP = 'pip install --user "copuppet[docs]" (install.ps1 installs it)'


def probe_documents() -> dict:
    """{fmt: {"read": problem or "", "write": problem or ""}}: a sample built and read back in the real contained
    worker; "missing" when the libraries are not installed. Cached for the process (doctor runs once)."""
    if _PROBE:
        return _PROBE
    import base64
    import json

    from . import __version__, docgate, docwrite
    for fmt, sample in DOC_SAMPLES.items():
        res = {"read": "missing" if docgate.available(fmt) else "",
               "write": "missing" if docgate.available(fmt, "write") else ""}
        if not res["write"]:
            try:
                spec, _ = docwrite.prepare(fmt, sample)
                data = base64.b64decode(docgate.run("write", fmt, json.dumps(spec).encode(), {"version": __version__},
                                                    name="the doctor sample")["file"])
                if not res["read"]:
                    back = docgate.run("read", fmt, data, {"inventory": True}, name="the doctor sample")
                    if "copuppet doctor" not in " ".join(str(p.get("text", "")) for p in back.get("passages") or []):
                        res["read"] = "the sample did not read back"
            except docgate.DocError as e:
                res["write"] = str(e)[:160]
        _PROBE[fmt] = res
    return _PROBE


_PROBE: dict = {}


def office_checks(rep: Report) -> None:
    """CM-87 (S10): read only; nothing starts Office."""
    from . import office
    apps = office.installed()
    rep.add(Check("office", "Microsoft Office", "With Office, copuppet can make PDFs with Office's own layout and "
                  "recalculate workbooks (switch office automation on).", OK,
                  ", ".join(office.NAMES[a] for a in ("word", "excel", "powerpoint") if a in apps) if apps else
                  "not installed: Office automation is off (a supported state; the built-in writers still work)"))
    if apps:
        mode = office.language_mode()
        rep.add(Check("office-ps", "PowerShell for Office", "Office is started through PowerShell; a PC that limits "
                      "PowerShell blocks it.", OK if mode == "FullLanguage" else WARN,
                      f"PowerShell runs in {mode or 'an unknown'} mode",
                      "" if mode == "FullLanguage" else
                      "this PC limits PowerShell, so Office automation is not available; the built-in writers work"))


def document_checks(rep: Report) -> None:
    import importlib.metadata as md
    import os

    from . import docwrite
    from .skills import HERE, discover
    probe = probe_documents()
    installed = [f for f, r in probe.items() if r["read"] != "missing"]
    if not installed:
        rep.add(Check("docs-libs", "Documents", "Copilot can read and make PDF, Word, Excel and PowerPoint files.",
                      detail=f"not installed: documents are off (a supported state). To add them: {DOCS_PIP}"))
    else:
        parts, bad = [], []
        for fmt, r in probe.items():
            can = [x for x in ("read", "write") if not r[x]]
            parts.append(f"{fmt} {' and '.join(can) or 'not available'}")
            bad += [f"{fmt} {x}: {r[x]}" for x in ("read", "write") if r[x] and r[x] != "missing"]
            if r["write"] == "missing" and r["read"] != "missing":
                bad.append(f"{fmt} write needs a library that is not installed")
        working = any(not r["read"] or not r["write"] for r in probe.values())
        rep.add(Check("docs-libs", "Documents", "Copilot can read and make PDF, Word, Excel and PowerPoint files.",
                      OK if not bad else WARN if working else FAIL, "; ".join(parts),
                      ("; ".join(bad)[:400] + f". Next: {DOCS_PIP}, or show this to IT") if bad else ""))
        contained = not any("could not start the document reader" in str(r["write"]) for r in probe.values())
        rep.add(Check("docs-contain", "Document containment",
                      "Files are opened in a separate Python with a job object, no network and no writes outside its "
                      "folder (Python-level guards; an operating-system boundary follows, #172).",
                      OK if contained else FAIL, "documents are parsed in the contained worker" if contained else
                      "the contained worker could not start, so document actions are off",
                      "" if contained else "ask IT: copuppet needs to start python.exe in a job object"))
        try:
            reviewed = json.loads((HERE / "reviewed-versions.json").read_text(encoding="utf-8"))["reviewed"]
        except (OSError, ValueError, KeyError):
            reviewed = {}
        diff = []
        for dist, want in reviewed.items():
            try:
                have = md.version(dist)
            except md.PackageNotFoundError:
                continue
            if have != want:
                diff.append(f"{dist} {have} installed, {want} reviewed")
        rep.add(Check("docs-versions", "Document library versions",
                      "copuppet reviewed these library versions for safety; others usually work.",
                      WARN if diff else OK, "; ".join(diff) if diff else "as reviewed",
                      f"to match the reviewed versions: {DOCS_PIP.split(' (')[0].replace('pip install', 'pip install -U')}"
                      if diff else ""))
    from .skin import HOME
    places = {"copuppet's folder": HOME, "Downloads": Path(os.path.expanduser("~")) / "Downloads"}
    can = {k: docwrite.can_mark(v) for k, v in places.items() if v.exists()}
    no = [k for k, ok in can.items() if not ok]
    rep.add(Check("docs-motw", "Internet mark on produced files",
                  "Files copuppet produces are marked as from the internet, so Office opens them in Protected View.",
                  WARN if no else OK, ("cannot be marked in: " + ", ".join(no)) if no else
                  "files can be marked here",
                  "files written there open without Protected View; the approval says so each time" if no else ""))
    office_checks(rep)
    d = discover()
    rep.add(Check("skills", "Guides", "Instructions copuppet gives Copilot for each kind of file.",
                  OK if d.manifest_ok else FAIL,
                  ", ".join(s.name for s in d.skills) if d.manifest_ok else "; ".join(d.notices[:2]),
                  "" if d.manifest_ok else "reinstall copuppet: its guide files differ from the released ones"))


def render(rep: Report) -> str:
    mark = {OK: "ok     ", WARN: "check  ", FAIL: "PROBLEM"}
    lines = [f"copuppet {rep.version}: doctor"]
    for c in rep.checks:
        lines.append(f"  {mark[c.state]} {c.title}: {c.detail}")
        if c.state != OK:
            lines.append(f"          why: {c.why}")
            if c.fix:
                lines.append(f"          fix: {c.fix}")
    lines.append({0: "Everything looks fine.", 1: "Works, with warnings.",
                  2: "Something blocks copuppet; see the fixes above (copuppet install applies them with your OK)."}
                 [rep.code()])
    return "\n".join(lines)


def doctor(args) -> int:
    rep = diagnose(online=not getattr(args, "offline", False))
    if getattr(args, "json", False):
        print(json.dumps({"version": rep.version, "status": rep.code(), "checks": [asdict(c) for c in rep.checks]},
                         indent=1))
    else:
        print(render(rep))
    return rep.code()


# ---------- state (what the wizard created) ----------
def _load_state() -> dict:
    try:
        data = json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"created": []}
    return data if isinstance(data, dict) and isinstance(data.get("created"), list) else {"created": []}


def _remember(kind: str, value: str) -> None:
    data = _load_state()
    item = {"kind": kind, "value": value}
    if item not in data["created"]:
        data["created"].append(item)
    data["version"] = __version__
    STATE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    tmp.replace(STATE)


def _inside(path: Path, root: Path) -> bool:
    """RT17-12: only a real path under the root (no links on the way) may be removed."""
    try:
        real = path.resolve(strict=True)
    except OSError:
        return False
    if path.is_symlink() or any(p.is_symlink() for p in path.parents if p != p.parent):
        return False
    return root.resolve() in real.parents


def shortcut(name: str, target: str, arguments: str, description: str) -> Path:
    """A Start-menu shortcut in copuppet's own folder (user scope); no autostart."""
    START_MENU.mkdir(parents=True, exist_ok=True)
    (START_MENU / MARKER).write_text("created by copuppet install\n", encoding="utf-8")
    lnk = START_MENU / f"{name}.lnk"
    ps = ("$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:CP_LNK); $s.TargetPath = $env:CP_TARGET; "
          "$s.Arguments = $env:CP_ARGS; $s.Description = $env:CP_DESC; $s.Save()")
    env = dict(os.environ, CP_LNK=str(lnk), CP_TARGET=target, CP_ARGS=arguments, CP_DESC=description)
    subprocess.run([_powershell(), "-NoProfile", "-NonInteractive", "-Command", ps], env=env, check=True,
                   capture_output=True, timeout=60)
    _remember("shortcut", str(lnk))
    return lnk


def _powershell() -> str:
    root = os.environ.get("SystemRoot", r"C:\Windows")
    return str(Path(root) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe")


def _pythonw() -> str:
    w = Path(sys.executable).with_name("pythonw.exe")
    return str(w if w.exists() else sys.executable)


def chatbox_link(token: str, port: int = 18470) -> str:
    """Chatbox's provider import deep link (Chatbox 1.15.1+): an OpenAI-compatible provider pointing at serve."""
    config = {"id": "copuppet", "name": "Copilot (copuppet)", "type": "openai",
              "iconUrl": "", "urls": {"website": "https://github.com/Wombat164/copuppet"},
              "settings": {"apiHost": f"http://127.0.0.1:{port}", "apiPath": "/v1/chat/completions",
                           "apiKey": token, "models": [{"modelId": "copilot", "nickname": "Copilot", "type": "chat"},
                                                       {"modelId": "copilot-local", "nickname": "Titles (local)",
                                                        "type": "chat"}]}}
    blob = base64.b64encode(json.dumps(config, separators=(",", ":")).encode()).decode()
    return "chatbox://provider/import?config=" + urllib.parse.quote(blob, safe="")


# ---------- the wizard ----------
def install(args, *, ask=input, out=print) -> int:
    from .provider import ClientTokens
    from .skin import read_config, write_config

    def yes(question: str, default: bool = True) -> bool:
        a = ask(f"{question} [{'Y/n' if default else 'y/N'}] ").strip().lower()
        return default if not a else a in ("y", "yes")

    if getattr(args, "uninstall", False):
        return uninstall(ask=(lambda q: "y") if getattr(args, "yes", False) else ask, out=out)
    if getattr(args, "revoke", None):
        ok = ClientTokens().revoke(args.revoke)
        out(f"the key for {args.revoke} was {'removed' if ok else 'not found'}")
        return 0 if ok else 1
    dry = getattr(args, "dry_run", False)
    out(f"copuppet {__version__}: setup. copuppet drives Microsoft Copilot through its own web page, in your user "
        "account only (no admin, nothing runs at startup). This wizard checks what is needed and asks before it "
        "changes anything; run it again any time to repair." + (" (dry run: nothing is changed)" if dry else ""))
    rep = diagnose()
    out(render(rep))
    by = {c.id: c for c in rep.checks}
    if by["python"].state == FAIL or by["edge"].state == FAIL or by["edge-policy"].state == FAIL:
        out("copuppet cannot work on this PC until the problems above are solved; the fix lines say what is needed.")
        return 2
    if by["lock"].state == WARN and not dry and yes("Remove the stale Edge profile lock?"):
        from .skin import HOME
        (HOME / "edge-profile" / "copuppet.lock").unlink(missing_ok=True)
    if by["skin"].state == FAIL:
        out("Next: the guided setup opens Copilot in a visible Edge window; you sign in once and answer a few yes/no "
            "questions so copuppet knows the page.")
        if dry or not yes("Start the guided setup now?"):
            out(f"Later: {command()} setup")
            return 1
        from .setup import main as setup_main
        if setup_main([]) != 0:
            out(f"The guided setup did not finish; run {command()} install again to continue.")
            return 1
    if "web-detection" in by and by["web-detection"].state == WARN and not dry:
        from .skin import resolve
        skin_dir = resolve(None)[0]
        if yes("Let copuppet recognise answers Copilot built from the web (adds one line to your skin)?"):
            out("Added." if add_web_citation(skin_dir) else
                f"Your skin was not written by setup; add this line under its selectors yourself: "
                f"web_citation: \"{WEB_CITATION_HINT}\"")
    cfg = read_config()
    current = cfg.get("frontend")
    if not current or getattr(args, "change", False) or "frontend" in (getattr(args, "pending", None) or []):
        out("How do you want to use copuppet?" + (f" (now: {current}; Enter keeps it)" if current else ""))
        keys = list(FRONT_ENDS)
        for i, k in enumerate(keys, 1):
            out(f"  {i}. {FRONT_ENDS[k]}")
        default = str(keys.index(current) + 1) if current in keys else "1"
        pick = ask(f"Choose 1-{len(keys)} [{default}]: ").strip() or default
        choice = keys[int(pick) - 1] if pick.isdigit() and 1 <= int(pick) <= len(keys) else "app"
        if not dry:
            cfg["frontend"] = choice
            write_config(cfg)
        current = choice
    if current == "app" and not dry:
        lnk = START_MENU / "copuppet.lnk"
        if not lnk.exists() and yes("Add copuppet to your Start menu (a shortcut, nothing runs at startup)?"):
            shortcut("copuppet", _pythonw(), "-m copuppet app", "Chat with Copilot through copuppet")
            out(f"Start menu: copuppet ({lnk})")
    if current == "chatbox":
        rc = _setup_chatbox(dry=dry, yes=yes, ask=ask, out=out)
        if rc:
            return rc
    if current == "openwebui":
        rc = _setup_openwebui(dry=dry, yes=yes, ask=ask, out=out)
        if rc == 3:                                   # it could not be installed: the app instead (CM-96)
            if not dry and yes("Use the copuppet app instead?"):
                current = "app"
                cfg["frontend"] = "app"
                write_config(cfg)
            else:
                return 1
        elif rc:
            return rc
    if not dry:                                       # #178: what setup has done, at which step versions
        from .deployment import write as write_deployment
        write_deployment(current)
    out("")
    out(_next_steps(current))
    return 0


def _calibrated_or_ask(*, dry, yes, out, who: str) -> bool:
    from .provider import known_limits
    from .skin import resolve
    try:
        if known_limits(resolve(None)[0].name) is not None:
            return True
    except Exception:  # noqa: BLE001
        pass
    out(f"{who} talks to copuppet serve, which needs Copilot's limits: one short calibration run (about 6 to 10 "
        "paced prompts); the limits are used from the first run.")
    if dry or not yes("Calibrate now?"):
        out(f"Later: {command()} calibrate")
        return False
    subprocess.run([sys.executable, "-m", "copuppet", "calibrate"], check=False)
    return True


def _setup_openwebui(*, dry, yes, ask, out, getpass=None) -> int:
    """#180 (CM-96): install Open WebUI pinned and hash-checked, lock it down, create the one account, add
    copuppet's document filter, add a Start-menu entry. 3 means it could not be installed (offer the app)."""
    from . import openwebui as owui
    if not owui.installed():
        problem = owui.install_problem()
        if problem:
            out(f"Open WebUI cannot be installed here: {problem}.")
            return 3
        out(f"Open WebUI {owui.VERSION} is not installed. copuppet installs it into its own folder "
            f"({owui.DIR}), {owui.SIZE_NOTE} from pypi.org through your proxy, every package checked against the "
            "hash copuppet ships. Nothing is installed for other users and nothing runs at startup.")
        if dry or not yes(f"Download and install Open WebUI now ({owui.SIZE_NOTE})?", default=False):
            out(f"Later: {command()} install --change")
            return 1
        _remember("folder", str(owui.DIR))
        if owui.install(out=out) != 0 or not owui.installed():
            out("Open WebUI could not be installed (the lines above say why; a blocked program or a proxy are the "
                "usual causes).")
            return 3
    if not _calibrated_or_ask(dry=dry, yes=yes, out=out, who="Open WebUI"):
        return 1
    if dry:
        return 0
    if not (owui.DIR / "data" / "webui.db").is_file():
        import getpass as _gp
        gp = getpass or _gp.getpass
        out("Open WebUI asks you to sign in, even on this PC: others on your network cannot use it, and nobody "
            "else gets an account (sign-up is off). Choose your sign-in now; copuppet does not keep the password.")
        email = ask("Your sign-in (an e-mail address; it stays on this PC): ").strip()
        pw = gp("Password: ")
        if not email or len(pw) < 8 or gp("Password again: ") != pw:
            out(f"Not set up: the passwords differ or are shorter than 8 characters. Run {command()} install again.")
            return 1
        from .provider import ClientTokens
        _remember("client", "openwebui")
        out("Starting Open WebUI for the first time (a few minutes)...")
        proc = owui.start(ClientTokens().register("openwebui"), admin=(email, pw, "You"))
        try:
            if not owui.wait_up(proc):
                out(f"Open WebUI did not start; its log is {owui.DIR / 'openwebui.log'}.")
                return 3
            owui.install_filter(email, pw)
            out("Added copuppet's document filter: files you attach in Open WebUI are shown to you in copuppet "
                "first.")
        except (OSError, KeyError, ValueError) as e:
            out(f"copuppet's document filter could not be added ({type(e).__name__}); attached files will not be "
                f"sent. Run {command()} install again to retry.")
        finally:
            del pw
            proc.terminate()
            try:
                proc.wait(timeout=30)
            except Exception:  # noqa: BLE001
                proc.kill()
    lnk = START_MENU / "copuppet (Open WebUI).lnk"
    if not lnk.exists() and yes("Add 'copuppet (Open WebUI)' to your Start menu? It starts Open WebUI with "
                                "copuppet and opens your browser."):
        shortcut("copuppet (Open WebUI)", sys.executable, "-m copuppet openwebui",
                 "Copilot in Open WebUI, through copuppet: keep this window open while you chat")
    return 0


def _setup_chatbox(*, dry, yes, ask, out) -> int:
    from .provider import ClientTokens, known_limits
    from .skin import resolve
    if not chatbox_installed():
        out(f"Chatbox is not installed. Its official site is {CHATBOX_SITE}; download the Windows installer there "
            "and run it (it installs for you only). copuppet does not download it for you: Chatbox publishes no "
            "checksum copuppet could verify.")
        if dry:
            return 1
        if yes("Open chatboxai.app in your browser now?"):
            webbrowser.open(CHATBOX_SITE)
        ask("Press Enter when Chatbox is installed (or Ctrl+C to stop; run this again later) ")
        if not chatbox_installed():
            out(f"Chatbox is still not listed as installed; run {command()} install again once it is.")
            return 1
    try:
        calibrated = known_limits(resolve(None)[0].name) is not None
    except Exception:  # noqa: BLE001
        calibrated = False
    if not calibrated:
        out("Chatbox talks to copuppet serve, which needs Copilot's measured limits: up to three calibration runs "
            "of at most 30 paced Copilot prompts, a few minutes each.")
        if dry or not yes("Calibrate now?"):
            out(f"Later: {command()} calibrate")
            return 1
        subprocess.run([sys.executable, "-m", "copuppet", "calibrate"], check=False)   # repeats until adopted
    if dry:
        return 0
    tokens = ClientTokens()
    if "chatbox" not in tokens.names() or yes("Create a new key for Chatbox (the old one stops working)?",
                                               default=False):
        token = tokens.register("chatbox")
        _remember("client", "chatbox")
        out("Chatbox will now ask you to import the provider 'Copilot (copuppet)'; accept it. The key is passed "
            "directly to Chatbox and is not shown here.")
        os.startfile(chatbox_link(token)) if sys.platform == "win32" else webbrowser.open(chatbox_link(token))
    lnk = START_MENU / "copuppet serve (for Chatbox).lnk"
    if not lnk.exists() and yes("Add 'copuppet serve (for Chatbox)' to your Start menu? Chatbox needs it running."):
        shortcut("copuppet serve (for Chatbox)", sys.executable, "-m copuppet serve",
                 "Copilot for Chatbox: keep this window open while you chat")
    return 0


def _next_steps(front: str) -> str:
    pm = command()
    new = " (in a new terminal, so it finds copuppet)" if pm == "copuppet" else ""
    common = (f"Also{new}: {pm} ask \"your question\" for one answer in the terminal, and "
              f"{pm} doctor to check everything again. Documents: in {pm} chat, /attach PATH gives Copilot a PDF, "
              "Word, Excel or PowerPoint file after you see its exact text.")
    if front == "app":
        return (f"Ready. Start 'copuppet' from the Start menu (or: {pm} app). You can chat with Copilot, "
                "or pick a folder and let it work there; every change asks your OK first. " + common)
    if front == "openwebui":
        return ("Ready. Start 'copuppet (Open WebUI)' from the Start menu (or: " + pm + " openwebui), keep its "
                "window open, and sign in in the browser. Titles are made on your PC, not by Copilot. " + common)
    if front == "chatbox":
        return ("Ready. Start 'copuppet serve (for Chatbox)' from the Start menu, keep its window open, then pick the "
                "model 'Copilot' in Chatbox. Chatbox's titles are made on your PC, not by Copilot. " + common)
    return "Ready. " + common


def uninstall(*, ask=input, out=print) -> int:
    """Removes only what the wizard recorded, only under copuppet's own folders; never Chatbox or your files."""
    from .provider import ClientTokens
    items = _load_state()["created"]
    if not items:
        out("The wizard created nothing on this PC (no state file).")
        return 0
    out("copuppet install created:")
    for it in items:
        out(f"  {it['kind']}: {it['value']}")
    if ask("Remove these? [y/N] ").strip().lower() not in ("y", "yes"):
        return 1
    for it in items:
        if it["kind"] == "shortcut":
            p = Path(it["value"])
            if _inside(p, START_MENU) and (START_MENU / MARKER).exists():
                p.unlink(missing_ok=True)
            else:
                out(f"  left alone (outside copuppet's folder or changed): {p}")
        elif it["kind"] == "client":
            ClientTokens().revoke(it["value"])
        elif it["kind"] == "folder":                   # #180: Open WebUI, its Python packages and its chats
            import shutil

            from .openwebui import DIR as OWUI
            p = Path(it["value"])
            if p == OWUI and p.is_dir() and not p.is_symlink():
                shutil.rmtree(p, ignore_errors=True)
            else:
                out(f"  left alone (not copuppet's Open WebUI folder): {p}")
    if START_MENU.exists() and [x.name for x in START_MENU.iterdir()] == [MARKER]:
        (START_MENU / MARKER).unlink()
        START_MENU.rmdir()
    STATE.unlink(missing_ok=True)
    out("Removed. " + removal_hint())
    return 0


WEB_CITATION_HINT = "[data-testid='lastChatMessage'] [aria-label^='Citation:']"
SETUP_HEAD = "# Written by `copuppet setup`."


def web_check(skin_dir: Path) -> Check:
    """#132: without web_citation, answers built from a web search are not recognised, so they are neither named nor
    kept apart from private data (CM-68, CM-69)."""
    import yaml
    why = ("copuppet recognises answers Copilot built from a web search, names their sources and keeps them apart "
           "from private data.")
    try:
        data = yaml.safe_load((skin_dir / "skin.yaml").read_text(encoding="utf-8")) or {}
        sel = ((data.get("backends") or {}).get("edge") or {}).get("selectors") or {}
    except (OSError, yaml.YAMLError, AttributeError):
        sel = {}
    if sel.get("web_citation"):
        return Check("web-detection", "Web answers", why, detail="recognised (web_citation in the skin)")
    return Check("web-detection", "Web answers", why, WARN, "not recognised: the skin has no web_citation",
                 f"{command()} install adds it, or add to the skin's selectors: web_citation: \"{WEB_CITATION_HINT}\"")


def add_web_citation(skin_dir: Path) -> bool:
    """Adds the citation hint to a skin written by setup (comments elsewhere would be lost, so only those)."""
    import yaml
    f = skin_dir / "skin.yaml"
    text = f.read_text(encoding="utf-8")
    if not text.startswith(SETUP_HEAD):
        return False
    head = "".join(line for line in text.splitlines(keepends=True) if line.startswith("#"))
    data = yaml.safe_load(text)
    data["backends"]["edge"].setdefault("selectors", {})["web_citation"] = WEB_CITATION_HINT
    tmp = f.with_name(f.name + ".tmp")
    tmp.write_text(head + yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    tmp.replace(f)
    return True


def removal_hint() -> str:
    """How copuppet itself goes away, for the way it was installed (#141)."""
    if os.environ.get("COPUPPET_INSTALL_PS1") == "uninstall":
        return "install.ps1 now removes copuppet itself."
    if INSTALL_ROOT.resolve() in Path(sys.executable).resolve().parents:     # a hint only: no strict checks
        how = (f"copuppet itself, its Python and uv stay in {INSTALL_ROOT}; to remove them, run install.ps1 -Uninstall "
               "(from the release page if you no longer have it).")
    else:
        how = "copuppet itself stays installed: python -m pip uninstall copuppet removes it."
    return how + " Chatbox, if you installed it, is removed in Windows Settings > Apps."


def main_install(args) -> int:
    return install(args)


def main_doctor(args) -> int:
    return doctor(args)

