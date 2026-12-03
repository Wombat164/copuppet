"""#151 S4: write_document with Word files (CM-83 for docx, CM-84). Copilot gives JSON content; copuppet checks it,
builds the file in the contained worker, reads it back, and writes exactly the approved bytes after one card."""
import io
import json
import os
import zipfile

import pytest

docx = pytest.importorskip("docx")

from test_driver import planner
from test_skills_docs import make_docx

from copuppet import docgate, docwrite
from copuppet.approvals import Broker, Question
from copuppet.driver import Driver
from copuppet.fake import FakeBackend
from copuppet.ledger import Ledger
from copuppet.policy import Policy, PolicyError
from copuppet.session import Limits, Session

ALL = {"approve", "exact", "hidden", "trusted"}
REPORT = {"title": "Trip report", "blocks": [
    {"type": "heading", "level": 1, "text": "Trip report"},
    {"type": "paragraph", "text": "We spent **1200** on travel, see [the policy](https://example.org/p?utm=1#x)."},
    {"type": "list", "ordered": False, "items": ["train", "hotel"]},
    {"type": "table", "header": ["Item", "Cost"], "rows": [["Train", 300], ["=HYPERLINK(\"http://x\")", 1.5]]},
]}


def build(content, **kw) -> tuple:
    spec, counts = docwrite.prepare("docx", content, **kw)
    import base64
    data = base64.b64decode(docgate.run("write", "docx", json.dumps(spec).encode(), {"version": "9.9"})["file"])
    return data, counts


def xml(data: bytes, name: str = "word/document.xml") -> str:
    return zipfile.ZipFile(io.BytesIO(data)).read(name).decode("utf-8")


# ---------- the content check (CM-83) ----------
@pytest.mark.model("CM-83")
def test_unknown_keys_wrong_types_and_bad_tables_are_refused_with_their_path():
    cases = {
        "content: unknown key \"images\"": {"blocks": [{"type": "paragraph", "text": "x"}], "images": ["a.png"]},
        "content.blocks[0]: unknown key \"xml\"": {"blocks": [{"type": "paragraph", "text": "x", "xml": "<w:p/>"}]},
        "content.blocks[0].type: must be one of": {"blocks": [{"type": "image", "src": "a.png"}]},
        "content.blocks[0].level: must be from 1 to 3": {"blocks": [{"type": "heading", "level": 7, "text": "x"}]},
        "content.blocks: needs at least 1": {"blocks": []},
        "content.blocks[0].rows[0]: 3 cells, the table has 2 columns": {
            "blocks": [{"type": "table", "header": ["a", "b"], "rows": [["1", "2", "3"]]}]},
    }
    for want, content in cases.items():
        with pytest.raises(docwrite.ContentError) as e:
            docwrite.prepare("docx", content)
        assert want in str(e.value), (want, str(e.value))
    with pytest.raises(docwrite.ContentError, match="comes in a later copuppet version"):
        docwrite.prepare("xlsx", {"sheets": []})


@pytest.mark.model("CM-83")
def test_the_guide_shows_the_format_generated_from_the_schema():
    text = docwrite.schema_text("docx")
    schema = docwrite.load_schema("docx")
    for kind in schema["$defs"]["block"]["oneOf"]:
        assert f'"type": "{kind}"' in text
    assert '"level": 1-3' in text and '"page"?: "A4"|"Letter"' in text


@pytest.mark.model("CM-83")
def test_strings_stay_text_and_the_package_holds_only_what_copuppet_writes():
    data, counts = build(REPORT)
    body = xml(data)
    assert "=HYPERLINK(&quot;http://x&quot;)" in body or '=HYPERLINK("http://x")' in body
    assert "instrText" not in body and "fldSimple" not in body and "w:drawing" not in body
    names = set(zipfile.ZipFile(io.BytesIO(data)).namelist())
    assert names <= docwrite.DOCX_PARTS and not any("thumbnail" in n or "customXml" in n or "media" in n
                                                    for n in names)
    core, app = xml(data, "docProps/core.xml"), xml(data, "docProps/app.xml")
    assert "<dc:title>Trip report</dc:title>" in core and "python-docx" not in core
    assert "<Application>copuppet 9.9</Application>" in app
    back = docgate.run("read", "docx", data, {"inventory": True})
    assert docwrite.check_package("docx", back["inventory"], counts["links"]) == ""
    assert docwrite.check_package("docx", {"parts": [*back["inventory"]["parts"], "word/vbaProject.bin"],
                                           "external": {}}, 0).startswith("unexpected parts")


@pytest.mark.model("CM-83")
def test_links_pass_the_link_policy_with_the_host_visible():
    c = {"blocks": [{"type": "paragraph", "text": "[the policy](https://example.org/p?utm=1#x), "
                                                  "[run me](file:///C:/x.exe), [me](https://user:pw@evil.example/), "
                                                  "[mail](mailto:info@example.org)"}]}
    data, counts = build(c)
    body = xml(data)
    rels = xml(data, "word/_rels/document.xml.rels")
    assert "the policy (example.org)" in body and "https://example.org/p" in rels and "utm" not in rels
    assert "run me (file:///C:/x.exe)" in body and "file:" not in rels
    assert "evil.example" not in rels and "mailto:info@example.org" in rels
    assert counts["links"] == 2 and counts["links_as_text"] == 2 and counts["links_rewritten"] == 1
    _, kept = docwrite.prepare("docx", {"blocks": [{"type": "paragraph", "text": "[a](https://e.org/?q=1)"}]},
                               keep_links=True)
    assert "links_rewritten" not in kept


