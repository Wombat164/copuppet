"""Producing documents (#151 S4): what copuppet checks in its own process before and after the contained worker
builds a file from Copilot's content.

Copilot supplies content as JSON; nothing here builds or parses a document. In order: the content is checked
against the format's schema.json (copuppet's own small validator; an unknown key, a wrong type or an over-limit
size is refused with the JSON path of the first problems); text is cleaned (bidi overrides, tag characters and
controls removed and counted); inline marks (**bold**, *italic*, `code`, [text](url)) become spans; links pass the
link policy (https, http and mailto only, no credentials, query and fragment stripped unless the run keeps links,
the host shown after the text). After the build, the worker's read-back gives the preview the person approves and
the package inventory that must hold only the expected parts.
"""
from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

SKILLS = Path(__file__).resolve().parent / "skills"
WRITABLE = ("docx",)                     # S4; xlsx, pptx and pdf follow in S5
MAX_PARTS = 20
MAX_FILE = 10 * 2 ** 20
MAX_PREVIEW = 60_000
MAX_CELLS = 5000
MAX_PARAGRAPHS = 8000                    # far below the reader's 20,000, so the read-back always reaches the end
KEEP = {"‌", "‍"}              # joiners some scripts need
DOCX_PARTS = {"[Content_Types].xml", "_rels/.rels", "docProps/app.xml", "docProps/core.xml",
              "word/_rels/document.xml.rels", "word/document.xml", "word/fontTable.xml", "word/numbering.xml",
              "word/settings.xml", "word/styles.xml", "word/stylesWithEffects.xml", "word/theme/theme1.xml",
              "word/webSettings.xml"}
_INLINE = re.compile(r"\*\*(?P<b>[^*\n]+?)\*\*|\*(?P<i>[^*\n]+?)\*|`(?P<c>[^`\n]+?)`"
                     r"|\[(?P<lt>[^\]\n]{1,500})\]\((?P<lu>[^()\s]{1,2000})\)")


class ContentError(ValueError):
    """Copilot's content does not fit the format; the text names the JSON paths and what to change."""


def load_schema(fmt: str) -> dict:
    return json.loads((SKILLS / fmt / "schema.json").read_text(encoding="utf-8"))


# ---------- the validator (a strict subset of JSON Schema, plus a discriminated oneOf) ----------
_TYPES = {"object": dict, "array": list, "string": str, "boolean": bool, "integer": int, "number": (int, float)}


def _type_ok(value, names) -> bool:
    for name in names if isinstance(names, list) else [names]:
        if name in ("integer", "number") and isinstance(value, bool):
            continue
        if isinstance(value, _TYPES[name]):
            return True
    return False


def _show(value) -> str:
    text = json.dumps(value, ensure_ascii=True)
    return text if len(text) <= 40 else text[:37] + "..."


def validate(value, schema: dict, root: dict | None = None, path: str = "content", out: list | None = None) -> list:
    """Problems as 'path: what is wrong', at most a few; [] when the value fits."""
    out = [] if out is None else out
    root = root or schema
    if len(out) >= 3:
        return out
    if "$ref" in schema:
        return validate(value, root["$defs"][schema["$ref"]], root, path, out)
    if "enum" in schema and value not in schema["enum"]:
        out.append(f"{path}: must be one of {', '.join(_show(x) for x in schema['enum'])}, not {_show(value)}")
        return out
    if "type" in schema and not _type_ok(value, schema["type"]):
        want = schema["type"] if isinstance(schema["type"], str) else " or ".join(schema["type"])
        out.append(f"{path}: must be {want}, not {type(value).__name__}")
        return out
    if isinstance(value, str):
        if len(value) > schema.get("maxLength", 10 ** 9):
            out.append(f"{path}: {len(value)} characters, at most {schema['maxLength']}")
        if len(value) < schema.get("minLength", 0):
            out.append(f"{path}: must not be empty")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if value < schema.get("minimum", -10 ** 18) or value > schema.get("maximum", 10 ** 18):
            out.append(f"{path}: must be from {schema.get('minimum')} to {schema.get('maximum')}")
    if isinstance(value, list):
        if len(value) > schema.get("maxItems", 10 ** 9):
            out.append(f"{path}: {len(value)} items, at most {schema['maxItems']}")
            return out
        if len(value) < schema.get("minItems", 0):
            out.append(f"{path}: needs at least {schema['minItems']} item(s)")
        for i, item in enumerate(value):
            if "items" in schema:
                validate(item, schema["items"], root, f"{path}[{i}]", out)
            if len(out) >= 3:
                break
    if isinstance(value, dict):
        if "discriminator" in schema:
            key = schema["discriminator"]
            kinds = schema["oneOf"]
            kind = value.get(key)
            if not isinstance(kind, str) or kind not in kinds:          # RT19-6: never a TypeError
                out.append(f"{path}.{key}: must be one of {', '.join(kinds)}, not {_show(kind)}")
                return out
            schema = kinds[kind]
        props = schema.get("properties", {})
        for k in value:
            if k not in props:
                out.append(f"{path}: unknown key {_show(k)} (allowed: {', '.join(props)})")
        for k in schema.get("required", []):
            if k not in value:
                out.append(f"{path}: {k} is required")
        for k, v in value.items():
            if k in props and len(out) < 3:
                validate(v, props[k], root, f"{path}.{k}", out)
    return out[:3]


