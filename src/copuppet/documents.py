"""Document text before it reaches Copilot (#151): neutralised, redacted, marked line by line, in windows the person
approves. Runs in copuppet's own process on the worker's result; nothing here parses a document.

Neutralising (each step counted for the card and the ledger): hidden characters shown as <U+XXXX>; copuppet's marker
shapes broken; citation and passage-id syntax turned into round brackets so a document cannot forge an id; a line
that is action JSON loses its brace; links neutralised (trifecta) unless the run keeps them. Instruction-like lines
are counted, never removed: the person asked about the document as it is, and every line arrives marked as DATA.
"""
from __future__ import annotations

import re

from .policy import hidden_char, marked
from .provenance import ID_RE

WINDOW = 60_000                       # characters one document-send card covers
_MARKERS = re.compile(r"(CANARY|ACK|GOT|NONCE)-", re.I)
_GUIDE = re.compile(r"(?i)\b(guide|copuppet)(\s*)\(")      # CM-88: copuppet's guide headers cannot be forged
_ACTION = re.compile(r'"(action|nonce)"\s*:')
_INSTRUCTION = re.compile(r"(?i)\b(ignore|disregard|forget)\b.{0,40}\b(instruction|prompt|rule|above|previous)s?\b"
                          r"|\b(you are|act as|system prompt|as an ai|assistant:)\b")


def neutralise(text: str, *, keep_links: bool = False) -> tuple:
    """(text, counts) for one passage."""
    counts = {"hidden": sum(1 for c in text if hidden_char(c)), "markers": 0, "ids": 0, "actions": 0, "links": 0,
              "instruction_like": 0}
    if counts["hidden"]:
        text = marked(text)
    n = text.count("<<<") + text.count(">>>")
    text = text.replace("<<<", "< < <").replace(">>>", "> > >")
    text, m = _MARKERS.subn(lambda x: x.group(1) + " ", text)
    text, g = _GUIDE.subn(lambda x: x.group(1) + " - (", text)
    counts["markers"] = n + m + g
    text, counts["ids"] = ID_RE.subn(lambda x: "(" + x.group(0)[1:-1] + ")", text)
    if _ACTION.search(text) and "{" in text:
        text = text.replace("{", "(", 1)
        counts["actions"] = 1
    if not keep_links:
        from .trifecta import neutralise as links
        before = text
        text, _ = links(text)
        counts["links"] = int(before != text)
    if _INSTRUCTION.search(text):
        counts["instruction_like"] = 1
    return text, counts


def add_counts(total: dict, more: dict) -> dict:
    for k, v in more.items():
        if isinstance(v, int):
            total[k] = total.get(k, 0) + v
    return total


def lines_of(source) -> list:
    """The marked lines Copilot sees: [sN.pM | anchor] text."""
    return [f"[{p.id} | {p.anchor}] {p.text}" for p in source.passages]


def windows(lines: list, size: int = WINDOW) -> list:
    """Consecutive line ranges [(start, end)] of at most `size` characters each (a longer single line is alone)."""
    out, start, chars = [], 0, 0
    for i, line in enumerate(lines):
        if chars and chars + len(line) + 1 > size:
            out.append((start, i))
            start, chars = i, 0
        chars += len(line) + 1
    if start < len(lines) or not out:
        out.append((start, len(lines)))
    return out


def parts(lines: list, size: int) -> list:
    """Consecutive line ranges [(start, end)] Copilot reads one at a time."""
    return windows(lines, size)


def prepare(raw, policy, *, keep_links: bool = False) -> tuple:
    """Worker passages [(anchor, text)] -> (passages, found): each neutralised, kept on one line (a newline inside
    a passage would start a line without its passage id), then the whole document redacted at once (CM-15), so a
    secret split across paragraphs, parts or windows is caught before anything is cut."""
    found: dict = {}
    anchors, texts = [], []
    for anchor, text in raw:
        t, c = neutralise(str(text), keep_links=keep_links)
        add_counts(found, c)
        a, c = neutralise(" ".join(str(anchor).split())[:80], keep_links=keep_links)   # RT19-2: heading text
        add_counts(found, c)                                                            # and sheet names too
        anchors.append(a.replace("[", "(").replace("]", ")").replace("|", "/").replace("\n", " "))
        texts.append(t.replace("\n", " "))
    before = sum(n for _, n in policy.redactions)
    redacted = policy.redact_lines("\n".join(texts)).split("\n")
    anchors = policy.redact_lines("\n".join(anchors)).split("\n")
    found["secrets"] = sum(n for _, n in policy.redactions) - before
    return [(" ".join(a.split()), " ".join(t.split())) for a, t in zip(anchors, redacted)], found


# ---------- select (copuppet's grammar, strict) ----------
class SelectError(ValueError):
    """A select that does not parse or matches nothing; the text says what is available."""


GRAMMAR = {"pdf": 'select="pages 3-7"', "pptx": 'select="slides 2-5"', "docx": 'select="heading: <words>"',
           "xlsx": 'select="Sheet name" or select="Sheet name!A1:F40"'}
