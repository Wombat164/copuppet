"""Copilot in Microsoft Edge, via Playwright on the installed Edge (channel "msedge") with a persistent profile,
so the user signs in once, themselves, and no browser is downloaded. Not implemented yet: the selectors come from
the skin, and they are discovered in a supervised session first."""
from __future__ import annotations

from ..backend import BackendError, Reply


class EdgeBackend:
    name = "edge"

    def __init__(self, config: dict):
        self.config = config

    def ready(self) -> list[str]:
        problems = []
        try:
            import playwright  # noqa: F401
        except ImportError:
            problems.append('Playwright is not installed; next: pip install "copuppet[edge]"')
        problems.append("the edge backend is not implemented yet (scaffold)")
        return problems

    def ask(self, prompt: str, *, timeout: float = 120.0) -> Reply:
        raise BackendError("the edge backend is not implemented yet (scaffold)")

    def close(self) -> None:
        pass
