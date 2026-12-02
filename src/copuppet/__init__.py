"""copuppet: drive Microsoft Copilot from a deterministic Python harness, as a normal user through its own UI."""
__version__ = "0.1.7.2"


def command() -> str:
    """How a person starts copuppet on this PC, for the next steps we print (#141): `copuppet` when it is on PATH
    (install.ps1, uv, pipx; there is often no `python` then), else `python -m copuppet` (pip --user, where the
    Scripts folder is often not on PATH)."""
    import shutil
    return "copuppet" if shutil.which("copuppet") else "python -m copuppet"


def __getattr__(name):                                  # lazy: importing copuppet stays cheap (no yaml or browser)
    if name in ("Copilot", "Chat", "Answer", "DriveResult", "CopilotError", "ask"):
        from . import api
        return getattr(api, name)
    raise AttributeError(name)


__all__ = ["Answer", "Chat", "Copilot", "CopilotError", "DriveResult", "__version__", "ask", "command"]