def schema_text(fmt: str) -> str:
    """The content format for Copilot, generated from schema.json so the guide never disagrees with the check."""
    s = load_schema(fmt)

    def one(spec) -> str:
        if "enum" in spec:
            return "|".join(json.dumps(x) for x in spec["enum"])
        t = spec.get("type")
        if t == "array":
            return "[" + one(spec.get("items", {})) + ", ...]"
        if t == "integer" and "minimum" in spec:
            return f"{spec['minimum']}-{spec['maximum']}"
        if "$ref" in spec:
            return spec["$ref"]
        if isinstance(t, list):
            return " or ".join("text" if x == "string" else x for x in t)
        return {"string": "text", "boolean": "true|false", "number": "number", "integer": "integer"}.get(t, "value")

    def obj(spec, fixed=None) -> str:
        req = set(spec.get("required", []))
        bits = []
        for k, v in spec.get("properties", {}).items():
            val = json.dumps(fixed) if k == "type" and fixed else one(v)
            bits.append(f'"{k}"{"" if k in req else "?"}: {val}')
        return "{" + ", ".join(bits) + "}"
    lines = [f"content = {obj(s)}"]
    block = s["$defs"]["block"]
    lines.append("block is one of:")
    lines += [f"  {obj(v, k)}" for k, v in block["oneOf"].items()]
    lines.append("In text: **bold**, *italic*, `code` and [text](https://...) links; nothing else is formatting. "
                 "Keys with ? may be left out.")
    return "\n".join(lines)


# ---------- text, inline marks and links ----------
def clean(text: str) -> tuple:
    """(text, removed): every character policy.hidden_char marks on a card is removed from the file (bidi overrides,
    tag characters, controls, surrogates, fillers, variation selectors); newline, tab and the two joiners kept."""
    from .policy import hidden_char
    out, removed = [], 0
    for ch in text:
        if ch in "\n\t" or ch in KEEP:
            out.append(ch)
        elif hidden_char(ch):
            removed += 1
        else:
            out.append(ch)
    return "".join(out), removed


def link(url: str, keep_links: bool = False) -> tuple:
    """(target or '', host): an allowed link target, or '' when the link must be written as plain text."""
    try:
        u = urlsplit(url.strip())
    except ValueError:
        return "", ""
    scheme = u.scheme.lower()
    if scheme == "mailto":
        addr = u.path
        if not re.fullmatch(r"[^@\s?&]{1,64}@[A-Za-z0-9.-]{1,253}", addr):
            return "", ""
        return f"mailto:{addr}", addr.rpartition("@")[2].lower()
    if scheme not in ("https", "http") or not u.hostname or u.username or u.password or "@" in u.netloc:
        return "", ""
    try:                                 # RT19-4: the host as it resolves (IDNA), so a lookalike shows as xn--
        port = u.port
        host = u.hostname.encode("idna").decode("ascii").lower()
    except (ValueError, UnicodeError):
        return "", ""
    netloc = (f"[{host}]" if ":" in host else host) + (f":{port}" if port else "")
    if keep_links:
        return urlunsplit((scheme, netloc, u.path, u.query, u.fragment)), host
    return urlunsplit((scheme, netloc, u.path, "", "")), host


