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
    counts["markers"] = n + m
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


def not_read(fmt: str, counts: dict) -> str:
    names = {"images": "images", "text_boxes": "text boxes", "tracked_deletions": "tracked deletions",
             "comments": "comments", "headers_footers": "headers or footers with text", "nested": "embedded objects"}
    bits = [f"{counts[k]} {v}" for k, v in names.items() if counts.get(k)]
    ext = counts.get("external") or {}
    if ext:
        bits.append(f"{sum(ext.values())} links or parts that point outside the file (none contacted)")
    return ", ".join(bits)
