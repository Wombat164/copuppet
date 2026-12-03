"""Updates (#153): a release check that only tells, and `copuppet update`, which the person starts.

The check (red team 18, RT18-7) runs at most once a day, with a generic agent, a short timeout and silent failure;
`update_check: false` in config.yaml turns it off. It never installs anything.

`copuppet update` (RT18-5, RT18-6):
1. finds the newest release on PyPI (or `--to VERSION`), never below MIN_SAFE and never a downgrade unless asked;
2. shows from, to, the wheel's file name, size and sha256 (PyPI's digest), and asks;
3. snapshots copuppet's settings (config, limits, deployment record, install state) under ~/.copuppet/backups;
4. installs exactly that wheel, hash-checked (pip `--require-hashes`, no other packages in that step), then lets
   the installer bring dependencies the new version needs; for an install.ps1 (uv) install, uv installs the pinned
   version;
5. self-tests in a fresh process (`--version` must be the new one, doctor must not be worse than before);
6. on a failed test, installs the previous version again (pinned, never below MIN_SAFE) and restores the snapshot.
After an update, the start-up check (#178) offers the setup steps that are new.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

PYPI = "https://pypi.org/pypi/copuppet/json"
MIN_SAFE = "0.1.7.2"                     # no update or rollback goes below this version (RT18-6)
CHECK_EVERY_S = 24 * 3600
TIMEOUT_S = 4
AGENT = "copuppet-update-check"          # generic: no user, host or PC details (RT18-7)


class UpdateError(RuntimeError):
    """Why an update did not happen, with the next step."""


def vkey(v: str) -> tuple:
    """A sortable key for copuppet's plain numeric versions (0.1.7.2); anything else sorts lowest."""
    try:
        return tuple(int(x) for x in str(v).split("."))
    except ValueError:
        return (-1,)


def _home() -> Path:
    from .skin import HOME
    return HOME


def _get(url: str, timeout: float = TIMEOUT_S) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:            # noqa: S310 - a fixed https URL
        return json.load(r)


