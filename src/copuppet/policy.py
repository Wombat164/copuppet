"""Policy for driver mode (docs/model.md): what an action may touch, and what may leave the machine.

- Paths: resolved inside the work root (I6). Rejected: absolute paths, `..` escapes, reparse points and junctions
  (any component), alternate data streams (`name:stream`), UNC and device paths, DOS device names, 8.3 short names,
  and any component ending in a dot or a space (Win32 strips those, so `a.py.` would become `a.py`).
- Deny globs (always): .env, .git/, keys, credentials, matched against the whole path, every prefix and every
  component (so `sub/credentials/db.yaml` is denied too).
- Writes: only below the output folder, only allowlisted text suffixes, never into a dot-folder.
- Egress: `redact` replaces secrets (also a private key cut by paging, and base64 blocks); `charge` enforces the
  per-run bytes-out budget. The driver redacts an observation BEFORE clipping and wrapping it.
"""
from __future__ import annotations

import fnmatch
import os
import re
from dataclasses import dataclass, field
from pathlib import Path, PureWindowsPath

DEFAULT_DENY = (".env", ".env.*", "*.pem", "*.key", "*.pfx", "*.p12", "id_rsa*", "id_ed25519*", "*.kdbx",
                "credentials*", "*secret*", ".git", ".copuppet", ".ssh", ".aws", ".azure", ".gnupg", ".npmrc", ".pypirc",
                ".netrc", "*.kube*", "kubeconfig*",
                # FK-1: note-app settings and caches (plugin data.json holds API keys; caches hold note copies)
                ".obsidian", ".trash", ".smart-env", ".logseq", ".foam", ".silverbullet", ".zettlr", ".dendron",
                ".vscode", ".idea")
WRITE_SUFFIXES = (".md", ".txt", ".csv", ".json", ".yaml", ".yml", ".log", ".tsv")
DOCUMENT_SUFFIXES = (".docx", ".xlsx", ".pptx", ".pdf")          # write_document (#151); one format per suffix
EDIT_SUFFIXES = (".md", ".txt")                 # files Copilot may create or change in the work folder (#43)
# files other agents read as instructions: an edit is allowed but the approval carries a warning
INSTRUCTION_FILES = ("claude.md", "claude.local.md", "agents.md", "agent.md", "agents.override.md", "gemini.md",
                     "copilot-instructions.md", ".cursorrules", ".windsurfrules", "conventions.md")   # RD-9
DOS_DEVICES = {"con", "prn", "aux", "nul", "conin$", "conout$", "clock$",
               *(f"com{i}" for i in (*range(10), "\u00b9", "\u00b2", "\u00b3")),
               *(f"lpt{i}" for i in (*range(10), "\u00b9", "\u00b2", "\u00b3"))}   # RT19-9: COM\u00b9 too
_KEY = r"(?:password|passwd|pwd|pass|secret|api[_-]?key|apikey|token|client[_-]?secret|access[_-]?key|auth)"
SECRET_PATTERNS = [
    ("private-key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)",
                               re.DOTALL)),
    # 3+ base64 lines, also behind the line numbers of read_file ("11: ") and search hits ("key.txt:12: ")
    ("base64-block", re.compile(r"(?:^[ \t]*(?:[\w./\\-]+:)?(?:\d+:[ \t]*)?[A-Za-z0-9+/=]{40,}[ \t]*\r?\n){2,}"
                                r"[ \t]*(?:[\w./\\-]+:)?(?:\d+:[ \t]*)?[A-Za-z0-9+/=]{20,}", re.MULTILINE)),
    ("github-token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,})")),
    ("gitlab-token", re.compile(r"\bglpat-[A-Za-z0-9_\-]{20,}")),
    ("openai-key", re.compile(r"\bsk-(?:proj-|ant-)?[A-Za-z0-9_\-]{20,}")),
    ("aws-key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("slack-token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}")),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_\-]{8,}\.eyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}")),
    ("url-credentials", re.compile(r"\b[a-z][a-z0-9+.\-]*://[^\s:/@]+:[^\s@/]+@")),
    ("bearer", re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-]{20,}")),
    # no leading \b: API_TOKEN, MY_API_KEY, DB_PASS; quotes allowed around the key and the value
    ("password-assignment", re.compile(rf"(?i){_KEY}[A-Za-z0-9_\-]*[\"']?[ \t]*[:=][ \t]*[\"']?[^\s\"',;]{{6,}}")),
    ("iban", re.compile(r"(?i)\b[A-Z]{2}\d{2}(?:[ ]?[A-Z0-9]{4}){3,7}\b")),
]


