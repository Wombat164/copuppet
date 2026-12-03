"""Building a PDF inside the contained worker (#151 S5, operator decision 2026-12-01: Typst). A fixed copuppet
template; Copilot's checked content arrives as one JSON string through sys_inputs and is decoded inside the
template, so it is only ever data (strings shown as text), never Typst markup or code. No files are read (the
source is bytes, no root), no packages are imported or fetched, and system fonts are ignored (Typst's embedded
fonts only), so the build does not depend on this PC."""
from __future__ import annotations

import base64

TEMPLATE = r"""
#let d = json(bytes(sys.inputs.at("content")))
#set document(title: d.at("title", default: ""), author: ())
#set page(paper: if d.at("page", default: "A4") == "Letter" { "us-letter" } else { "a4" },
          flipped: d.at("landscape", default: false), margin: 2cm)
#set text(size: 11pt, hyphenate: false, ligatures: false, lang: "en")
#set smartquote(enabled: false)
#set par(justify: false)
#show link: underline
#let spans(sp) = {
  for s in sp {
    let t = s.at("t")
    let c = if s.at("code", default: false) { raw(t) } else { t }
    if s.at("b", default: false) { c = strong(c) }
    if s.at("i", default: false) { c = emph(c) }
    if s.at("link", default: none) != none { c = link(s.at("link"), c) }
    c
  }
}
#for b in d.at("blocks") {
  let k = b.at("type")
  if k == "heading" {
    heading(level: b.at("level"), spans(b.at("spans")))
  } else if k == "paragraph" {
    if b.at("style", default: "normal") == "quote" { quote(block: true, spans(b.at("spans"))) }
    else { block(spans(b.at("spans"))) }
  } else if k == "list" {
    let items = b.at("items").map(i => spans(i))
    if b.at("ordered", default: false) { enum(..items) } else { list(..items) }
  } else if k == "table" {
    let n = b.at("header").len()
    table(columns: n, table.header(..b.at("header").map(h => strong(h))), ..b.at("rows").flatten())
  } else if k == "code" {
    raw(b.at("text"), block: true)
  } else if k == "page_break" {
    pagebreak(weak: true)
  }
}
"""


def run(data: bytes, options: dict) -> dict:
    import datetime

    import typst

    pdf = typst.compile(TEMPLATE.encode("utf-8"), format="pdf", sys_inputs={"content": data.decode("utf-8")},
                        ignore_system_fonts=True, timestamp=int(datetime.datetime.now().timestamp()))
    links = sum(1 for b in __import__("json").loads(data)["blocks"] for sp in _all_spans(b) if sp.get("link"))
    return {"format": "pdf", "file": base64.b64encode(pdf).decode("ascii"), "links": links}


def _all_spans(b) -> list:
    if b["type"] in ("heading", "paragraph"):
        return b["spans"]
    if b["type"] == "list":
        return [s for item in b["items"] for s in item]
    return []
