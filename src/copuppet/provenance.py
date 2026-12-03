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

    def add(self, kind: str, name: str, sha: str, label: str, passages, sid: str | None = None) -> Source:
        """passages: [(anchor, text)] already neutralised; long ones are split at a sentence end."""
        for s in self.sources.values():
            if s.sha == sha and s.kind == kind:
                return s
        sid = sid or f"s{len(self.sources) + 1}"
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


# ---------- checking what Copilot cites (#152; red team 18: RT18-1 to RT18-3, RT18-13) ----------
# A citation is [s1.p12] or [s1.p12 "exact words"]. A found quote proves only that the words are in that passage,
# never that the claim is true: the label says "quote found in <source>", never "checked" or "true" (RT18-1). The
# match is exact after NFKC and whitespace normalisation, so a flipped number or negation never passes (RT18-2);
# a near miss is "quote differs" with a word diff; a quote shorter than MIN_QUOTE is only a citation.
import difflib
import ipaddress
import unicodedata
from urllib.parse import urlsplit

CITE_RE = re.compile(r"\[(s\d+\.p\d+)(?:\s*:?\s*[\"\u201c\u201e]([^\"\u201c\u201d\u201e\]]{1,600})[\"\u201d])?\]")
MIN_QUOTE = 12
STATUS = {"found": "quote found in", "differs": "quote differs from", "cited": "cited, no quote:",
          "short": "quote too short to check, cited:", "unknown": "unknown source"}


@dataclass
class Finding:
    id: str
    status: str               # found | differs | cited | short | unknown
    quote: str = ""
    source: str = ""          # the source's name
    anchor: str = ""
    label: str = ""           # private | untrusted (the source's class, RT18-3)
    passage: str = ""
    diff: str = ""

    def line(self) -> str:
        if self.status == "unknown":
            return f"[{self.id}] unknown source: copuppet gave Copilot no passage with this id"
        where = f"{self.source} ({self.anchor})" + (", untrusted" if self.label == "untrusted" else "")
        text = f"[{self.id}] {STATUS[self.status]} {where}"
        if self.status == "differs":
            text += f": {self.diff}"
        return text


def norm(text: str) -> str:
    t = unicodedata.normalize("NFKC", text)
    t = t.replace("\u2018", "'").replace("\u2019", "'").replace("\u201c", '"').replace("\u201d", '"')
    return " ".join(t.split())


def word_diff(a: str, b: str) -> str:
    """The quote against the closest words of the passage: [-removed-] {+added+}."""
    out = []
    aw, bw = a.split(), b.split()
    cmp = (lambda ws: [w.rstrip(".,;:!?") for w in ws])          # "included." and "included" are one word
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, cmp(aw), cmp(bw), autojunk=False).get_opcodes():
        if op == "equal":
            out.append(" ".join(aw[i1:i2]))
        else:
            if i2 > i1:
                out.append("[-" + " ".join(aw[i1:i2]) + "-]")
            if j2 > j1:
                out.append("{+" + " ".join(bw[j1:j2]) + "+}")
    return " ".join(out)


def _closest(quote: str, passage: str) -> tuple:
    """(ratio, the passage words closest to the quote), over windows of the quote's length."""
    qw, pw = quote.split(), passage.split()
    best = (0.0, "")
    for n in {max(1, len(qw) - 1), max(1, len(qw)), len(qw) + 1}:      # a word dropped or added still aligns
        for i in range(0, max(1, len(pw) - n + 1)):
            cand = " ".join(pw[i:i + n])
            r = difflib.SequenceMatcher(None, quote, cand, autojunk=False).ratio()
            if r > best[0]:
                best = (r, cand)
    return best


def check(text: str, register: Register) -> list:
    """One Finding per citation in `text`, in order (a repeated id with the same quote once)."""
    out, seen = [], set()
    for m in CITE_RE.finditer(text or ""):
        pid, quote = m.group(1), (m.group(2) or "").strip()
        if (pid, quote) in seen:
            continue
        seen.add((pid, quote))
        p = register.passage(pid)
        if p is None:
            out.append(Finding(pid, "unknown", quote))
            continue
        src = register.sources[pid.split(".")[0]]
        f = Finding(pid, "cited", quote, src.name, p.anchor, src.label, p.text)
        if quote:
            if len(norm(quote)) < MIN_QUOTE:
                f.status = "short"
            elif norm(quote) in norm(p.text):
                f.status = "found"
            else:
                ratio, near = _closest(norm(quote), norm(p.text))
                f.status = "differs"
                f.diff = word_diff(near, norm(quote)) if ratio >= 0.6 else "not in this passage"
        out.append(f)
    return out


def footer(findings: list) -> str:
    if not findings:
        return ""
    return "Sources Copilot cited (a found quote shows the words are there, not that the claim is right):\n" + \
        "\n".join("  " + f.line() for f in findings)


# ---------- links in Copilot's text (RT18-13): open only after a warning, a stronger one for internal hosts ----------
_URLS = re.compile(r"\b(?:https?|ftp|file|smb|mailto|ms-[a-z-]+|search-ms):[^\s<>\"'\])]+", re.I)
INTRANET_SUFFIXES = (".local", ".lan", ".internal", ".intranet", ".corp", ".home", ".localdomain", ".home.arpa")


def classify(url: str) -> dict:
    """{"url", "kind", "host", "warning"}: kind web | intranet | address | idn | blocked."""
    try:
        u = urlsplit(url)
        scheme, host = u.scheme.lower(), (u.hostname or "").rstrip(".").lower()
    except ValueError:
        return {"url": url, "kind": "blocked", "host": "", "warning": "this is not a valid web address"}
    if scheme not in ("http", "https"):
        return {"url": url, "kind": "blocked", "host": host,
                "warning": f"a {scheme}: link can open a program or a file share; copuppet does not open it"}
    try:
        ip = ipaddress.ip_address(host.strip("[]"))
        internal = ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved
        return {"url": url, "kind": "intranet" if internal else "address", "host": host,
                "warning": ("an address inside a private network: opening it can reach systems on your network"
                            if internal else "a bare IP address: there is no name to check who runs it")}
    except ValueError:
        pass
    if "." not in host or host.endswith(INTRANET_SUFFIXES):
        return {"url": url, "kind": "intranet", "host": host,
                "warning": "an internal name: opening it can reach systems on your network or intranet"}
    if host.startswith("xn--") or ".xn--" in host:
        return {"url": url, "kind": "idn", "host": host,
                "warning": "an international name that may imitate a known site; check every letter"}
    return {"url": url, "kind": "web", "host": host,
            "warning": "a web page of " + host + "; it opens in your browser, not in copuppet"}


def links(text: str) -> list:
    seen, out = set(), []
    for m in _URLS.finditer(text or ""):
        url = m.group(0).rstrip(".,;:!?")
        if url not in seen:
            seen.add(url)
            out.append(classify(url))
    return out
