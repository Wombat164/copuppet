"""#151 S5: Excel, PowerPoint and PDF writers (CM-83 for every format, CM-84). The same path as Word files:
content JSON checked against the format's schema, built in the contained worker, read back and compared, one card
bound to the file's sha256, exactly those bytes written, then marked."""
import base64
import io
import json
import zipfile

import pytest

pytest.importorskip("openpyxl")
pytest.importorskip("pptx")

from test_documents_write import drive

from copuppet import docgate, docwrite

SHEET = {"title": "Costs", "sheets": [{"name": "Data", "header": True, "widths": [20, 10], "rows": [
    ["Item", "Cost"], ["=HYPERLINK(\"http://x\")", 300], ["@cmd", 1.5],
    ["Total", {"formula": "=SUM(B2:B3)"}], ["Rate", {"formula": "=WEBSERVICE(\"https://example.org/r\")"}]]}]}
DECK = {"title": "Review", "slides": [
    {"title": "Q3 review", "subtitle": "Team A", "notes": "Welcome.\nThen the numbers."},
    {"title": "Points", "bullets": ["One **bold** point", "See [the site](https://example.org/a)"]},
    {"title": "Costs", "table": {"header": ["Item", "Cost"], "rows": [["Train", 300]]}},
    {"title": "Questions"}]}
PAPER = {"title": "Summary", "blocks": [
    {"type": "heading", "level": 1, "text": "Summary"},
    {"type": "paragraph", "text": "Typst markup stays text: #import \"@preview/x:1.0.0\" = not a heading $x^2$"},
    {"type": "list", "items": ["first", "see [docs](https://example.org/d)"]},
    {"type": "table", "header": ["A", "B"], "rows": [["1", 2]]},
    {"type": "code", "text": "print('hi')"}]}


def build(fmt, content) -> tuple:
    spec, counts = docwrite.prepare(fmt, content)
    out = docgate.run("write", fmt, json.dumps(spec).encode(), {"version": "9.9"})
    data = base64.b64decode(out["file"])
    back = docgate.run("read", fmt, data, {"inventory": True, "formulas": True})
    return spec, counts, data, back


# ---------- Excel ----------
@pytest.mark.model("CM-83")
def test_excel_text_stays_text_and_only_approved_formulas_exist():
    spec, counts, data, back = build("xlsx", SHEET)
    sheet = zipfile.ZipFile(io.BytesIO(data)).read("xl/worksheets/sheet1.xml").decode()
    assert sheet.count("<f>") == 2
    assert 'HYPERLINK("http://x")</t>' in sheet.replace("&quot;", '"')       # text, not a formula
    assert docwrite.check_package("xlsx", back["inventory"], 0) == ""
    assert docwrite.check_readback(spec, back, "xlsx") == ""
    assert [c for c, _, _ in counts["formulas"]] == ["Data!B4", "Data!B5"]
    assert counts["formulas"][0][2] == [] and any("WEBSERVICE" in f for f in counts["formulas"][1][2])
    tampered = dict(back, formulas=back["formulas"][:1])
    assert "formulas in the file differ" in docwrite.check_readback(spec, tampered, "xlsx")


@pytest.mark.model("CM-83")
def test_formulas_that_reach_outside_the_file_are_flagged():
    f = docwrite.flags
    assert f("=SUM(A1:A3)", ["Data"]) == [] and f("=Data!A1*2", ["Data"]) == []
    assert "refers to another workbook" in f("=[Book2.xlsx]Sheet1!A1", ["Data"])
    assert any("DDE" in x for x in f("=cmd|' /c calc'!A0", ["Data"]))
    assert any("HYPERLINK" in x for x in f('=HYPERLINK("https://x.example")', ["Data"]))
    assert "contains an address" in f('=CONCAT("\\\\\\\\server\\\\share")', ["Data"])
    assert any("not in this file" in x for x in f("='Other sheet'!B2", ["Data"]))
    assert any("CUBE" in x for x in f('=CUBEVALUE("conn")', ["Data"]))


@pytest.mark.model("CM-83")
def test_excel_sheet_names_and_formulas_are_checked():
    bad = [({"sheets": [{"name": "a/b", "rows": [["x"]]}]}, "not a valid sheet name"),
           ({"sheets": [{"name": "A", "rows": [["x"]]}, {"name": "a", "rows": [["y"]]}]}, "used twice"),
           ({"sheets": [{"name": "A", "rows": [[{"formula": "SUM(1)"}]]}]}, "starts with ="),
           ({"sheets": [{"name": "A", "rows": [[{"formula": "=1", "x": 1}]]}]}, "unknown key")]
    for content, want in bad:
        with pytest.raises(docwrite.ContentError, match=want):
            docwrite.prepare("xlsx", content)


