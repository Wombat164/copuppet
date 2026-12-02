"""Reading a Word file inside the contained worker (#151). Bytes in, passages out: one per paragraph, list item or
table row, anchored to the nearest heading and the paragraph number. Not read, only counted: images, text boxes,
comments, tracked deletions, headers and footers."""
from __future__ import annotations

import io

MAX_PARAS = 20_000
MAX_CELLS = 50_000
MAX_TEXT = 400_000


def run(data: bytes, options: dict) -> dict:
    import docx
    from docx.oxml.ns import qn
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    doc = docx.Document(io.BytesIO(data))
    body = doc.element.body
    passages, notes = [], []
    heading, para, tables, cells, chars = "", 0, 0, 0, 0
    stopped = ""
    for child in body.iterchildren():
        if child.tag == qn("w:p"):
            para += 1
            if para > MAX_PARAS:
                stopped = f"stopped after {MAX_PARAS} paragraphs"
                break
            p = Paragraph(child, doc)
            text = " ".join(p.text.split())
            try:
                style = (p.style.name or "") if p.style is not None else ""
            except (KeyError, ValueError, AttributeError):
                style = ""
            if text and (style.lower().startswith("heading") or style.lower() == "title"):
                heading = text[:80]
            if text:
                anchor = f"H: {heading}, para {para}" if heading else f"para {para}"
                passage = {"anchor": anchor, "text": text}
                level = style[8:].strip() if style.lower().startswith("heading ") else ""
                if level.isdigit():
                    passage["level"] = int(level)        # the preview of a produced file indents by it (S4)
                elif style.startswith(("List Bullet", "List Number")):
                    passage["list"] = "number" if "Number" in style else "bullet"
                passages.append(passage)
                chars += len(text)
        elif child.tag == qn("w:tbl"):
            tables += 1
            for r, row in enumerate(Table(child, doc).rows, 1):
                seen, vals = set(), []
                for c in row.cells:                      # merged cells repeat the same cell object
                    if id(c._tc) in seen:
                        continue
                    seen.add(id(c._tc))
                    vals.append(" ".join(c.text.split()))
                    cells += 1
                if any(vals):
                    text = " | ".join(vals)
                    passages.append({"anchor": f"table {tables} row {r}", "text": text})
                    chars += len(text)
                if cells > MAX_CELLS:
                    stopped = f"stopped after {MAX_CELLS} table cells"
                    break
        if chars > MAX_TEXT:
            stopped = f"stopped after {MAX_TEXT} characters"
            break
        if stopped:
            break
    if stopped:
        notes.append(stopped)
    counts = {
        "paragraphs": para, "tables": tables,
        "images": len(body.findall(".//" + qn("w:drawing"))) + len(body.findall(".//" + qn("w:pict"))),
        "text_boxes": len(body.findall(".//" + qn("w:txbxContent"))),
        "tracked_deletions": len(body.findall(".//" + qn("w:del"))),
        "comments": sum(1 for rel in doc.part.rels.values() if rel.reltype.endswith("/comments")),
        "headers_footers": sum(1 for s in doc.sections for hf in (s.header, s.footer)
                               if not hf.is_linked_to_previous and any(p.text.strip() for p in hf.paragraphs)),
    }
    return {"format": "docx", "passages": passages, "counts": counts, "notes": notes}
