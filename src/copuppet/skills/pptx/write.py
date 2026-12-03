"""Building a PowerPoint file inside the contained worker (#151 S5). A checked spec in (see copuppet/docwrite.py),
file bytes out: 16:9 slides from python-pptx's default template, each with a title and either a subtitle, bullets
or one table, plus speaker notes. Text is always text; links come only from approved spans. The template's
thumbnail is dropped, so the file holds no image."""
from __future__ import annotations

import base64
import io


def _runs(paragraph, spans) -> int:
    links = 0
    for s in spans:
        run = paragraph.add_run()
        run.text = s["t"].replace("\n", " ")
        if s.get("b"):
            run.font.bold = True
        if s.get("i"):
            run.font.italic = True
        if s.get("code"):
            run.font.name = "Consolas"
        if s.get("link"):
            run.hyperlink.address = s["link"]
            links += 1
    return links


def run(data: bytes, options: dict) -> dict:
    import json

    from pptx import Presentation
    from pptx.util import Emu, Inches, Pt

    spec = json.loads(data.decode("utf-8"))
    prs = Presentation()
    pkg = prs.part.package
    for r_id in [k for k, r in pkg._rels.items() if r.reltype.endswith("/thumbnail")]:
        pkg.drop_rel(r_id) if hasattr(pkg, "drop_rel") else pkg._rels.pop(r_id)
    for r_id in [k for k, r in prs.part._rels.items() if r.reltype.endswith("/printerSettings")]:
        prs.part._rels.pop(r_id)                    # the template's binary printer settings
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
    width = prs.slide_width
    margin = Inches(0.6)
    links = 0
    for sl in spec["slides"]:
        layout = prs.slide_layouts[0 if sl["kind"] == "title" else 5 if sl["kind"] == "table" else 1]
        slide = prs.slides.add_slide(layout)
        title = slide.shapes.title
        title.left, title.width = margin, Emu(width - 2 * margin)
        title.text_frame.text = ""
        links += _runs(title.text_frame.paragraphs[0], sl["title"])
        if sl["kind"] == "title":
            sub = slide.placeholders[1]
            sub.left, sub.width = margin, Emu(width - 2 * margin)
            sub.text_frame.text = ""
            links += _runs(sub.text_frame.paragraphs[0], sl.get("subtitle") or [])
            if not sl.get("subtitle"):
                sub._element.getparent().remove(sub._element)
        elif sl["kind"] == "bullets":
            body = slide.placeholders[1]
            body.left, body.top = margin, Inches(1.6)
            body.width, body.height = Emu(width - 2 * margin), Inches(5.4)
            frame = body.text_frame
            frame.text = ""
            for n, item in enumerate(sl["bullets"]):
                p = frame.paragraphs[0] if n == 0 else frame.add_paragraph()
                links += _runs(p, item)
        elif sl["kind"] == "table":
            t = sl["table"]
            rows, cols = 1 + len(t["rows"]), len(t["header"])
            shape = slide.shapes.add_table(rows, cols, margin, Inches(1.6), Emu(width - 2 * margin),
                                           Inches(0.4) * rows)
            for c, text in enumerate(t["header"]):
                shape.table.cell(0, c).text = text
            for r, row in enumerate(t["rows"], 1):
                for c, text in enumerate(row):
                    cell = shape.table.cell(r, c)
                    cell.text = text
                    for p in cell.text_frame.paragraphs:
                        for run in p.runs:
                            run.font.size = Pt(14)
        else:                                       # title only: remove the empty body placeholder
            for ph in list(slide.placeholders):
                if ph.placeholder_format.idx != 0:
                    ph._element.getparent().remove(ph._element)
        if sl.get("notes"):
            slide.notes_slide.notes_text_frame.text = sl["notes"]
    cp = prs.core_properties
    cp.title, cp.author, cp.last_modified_by = spec.get("title", ""), "", ""
    cp.subject = cp.keywords = cp.comments = cp.category = ""
    cp.revision = 1
    out = io.BytesIO()
    prs.save(out)
    return {"format": "pptx", "file": base64.b64encode(out.getvalue()).decode("ascii"), "links": links}
