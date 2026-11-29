"""#27 account proof and host pin; #19 Copilot surfaces without a temporary chat."""
import pytest

from copuppet import runner as runner_mod
from copuppet.backend import BackendError
from copuppet.backends import edge as edge_mod
from copuppet.backends.edge import EdgeBackend
from copuppet.fake import FakeBackend
from copuppet.ledger import Ledger
from copuppet.session import Limits, Session

from test_md_read_edit import acker


class El:
    def __init__(self, label="", text=""):
        self.label, self.text = label, text

    def get_attribute(self, name):
        return self.label

    def inner_text(self):
        return self.text


def edge_with(monkeypatch, element, account_text="", hosts=(), host="copilot.example"):
    b = EdgeBackend.__new__(EdgeBackend)
    b.sel = {"signed_in": "#me"}
    b.notes, b.account_text, b.allowed_hosts, b.pinned_host = [], account_text, list(hosts), ""
    b.page = type("P", (), {"locator": lambda self, s: s})()
    monkeypatch.setattr(edge_mod, "first_visible", lambda loc: element)
    b._host = lambda: host
    return b


def test_presence_alone_when_no_account_text(monkeypatch):
    assert edge_with(monkeypatch, El("Any work account")).\
        _signed_in() is True


def test_account_text_must_match_and_is_never_recorded(monkeypatch):
    ok = edge_with(monkeypatch, El("Jane Doe, Contoso, Work account"), account_text="contoso")
    assert ok._signed_in() is True
    other = edge_with(monkeypatch, El("Jane Doe, Fabrikam, Work account"), account_text="contoso")
    assert other._signed_in() is False
    assert other.notes and "contoso" not in " ".join(other.notes).lower()          # the expected text stays local
    assert edge_with(monkeypatch, None, account_text="contoso")._signed_in() is False


def test_host_pin_without_a_list_pins_the_first_host(monkeypatch):
    b = edge_with(monkeypatch, El())
    b._check_host()
    b._host = lambda: "evil.example"
    with pytest.raises(BackendError, match="moved from copilot.example to evil.example"):
        b._check_host()


def test_host_list_allows_subdomains_only_of_listed_hosts(monkeypatch):
    b = edge_with(monkeypatch, El(), hosts=["cloud.microsoft"], host="copilot.cloud.microsoft")
    b._check_host()
    b._host = lambda: "cloud.microsoft.evil.example"
    with pytest.raises(BackendError, match="not on the skin's hosts"):
        b._check_host()


def test_kept_chats_need_the_opt_in(monkeypatch, tmp_path):
    from copuppet.runner import RunConfig, Runner
    monkeypatch.setattr(runner_mod, "RUNS", tmp_path / "runs")
    skin = type("S", (), {"backends": {"edge": {"temporary": "unavailable"}}, "name": "t", "path": tmp_path})()
    monkeypatch.setattr(runner_mod, "load", lambda s: skin)
    monkeypatch.setattr(runner_mod, "resolve", lambda s: (tmp_path, "test"))
    with pytest.raises(BackendError, match="allow-kept-chats"):
        Runner(RunConfig()).temporary()
    assert Runner(RunConfig(allow_kept_chats=True)).temporary() is False


def test_a_kept_chat_session_opens_non_temporary_and_records_it(tmp_path):
    fb = FakeBackend([acker([])] * 5)
    fb.temporary = False                                       # a surface that cannot prove a temporary chat
    led = Ledger(tmp_path / "l.jsonl")
    s = Session(fb, led, limits=Limits(check_every=99), temporary=False)
    assert s.turn("hello") .text == "the answer"
    assert next(e for e in led.read() if e["kind"] == "chat")["data"]["temporary"] is False
