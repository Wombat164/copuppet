"""#151 S10 (CM-85, CM-87): Office automation. Word, Excel or PowerPoint start only when installed, switched on and
approved by a trusted person, through copuppet's fixed, hash-checked script; the result is a produced file with its
own card (CM-84). Office itself is faked here; one live test runs behind COPUPPET_LIVE_OFFICE=1."""
import json
import os
import re
import sys

import pytest

pytest.importorskip("openpyxl")

from test_documents_write import ALL, drive

from copuppet import docgate, docwrite, office
from copuppet.install import Report, office_checks
from copuppet.skills import HERE

BOOK = {"sheets": [{"name": "Costs", "rows": [["Item", "Cost"], ["Train", 300], ["Total", "=B2*2"]]}]}
SCRIPT = (HERE / office.SCRIPT_REL).read_text(encoding="utf-8")


def built_xlsx() -> bytes:
    import base64
    spec, _ = docwrite.prepare("xlsx", BOOK)
    return base64.b64decode(docgate.run("write", "xlsx", json.dumps(spec).encode(), {"version": "9.9"})["file"])


@pytest.fixture
def fake_office(monkeypatch):
    calls = []

    def convert(data, fmt, to, **kw):
        calls.append((fmt, to, len(data)))
        return {"ok": True, "data": data, "reason": "", "pid": 4242, "ended": "", "seconds": 1.0, "version": "16.0"}
    monkeypatch.setattr(office, "unavailable", lambda fmt="", to="": "")
    monkeypatch.setattr(office, "convert", convert)
    monkeypatch.setattr(office, "running", lambda image: False)
    return calls


@pytest.mark.model("CM-85")
def test_not_offered_without_office(tmp_path, monkeypatch):
    monkeypatch.setattr(office, "unavailable", lambda fmt="", to="": "Microsoft Office is not installed on this PC")
    *_, d, _ = drive(tmp_path, [("finish", {"answer": "x"})], docs=("write", "office"))
    assert "convert_with_office" not in d.catalog and "Office is not installed" in d.office_missing
    monkeypatch.setattr(office, "unavailable", lambda fmt="", to="": "")
    *_, d, _ = drive(tmp_path, [("finish", {"answer": "x"})], docs=("write",))
    assert "convert_with_office" not in d.catalog                         # the switch is off
    *_, d, _ = drive(tmp_path, [("finish", {"answer": "x"})], docs=("office",), guarantees={"approve", "exact",
                                                                                            "hidden"})
    assert "convert_with_office" not in d.catalog                         # nobody trusted can start Office
    _, _, fb, _, d, _ = drive(tmp_path, [("finish", {"answer": "x"})], docs=("office",))
    assert "convert_with_office" in d.catalog
    assert any("convert_with_office(path, to)" in t for _, t in fb.sent)


@pytest.mark.model("CM-85")
def test_only_run_produced_files_without_a_warning(tmp_path, fake_office):
    steps = [("write_document", {"path": "costs.xlsx", "content": BOOK}),
             ("convert_with_office", {"path": "_copuppet_out/costs.xlsx", "to": "recalculated"}),
             ("finish", {"answer": "done"})]
    res, seen, _fb, entries, _d, out = drive(tmp_path, steps, docs=("write", "office"))
    assert res.status == "finished" and len(seen) == 3, seen
    assert seen[1].startswith("Start Microsoft Excel, invisibly") and "Macros are disabled" in seen[1]
    assert "WARNING" not in seen[1] and "read-only" in seen[1]
    assert "Excel made a NEW file costs-recalculated.xlsx" in seen[2] and "sha256" in seen[2]
    assert (out / "costs-recalculated.xlsx").is_file() and fake_office == [("xlsx", "recalculated",
                                                                           (out / "costs.xlsx").stat().st_size)]
    rec = next(e["data"] for e in entries if e["kind"] == "office")
    assert rec["own"] is False and rec["app"] == "excel" and rec["ok"] is True
    written = [e["data"] for e in entries if e["kind"] == "document-written"]
    assert written[-1]["office"] == "excel" and written[-1]["name"] == "costs-recalculated.xlsx"