# AP-7: characters a person cannot see (controls, format characters such as zero-width and bidi marks and the
# U+E0000 tag block used for "ASCII smuggling", unassigned and private-use code points, line and paragraph
# separators) plus the default-ignorable ones Unicode gives a letter or mark category (Hangul fillers, the
# combining grapheme joiner, variation selectors).
_IGNORABLE = {0x034F, 0x115F, 0x1160, 0x17B4, 0x17B5, 0x3164, 0xFFA0, *range(0x180B, 0x1810), *range(0xFE00, 0xFE10),
              *range(0xE0100, 0xE01F0)}


def marked(text: str) -> str:
    """Text a person reads, with every character they cannot see shown as <U+XXXX> (escape sequences, zero-width,
    bidi, private use, stray carriage returns, line and paragraph separators). Only newline and tab stay as they
    are, so the text keeps its lines (SX14-2, SX14-3, SX14-5)."""
    return "".join(c if c in "\n\t" or not hidden_char(c) else f"<U+{ord(c):04X}>" for c in text)


def hidden_char(ch: str) -> bool:
    import unicodedata
    if ch in "\n\t":
        return False
    return unicodedata.category(ch) in ("Cc", "Cf", "Co", "Cn", "Cs", "Zl", "Zp") or ord(ch) in _IGNORABLE


def redact_text(text: str) -> str:
    """The secret patterns applied to any text (used where no Policy exists, e.g. a file the person feeds)."""
    for name, pat in SECRET_PATTERNS:
        text = pat.sub(f"[REDACTED:{name}]", text)
    return text


class PolicyError(PermissionError):
    def __init__(self, rule: str, detail: str):
        super().__init__(f"{rule}: {detail}")
        self.rule = rule


