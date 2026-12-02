"""Building a Word file inside the contained worker (#151 S4). A checked spec in (see copuppet/docwrite.py), file
bytes out. Only copuppet's own code decides the file's structure: headings, paragraphs, one-level lists, tables,
code and page breaks from python-docx's default template, with text always written as text. The template's
thumbnail image and custom XML parts are dropped, so the file holds no image and nothing copuppet did not write.
"""
from __future__ import annotations

import base64
import datetime
import io
import re


def _runs(paragraph, spans, qn, OxmlElement, RT) -> int:
    links = 0
    for s in spans:
        text = s["t"]
        if s.get("link"):
            r_id = paragraph.part.relate_to(s["link"], RT.HYPERLINK, is_external=True)
            h = OxmlElement("w:hyperlink")
            h.set(qn("r:id"), r_id)
            r = OxmlElement("w:r")
            rpr = OxmlElement("w:rPr")
            color = OxmlElement("w:color")
            color.set(qn("w:val"), "0563C1")
            u = OxmlElement("w:u")
            u.set(qn("w:val"), "single")
            rpr.append(color)
            rpr.append(u)
            r.append(rpr)
            t = OxmlElement("w:t")
            t.text = text
            t.set(qn("xml:space"), "preserve")
            r.append(t)
            h.append(r)
            paragraph._p.append(h)
            links += 1
            continue
        lines = text.split("\n")
        for n, line in enumerate(lines):
            run = paragraph.add_run(line)
            run.bold = bool(s.get("b")) or None
            run.italic = bool(s.get("i")) or None
            if s.get("code"):
                run.font.name = "Consolas"
            if n < len(lines) - 1:
                run.add_break()
    return links


def run(data: bytes, options: dict) -> dict:
    import docx
    from docx.enum.section import WD_ORIENT
    from docx.opc.constants import RELATIONSHIP_TYPE as RT
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Mm, Pt

    import json
    spec = json.loads(data.decode("utf-8"))
    doc = docx.Document()
    for rels in (doc.part.package.rels, doc.part.rels):        # the template's thumbnail and custom XML
        for r_id in [k for k, r in rels.items() if r.reltype.endswith(("/thumbnail", "/customXml"))]:
            rels.pop(r_id)
    sec = doc.sections[0]
    w, h = (Mm(210), Mm(297)) if spec.get("page", "A4") == "A4" else (Mm(215.9), Mm(279.4))
    if spec.get("landscape"):
        sec.orientation = WD_ORIENT.LANDSCAPE
        w, h = h, w
    sec.page_width, sec.page_height = w, h
    links = 0
    for b in spec["blocks"]:
        kind = b["type"]
        if kind == "heading":
            p = doc.add_heading("", int(b["level"]))
            links += _runs(p, [dict(s, t=" ".join(s["t"].split())) for s in b["spans"]], qn, OxmlElement, RT)
        elif kind == "paragraph":
            p = doc.add_paragraph(style="Quote" if b.get("style") == "quote" else None)
            links += _runs(p, b["spans"], qn, OxmlElement, RT)
        elif kind == "list":
            style = "List Number" if b.get("ordered") else "List Bullet"
            for item in b["items"]:
                links += _runs(doc.add_paragraph(style=style), item, qn, OxmlElement, RT)
        elif kind == "table":
            t = doc.add_table(rows=1 + len(b["rows"]), cols=len(b["header"]))
            t.style = "Table Grid"
            for c, text in enumerate(b["header"]):
                cell = t.cell(0, c)
                cell.text = ""
                cell.paragraphs[0].add_run(text).bold = True
            trpr = t.rows[0]._tr.get_or_add_trPr()
            head = OxmlElement("w:tblHeader")
            head.set(qn("w:val"), "true")
            trpr.append(head)
            for r, row in enumerate(b["rows"], 1):
                for c, text in enumerate(row):
                    t.cell(r, c).text = text
        elif kind == "code":
            p = doc.add_paragraph()
            lines = b["text"].split("\n")
            for n, line in enumerate(lines):
                run = p.add_run(line)
                run.font.name = "Consolas"
                run.font.size = Pt(9.5)
                if n < len(lines) - 1:
                    run.add_break()
        elif kind == "page_break":
            doc.add_page_break()
    cp = doc.core_properties
    now = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0, tzinfo=None)
    cp.title, cp.author, cp.last_modified_by = spec.get("title", ""), "", ""
    cp.subject = cp.keywords = cp.comments = cp.category = ""
    cp.created = cp.modified = now
    cp.revision = 1
    app = f"copuppet {options.get('version', '')}".strip()
    for part in doc.part.package.iter_parts():
        if str(part.partname) == "/docProps/app.xml":
            blob = re.sub(rb"<Application>[^<]*</Application>", b"<Application>" + app.encode("ascii", "replace")
                          + b"</Application>", part.blob)
            blob = re.sub(rb"<(Company|Manager|Template)>[^<]*</\1>", rb"<\1></\1>", blob)
            part._blob = blob
    out = io.BytesIO()
    doc.save(out)
    return {"format": "docx", "file": base64.b64encode(out.getvalue()).decode("ascii"), "links": links}
