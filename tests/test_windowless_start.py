"""Live #138 (2026-12-04): the Start-menu 'copuppet' shortcut runs pythonw, which gives no stdin, stdout or
stderr; copuppet crashed on the first isatty() and nothing appeared. Such a start now gets real streams (output to
a log) and shows an error in a message box."""
import io
import sys
from unittest import mock

from copuppet import cli


def test_a_windowless_start_gets_streams_and_a_log(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "stdin", None)
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)
    log = cli.windowless_streams(tmp_path / "logs" / "window.log")
    try:
        assert log == tmp_path / "logs" / "window.log"
        assert sys.stdin.isatty() is False and sys.stdin.read() == ""
        print("hello from a windowless start", file=sys.stderr)
        sys.stderr.flush()
        assert "hello from a windowless start" in log.read_text(encoding="utf-8")
    finally:
        sys.stderr.close()
        sys.stdin.close()


def test_a_console_start_keeps_its_streams(tmp_path):
    assert cli.windowless_streams(tmp_path / "x.log") is None
    assert not (tmp_path / "x.log").exists()


def test_a_windowless_error_is_shown_in_a_message_box(tmp_path):
    shown, waited = [], []
    with mock.patch.object(cli, "main", lambda argv: 1):
        rc = cli.run([], own=lambda: True, wait=lambda: waited.append(1),
                     streams=lambda: tmp_path / "window.log", notify=shown.append)
    assert rc == 1 and waited == []                       # no console to wait in
    assert len(shown) == 1 and "window.log" in shown[0] and "app" in shown[0]


def test_a_windowless_clean_exit_shows_nothing(tmp_path):
    shown = []
    with mock.patch.object(cli, "main", lambda argv: 0):
        assert cli.run([], streams=lambda: tmp_path / "w.log", notify=shown.append) == 0
    assert shown == []


def test_main_survives_a_windowless_start(monkeypatch, tmp_path):
    """The crash itself: main's terminal check with pythonw's streams."""
    monkeypatch.setattr(sys, "stdin", None)
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)
    cli.windowless_streams(tmp_path / "w.log")
    try:
        assert cli.main(["init-skin", str(tmp_path / "skin")]) in (0, None)
    finally:
        sys.stderr.close()
        sys.stdin.close()