@pytest.mark.model("CM-83")
def test_hidden_and_control_characters_are_removed_and_counted():
    spec, counts = docwrite.prepare("docx", {"blocks": [{"type": "paragraph",
                                                         "text": "pay\u202e to\u200b me\x07 \U000E0041 ok\u200d"}]})
    assert counts["removed"] == 4
    assert spec["blocks"][0]["spans"][0]["t"] == "pay to me  ok\u200d"


# ---------- the name and the folder (CM-84) ----------
@pytest.mark.model("CM-84")
def test_a_document_name_is_plain_new_and_in_the_output_folder(tmp_path):
    p = Policy(tmp_path, effects=("read", "write-document"))
    assert p.resolve_document("reports/Begroting 2027 (v2).docx") == (tmp_path / "_copuppet_out" / "reports"
                                                                       / "Begroting 2027 (v2).docx").resolve()
    for bad in ("../x.docx", "C:/x.docx", "report.exe.docx", "report.docm", "a\u202eb.docx", "report.docx:x",
                ".hidden.docx", "con.docx", "x" * 80 + ".docx", "notes.md", "a;b.docx"):
        with pytest.raises(PolicyError):
            p.resolve_document(bad)


# ---------- in a drive ----------
def drive(tmp_path, steps, *, answer=True, docs=("write",), guarantees=ALL, read=None, motw=None, monkeypatch=None):
    work = tmp_path / "work"
    work.mkdir(exist_ok=True)
    if read:
        (work / "old.docx").write_bytes(read)
    if motw is not None:
        monkeypatch.setattr(docwrite, "can_mark", lambda folder: motw)
    seen = []
    fb = FakeBackend([])
    fb.script = [planner(steps)] * 40
    ledger = tmp_path / f"l{len(list(tmp_path.glob('l*.jsonl')))}.jsonl"     # one ledger per drive
    led = Ledger(ledger)
    s = Session(fb, led, limits=Limits(check_every=99))
    reply = answer if callable(answer) else (lambda t: answer)
    broker = Broker([Question(lambda t: seen.append(t) or reply(t), guarantees, "terminal")], ledger=led, run="r")
    d = Driver(s, Policy(work, effects=("read", "write-document")), goal="g", approvals=broker, docs=docs)
    res = d.run()
    entries = [json.loads(x) for x in ledger.read_text(encoding="utf-8").splitlines()]
    return res, seen, fb, entries, d, work / "_copuppet_out"


@pytest.mark.model("CM-84")
def test_the_card_is_bound_to_the_file_and_exactly_those_bytes_are_written(tmp_path):
    res, seen, fb, entries, _d, out = drive(tmp_path, [("write_document", {"path": "trip.docx", "content": REPORT}),
                                                     ("finish", {"answer": "done"})])
    assert res.status == "finished" and len(seen) == 1
    card = seen[0]
    data = (out / "trip.docx").read_bytes()
    assert f"sha256 {docgate.sha256(data)}" in card and f"{len(data):,} bytes" in card
    assert "Copilot asks to write a NEW file trip.docx" in card and "1 links (host shown after each)" in card
    preview = card.split("read back from the built file", 1)[1]
    assert "# Trip report" in preview and "the policy (example.org)" in preview and "- train" in preview
    assert "| Train | 300 |" in preview
    written = next(e for e in entries if e["kind"] == "document-written")["data"]
    assert written["sha"] == docgate.sha256(data) and written["name"] == "trip.docx"
    assert "Trip report" not in json.dumps(written)                          # the ledger holds no document text
    assert not any("Guide (docx, write)" in t for _, t in fb.sent)       # a clean write needs no guide


@pytest.mark.model("CM-83")
def test_a_refusal_carries_the_format_once_per_chat(tmp_path):
    bad = {"blocks": [{"type": "image", "src": "a.png"}]}
    steps = [("write_document", {"path": "a.docx", "content": bad}),
             ("write_document", {"path": "b.docx", "content": bad}), ("finish", {"answer": "x"})]
    _res, seen, fb, _entries, _d, _out = drive(tmp_path, steps)
    texts = [t for _, t in fb.sent]
    first = next(t for t in texts if "content.blocks[0].type" in t)
    assert "Guide (docx, write) from copuppet:" in first and docwrite.schema_text("docx") in first
    assert sum("block is one of:" in t for t in texts) == 1 and seen == []


