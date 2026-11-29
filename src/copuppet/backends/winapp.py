"""The Windows Copilot app, via Windows UI Automation (pywinauto, "uia" backend). Not implemented yet: the window
and element paths come from the skin, discovered with an inspector in a supervised session first."""
from __future__ import annotations

from ..backend import BackendError, Reply


class WinAppBackend:
    name = "winapp"

    def __init__(self, config: dict):
        self.config = config

    def ready(self) -> list[str]:
        problems = []
        try:
            import pywinauto  # noqa: F401
        except ImportError:
            problems.append('pywinauto is not installed; next: pip install "copuppet[winapp]"')
        problems.append("the winapp backend is not implemented yet (scaffold)")
        return problems

    def ask(self, prompt: str, *, timeout: float = 120.0) -> Reply:
        raise BackendError("the winapp backend is not implemented yet (scaffold)")

    def close(self) -> None:
        pass
