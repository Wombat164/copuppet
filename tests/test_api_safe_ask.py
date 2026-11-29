"""#26 ask on the safe path (ledger, redaction, P6); #25 the Python facade."""
import pytest

import copuppet
from copuppet import runner as runner_mod
from copuppet.backend import Reply
from copuppet.fake import FakeBackend

from test_md_read_edit import acker


@pytest.fixture
def fake(tmp_path, monkeypatch):
    seen = []
    state = {"script": [acker(seen)] * 50}
    monkeypatch.setattr(runner_mod, "RUNS", tmp_path / "runs")
    monkeypatch.setattr(runner_mod, "load", lambda skin: type("S", (), {"backends": {"edge": {}}, "name": "t",
                                                                          "path": tmp_path})())
    monkeypatch.setattr(runner_mod, "resolve", lambda skin: (tmp_path, "test"))
    monkeypatch.setattr(runner_mod, "make", lambda name, skin: FakeBackend(state["script"]))
    return seen, state, tmp_path


def test_module_ask_is_one_turn_without_a_brief(fake):
    seen, _, tmp = fake
    a = copuppet.ask("Name one colour. My token: API_TOKEN=abcdef123456")
    assert a == "the answer" and isinstance(a, str) and a.reply.bound
    assert len(seen) == 1 and "abcdef123456" not in seen[0]            # one turn, redacted
    assert list((tmp / "runs").glob("*-ask.jsonl"))                     # a ledger was written


def test_unusable_replies_raise_instead_of_returning_text(fake):
    _, state, _ = fake
    bad = Reply(text="half an ans", backend="fake", complete=False, seconds=0)
    state["script"] = [bad] * 6
    with pytest.raises(copuppet.CopilotError, match="unusable"):
        copuppet.ask("anything")


def test_facade_chat_and_files(fake, tmp_path):
    seen, _, _ = fake
    (tmp_path / "n.md").write_text("# Notes\nthe backup moved to Wednesday\n", encoding="utf-8")
    with copuppet.Copilot() as cp:
        assert "test" in cp.skin
        chat = cp.chat(brief="You help.")
        assert chat.file(str(tmp_path / "n.md")) == 1
        assert chat.say("when is the backup?") == "the answer" and chat.switched == 0
        assert cp.ask("q", files=[str(tmp_path / "n.md")]) == "the answer"


def test_cli_ask_prints_no_text_for_an_unusable_reply(fake, capsys):
    from copuppet.cli import main
    _, state, _ = fake
    state["script"] = [Reply(text="partial", backend="fake", complete=False, seconds=0)] * 6
    assert main(["ask", "x", "--skin", "s"]) == 2
    out = capsys.readouterr()
    assert "partial" not in out.out and "unusable" in out.err
