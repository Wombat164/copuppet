"""#45 and #31: copuppet's own folder is hidden from Copilot; the session brief (and goal) is redacted."""
import pytest

from copuppet.fake import FakeBackend
from copuppet.ledger import Ledger
from copuppet.policy import Policy, PolicyError
from copuppet.session import Limits, Session

from test_md_read_edit import acker


def test_dot_copuppet_is_denied_and_unlisted(tmp_path):
    (tmp_path / ".copuppet").mkdir()
    (tmp_path / ".copuppet" / "MEMORY.md").write_text("secret memory", encoding="utf-8")
    with pytest.raises(PolicyError, match="path-denied"):
        Policy(tmp_path).resolve(".copuppet/MEMORY.md")


def test_a_root_containing_copuppet_home_is_refused(monkeypatch, tmp_path):
    from pathlib import Path
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path / "user"))
    (tmp_path / "user" / ".copuppet").mkdir(parents=True)
    with pytest.raises(PolicyError, match="root-home"):
        Policy(tmp_path / "user")
    with pytest.raises(PolicyError, match="root-home"):
        Policy(tmp_path / "user" / ".copuppet")
    Policy(tmp_path / "user" / "Documents")                     # a narrower folder is fine


def test_the_session_brief_is_redacted(tmp_path):
    fb = FakeBackend([acker([])] * 5)
    s = Session(fb, Ledger(tmp_path / "l.jsonl"), limits=Limits(check_every=99),
                brief=lambda: "Goal: use API_TOKEN=abcdef123456 to log in")
    s.turn("go")
    assert "abcdef123456" not in fb.sent[0][1] and "[REDACTED" in fb.sent[0][1]
