"""Breaking the lethal trifecta structurally (CM-68, CM-69).

A run that holds private data, reads untrusted content and has a way out can be steered to send the data out.
copuppet's way out is Copilot itself and whatever renders Copilot's replies. Three breaks:

1. Replies are neutralised before any renderer sees them (CM-68): remote images (Markdown, reference-style and
   HTML) are removed, because a client loads them with no click; links and bare URLs lose their query string and
   fragment, the usual place a steered model puts data. The person can opt out per run (`--keep-reply-links`).
2. Web search is detected (CM-68): a skin with a web-search toggle stops the run before sending when it is on; on a
   Copilot that searches by itself, a reply carrying web citations counts as untrusted content entering the chat.
3. Chats carry labels (CM-69): sources are private (personal rules and memory, folders the person names) or
   untrusted (folders the person names, the web). Once one kind is in a chat, the other needs the person's OK; a
   web-backed reply in a chat that holds private data stops the run (it cannot be undone). The ledger records
   every label.
"""
from __future__ import annotations

import fnmatch
import re
from urllib.parse import urlsplit, urlunsplit

PRIVATE, UNTRUSTED = "private", "untrusted"
WEB_ON, WEB_CITATION = "web_on", "web_citation"          # skin markers (backend probe and reply markers)


def web_of(reply) -> dict | None:
    """#132: {"web": True, "sources": [...]} for a reply Copilot built from a web search, else None."""
    if WEB_CITATION not in (getattr(reply, "markers", None) or []):
        return None
    return {"web": True, "sources": list(getattr(reply, "sources", None) or [])}


def sources_line(sources: list[str]) -> str:
    """The one plain line serve and MCP append to a web-backed reply (#132): clients cannot be given a badge."""
    return "[web sources: " + "; ".join(sources) + "]" if sources else "[web sources: not named]"


_URL = r"(?:https?:)?//[^\s<>()\"']+"
_MD_IMAGE = re.compile(r"!\[([^\]\n]{0,500})\]\(\s*<?(" + _URL + r")>?(?:\s+\"[^\"\n]*\")?\s*\)", re.IGNORECASE)
_REF_DEF = re.compile(r"(?m)^( {0,3}\[[^\]\n]{1,200}\]:\s*)<?(" + _URL + r")>?(.*)$", re.IGNORECASE)
_REF_IMAGE = re.compile(r"!\[([^\]\n]{0,500})\]\[([^\]\n]{0,200})\]")
_HTML_MEDIA = re.compile(r"<\s*(img|image|iframe|frame|video|audio|source|track|embed|object|link|script|svg|input"
                         r"|meta|picture|use)\b[^>]*>", re.IGNORECASE)
_CSS_URL = re.compile(r"url\(\s*['\"]?" + _URL + r"['\"]?\s*\)", re.IGNORECASE)
_LINK_URL = re.compile(_URL, re.IGNORECASE)


def _host(url: str) -> str:
    try:
        return (urlsplit(url if "://" in url else "https:" + url).hostname or "?")[:80]
    except ValueError:
        return "?"


def _strip_query(url: str) -> tuple[str, bool]:
    """The URL without query string and fragment; True when something was removed."""
    trail = ""
    while url and url[-1] in ".,;:!?*_~":                 # sentence punctuation after a bare URL
        trail, url = url[-1] + trail, url[:-1]
    try:
        p = urlsplit(url if "://" in url else "https:" + url)
    except ValueError:
        return "[link removed by copuppet]" + trail, True
    if not p.query and not p.fragment and "?" not in url and "#" not in url:
        return url + trail, False
    clean = urlunsplit((p.scheme, p.netloc, p.path, "", ""))
    return clean + trail, True


def neutralise(text: str) -> tuple[str, list[str]]:
    """CM-68: the reply with remote images removed and link queries stripped; and the hosts that were affected."""
    hosts: list[str] = []
    if not text:
        return text, hosts

    def image(m):
        hosts.append(_host(m.group(2)))
        alt = m.group(1).strip() or "image"
        return f"[image removed by copuppet: {alt} ({_host(m.group(2))})]"
    text = _MD_IMAGE.sub(image, text)

    image_refs = {m.group(2).strip().lower() or m.group(1).strip().lower() for m in _REF_IMAGE.finditer(text)}

    def refdef(m):
        label = m.group(1).strip()[1:].split("]")[0].strip().lower()
        if label in image_refs:
            hosts.append(_host(m.group(2)))
            return f"{m.group(1)}[image removed by copuppet ({_host(m.group(2))})]"
        clean, changed = _strip_query(m.group(2))
        if changed:
            hosts.append(_host(m.group(2)))
        return m.group(1) + clean + m.group(3)
    text = _REF_DEF.sub(refdef, text)

    def media(m):
        src = re.search(r"(?:src|href|data|poster|srcset|xlink:href)\s*=\s*['\"]?([^'\" >]+)", m.group(0), re.IGNORECASE)
        hosts.append(_host(src.group(1)) if src else "?")
        return f"[{m.group(1).lower()} removed by copuppet]"
    text = _HTML_MEDIA.sub(media, text)

    def css(m):
        hosts.append(_host(_LINK_URL.search(m.group(0)).group(0)))
        return "url(removed-by-copuppet)"
    text = _CSS_URL.sub(css, text)

    out, last = [], 0
    for m in _LINK_URL.finditer(text):                    # links already cleaned above keep their place
        url = m.group(0)
        trail = url[len(url.rstrip(".,;:!?*_~")):]       # sentence punctuation stays after the note
        clean, changed = _strip_query(url[:len(url) - len(trail)])
        if changed:
            hosts.append(_host(url))
            inside = text[max(0, m.start() - 2):m.start()] in ("](", "]<") or text[m.start() - 1:m.start()] == "<"
            if not inside:                                 # a bare URL says so; a Markdown link keeps its syntax
                clean += " [query removed by copuppet]"
        clean += trail
        out.append(text[last:m.start()])
        out.append(clean)
        last = m.end()
    out.append(text[last:])
    return "".join(out), hosts


def label_of(rel: str, labels: dict) -> str | None:
    """CM-69: the label of a work-folder path from the person's profile ({private: [...], untrusted: [...]}, each a
    folder or a glob relative to the work folder). Untrusted wins when both match."""
    import posixpath
    rel = posixpath.normpath(rel.replace("\\", "/")).lstrip("./").casefold()   # RT19-3: one spelling per file
    found = None
    for kind in (PRIVATE, UNTRUSTED):
        for pat in labels.get(kind) or ():
            pat = posixpath.normpath(str(pat).replace("\\", "/")).strip("/").casefold()
            if not pat or pat == ".":
                continue
            if rel == pat or rel.startswith(pat + "/") or fnmatch.fnmatchcase(rel, pat):
                found = kind
    return found


def other(label: str) -> str:
    return UNTRUSTED if label == PRIVATE else PRIVATE
