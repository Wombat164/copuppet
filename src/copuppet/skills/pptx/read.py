"""Reading a PowerPoint file inside the contained worker (#151). Bytes in, passages out: per slide its title, each
body paragraph, each table row and the speaker notes, anchored as `slide N title|body|table|notes`. Images, charts,
SmartArt and media are counted, never opened."""
from __future__ import annotations

import io

MAX_SLIDES = 500
MAX_SHAPES = 500
MAX_DEPTH = 8
MAX_TEXT = 400_000


def run(data: bytes, options: dict) -> dict:
    from pptx import Presentation
    from pptx.enum.shapes import MSO_SHAPE_TYPE

    prs = Presentation(io.BytesIO(data))
    passages, notes = [], []
    counts = {"slides": 0, "images": 0, "charts": 0, "other_objects": 0}
    state = {"chars": 0}

    def add(anchor: str, text: str) -> None:
        text = " ".join(text.split())
        if text:
            passages.append({"anchor": anchor, "text": text})
            state["chars"] += len(text)

    def walk(shapes, n: int, title_id, depth: int, seen: list) -> None:
        for shape in shapes:
            seen[0] += 1
            if seen[0] > MAX_SHAPES:
                return
            if shape.shape_id == title_id:
                continue
            kind = getattr(shape, "shape_type", None)
            if kind == MSO_SHAPE_TYPE.GROUP:
                if depth < MAX_DEPTH:
                    walk(shape.shapes, n, title_id, depth + 1, seen)
                continue
            if kind == MSO_SHAPE_TYPE.PICTURE:
                counts["images"] += 1
            elif getattr(shape, "has_chart", False):
                counts["charts"] += 1
            elif getattr(shape, "has_table", False):
                for row in shape.table.rows:
                    add(f"slide {n} table", " | ".join(" ".join(c.text.split()) for c in row.cells))
            elif getattr(shape, "has_text_frame", False):
                for p in shape.text_frame.paragraphs:
                    add(f"slide {n} body", p.text)
            elif kind is not None:
                counts["other_objects"] += 1

    for n, slide in enumerate(prs.slides, 1):
        if n > MAX_SLIDES:
            notes.append(f"stopped after {MAX_SLIDES} slides")
            break
        counts["slides"] = n
        title = slide.shapes.title
        if title is not None and title.has_text_frame:
            add(f"slide {n} title", title.text_frame.text)
        seen = [0]
        walk(slide.shapes, n, title.shape_id if title is not None else None, 0, seen)
        if seen[0] > MAX_SHAPES:
            notes.append(f"slide {n}: stopped after {MAX_SHAPES} shapes")
        if slide.has_notes_slide:
            frame = slide.notes_slide.notes_text_frame
            if frame is not None:
                for p in frame.paragraphs:
                    add(f"slide {n} notes", p.text)
        if state["chars"] > MAX_TEXT:
            notes.append(f"stopped after {MAX_TEXT} characters, on slide {n}")
            break
    return {"format": "pptx", "passages": passages, "counts": counts, "notes": notes}