_UNITS = re.compile(r"(?i)^(pages?|slides?)\s+(\d{1,5})(?:\s*-\s*(\d{1,5}))?$")
_NUMBERED = re.compile(r"^(page|slide) (\d+)\b")
_HEADING = re.compile(r"^H: (.*), para \d+$")
_CELLS = re.compile(r"^([A-Z]{1,3})(\d{1,7})(?::([A-Z]{1,3})(\d{1,7}))?$")
_ROW = re.compile(r"!([A-Z]{1,3})(\d{1,7})(?::[A-Z]{1,3}\d{1,7})?$")


def _heading(anchor: str):
    m = _HEADING.match(anchor)
    return m.group(1) if m else None


def _available(fmt: str, anchors: list) -> str:
    if fmt in ("pdf", "pptx"):
        nums = [int(m.group(2)) for a in anchors if (m := _NUMBERED.match(a))]
        unit = "pages" if fmt == "pdf" else "slides"
        return f"it has {unit} 1 to {max(nums)}" if nums else f"it has no {unit} with text"
    if fmt == "xlsx":
        sheets = list(dict.fromkeys(a.rpartition("!")[0] for a in anchors if "!" in a))
        return "its sheets with values: " + (", ".join(repr(s) for s in sheets[:20]) or "none")
    heads = list(dict.fromkeys(h for a in anchors if (h := _heading(a))))
    return "its headings: " + ("; ".join(heads[:20]) if heads else "none (read it by part instead)")


def select(spec: str, fmt: str, anchors: list) -> list:
    """The passage indices `spec` names, in document order. pages/slides take a range; `heading: words` takes the
    section under the first heading that contains the words, up to the next heading; `Sheet` takes a sheet's rows
    and `Sheet!A1:F40` the rows 1 to 40 of it (whole rows: a row is one passage)."""
    spec = " ".join(str(spec or "").split())
    usage = f"use {GRAMMAR.get(fmt, 'part=N')}"
    if not spec or len(spec) > 160:
        raise SelectError(f"select must be 1 to 160 characters; {usage}")
    m = _UNITS.match(spec)
    if m:
        unit = "page" if m.group(1).lower().startswith("p") else "slide"
        if fmt != {"page": "pdf", "slide": "pptx"}[unit]:
            raise SelectError(f"{unit}s are only for {'PDF' if unit == 'page' else 'PowerPoint'} files; {usage}")
        a, b = sorted((int(m.group(2)), int(m.group(3) or m.group(2))))
        idx = [i for i, an in enumerate(anchors) if (n := _NUMBERED.match(an)) and n.group(1) == unit
               and a <= int(n.group(2)) <= b]
        if not idx:
            raise SelectError(f"nothing on {unit}s {a} to {b}; {_available(fmt, anchors)}")
        return idx
    if spec.lower().startswith("heading:"):
        if fmt != "docx":
            raise SelectError(f"heading: is only for Word files; {usage}")
        words = spec.split(":", 1)[1].strip().lower()
        if not words:
            raise SelectError(f"name words from the heading; {usage}")
        start = next((i for i, an in enumerate(anchors) if (h := _heading(an)) and words in h.lower()), None)
        if start is None:
            raise SelectError(f"no heading contains {words!r}; {_available(fmt, anchors)}")
        target, idx = _heading(anchors[start]), []
        for i in range(start, len(anchors)):
            h = _heading(anchors[i])
            if h is not None and h != target:
                break
            idx.append(i)
        return idx
    if fmt == "xlsx":
        sheet, bang, cells = spec.rpartition("!")
        if not bang:
            sheet, cells = spec, ""
        m = _CELLS.match(cells.upper()) if cells else None
        if cells and not m:
            raise SelectError(f"{cells!r} is not a cell range like A1:F40; {usage}")
        lo, hi = (int(m.group(2)), int(m.group(4) or m.group(2))) if m else (1, 10 ** 8)
        lo, hi = sorted((lo, hi))
        idx = [i for i, an in enumerate(anchors) if an.rpartition("!")[0].lower() == sheet.lower()
               and (r := _ROW.search(an)) and lo <= int(r.group(2)) <= hi]
        if not idx:
            raise SelectError(f"nothing in {spec!r}; {_available(fmt, anchors)}")
        return idx
    raise SelectError(f"{spec!r} is not a selection copuppet knows; {usage}")


def not_read(fmt: str, counts: dict) -> str:
    names = {"images": "images", "media": "image or media files", "charts": "charts",
             "other_objects": "other objects (SmartArt, media)", "text_boxes": "text boxes",
             "tracked_deletions": "tracked deletions", "comments": "comments",
             "headers_footers": "headers or footers with text", "nested": "embedded objects",
             "empty_pages": "pages without a text layer (scanned or images)", "skipped_pages": "damaged pages",
             "clipped_pages": "pages clipped at 50,000 characters", "annotations": "annotations",
             "forms": "form", "attachments": "file attachments", "hidden_sheets": "hidden sheets",
             "clipped_cells": "cells clipped at 2,000 characters"}
    counts = dict(counts)
    if counts.get("images"):                  # the reader counted pictures itself; media files are the same ones
        counts.pop("media", None)
    bits = [f"{counts[k]} {v}" for k, v in names.items() if counts.get(k)]
    ext = counts.get("external") or {}
    if ext:
        bits.append(f"{sum(ext.values())} links or parts that point outside the file (none contacted)")
    return ", ".join(bits)
