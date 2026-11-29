"""Backends, one per Copilot surface. Each is imported lazily, so the optional dependency of one (Playwright,
pywinauto) is never needed to use another."""
from __future__ import annotations

from ..backend import Backend, BackendError
from ..skin import Skin


def make(name: str, skin: Skin) -> Backend:
    if name == "edge":
        from .edge import EdgeBackend
        return EdgeBackend(skin.backend("edge"))
    if name == "winapp":
        from .winapp import WinAppBackend
        return WinAppBackend(skin.backend("winapp"))
    if name == "relay":
        from ..relay import RelayBackend
        return RelayBackend(skin.backends.get("relay", {}))
    raise BackendError(f"unknown backend '{name}'; known: edge, winapp, relay")
