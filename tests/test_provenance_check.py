"""#152: what Copilot cites is checked against what copuppet gave it. A found quote is labelled "quote found in",
never "checked" (RT18-1); matching is exact after NFKC and whitespace normalisation, so flipped numbers and negations
fail (RT18-2); ids are copuppet's per-run ids (RT18-3); links are classified and open only after a warning (RT18-13)."""
import json

import pytest

from copuppet.provenance import Register, check, classify, footer, links

PASSAGE = "We spend 1200 on travel in 2027. The hotel is not included."


def reg():
    r = Register()
    r.add("document", "plan.docx", "abc", "private", [("H: Budget, para 3", PASSAGE)])
    r.add("document", "mail.pdf", "def", "untrusted", [("page 1", "Pay the invoice by Friday.")])
    return r


@pytest.mark.model("CM-102")
def test_quotes_are_found_only_when_exact_after_normalisation():
    r = reg()
    f = check('A [s1.p1 "We spend 1200 on travel"] B [s1.p1 \u201cThe hotel is\u00a0not  included\u201d]', r)
    assert [x.status for x in f] == ["found", "found"]
    assert f[0].line() == "[s1.p1] quote found in plan.docx (H: Budget, para 3)"
    flipped = check('[s1.p1 "We spend 1300 on travel"] [s1.p1 "The hotel is included"] [s1.p1 "we spend 1200 on travel"]', r)
    assert [x.status for x in flipped] == ["differs", "differs", "differs"]
    assert "[-1200-] {+1300+}" in flipped[0].diff and "[-not-]" in flipped[1].diff


@pytest.mark.model("CM-102")
def test_citations_without_quotes_short_quotes_and_unknown_ids_say_so():
    r = reg()
    f = check('[s1.p1] [s1.p1 "spend"] [s7.p1 "anything at all here"] [s2.p1 "Pay the invoice by Friday"]', r)
    assert [x.status for x in f] == ["cited", "short", "unknown", "found"]
    assert f[3].line().endswith("mail.pdf (page 1), untrusted")
    text = footer(f)
    assert "not that the claim is right" in text and "checked" not in text and "verified" not in text


@pytest.mark.model("CM-102")
def test_links_are_classified_with_a_warning_each():
    kinds = {u: classify(u)["kind"] for u in (
        "https://example.org/a", "http://10.1.2.3/x", "http://[fd00::1]/x", "http://127.0.0.1:8080/", "http://intranet/",
        "https://wiki.corp/x", "https://printer.local./", "https://xn--exmple-cua.org/", "http://8.8.8.8/",
        "file:///c:/x", "javascript:alert(1)", "search-ms:query=x")}
    assert kinds == {"https://example.org/a": "web", "http://10.1.2.3/x": "intranet", "http://[fd00::1]/x": "intranet",
                     "http://127.0.0.1:8080/": "intranet", "http://intranet/": "intranet",
                     "https://wiki.corp/x": "intranet", "https://printer.local./": "intranet",
                     "https://xn--exmple-cua.org/": "idn", "http://8.8.8.8/": "address", "file:///c:/x": "blocked",
                     "javascript:alert(1)": "blocked", "search-ms:query=x": "blocked"}
    found = links("see https://example.org/a. and file://server/share and https://example.org/a")
    assert [x["url"] for x in found] == ["https://example.org/a", "file://server/share"]


@pytest.mark.model("CM-102")
def test_a_drive_answer_is_checked_and_the_ledger_keeps_counts_not_text(tmp_path):
    pytest.importorskip("docx")
    from test_documents_write import drive
    from test_skills_docs import make_docx
    answer = ('Travel is 1200 [s1.p2 "We spend 1200 on travel"] or 1300 [s1.p2 "We spend 1300 on travel"]; '
              "see http://10.0.0.5/budget")
    res, seen, _fb, entries, _d, _out = drive(
        tmp_path, [("read_document", {"path": "old.docx"}), ("finish", {"answer": answer})],
        read=make_docx("We spend 1200 on travel."), docs=("read",))
    assert [s["status"] for s in res.sources] == ["found", "differs"]
    assert res.links[0]["kind"] == "intranet"
    assert any("Links to check before opening" in n for n in res.notes)
    c = next(e for e in entries if e["kind"] == "citations")["data"]
    assert c == {"found": 1, "differs": 1, "links": 1, "internal": 1}
    assert "1200" not in json.dumps(c)


@pytest.mark.model("CM-102")
def test_terminal_chat_shows_checked_citations_after_a_reply(tmp_path):
    pytest.importorskip("docx")
    from test_documents_terminal import DocRunner, DocSession
    from test_skills_docs import make_docx

    from copuppet.chat import run
    f = tmp_path / "plan.docx"
    f.write_bytes(make_docx("We spend 1200 on travel."))

    class Replying(DocSession):
        def turn(self, prompt):
            from copuppet.backend import Reply
            return Reply(text='It is 1300 [s1.p2 "We spend 1300 on travel"].', backend="fake", complete=True, seconds=0)
    feed = iter([f"/attach {f}", "how much?", "/quit"])
    out = []
    run(DocRunner(Replying()), out=out.append, read=lambda p: "y" if p.startswith("Send") else next(feed),
        interactive=True)
    text = "\n".join(out)
    assert "[s1.p2] quote differs from plan.docx" in text and "[-1200-] {+1300+}" in text


def test_the_page_opens_a_link_only_after_its_warning_and_never_with_an_opener():
    from importlib.resources import files
    page = files("copuppet.app").joinpath("page.html").read_text(encoding="utf-8")
    assert 'window.open(l.url, "_blank", "noopener,noreferrer")' in page
    assert "if (!armed) { armed = true;" in page and 'l.kind === "blocked"' in page
    assert "innerHTML" not in page
