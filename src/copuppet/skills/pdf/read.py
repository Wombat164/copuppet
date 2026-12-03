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


LIMITS = {"maximum_declared_stream_length": STREAM_MAX, "array_based_stream_maximum_output_length": STREAM_MAX,
          "zlib_maximum_output_length": STREAM_MAX, "lzw_maximum_output_length": STREAM_MAX,
          "run_length_maximum_output_length": STREAM_MAX, "jbig2_maximum_output_length": STREAM_MAX,
          "brotli_maximum_output_length": STREAM_MAX, "image_maximum_buffer_size": STREAM_MAX,
          "embedded_files_maximum_count": 0, "jbig2dec_binary": None, "disable_legacy_handling": True}


def configure() -> dict:
    """pypdf's own resource limits, set explicitly (pypdf 7 Configuration; module constants on older versions).
    Returns the values in force, for the tests."""
    import pypdf
    if hasattr(pypdf, "overwrite_configuration"):
        from pypdf._configuration import Configuration
        known = {f.name for f in __import__("dataclasses").fields(Configuration)}
        pypdf.overwrite_configuration(**{k: v for k, v in LIMITS.items() if k in known})
        cfg = pypdf.get_configuration() if hasattr(pypdf, "get_configuration") else None
        return {k: getattr(cfg, k) for k in LIMITS if cfg is not None and hasattr(cfg, k)}
    import pypdf.filters as filters                     # pypdf 6
    for name in ("ZLIB_MAX_OUTPUT_LENGTH", "LZW_MAX_OUTPUT_LENGTH", "RUN_LENGTH_MAX_OUTPUT_LENGTH",
                 "MAX_DECLARED_STREAM_LENGTH", "MAX_ARRAY_BASED_STREAM_OUTPUT_LENGTH"):
        if name in vars(filters):
            setattr(filters, name, min(vars(filters)[name], STREAM_MAX))
    return {"zlib_maximum_output_length": vars(filters).get("ZLIB_MAX_OUTPUT_LENGTH")}


def run(data: bytes, options: dict) -> dict:
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    configure()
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
    out = {"format": "pdf", "passages": passages, "counts": counts, "notes": notes}
    if options.get("inventory"):                         # S5: the read-back of a PDF copuppet built
        out["inventory"] = inventory(reader, root, names)
    return out


def inventory(reader, root, names) -> dict:
    """What a built PDF holds beyond text: catalog keys, name trees, annotation kinds and link targets, and
    whether any action other than a URI link exists. The parent compares it with what was approved."""
    annots, uris, actions = {}, [], set()
    for page in reader.pages:
        for ref in page.get("/Annots") or []:
            a = ref.get_object()
            kind = str(a.get("/Subtype", "")).lstrip("/")
            annots[kind] = annots.get(kind, 0) + 1
            act = a.get("/A")
            if act is not None:
                act = act.get_object()
                s = str(act.get("/S", "")).lstrip("/")
                if s == "URI":
                    uris.append(str(act.get("/URI", "")))
                else:
                    actions.add(s)
            if "/AA" in a:
                actions.add("AA")
        if "/AA" in page:
            actions.add("page AA")
    return {"catalog": sorted(str(k).lstrip("/") for k in root.keys()),
            "names": sorted(str(k).lstrip("/") for k in names.keys()),
            "annots": annots, "uris": uris, "actions": sorted(actions)}