@pytest.mark.model("CM-85")
def test_the_persons_own_file_is_converted_only_after_a_card_that_warns(tmp_path, fake_office):
    steps = [("convert_with_office", {"path": "mine.xlsx", "to": "recalculated"}), ("finish", {"answer": "done"})]
    for sub in ("a", "b"):
        (tmp_path / sub / "work").mkdir(parents=True)
        (tmp_path / sub / "work" / "mine.xlsx").write_bytes(built_xlsx())
    res, seen, *_ = drive(tmp_path / "a", steps, docs=("office",))
    assert "WARNING: this is your own file" in seen[0] and "skips Protected View" in seen[0]
    assert len(fake_office) == 1 and len(seen) == 2
    # a decline starts nothing and writes nothing
    fake_office.clear()
    res, seen, _fb, entries, _d, out = drive(tmp_path / "b", steps, docs=("office",), answer=False)
    assert fake_office == [] and (not out.exists() or not list(out.glob("*")))
    assert not any(e["kind"] == "office" for e in entries)


@pytest.mark.model("CM-85")
def test_powerpoint_running_refuses(tmp_path, fake_office, monkeypatch):
    monkeypatch.setattr(office, "running", lambda image: image == "POWERPNT.EXE")
    work = tmp_path / "work"
    work.mkdir()
    (work / "deck.pptx").write_bytes(b"PK\x03\x04 not opened")
    steps = [("convert_with_office", {"path": "deck.pptx", "to": "pdf"}), ("finish", {"answer": "done"})]
    res, seen, fb, *_ = drive(tmp_path, steps, docs=("office",))
    assert seen == [] and fake_office == []
    assert any("PowerPoint is open on this PC" in t for _, t in fb.sent)


@pytest.mark.model("CM-85")
def test_script_hash_checked(monkeypatch, tmp_path):
    ran = []
    monkeypatch.setattr(office, "_script", lambda: (HERE / office.SCRIPT_REL, "0" * 64))
    res = office.convert(b"x", "xlsx", "pdf", runner=lambda *a: ran.append(a))
    assert not res["ok"] and "differs from the release" in res["reason"] and ran == []
    # with the right hash, the runner gets the exact copy, fixed names and no path from the caller
    monkeypatch.undo()
    seen = {}

    def runner(args, cwd, env, timeout):
        seen.update(args=args, files=sorted(p.name for p in cwd.iterdir()), env=env)
        (cwd / "out.pdf").write_bytes(b"%PDF-1.7 fake")
        return "COPUPPET-OFFICE-PID none\nCOPUPPET-OFFICE-VERSION 16.0\nCOPUPPET-OFFICE-DONE\n", "", 0, False
    res = office.convert(b"data", "xlsx", "pdf", runner=runner)
    assert res["ok"] and res["data"] == b"%PDF-1.7 fake" and res["version"] == "16.0" and res["pid"] is None
    assert seen["files"] == ["convert.ps1", "in.xlsx"]
    assert seen["args"][1:4] == ["-NoProfile", "-NonInteractive", "-File"] and "Bypass" not in " ".join(seen["args"])
    assert seen["args"][5:9] == ["-App", "excel", "-To", "pdf"]
    assert not any(k.upper().endswith("TOKEN") for k in seen["env"])


@pytest.mark.model("CM-85")
def test_script_sets_the_security_properties():
    assert all(ord(c) < 128 for c in SCRIPT)
    first_open = min(SCRIPT.index(x) for x in (".Documents.Open(", ".Workbooks.Open(", ".Presentations.Open("))
    assert SCRIPT.index("AutomationSecurity = 3") < first_open                 # macros off before anything opens
    assert "DisplayAlerts = 0" in SCRIPT and "DisplayAlerts = $false" in SCRIPT and "DisplayAlerts = 1" in SCRIPT
    assert "EnableEvents = $false" in SCRIPT and "AskToUpdateLinks = $false" in SCRIPT
    assert "Documents.Open($in, $false, $true, $false)" in SCRIPT          # no conversion dialog, read-only
    assert "Workbooks.Open($in, 0, $true)" in SCRIPT                         # links never updated, read-only
    assert "Presentations.Open($in, -1, 0, 0)" in SCRIPT
    assert not re.search(r"\$doc\.Save\(|\$doc\.SaveAs\(\$in", SCRIPT)       # the input is never saved
    tail = SCRIPT.split("finally", 1)[1]
    assert "Quit()" in tail and tail.count("ReleaseComObject") == 2
    # PowerShell variables ignore case: no variable may shadow a parameter (the $app/$App bug found live)
    params = {"app", "to", "folder"}
    assigned = {m.lower() for m in re.findall(r"^\s*\$(\w+)\s*=", SCRIPT, re.M)}
    assert not params & assigned


