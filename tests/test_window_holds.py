"""A window Windows opened just for copuppet (a Start-menu shortcut) stays open after an error until Enter, so the
error can be read; a terminal someone opened, a clean exit and Ctrl+C close at once (live 2026-12-03, #180)."""
from unittest import mock

from copuppet import cli


def _run(result, own=True):
    waited = []

    def fake_main(argv):
        if isinstance(result, BaseException):
            raise result
        return result

    with mock.patch.object(cli, "main", fake_main):
        rc = cli.run([], own=lambda: own, wait=lambda: waited.append(1))
    return rc, bool(waited)


def test_an_error_in_its_own_window_waits_for_enter():
    assert _run(1) == (1, True)


def test_a_crash_in_its_own_window_waits_for_enter(capsys):
    assert _run(RuntimeError("boom")) == (1, True)
    assert "boom" in capsys.readouterr().err


def test_a_text_exit_is_shown_and_waits(capsys):
    assert _run(SystemExit("Open WebUI is not set up")) == (1, True)
    assert "not set up" in capsys.readouterr().err


def test_a_clean_exit_closes_at_once():
    assert _run(0) == (0, False)
    assert _run(None) == (0, False)
    assert _run(SystemExit(0)) == (0, False)


def test_ctrl_c_closes_at_once():
    assert _run(KeyboardInterrupt()) == (130, False)


def test_a_terminal_someone_opened_never_waits():
    assert _run(2, own=False) == (2, False)


def test_enter_that_never_comes_does_not_hang():
    with mock.patch.object(cli, "main", lambda argv: 1):
        def eof():
            raise EOFError
        assert cli.run([], own=lambda: True, wait=eof) == 1


def test_both_ways_to_start_copuppet_use_the_holding_entry():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    assert 'copuppet = "copuppet.cli:run"' in (root / "pyproject.toml").read_text(encoding="utf-8")
    assert "sys.exit(run())" in (root / "src/copuppet/__main__.py").read_text(encoding="utf-8")


def test_off_windows_there_is_no_own_window():
    with mock.patch.object(cli.sys, "platform", "linux"):
        assert cli.own_console() is False