def spans(text: str, counts: dict, keep_links: bool) -> list:
    """Inline marks to spans [{t, b?, i?, code?, link?}]; a link's visible text ends with its host in brackets when
    the text is not the link itself, so text and target cannot disagree unseen."""
    out, pos = [], 0
    for m in _INLINE.finditer(text):
        if m.start() > pos:
            out.append({"t": text[pos:m.start()]})
        if m.group("b"):
            out.append({"t": m.group("b"), "b": True})
        elif m.group("i"):
            out.append({"t": m.group("i"), "i": True})
        elif m.group("c"):
            out.append({"t": m.group("c"), "code": True})
        else:
            label, url = m.group("lt"), m.group("lu")
            target, host = link(url, keep_links)
            if not target:
                counts["links_as_text"] = counts.get("links_as_text", 0) + 1
                out.append({"t": f"{label} ({url})"})
            else:
                shown = label if label.strip() in (target, url, target.removeprefix("mailto:")) else f"{label} ({host})"
                counts["links"] = counts.get("links", 0) + 1
                counts.setdefault("targets", []).append(target)               # every target, whole, on the card
                if host.startswith("xn--") or ".xn--" in host:
                    counts["idn"] = counts.get("idn", 0) + 1
                if target != url.strip():
                    counts["links_rewritten"] = counts.get("links_rewritten", 0) + 1
                out.append({"t": shown, "link": target})
        pos = m.end()
    if pos < len(text):
        out.append({"t": text[pos:]})
    return [s for s in out if s["t"]]


def prepare(fmt: str, content, *, keep_links: bool = False) -> tuple:
    """(spec for the worker, counts) or ContentError. Only docx in S4."""
    if fmt not in WRITABLE:
        raise ContentError(f"writing .{fmt} files comes in a later copuppet version; write a .docx file")
    if not isinstance(content, dict):
        raise ContentError("content must be a JSON object")
    problems = validate(content, load_schema(fmt))
    if problems:
        raise ContentError("the content does not fit the .docx format: " + "; ".join(problems)
                           + ". Fix these and send it again.")
    counts: dict = {"removed": 0}

    def txt(s) -> str:
        s, n = clean(str(s))
        counts["removed"] += n
        return s

    def filled(s, where: str) -> str:    # text that would read back as nothing is refused, not silently dropped
        s = txt(s)
        if not s.split():
            raise ContentError(f"{where}: the text is empty or only spaces and hidden characters. Fix it and send it "
                               "again.")
        return s
    cells = sum(len(b["header"]) * (1 + len(b["rows"])) for b in content["blocks"] if b["type"] == "table")
    if cells > MAX_CELLS:
        raise ContentError(f"the tables hold {cells} cells; at most {MAX_CELLS} per file. Split it into two files.")
    paras = sum(len(b["items"]) if b["type"] == "list" else 0 if b["type"] == "table" else 1
                for b in content["blocks"])
    if paras > MAX_PARAGRAPHS:
        raise ContentError(f"the content makes {paras} paragraphs; at most {MAX_PARAGRAPHS} per file. Split it into "
                           "two files.")
    blocks = []
    for i, b in enumerate(content["blocks"]):
        kind = b["type"]
        at = f"content.blocks[{i}]"
        if kind == "heading":
            blocks.append({"type": kind, "level": b["level"],
                           "spans": spans(filled(b["text"], at), counts, keep_links)})
        elif kind == "paragraph":
            blocks.append({"type": kind, "style": b.get("style", "normal"),
                           "spans": spans(filled(b["text"], at), counts, keep_links)})
        elif kind == "list":
            blocks.append({"type": kind, "ordered": bool(b.get("ordered")),
                           "items": [spans(filled(x, f"{at}.items[{n}]"), counts, keep_links)
                                     for n, x in enumerate(b["items"])]})
        elif kind == "table":
            width = len(b["header"])
            for r, row in enumerate(b["rows"]):
                if len(row) != width:
                    raise ContentError(f"content.blocks[{i}].rows[{r}]: {len(row)} cells, the table has {width} "
                                       "columns. Fix it and send it again.")
            blocks.append({"type": kind, "header": [txt(h) for h in b["header"]],
                           "rows": [[txt(c if isinstance(c, str) else _number(c)) for c in row] for row in b["rows"]]})
        elif kind == "code":
            blocks.append({"type": kind, "text": filled(b["text"], at)})
        else:
            blocks.append({"type": kind})
    spec = {"title": txt(content.get("title", ""))[:200], "page": content.get("page", "A4"),
            "landscape": bool(content.get("landscape")), "blocks": blocks}
    return spec, counts


def _number(v) -> str:
    return str(int(v)) if isinstance(v, float) and v.is_integer() and abs(v) < 1e15 else str(v)


