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


def test_a_reply_node_replaced_while_reading_is_read_again_not_fatal():
    """Live on a managed PC: the reply node was re-rendered between count() and inner_text(); Playwright waited
    30 s for the gone node and its TimeoutError ended calibrate with a traceback."""
    import pytest
    pw = pytest.importorskip("playwright.sync_api")

    class Node:
        def __init__(self, text):
            self.text = text

        def inner_text(self, timeout=None):
            assert timeout and timeout <= 2000                    # never Playwright's 30 s default
            if self.text is None:
                raise pw.TimeoutError("Locator.inner_text: Timeout 2000ms exceeded.")
            return self.text

    class Fresh:
        def __init__(self, text):
            self.node = Node(text)

        def count(self):
            return 2                                              # counted two blocks; one is already merged away

        @property
        def last(self):
            return self.node

        def nth(self, i):
            raise AssertionError("nth(count - 1) can name a node that is gone; read .last")

    b = EdgeBackend.__new__(EdgeBackend)
    assert b._newest_text(Fresh(None)) == ""
    assert b._newest_text(Fresh("  Hello\n")) == "Hello"


def test_a_browser_error_in_a_turn_becomes_a_backend_error_with_a_next_step():
    import pytest
    pw = pytest.importorskip("playwright.sync_api")
    from copuppet.backend import BackendError
    b = EdgeBackend.__new__(EdgeBackend)

    def boom(*a, **kw):
        raise pw.TimeoutError("Locator.inner_text: Timeout 30000ms exceeded.\nCall log: ...")
    b._turn = boom
    with pytest.raises(BackendError) as e:
        b.send(object(), "hi")
    assert "did not respond as expected (Locator.inner_text: Timeout 30000ms exceeded.)" in str(e.value)
    assert "next: run the command again" in str(e.value) and "Call log" not in str(e.value)