@dataclass
class Policy:
    root: Path
    output: Path | None = None
    deny: tuple = DEFAULT_DENY
    effects: tuple = ("read",)                  # allowed side-effect classes; "write-local" adds writes
    max_read_bytes: int = 60_000                # per observation
    max_file_bytes: int = 2_000_000             # larger files are not read or searched
    labels: dict = field(default_factory=dict)  # CM-69: {private: [...], untrusted: [...]} folders or globs
    bytes_out_budget: int = 400_000             # per run
    sent: int = 0
    redactions: list = field(default_factory=list)

    def __post_init__(self):
        self.root = Path(self.root).resolve()
        self.output = Path(self.output).resolve() if self.output else (self.root / "_copuppet_out")
        home = (Path.home() / ".copuppet").resolve()
        if self.root == home or self.root in home.parents or home in self.root.parents:
            raise PolicyError("root-home", f"the work folder {self.root} contains or is copuppet's own folder ({home}): "
                                           "memory, skins and backups would be readable; choose a narrower folder")

    # ---------- paths ----------
    def _denied(self, relposix: str) -> str:
        parts = [p for p in relposix.lower().split("/") if p]
        prefixes = ["/".join(parts[:i + 1]) for i in range(len(parts))]
        for g in self.deny:
            g = g.lower()
            if any(fnmatch.fnmatch(x, g) for x in parts + prefixes):
                return g
        return ""

    def resolve_edit(self, rel: str) -> Path:
        """A markdown or text file in the work folder that may be created or edited (effect `edit-text`, #43):
        every path rule of `resolve`, plus no dot-files or dot-folders, plus only EDIT_SUFFIXES."""
        if any(p.startswith(".") and p not in (".", "..")
               for p in PureWindowsPath(str(rel).strip().replace("/", "\\")).parts):
            raise PolicyError("edit-dotdir", "editing dot-files or dot-folders is not allowed")
        if any(hidden_char(c) for c in str(rel)):                                       # AP-7
            raise PolicyError("edit-invisible", "the path contains characters a person cannot see")
        resolved = self.resolve(rel)
        if resolved.suffix.lower() not in EDIT_SUFFIXES:
            raise PolicyError("edit-suffix", f"only {', '.join(EDIT_SUFFIXES)} files can be created or edited")
        if self.output in (resolved, *resolved.parents):
            raise PolicyError("edit-output", "the output folder is for write_file; edit files in the work folder")
        if resolved.parent == self.root and resolved.name.lower() == "agents.md":       # CM-41
            raise PolicyError("edit-rules", "copuppet reads this AGENTS.md as the project's rules; Copilot cannot "
                                            "change its own future rules")
        return resolved

    def resolve(self, rel: str, *, for_write: bool = False, suffixes: tuple = WRITE_SUFFIXES) -> Path:
        if not isinstance(rel, str) or not rel.strip():
            raise PolicyError("path", "a path is required")
        raw = rel.strip().replace("/", "\\")
        pw = PureWindowsPath(raw)
        if pw.drive or raw.startswith(("\\\\", "\\")):
            raise PolicyError("path-absolute", "paths are relative to the work folder")
        parts = [p for p in pw.parts if p not in ("", ".")]
        for part in parts:
            if part == "..":
                raise PolicyError("path-escape", "'..' is not allowed")
            if ":" in part:
                raise PolicyError("path-stream", "alternate data streams are not allowed")
            if part != part.rstrip(". "):
                raise PolicyError("path-trailing", f"{part!r} ends in a dot or space (Windows would strip it)")
            stem = part.split(".")[0].strip(" .").lower()
            if stem in DOS_DEVICES:
                raise PolicyError("path-device", f"{part} is a DOS device name")
            if re.fullmatch(r"[^.~]{1,6}~\d+(\.[^.]{0,3})?", part):
                raise PolicyError("path-shortname", "8.3 short names are not allowed")
            if for_write and part.startswith("."):
                raise PolicyError("write-dotdir", "writing into dot-files or dot-folders is not allowed")
        base = self.output if for_write else self.root
        target = base.joinpath(*parts) if parts else base
        cur = base
        for part in parts:                      # no reparse point anywhere on the way (junctions, symlinks)
            cur = cur / part
            if cur.exists() and (cur.is_symlink() or _is_reparse(cur)):
                raise PolicyError("path-reparse", f"{part} is a link or junction")
        resolved = target.resolve()
        if resolved != base and base not in resolved.parents:
            raise PolicyError("path-outside", "the path resolves outside the allowed folder")
        relposix = resolved.relative_to(self.root).as_posix() if self.root in (resolved, *resolved.parents) else ""
        hit = self._denied(relposix or resolved.name)
        if hit:
            raise PolicyError("path-denied", f"{relposix or resolved.name} matches the deny rule {hit!r}")
        if for_write and resolved.suffix.lower() not in suffixes:
            raise PolicyError("write-suffix", f"only {', '.join(suffixes)} files can be written")
        return resolved

    def resolve_document(self, rel: str) -> Path:
        """A new document in the output folder (#151 S4): every rule of resolve(for_write=True) but with document
        suffixes, plus a plain file name: at most 80 characters of letters, digits, space, - _ ( ) and ., exactly
        one suffix (the stem may not end in another file type such as .exe), no hidden characters."""
        if any(hidden_char(c) for c in str(rel)):                                       # AP-7
            raise PolicyError("doc-invisible", "the path contains characters a person cannot see")
        name = PureWindowsPath(str(rel).strip().replace("/", "\\")).name
        suffix = Path(name).suffix.lower()
        if suffix not in DOCUMENT_SUFFIXES:
            raise PolicyError("doc-suffix", f"a document must end in {', '.join(DOCUMENT_SUFFIXES)}")
        if len(name) > 80 or not re.fullmatch(r"[\w \-().]+", name) or name.startswith((".", " ")):
            raise PolicyError("doc-name", "use a file name of at most 80 characters: letters, digits, spaces, "
                                          "- _ ( ) and one dot before the extension, for example report-2027.docx")
        inner = Path(name[: -len(suffix)]).suffix.lower()
        if inner and inner[1:].isalnum() and len(inner) <= 5:
            raise PolicyError("doc-name", f"the name looks like two file types ({inner}{suffix}); use one, "
                                          "for example report.docx")
        return self.resolve(rel, for_write=True, suffixes=DOCUMENT_SUFFIXES)

    def allow_effect(self, effect: str) -> None:
        if effect not in self.effects:
            raise PolicyError("effect", f"actions with effect {effect!r} are not allowed in this run")

    # ---------- egress ----------
    def redact(self, text: str) -> str:
        out = text
        for name, pat in SECRET_PATTERNS:
            out, n = pat.subn(f"[REDACTED:{name}]", out)
            if n:
                self.redactions.append((name, n))
        return out

    def redact_lines(self, text: str) -> str:
        """RD-2 (CM-15): redact a whole file before it is paged or searched, keeping its line count, so a page or a
        clipped search hit can never hold an unredacted part of a secret that spans lines."""
        out = text
        for name, pat in SECRET_PATTERNS:
            out, n = pat.subn(lambda m, name=name: f"[REDACTED:{name}]" + "\n" * m.group(0).count("\n"), out)
            if n:
                self.redactions.append((name, n))
        return out

    def charge(self, text: str) -> str:
        size = len(text.encode("utf-8"))
        if self.sent + size > self.bytes_out_budget:
            raise PolicyError("bytes-out", f"sending {size} more bytes would pass the run budget "
                                           f"({self.bytes_out_budget}); stopping")
        self.sent += size
        return text

    def outbound(self, text: str) -> str:
        """Redact, then charge the budget (for text that is not wrapped afterwards)."""
        return self.charge(self.redact(text))


def _is_reparse(path: Path) -> bool:
    try:
        st = os.lstat(path)
    except OSError:
        return False
    return bool(getattr(st, "st_file_attributes", 0) & 0x400)      # FILE_ATTRIBUTE_REPARSE_POINT
