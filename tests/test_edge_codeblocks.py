"""Issue #1: the code-block read-back must agree across reads and with the reply's own text."""
from copuppet.backends import edge as edge_mod
from copuppet.backends.edge import EdgeBackend

GOOD = '{"nonce":"2725f329","step_id":"s2","action":"read_file","args":{"path":"README.md"}}'
REPLY_TEXT = "JSON\n" + GOOD


def backend_with_reads(reads, monkeypatch):
    b = EdgeBackend.__new__(EdgeBackend)              # no browser: only the read-back logic is under test
    b.notes = []
    seq = list(reads)
    b._code_blocks = lambda reply: seq.pop(0) if len(seq) > 1 else seq[0]
    monkeypatch.setattr(edge_mod.time, "sleep", lambda s: None)
    return b


def test_a_transient_extra_line_is_read_again(monkeypatch):
    b = backend_with_reads([[GOOD + "\n" + GOOD[:20]], [GOOD], [GOOD]], monkeypatch)
    assert b._stable_code_blocks(object(), REPLY_TEXT) == [GOOD] and b.notes == []


def test_a_lasting_difference_is_noted_not_patched(monkeypatch):
    bad = GOOD + "\nextra"
    b = backend_with_reads([[bad]], monkeypatch)
    assert b._stable_code_blocks(object(), REPLY_TEXT) == [bad]
    assert any("issue #1" in n for n in b.notes)


def test_multiline_blocks_match_with_collapsed_whitespace(monkeypatch):
    block = '{\n  "a": 1,\n  "b": [1, 2]\n}'
    b = backend_with_reads([[block]], monkeypatch)
    assert b._stable_code_blocks(object(), "JSON\n{\n  \"a\": 1,\n  \"b\": [1, 2]\n}\nCopy") == [block]
    assert b.notes == []
