"""#151 S8 (CM-87): doctor reports, read only and with stable ids, whether each format works in the contained worker,
the reviewed versions, whether produced files can be marked, and the guides; a missing extra is a supported state
with a next step."""
import importlib.metadata as md

import pytest

import copuppet.install as I
from copuppet import docgate
from test_install import by_id, isolated  # noqa: F401  (the autouse fixture isolates copuppet's folders)


@pytest.mark.model("CM-87")
def test_document_checks_have_stable_ids_and_the_probe_runs_in_the_worker(monkeypatch):
    pytest.importorskip("docx")
    runs = []
    real = docgate.run
    monkeypatch.setattr(docgate, "run", lambda *a, **k: runs.append(a[:2]) or real(*a, **k))
    monkeypatch.setattr(I, "_PROBE", {})
    c = by_id(I.diagnose(online=False))
    for cid in ("docs-libs", "docs-contain", "docs-versions", "docs-motw", "skills"):
        assert cid in c, cid
    assert ("write", "docx") in runs and ("read", "docx") in runs        # a real round trip in the worker
    assert "docx read and write" in c["docs-libs"].detail
    assert c["skills"].state == I.OK and "docx" in c["skills"].detail


@pytest.mark.model("CM-87")
def test_a_missing_extra_is_a_supported_state_with_the_next_step(monkeypatch):
    monkeypatch.setattr(I, "_PROBE", {})
    monkeypatch.setattr(docgate, "available", lambda fmt, op="read": "missing")
    c = by_id(I.diagnose(online=False))
    assert c["docs-libs"].state == I.OK and "not installed" in c["docs-libs"].detail
    assert 'copuppet[docs]' in c["docs-libs"].detail and "docs-contain" not in c


@pytest.mark.model("CM-87")
def test_pdf_writing_without_typst_is_reported_and_reading_still_counts(monkeypatch):
    pytest.importorskip("pypdf")
    monkeypatch.setattr(I, "_PROBE", {})
    real = docgate.available
    monkeypatch.setattr(docgate, "available", lambda fmt, op="read": "missing" if (fmt, op) == ("pdf", "write")
                        else real(fmt, op))
    c = by_id(I.diagnose(online=False))
    assert "pdf read" in c["docs-libs"].detail and c["docs-libs"].state == I.WARN
    assert "pdf write needs a library" in c["docs-libs"].fix


@pytest.mark.model("CM-87")
def test_versions_other_than_the_reviewed_ones_are_a_warning(monkeypatch):
    pytest.importorskip("docx")
    monkeypatch.setattr(I, "_PROBE", {"docx": {"read": "", "write": ""}})
    real = md.version
    monkeypatch.setattr(md, "version", lambda d: "0.0.1" if d == "python-docx" else real(d))
    c = by_id(I.diagnose(online=False))
    assert c["docs-versions"].state == I.WARN and "python-docx 0.0.1 installed, 1.2.0 reviewed" in c["docs-versions"].detail
