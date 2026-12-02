"""Reading a PDF inside the contained worker (#151). Bytes in, passages out: the text of each page split at blank
lines, anchored to the page number. Text only: images, forms, attachments and annotations are counted, never
opened; a scanned page has no text layer and comes back empty (counted, so Copilot says so instead of guessing)."""
from __future__ import annotations

import io
import re

MAX_PAGES = 300
PAGE_TEXT = 50_000
MAX_TEXT = 400_000
STREAM_MAX = 50 * 2 ** 20


def run(data: bytes, options: dict) -> dict:
    import pypdf.filters as filters
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    for name in ("ZLIB_MAX_OUTPUT_LENGTH", "LZW_MAX_OUTPUT_LENGTH", "RUN_LENGTH_MAX_OUTPUT_LENGTH",
                 "MAX_DECLARED_STREAM_LENGTH", "MAX_ARRAY_BASED_STREAM_OUTPUT_LENGTH", "FLATE_MAX_BUFFER_SIZE"):
        if hasattr(filters, name):                      # pypdf's own decompression limits, set explicitly
            setattr(filters, name, min(getattr(filters, name), STREAM_MAX))
    try:
        reader = PdfReader(io.BytesIO(data), strict=False)
        if reader.is_encrypted and not reader.decrypt(""):
            return {"refused": "the PDF is protected with a password; save an unprotected copy"}
        total = len(reader.pages)
    except (PdfReadError, ValueError, KeyError, TypeError) as e:
        return {"refused": f"the PDF could not be read ({type(e).__name__}); it may be damaged"}
    root = reader.trailer.get("/Root") or {}
    names = root.get("/Names") or {}
    counts = {"pages": total, "empty_pages": 0, "clipped_pages": 0, "skipped_pages": 0, "annotations": 0,
              "forms": int("/AcroForm" in root), "attachments": int("/EmbeddedFiles" in names)}
    passages, notes, chars = [], [], 0
    for i in range(min(total, MAX_PAGES)):
        try:
            page = reader.pages[i]
            counts["annotations"] += len(page.get("/Annots") or [])
            text = page.extract_text() or ""
        except Exception:                               # one bad page (bomb limit, broken stream) is skipped
            counts["skipped_pages"] += 1
            continue
        if len(text) > PAGE_TEXT:
            text, counts["clipped_pages"] = text[:PAGE_TEXT], counts["clipped_pages"] + 1
        pieces = [" ".join(p.split()) for p in re.split(r"\n\s*\n", text)]
        pieces = [p for p in pieces if p]
        if not pieces:
            counts["empty_pages"] += 1
        for p in pieces:
            passages.append({"anchor": f"page {i + 1}", "text": p})
            chars += len(p)
        if chars > MAX_TEXT:
            notes.append(f"stopped after {MAX_TEXT} characters, on page {i + 1} of {total}")
            break
    if total > MAX_PAGES and not notes:
        notes.append(f"pages 1 to {MAX_PAGES} of {total} were read")
    if counts["empty_pages"]:
        notes.append(f"{counts['empty_pages']} pages have no text layer (scanned or images); their content is "
                     "unknown, not empty")
    return {"format": "pdf", "passages": passages, "counts": counts, "notes": notes}