@pytest.mark.model("CM-85")
def test_watchdog_kills_only_the_recorded_pid(monkeypatch):
    killed = []
    term = lambda pid: killed.append(pid) or True                              # noqa: E731
    assert office.end_office(None, "EXCEL.EXE", 100.0, process=lambda p: None, terminate=term) == "unknown"
    assert office.end_office(7, "EXCEL.EXE", 100.0, process=lambda p: None, terminate=term) == "gone"
    assert office.end_office(7, "EXCEL.EXE", 100.0, process=lambda p: ("notepad.exe", 200.0),
                             terminate=term) == "not ours"
    assert office.end_office(7, "EXCEL.EXE", 100.0, process=lambda p: ("EXCEL.EXE", 50.0),
                             terminate=term) == "not ours"                    # the person's own, older Excel
    assert killed == []
    assert office.end_office(7, "EXCEL.EXE", 100.0, process=lambda p: ("excel.exe", 101.0),
                             terminate=term) == "killed" and killed == [7]
    # a timed-out run ends the printed pid through the same check, and says so when it could not
    monkeypatch.setattr(office, "_process", lambda pid: ("EXCEL.EXE", 10 ** 12))
    monkeypatch.setattr(office, "_terminate", lambda pid: killed.append(pid) or True)
    res = office.convert(b"x", "xlsx", "pdf", runner=lambda *a: ("COPUPPET-OFFICE-PID 99\n", "", 1, True))
    assert not res["ok"] and res["ended"] == "killed" and killed[-1] == 99 and "was stopped" in res["reason"]
    res = office.convert(b"x", "xlsx", "pdf", runner=lambda *a: ("COPUPPET-OFFICE-PID none\n", "", 1, True))
    assert res["ended"] == "unknown" and "close it in Task Manager" in res["reason"]


@pytest.mark.model("CM-87")
def test_doctor_reports_office_without_starting_it(monkeypatch):
    monkeypatch.setattr(office, "installed", lambda: {})
    rep = Report()
    office_checks(rep)
    assert [c.id for c in rep.checks] == ["office"] and "not installed" in rep.checks[0].detail
    assert rep.checks[0].state == "ok"
    monkeypatch.setattr(office, "installed", lambda: {"word": True, "excel": True})
    monkeypatch.setattr(office, "language_mode", lambda: "ConstrainedLanguage")
    rep = Report()
    office_checks(rep)
    assert rep.checks[0].detail == "Word, Excel" and rep.checks[1].id == "office-ps"
    assert rep.checks[1].state == "warning" and "limits PowerShell" in rep.checks[1].fix


def test_unavailable_says_why():
    assert "docx, .xlsx and .pptx" in office.unavailable("docm") or sys.platform != "win32"
    assert office.unavailable("docx", "recalculated") in ("only Excel workbooks (.xlsx) can be recalculated",
                                                          "Office automation works only on Windows")


@pytest.mark.skipif(os.environ.get("COPUPPET_LIVE_OFFICE") != "1", reason="live Office run: COPUPPET_LIVE_OFFICE=1")
@pytest.mark.model("CM-85")
def test_live_excel_to_pdf_and_recalculated():
    assert office.unavailable("xlsx", "pdf") == ""
    data = built_xlsx()
    r = office.convert(data, "xlsx", "pdf")
    assert r["ok"], r["reason"]
    assert r["data"].startswith(b"%PDF-") and r["pid"] is not None
    r = office.convert(data, "xlsx", "recalculated")
    assert r["ok"] and r["data"].startswith(b"PK")


@pytest.mark.model("CM-85")
def test_the_script_hands_office_plain_strings():
    # live 2026-12-03: Word's save waited forever on the PowerShell-wrapped string Join-Path returns (Excel and
    # PowerPoint accept it), so every path Office gets is cast to a plain [string]
    src = (HERE / office.SCRIPT_REL).read_text(encoding="utf-8-sig")
    assert re.search(r"^\[string\]\$in = Join-Path", src, re.M)
    assert re.search(r"^\[string\]\$out = if", src, re.M)


@pytest.mark.skipif(os.environ.get("COPUPPET_LIVE_OFFICE") != "1", reason="live Office run: COPUPPET_LIVE_OFFICE=1")
@pytest.mark.model("CM-85")
def test_live_word_to_pdf():
    from test_skills_docs import make_docx
    assert office.unavailable("docx", "pdf") == ""
    r = office.convert(make_docx("Word live check", "second paragraph"), "docx", "pdf", timeout=90)
    assert r["ok"], r["reason"]
    assert r["data"].startswith(b"%PDF-") and r["ended"] == ""
