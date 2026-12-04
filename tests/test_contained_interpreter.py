"""Live #138 (2026-12-04): installed with uv, sys.executable is a launcher that starts the real Python as a child,
which the one-process job refuses; contained workers start the base interpreter instead."""
import sys
from pathlib import Path

from copuppet import contained


def test_a_venv_launcher_is_replaced_by_the_base_interpreter(monkeypatch, tmp_path):
    base = tmp_path / "python.exe"
    base.write_bytes(b"")
    monkeypatch.setattr(sys, "executable", str(tmp_path / "venv" / "Scripts" / "python.exe"))
    monkeypatch.setattr(sys, "_base_executable", str(base), raising=False)
    assert contained.interpreter() == str(base)


def test_outside_a_venv_it_is_sys_executable(monkeypatch):
    monkeypatch.setattr(sys, "_base_executable", sys.executable, raising=False)
    assert contained.interpreter() == sys.executable


def test_a_missing_base_falls_back(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "_base_executable", str(tmp_path / "gone.exe"), raising=False)
    assert contained.interpreter() == sys.executable


def test_every_contained_worker_starts_the_base_interpreter():
    src = Path(contained.__file__).parent
    for name in ("docgate.py", "codegate.py"):
        text = (src / name).read_text(encoding="utf-8")
        assert "Popen([interpreter()," in text and "Popen([sys.executable" not in text, name
