"""#151 S0: the plumbing the document skills build on - one containment module for every child process, the
write-document effect, and paging a document counted as progress."""
import json
import re
from pathlib import Path

import copuppet.codegate as codegate
import copuppet.contained as contained
from copuppet.driver import _paths
from copuppet.protocol import EFFECTS

ROOT = Path(__file__).resolve().parents[1]


def test_every_contained_process_uses_one_module():
    assert codegate.contain is contained.contain and codegate.close is contained.close
    ps = (ROOT / "src/copuppet/psgate.py").read_text(encoding="utf-8")
    assert "from .contained import" in ps and "from .codegate import _close" not in ps
    assert callable(contained.posix_limits(10, 128))


def test_the_write_document_effect_exists():
    assert "write-document" in EFFECTS


def test_reading_the_next_part_of_a_document_is_progress_not_a_loop():
    a = _paths(json.dumps({"path": "r.pdf", "part": 1}))
    b = _paths(json.dumps({"path": "r.pdf", "part": 2}))
    c = _paths(json.dumps({"path": "r.pdf", "select": "pages 1-5"}))
    assert len({a, b, c}) == 3
    assert _paths(json.dumps({"path": "a.md", "max_lines": 5})) == _paths(json.dumps({"path": "a.md"}))


def test_the_docs_extra_names_the_reviewed_libraries_and_not_markitdown():
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")       # no tomllib on Python 3.10
    docs = re.search(r"^docs = \[(.*?)\]", text, re.S | re.M).group(1)
    names = set(re.findall(r'"([A-Za-z0-9_.-]+)[<>=]', docs))
    assert names == {"pypdf", "python-docx", "python-pptx", "openpyxl", "defusedxml", "lxml", "typst"}
    assert "markitdown" not in docs                                     # red team 18: its tree fetches and is large
