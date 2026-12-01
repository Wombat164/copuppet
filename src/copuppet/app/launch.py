"""Start the app: the local server, then Edge in app mode with a fresh profile per launch (CM-55, CM-58)."""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path


def find_edge() -> str:
    """The installed Microsoft Edge (per machine or per user), or "" when none is found."""
    roots = [os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
             os.environ.get("ProgramFiles", r"C:\Program Files"), os.environ.get("LOCALAPPDATA", "")]
    for root in roots:
        p = Path(root) / "Microsoft" / "Edge" / "Application" / "msedge.exe"
        if root and p.is_file():
            return str(p)
    return shutil.which("msedge") or shutil.which("microsoft-edge") or ""


def edge_args(edge: str, url: str, profile: Path) -> list[str]:
    """A separate Edge with its own throwaway profile (so it never hands off to the person's running Edge, AP-4)."""
    return [edge, f"--app={url}", f"--user-data-dir={profile}", "--no-first-run", "--no-default-browser-check",
            "--disable-sync", "--hide-crash-restore-bubble", "--window-size=1100,820"]


def main(runner, *, out=print, port: int = 0) -> int:
    from ..skin import HOME
    from .server import App, serve, user_lock, watchdog
    lock = user_lock(HOME)
    if lock is None:
        out("copuppet app: it is already open for you; switch to its window (one app per person, CM-58)")
        return 2
    profile = Path(tempfile.mkdtemp(prefix="copuppet-app-"))
    proc = None
    app = App(runner, port=port, ledger=runner.ledger("app"), out=out)
    srv = serve(app)
    try:
        url = f"http://127.0.0.1:{app.port}/#c={app.code}"
        edge = find_edge()
        threading.Thread(target=watchdog, args=(app, srv), daemon=True).start()
        if edge:
            proc = subprocess.Popen(edge_args(edge, url, profile), stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL)
            out("copuppet app: the window is opening (close it to stop copuppet)")
        else:
            out("copuppet app: Microsoft Edge was not found; open this address in a browser within 30 seconds "
                f"(it works once): {url}")
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        app.close()
        srv.server_close()
        if proc is not None and proc.poll() is None:            # CM-55: the server kills its Edge on exit
            proc.terminate()
            try:
                proc.wait(10)
            except subprocess.TimeoutExpired:
                proc.kill()
        shutil.rmtree(profile, ignore_errors=True)               # the throwaway profile goes with the window
        try:
            app.worker.submit(runner.close).result(timeout=30)
        except Exception:  # noqa: BLE001 - best effort on the way out
            pass
        try:
            lock.unlink()
        except OSError:
            pass
    return 0
