"""#22 skin resolution and config, #23 chat, #24 help examples."""
import pytest

from copuppet import skin as skin_mod
from copuppet.backend import BackendError, Reply
from copuppet.chat import run, safe_text
from copuppet.skin import SkinError, resolve

EXAMPLE = (skin_mod.Path(__file__).resolve().parents[1] / "config.example" / "skin.yaml").read_text(encoding="utf-8")


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(skin_mod, "HOME", tmp_path)
    monkeypatch.setattr(skin_mod, "CONFIG", tmp_path / "config.yaml")
    monkeypatch.setattr(skin_mod, "SKINS", tmp_path / "skins")
    monkeypatch.delenv("COPUPPET_SKIN", raising=False)
    return tmp_path


def make_skin(folder):
    folder.mkdir(parents=True)
    (folder / "skin.yaml").write_text(EXAMPLE, encoding="utf-8")
    return folder


def test_resolution_order(home, monkeypatch):
    only = make_skin(home / "skins" / "m365")
    assert resolve(None) == (only, f"the only skin in {home / 'skins'}")
    other = make_skin(home / "elsewhere")
    skin_mod.write_config({"skin": str(other)})
    assert resolve(None)[0] == other and "default in" in resolve(None)[1]
    monkeypatch.setenv("COPUPPET_SKIN", str(only))
    assert resolve(None) == (only, "COPUPPET_SKIN")
    assert resolve(str(other)) == (other, "--skin")


def test_several_skins_ask_to_choose(home):
    make_skin(home / "skins" / "a")
    make_skin(home / "skins" / "b")
    with pytest.raises(SkinError, match="several skins.*config set skin"):
        resolve(None)


def test_no_skin_says_how_to_start(home):
    with pytest.raises(SkinError, match="init-skin"):
        resolve(None)


def test_config_set_refuses_an_invalid_folder(home, capsys):
    from copuppet.cli import main
    assert main(["config", "set", "skin", str(home / "nope")]) == 2
    good = make_skin(home / "s")
    assert main(["config", "set", "skin", str(good)]) == 0
    assert skin_mod.read_config()["skin"] == str(good.resolve())
    assert main(["config", "show"]) == 0 and str(good.resolve()) in capsys.readouterr().out
    assert main(["config", "unset", "skin"]) == 0 and "skin" not in skin_mod.read_config()


class FakeSession:
    def __init__(self, replies):
        self.replies = replies            # shared with the runner: a new session continues the script
        self.rotations = 0

    def turn(self, prompt):
        item = self.replies.pop(0)
        if isinstance(item, BaseException):
            raise item
        if item == "ROTATE":
            self.rotations += 1
            item = "after rotation"
        return Reply(text=item, backend="fake", complete=True, seconds=0)


class FakeRunner:
    def __init__(self, replies):
        self.skin = type("S", (), {"name": "test"})()
        self.skin_source = "the only skin in X"
        self.replies = replies
        self.sessions = 0

    def session(self, reset=False, brief=""):
        self.sessions += 1
        return FakeSession(self.replies)


def test_chat_loop(capsys):
    runner = FakeRunner(["hello \x1b[31mthere\x1b[0m", "ROTATE", BackendError("two unusable replies"), "fine"])
    lines = iter(["hi", "next", "again", "/new", "ok", "/quit"])
    out = []
    assert run(runner, out=out.append, read=lambda p: next(lines)) == 0
    text = "\n".join(out)
    assert "copilot> hello there" in text and "\x1b" not in text
    assert "moved to a fresh Copilot chat" in text
    assert "two unusable replies" in text and "/new starts a fresh session" in text
    assert runner.sessions == 2 and "copilot> fine" in text


def test_chat_ends_on_eof():
    def eof(prompt):
        raise EOFError
    assert run(FakeRunner([]), out=lambda s: None, read=eof) == 0


def test_safe_text_strips_terminal_controls():
    s = "a\x1b]0;title\x07b‮c\x07d\te\nf"
    assert safe_text(s) == "abcd\te\nf"


def test_every_command_has_examples():
    from copuppet.cli import EXAMPLES
    for name in ("check", "ask", "chat", "drive", "mcp", "calibrate", "init-skin", "config"):
        assert EXAMPLES[name]


def test_chat_explains_files_once_when_asked():
    runner = FakeRunner(["I cannot read local files.", "Sure."])
    lines = iter(["can you read my files?", "and create a file?", "/quit"])
    out = []
    run(runner, out=out.append, read=lambda p: next(lines))
    text = "\n".join(out)
    assert text.count("about files: Copilot cannot see your computer") == 1 and "--allow-edits" in text
    assert "/file PATH gives it a file to read" in out[1]


def test_ctrl_c_mid_answer_drops_the_browser_and_recovers():
    closed = []
    runner = FakeRunner([KeyboardInterrupt(), "fine"])
    runner.close = lambda: closed.append(1)
    lines = iter(["first", "second", "/quit"])
    out = []
    run(runner, out=out.append, read=lambda p: next(lines))
    text = "\n".join(out)
    assert closed and "next message starts a fresh session" in text and "copilot> fine" in text
    assert runner.sessions == 2


def test_backend_close_survives_a_dead_driver(tmp_path):
    from copuppet.backends.edge import EdgeBackend

    class Dead:
        def close(self):
            raise RuntimeError("Target page, context or browser has been closed")

        def stop(self):
            raise RuntimeError("Connection closed while reading from the driver")
    b = EdgeBackend.__new__(EdgeBackend)
    lock = tmp_path / "copuppet.lock"
    import os
    lock.write_text(str(os.getpid()), encoding="utf-8")
    b._ctx, b._pw, b.page, b._lock = Dead(), Dead(), None, lock
    b.close()                                          # must not raise
    assert not lock.exists() and b._ctx is None
