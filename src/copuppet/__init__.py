"""copuppet: drive Microsoft Copilot from a deterministic Python harness, as a normal user through its own UI."""
__version__ = "0.1.3.1"


def __getattr__(name):                                  # lazy: importing copuppet stays cheap (no yaml or browser)
    if name in ("Copilot", "Chat", "Answer", "DriveResult", "CopilotError", "ask"):
        from . import api
        return getattr(api, name)
    raise AttributeError(name)


__all__ = ["Copilot", "Chat", "Answer", "DriveResult", "CopilotError", "ask", "__version__"]
