"""What setup has been done on this PC, and what a new version adds (#178).

`~/.copuppet/deployment.json` is written at the end of every finished `copuppet install`, whether or not it changed
anything: the copuppet version, the chosen front end, and each setup step with the version of that step. A new
copuppet raises a step's version when the step changed (for example the front-end question in 0.1.8, when the
golden path became a window); a start-up check then offers only those steps, with the reason, and never runs
anything without a person at a terminal. A pip install that never met the wizard is noticed the same way.
"""
from __future__ import annotations

import json
import os

SCHEMA = 1
STEPS = {"skin": 1, "frontend": 2, "shortcut": 1, "documents": 1}
WHY = {
    "skin": "copuppet needs to know Copilot's page (the guided setup, once)",
    "frontend": "copuppet now recommends a window (the copuppet app) for everyday use; you can keep your choice",
    "shortcut": "a Start-menu entry for the window you use",
    "documents": "copuppet can read and make PDF, Word, Excel and PowerPoint files; setup checks their libraries",
}


def path():
    from .skin import HOME
    return HOME / "deployment.json"


def read() -> dict | None:
    try:
        data = json.loads(path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and isinstance(data.get("steps"), dict) else None


def write(frontend: str, steps: dict | None = None, *, postponed: str = "") -> None:
    """Atomic: temp file, fsync, replace."""
    from . import __version__
    p = path()
    p.parent.mkdir(parents=True, exist_ok=True)
    data = {"schema": SCHEMA, "version": __version__, "frontend": frontend,
            "steps": dict(STEPS if steps is None else steps)}
    if postponed:
        data["postponed"] = postponed
    tmp = p.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, p)


def pending(state: dict | None) -> list:
    """[(step, why)] for steps never done or done at an older step version."""
    done = (state or {}).get("steps") or {}
    out = []
    for step, version in STEPS.items():
        try:
            have = int(done.get(step, 0))
        except (TypeError, ValueError):
            have = 0
        if have < version:
            out.append((step, WHY[step]))
    return out


def status() -> tuple:
    """("missing" | "pending" | "ok", state, pending steps)."""
    state = read()
    if state is None:
        return "missing", None, pending(None)
    todo = pending(state)
    return ("pending" if todo else "ok"), state, todo


def gate(*, interactive: bool, ask=input, out=print, err=None) -> int | None:
    """Before a command: offer setup when it is missing or has new steps. Returns None to go on, or an exit code.
    Without a person at a terminal nothing is asked or run; a pending step is one line on stderr."""
    from . import __version__, command
    kind, state, todo = status()
    if kind == "ok":
        return None
    if (state or {}).get("postponed") == __version__:
        return None                                    # the person said "later" for this version
    if not interactive:
        if kind == "pending" and err is not None:
            err(f"copuppet: setup has new steps for {__version__} ({', '.join(s for s, _ in todo)}); run "
                f"{command()} install when you are at the PC")
        return None
    from .skin import SkinError, read_config, resolve
    try:
        resolve(None)
        has_skin = True
    except (SkinError, OSError):
        has_skin = False
    if kind == "missing" and not has_skin:
        out("copuppet is not set up on this PC yet: it needs to learn Copilot's page once and to know how you want "
            "to use it (a window is recommended).")
    elif kind == "missing":
        out(f"copuppet {__version__} keeps a record of its setup, and this PC has none yet. Setup would now:")
        for step, why in todo:
            out(f"  - {step}: {why}")
    else:
        out(f"copuppet {__version__} has new setup steps since {state.get('version', 'an earlier version')}:")
        for step, why in todo:
            out(f"  - {step}: {why}")
    answer = ask("Run setup now? [Y/n] ").strip().lower()
    if answer and answer not in ("y", "yes", "j", "ja"):
        frontend = (state or {}).get("frontend") or read_config().get("frontend") or ""
        write(frontend, (state or {}).get("steps") or ({"skin": STEPS["skin"]} if has_skin else {}),
              postponed=__version__)
        out(f"Later: {command()} install (you will not be asked again for {__version__}).")
        return None
    from argparse import Namespace

    from .install import install
    rc = install(Namespace(uninstall=False, revoke=None, dry_run=False, change=False,
                           pending=[s for s, _ in todo]), ask=ask, out=out)
    return None if rc == 0 else rc