@pytest.mark.model("CM-84")
def test_the_excel_card_lists_every_formula_and_its_flags(tmp_path):
    res, seen, _fb, entries, _d, out = drive(tmp_path, [("write_document", {"path": "costs.xlsx", "content": SHEET}),
                                                       ("finish", {"answer": "x"})])
    assert res.status == "finished" and len(seen) == 1
    card = seen[0]
    assert "2 formulas, 1 of them reach outside the file" in card
    assert "Data!B4 =SUM(B2:B3)" in card and "! WEBSERVICE: fetches a web address" in card
    assert "[Data!A2:B2] =HYPERLINK(\"http://x\") | 300" in card
    data = (out / "costs.xlsx").read_bytes()
    assert f"sha256 {docgate.sha256(data)}" in card
    assert next(e for e in entries if e["kind"] == "document-written")["data"]["fmt"] == "xlsx"


# ---------- PowerPoint ----------
@pytest.mark.model("CM-83")
def test_slides_hold_only_what_copuppet_writes():
    spec, counts, data, back = build("pptx", DECK)
    names = zipfile.ZipFile(io.BytesIO(data)).namelist()
    assert not any("thumbnail" in n or "printerSettings" in n or "media" in n for n in names)
    assert docwrite.check_package("pptx", back["inventory"], counts["links"]) == ""
    assert docwrite.check_readback(spec, back, "pptx") == ""
    assert counts["links"] == 1
    texts = [p["text"] for p in back["passages"]]
    assert texts[:4] == ["Q3 review", "Team A", "Welcome.", "Then the numbers."]
    assert "See the site (example.org)" in texts and "Train | 300" in texts


@pytest.mark.model("CM-83")
def test_a_slide_has_one_kind_of_body():
    for slide, want in (({"title": "x", "bullets": ["a"], "table": {"header": ["h"], "rows": []}}, "not both"),
                        ({"title": "x", "subtitle": "s", "bullets": ["a"]}, "subtitle goes on a slide"),
                        ({"title": "x", "table": {"header": ["a", "b"], "rows": [["1"]]}}, "1 cells")):
        with pytest.raises(docwrite.ContentError, match=want):
            docwrite.prepare("pptx", {"slides": [slide]})


# ---------- PDF ----------
@pytest.mark.model("CM-83")
def test_pdf_content_is_data_never_typst_markup():
    pytest.importorskip("typst")
    spec, counts, data, back = build("pdf", PAPER)
    assert data.startswith(b"%PDF")
    assert docwrite.check_package("pdf", back["inventory"], counts["links"]) == ""
    assert docwrite.check_readback(spec, back, "pdf") == ""
    text = " ".join(p["text"] for p in back["passages"])
    assert '#import "@preview/x:1.0.0" = not a heading $x^2$' in text
    assert back["inventory"]["uris"] == ["https://example.org/d"]


@pytest.mark.model("CM-84")
def test_pdf_package_checks_refuse_actions_and_unapproved_links():
    good = {"catalog": ["Pages", "Type"], "names": [], "annots": {"Link": 1}, "uris": ["https://x"], "actions": []}
    assert docwrite.check_package("pdf", good, 1) == ""
    assert "unexpected" in docwrite.check_package("pdf", dict(good, catalog=["Pages", "OpenAction"]), 1)
    assert "unexpected" in docwrite.check_package("pdf", dict(good, actions=["JavaScript"]), 1)
    assert "annotations" in docwrite.check_package("pdf", good, 0)
    assert "annotations" in docwrite.check_package("pdf", dict(good, annots={"Link": 1, "FileAttachment": 1}), 1)


@pytest.mark.model("CM-84")
def test_a_pdf_is_written_after_its_card_and_refused_without_its_library(tmp_path, monkeypatch):
    pytest.importorskip("typst")
    res, seen, _fb, _e, _d, out = drive(tmp_path, [("write_document", {"path": "s.pdf", "content": PAPER}),
                                                  ("finish", {"answer": "x"})])
    assert len(seen) == 1 and "[page 1]" in seen[0] and (out / "s.pdf").read_bytes().startswith(b"%PDF")
    monkeypatch.setattr(docgate, "available", lambda fmt, op="read": "making PDF files needs typst. Next: x"
                        if op == "write" else "")
    _res, seen, fb, _e, _d, out = drive(tmp_path, [("write_document", {"path": "t.pdf", "content": PAPER}),
                                                  ("finish", {"answer": "x"})])
    assert seen == [] and any("writing PDF files is not available in this run" in t for _, t in fb.sent)


@pytest.mark.model("CM-83")
def test_each_format_has_a_write_guide_generated_from_its_schema():
    for fmt in ("xlsx", "pptx", "pdf"):
        text = docwrite.schema_text(fmt)
        assert text.startswith("content = {") and "Keys with ?" in text
    assert '{"formula": text}' in docwrite.schema_text("xlsx")
    assert '"bullets"?: [text, ...]' in docwrite.schema_text("pptx")