def merge(draft: dict | None, content: dict) -> dict:
    """A later part adds its blocks to the draft; title, page and landscape are kept from the first part that
    names them."""
    if not isinstance(content, dict):                     # RT19-6: a refusal, never a TypeError
        raise ContentError("content must be a JSON object with a blocks list")
    if not draft:
        return dict(content)
    if not isinstance(content.get("blocks", []), list):
        raise ContentError("content.blocks: must be a list of blocks")
    out = dict(draft)
    for k in ("title", "page", "landscape"):
        if k not in out and k in content:
            out[k] = content[k]
    extra = set(content) - {"title", "page", "landscape", "blocks"}
    out.update({k: content[k] for k in extra})            # unknown keys still reach the validator
    out["blocks"] = list(draft.get("blocks") or []) + list(content.get("blocks") or [])
    return out


# ---------- after the build ----------
def preview(passages: list) -> str:
    """The read-back as an outline: headings indented by level, paragraphs and list items whole, tables as rows."""
    lines = []
    for p in passages:
        text, anchor, level = str(p.get("text", "")), str(p.get("anchor", "")), p.get("level")
        if level:
            lines.append("  " * (int(level) - 1) + "#" * int(level) + " " + text)
        elif p.get("list"):
            lines.append("    " + ("1. " if p["list"] == "number" else "- ") + text)
        elif anchor.startswith("table "):
            lines.append("    | " + text + " |")
        else:
            lines.append("    " + text)
    return "\n".join(lines)


def expected_text(spec: dict) -> list:
    """The passages the reader must give back for a built spec, whitespace-collapsed, in order (docx)."""
    def flat(s) -> str:
        return " ".join(str(s).split())

    def joined(sp) -> str:
        return flat("".join(x["t"] for x in sp))
    out = []
    for b in spec["blocks"]:
        kind = b["type"]
        if kind in ("heading", "paragraph"):
            out.append(joined(b["spans"]))
        elif kind == "list":
            out += [joined(item) for item in b["items"]]
        elif kind == "table":
            for row in [b["header"], *b["rows"]]:
                vals = [flat(c) for c in row]
                if any(vals):
                    out.append(" | ".join(vals))
        elif kind == "code":
            out.append(flat(b["text"]))
    return [t for t in out if t]


def check_readback(spec: dict, back: dict) -> str:
    """RT19-1 (CM-84): '' when the read-back is complete and equal to the spec, passage by passage; else what
    differs. The card shows the read-back, so a reader that stopped early or lost text would hide it."""
    if back.get("notes"):
        return "the read-back is incomplete: " + "; ".join(str(n) for n in back["notes"])[:200]
    want = expected_text(spec)
    got = [" ".join(str(p.get("text", "")).split()) for p in back.get("passages") or []]
    if len(want) != len(got):
        return f"the read-back has {len(got)} passages, the content {len(want)}"
    for n, (w, g) in enumerate(zip(want, got)):
        if w != g:
            return f"passage {n + 1} reads back differently from the content"
    return ""


def check_package(fmt: str, inventory: dict, links: int) -> str:
    """'' when the built package holds only what copuppet writes, else what is wrong (a copuppet bug)."""
    names = set(inventory.get("parts") or [])
    extra = names - DOCX_PARTS if fmt == "docx" else set()
    if extra:
        return "unexpected parts " + ", ".join(sorted(extra))
    external = inventory.get("external") or {}
    if set(external) - {"hyperlink"}:
        return "external parts other than links: " + ", ".join(sorted(external))
    if external.get("hyperlink", 0) != links:
        return f"{external.get('hyperlink', 0)} links in the file, {links} approved"
    return ""


# ---------- Mark-of-the-Web ----------
ZONE = "[ZoneTransfer]\r\nZoneId=3\r\n"


def can_mark(folder) -> bool:
    """Whether files in `folder` can carry the 'from the internet' stream: a read-only question to Windows about
    the volume (FILE_NAMED_STREAMS), so nothing is written before the person approves. False off Windows."""
    import os
    if os.name != "nt":
        return False
    import ctypes
    from ctypes import wintypes
    path = Path(folder).resolve()
    root = ctypes.create_unicode_buffer(1024)
    if not ctypes.windll.kernel32.GetVolumePathNameW(str(path), root, 1024):
        return False
    flags = wintypes.DWORD()
    ok = ctypes.windll.kernel32.GetVolumeInformationW(root.value, None, 0, None, None, ctypes.byref(flags), None, 0)
    return bool(ok) and bool(flags.value & 0x00040000)


def mark(path) -> bool:
    """Write the Zone.Identifier stream (ZoneId=3) so Office opens the file in Protected View. A fixed internal
    function: the stream name never comes from Copilot and never passes Policy.resolve, which refuses ':'."""
    import os
    if os.name != "nt":
        return False
    try:
        with open(str(path) + ":Zone.Identifier", "w", encoding="ascii", newline="") as f:
            f.write(ZONE)
        return True
    except OSError:
        return False