# ---------- the check: tells, never installs ----------
def check(*, now: float | None = None, fetch=_get) -> str:
    """The newer version to mention, or ''. At most one network call per day; any failure is silent."""
    from . import __version__
    from .skin import read_config
    if read_config().get("update_check") is False:
        return ""
    state_file = _home() / "update-check.json"
    now = time.time() if now is None else now
    try:
        state = json.loads(state_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {}
    if "at" not in state or abs(now - float(state.get("at", 0))) >= CHECK_EVERY_S:
        try:
            newest = str(fetch(PYPI)["info"]["version"])
        except Exception:                               # noqa: BLE001 - offline, proxy, PyPI down: say nothing
            newest = state.get("newest", "")
        state = {"at": now, "newest": newest}
        try:
            state_file.parent.mkdir(parents=True, exist_ok=True)
            state_file.write_text(json.dumps(state), encoding="utf-8")
        except OSError:
            pass
    newest = str(state.get("newest") or "")
    return newest if vkey(newest) > vkey(__version__) else ""


def notice(newest: str) -> str:
    from . import command
    return (f"copuppet {newest} is available (you have {__import__('copuppet').__version__}). "
            f"To update: {command()} update")


# ---------- the update ----------
def install_kind() -> str:
    """"uv" for an install.ps1 install, "pip" for a pip install, "dev" for a source checkout (not updated)."""
    from .install import INSTALL_ROOT
    here = Path(__file__).resolve()
    if (here.parents[2] / "pyproject.toml").exists() and (here.parents[2] / ".git").exists():
        return "dev"
    try:
        here.relative_to(INSTALL_ROOT.resolve())
        return "uv"
    except ValueError:
        return "pip"


def release(version: str | None = None, fetch=_get) -> dict:
    """{"version", "file", "url", "sha256", "size"} for the wheel of a release on PyPI."""
    data = fetch(PYPI if not version else f"https://pypi.org/pypi/copuppet/{version}/json")
    v = str(data["info"]["version"])
    wheels = [u for u in data.get("urls") or [] if u.get("packagetype") == "bdist_wheel"]
    if not wheels:
        raise UpdateError(f"copuppet {v} has no wheel on PyPI")
    w = wheels[0]
    return {"version": v, "file": w["filename"], "url": w["url"], "sha256": w["digests"]["sha256"],
            "size": int(w.get("size") or 0)}


SNAPSHOT = ("config.yaml", "limits.yaml", "deployment.json", "serve-clients.json")


def snapshot(from_version: str) -> Path:
    home = _home()
    dest = home / "backups" / f"update-from-{from_version}-{time.strftime('%Y%m%d-%H%M%S')}"
    dest.mkdir(parents=True, exist_ok=True)
    for name in SNAPSHOT:
        src = home / name
        if src.is_file():
            shutil.copy2(src, dest / name)
    return dest


def restore(snap: Path) -> None:
    for f in snap.iterdir():
        if f.name in SNAPSHOT:
            shutil.copy2(f, _home() / f.name)


def _extras() -> str:
    import importlib.util
    have = [x for x, mod in (("edge", "playwright"), ("mcp", "mcp"), ("docs", "docx")) if importlib.util.find_spec(mod)]
    return f"[{','.join(have)}]" if have else ""


def install_commands(kind: str, rel: dict) -> list:
    """The commands that install exactly this release (the first one hash-checked for pip)."""
    from .install import INSTALL_ROOT
    v = rel["version"]
    if kind == "uv":
        uv = INSTALL_ROOT / "uv" / "uv.exe"
        return [[str(uv), "tool", "install", "--force", "--python", "3.12", f"copuppet{_extras()}=={v}"]]
    req = _home() / "update-requirement.txt"
    req.parent.mkdir(parents=True, exist_ok=True)
    req.write_text(f"copuppet=={v} --hash=sha256:{rel['sha256']}\n", encoding="utf-8")
    return [[sys.executable, "-m", "pip", "install", "--user", "--no-deps", "--require-hashes", "--force-reinstall",
             "-r", str(req)],
            [sys.executable, "-m", "pip", "install", "--user", f"copuppet{_extras()}=={v}"]]


def self_test(run=subprocess.run) -> tuple:
    """(version, doctor code) from a fresh process, so the new code is what runs."""
    exe = [sys.executable, "-m", "copuppet"]
    v = run([*exe, "--version"], capture_output=True, text=True, timeout=120)
    version = (v.stdout or "").strip().split()[-1] if v.returncode == 0 and v.stdout.strip() else ""
    d = run([*exe, "doctor", "--json"], capture_output=True, text=True, timeout=300)
    try:
        code = int(json.loads(d.stdout or "{}").get("status", 2))
    except ValueError:
        code = 2
    return version, code


def update(*, to: str | None = None, yes: bool = False, allow_downgrade: bool = False, ask=input, out=print,
           fetch=_get, run=subprocess.run) -> int:
    from . import __version__
    kind = install_kind()
    if kind == "dev":
        out("copuppet runs from a source checkout here; update it with git, not with copuppet update.")
        return 1
    try:
        rel = release(to, fetch)
    except UpdateError as e:
        out(f"copuppet: {e}")
        return 1
    except Exception as e:                              # noqa: BLE001 - the network: say why and what to do
        out(f"copuppet: could not reach PyPI ({type(e).__name__}). Next: try again later, or ask IT whether "
            "pypi.org is reachable from this PC.")
        return 1
    v = rel["version"]
    if vkey(v) < vkey(MIN_SAFE):
        out(f"copuppet: {v} is older than {MIN_SAFE}, the oldest version copuppet installs; not installed.")
        return 1
    if vkey(v) == vkey(__version__):
        out(f"copuppet {__version__} is the newest release.")
        return 0
    if vkey(v) < vkey(__version__) and not allow_downgrade:
        out(f"copuppet: {v} is older than the installed {__version__}; to go back on purpose: --allow-downgrade.")
        return 1
    out(f"Update copuppet {__version__} -> {v} ({'install.ps1 install, through uv' if kind == 'uv' else 'pip, for you only'})\n"
        f"  file:   {rel['file']} ({rel['size']:,} bytes)\n  sha256: {rel['sha256']} (from PyPI; the install "
        "checks it)\n  your settings are copied to ~/.copuppet/backups first; a failed self-test goes back to "
        f"{__version__}.")
    if not yes and ask("Update now? [y/N] ").strip().lower() not in ("y", "yes", "j", "ja"):
        out("Not updated.")
        return 1
    _, before = self_test(run)
    snap = snapshot(__version__)
    for cmd in install_commands(kind, rel):
        r = run(cmd, capture_output=True, text=True, timeout=900)
        if r.returncode != 0:
            out(f"copuppet: the install step failed ({(r.stderr or r.stdout or '').strip()[-300:]}); nothing "
                "else was changed.")
            return _roll_back(kind, __version__, snap, out, fetch, run) or 1
    version, after = self_test(run)
    if version != v or after > before:
        out(f"copuppet: the self-test failed after the update (version {version or 'unknown'}, doctor {after} where "
            f"it was {before}); going back to {__version__}.")
        return _roll_back(kind, __version__, snap, out, fetch, run) or 1
    _log({"from": __version__, "to": v, "sha256": rel["sha256"], "kind": kind, "ok": True, "snapshot": str(snap)})
    from . import command
    out(f"Updated to copuppet {v}. Your settings were kept (a copy is in {snap}). The next start offers any new "
        f"setup steps; {command()} doctor checks everything.")
    return 0


def _roll_back(kind, version, snap, out, fetch, run) -> int:
    if vkey(version) < vkey(MIN_SAFE):
        out(f"copuppet: not going back to {version}: it is older than {MIN_SAFE}. Next: copuppet update again.")
        return 1
    try:
        rel = release(version, fetch)
        for cmd in install_commands(kind, rel):
            run(cmd, capture_output=True, text=True, timeout=900)
        restore(snap)
        _log({"to": version, "rolled_back": True, "snapshot": str(snap)})
        out(f"Back on copuppet {version}, with your settings restored.")
    except Exception as e:                              # noqa: BLE001
        out(f"copuppet: going back failed too ({type(e).__name__}). Next: run install.ps1 again, or "
            f'pip install --user "copuppet=={version}".')
    return 1


def _log(entry: dict) -> None:
    try:
        with open(_home() / "updates.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps({"at": time.strftime("%Y-%m-%d %H:%M"), **entry}) + "\n")
    except OSError:
        pass
