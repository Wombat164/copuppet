"""Tests always run against this working tree's src, never an installed copuppet (a pip --user install would
otherwise shadow it and the suite would test the release, not the change)."""
import sys
from pathlib import Path

SRC = str(Path(__file__).resolve().parents[1] / "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)
for name in [m for m in sys.modules if m == "copuppet" or m.startswith("copuppet.")]:
    del sys.modules[name]


import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _personal_home(tmp_path_factory, monkeypatch):
    """#47: personal rules and memory live in a throwaway folder, never the real ~/.copuppet."""
    import copuppet.rules
    monkeypatch.setattr(copuppet.rules, "HOME", tmp_path_factory.mktemp("personal"))
