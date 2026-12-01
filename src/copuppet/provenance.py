"""Sources and passages (#151, #152): every document copuppet hands Copilot gets a per-run source number and every
passage an id `sN.pM`, with its anchor and the sha256 of its neutralised text. Copilot cites ids; a citation means
"Copilot says it came from here", never that it is true. Later kinds (your input, files, web, script output) use the
same register."""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field

PASSAGE_CHARS = 800
ID_RE = re.compile(r"\[s\d+\.p\d+[^\]]*\]")


@dataclass
class Passage:
    id: str
    anchor: str
    text: str
    sha: str


@dataclass
class Source:
    id: str
    kind: str
    name: str
    sha: str
    label: str
    passages: list = field(default_factory=list)

    @property
    def chars(self) -> int:
        return sum(len(p.text) for p in self.passages)


class Register:
    def __init__(self):
        self.sources: dict = {}

    def add(self, kind: str, name: str, sha: str, label: str, passages) -> Source:
        """passages: [(anchor, text)] already neutralised; long ones are split at a sentence end."""
        for s in self.sources.values():
            if s.sha == sha and s.kind == kind:
                return s
        sid = f"s{len(self.sources) + 1}"
        src = Source(sid, kind, name, sha, label)
        n = 0
        for anchor, text in passages:
            for piece in split(text):
                n += 1
                src.passages.append(Passage(f"{sid}.p{n}", anchor, piece,
                                            hashlib.sha256(piece.encode("utf-8")).hexdigest()))
        self.sources[sid] = src
        return src

    def passage(self, pid: str):
        sid = pid.split(".")[0]
        src = self.sources.get(sid)
        return next((p for p in src.passages if p.id == pid), None) if src else None


def split(text: str, limit: int = PASSAGE_CHARS) -> list:
    """Pieces of at most `limit` characters, cut after a sentence end (or a space) where possible."""
    out = []
    while len(text) > limit:
        cut = max(text.rfind(". ", 0, limit), text.rfind("? ", 0, limit), text.rfind("! ", 0, limit))
        if cut < limit // 2:
            cut = text.rfind(" ", 0, limit)
        cut = cut + 1 if cut > 0 else limit
        out.append(text[:cut].strip())
        text = text[cut:].strip()
    if text:
        out.append(text)
    return out