@pytest.mark.model("CM-84")
def test_a_decline_writes_nothing_and_an_existing_file_is_never_replaced(tmp_path):
    res, seen, fb, entries, d, out = drive(tmp_path, [("write_document", {"path": "trip.docx", "content": REPORT}),
                                                     ("finish", {"answer": "no"})], answer=False)
    assert len(seen) == 1 and not out.exists()
    out.mkdir(parents=True)
    (out / "trip.docx").write_bytes(b"mine")
    res, seen, fb, _entries, _d, out = drive(tmp_path, [("write_document", {"path": "trip.docx", "content": REPORT}),
                                                     ("finish", {"answer": "x"})])
    assert seen == [] and (out / "trip.docx").read_bytes() == b"mine" and res.status == "finished"
    assert any("trip.docx already exists; choose a new name" in t for _, t in fb.sent)


@pytest.mark.model("CM-84")
def test_parts_collect_in_memory_and_one_card_covers_the_whole_file(tmp_path):
    p1 = {"title": "Long", "blocks": [{"type": "heading", "level": 1, "text": "Part one"}]}
    p2 = {"blocks": [{"type": "paragraph", "text": "Second part text."}]}
    steps = [("write_document", {"path": "long.docx", "content": p1, "part": 1, "final": False}),
             ("write_document", {"path": "long.docx", "content": p2, "part": 3}),
             ("write_document", {"path": "long.docx", "content": p2, "part": 2, "final": True}),
             ("finish", {"answer": "ok"})]
    _res, seen, fb, _entries, _d, out = drive(tmp_path, steps)
    assert len(seen) == 1 and "# Part one" in seen[0] and "Second part text." in seen[0]
    texts = [t for _, t in fb.sent]
    assert any("part 1 of long.docx kept" in t for t in texts) and any("expected part 2" in t for t in texts)
    assert (out / "long.docx").exists()


@pytest.mark.model("CM-84")
def test_based_on_needs_a_document_read_in_this_task_and_shows_the_changes(tmp_path):
    new = {"blocks": [{"type": "heading", "level": 1, "text": "Budget 2027"},
                      {"type": "paragraph", "text": "We spend 900 on travel."}]}
    res, seen, fb, entries, d, out = drive(tmp_path, [("write_document", {"path": "b.docx", "content": new,
                                                                           "based_on": "old.docx"}),
                                                     ("finish", {"answer": "x"})],
                                           read=make_docx("We spend 1200 on travel."), docs=("read", "write"))
    assert seen == [] and any("read old.docx with read_document first" in t for _, t in fb.sent)
    _res, seen, fb, _entries, _d, out = drive(tmp_path, [("read_document", {"path": "old.docx"}),
                                                     ("write_document", {"path": "b2.docx", "content": new,
                                                                         "based_on": "old.docx"}),
                                                     ("finish", {"answer": "x"})],
                                           read=make_docx("We spend 1200 on travel."), docs=("read", "write"))
    card = seen[-1]
    assert "Based on old.docx" in card and "-We spend 1200 on travel." in card and "+We spend 900 on travel." in card
    assert (out / "b2.docx").exists() and (tmp_path / "work" / "old.docx").exists()


@pytest.mark.model("CM-84")
def test_the_file_is_marked_from_the_internet_or_the_card_says_it_cannot_be(tmp_path, monkeypatch):
    res, seen, fb, entries, d, out = drive(tmp_path, [("write_document", {"path": "t.docx", "content": REPORT}),
                                                     ("finish", {"answer": "x"})], motw=False, monkeypatch=monkeypatch)
    assert "cannot carry the 'from the internet' mark" in seen[0]
    assert next(e for e in entries if e["kind"] == "document-written")["data"]["motw"] is False
    monkeypatch.undo()
    if os.name == "nt" and docwrite.can_mark(tmp_path):
        _res, seen, _fb, entries, _d, out = drive(tmp_path, [("write_document", {"path": "u.docx", "content": REPORT}),
                                                         ("finish", {"answer": "x"})])
        assert "marked as from the internet" in seen[0]
        with open(str(out / "u.docx") + ":Zone.Identifier", encoding="ascii") as f:
            assert "ZoneId=3" in f.read()


@pytest.mark.model("CM-84")
def test_writing_is_offered_only_with_its_switch_and_a_front_end_that_shows_the_whole_card(tmp_path):
    _, _, _, _, d, _ = drive(tmp_path, [("finish", {"answer": "x"})], docs=("read",))
    assert "write_document" not in d.catalog
    _, _, _, _, d, _ = drive(tmp_path, [("finish", {"answer": "x"})], guarantees={"approve"})
    assert "write_document" not in d.catalog
    _, _, fb, _, d, _ = drive(tmp_path, [("finish", {"answer": "x"})])
    assert "write_document" in d.catalog and "docx" in d.skills
    assert any("write_document(path, content) makes a NEW .docx" in t for _, t in fb.sent)


@pytest.mark.model("CM-84")
def test_a_preview_too_large_to_show_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(docwrite, "MAX_PREVIEW", 20)
    _res, seen, fb, _entries, _d, out = drive(tmp_path, [("write_document", {"path": "t.docx", "content": REPORT}),
                                                     ("finish", {"answer": "x"})])
    assert seen == [] and not out.exists() and any("too large to show for approval" in t for _, t in fb.sent)
