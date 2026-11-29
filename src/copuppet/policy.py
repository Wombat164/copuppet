"""Policy for driver mode (docs/model.md): what an action may touch, and what may leave the machine.

- Paths: resolved inside the work root (I6). Rejected: absolute paths, `..` escapes, reparse points and junctions
  (any component), alternate data streams (`name:stream`), UNC and device paths, DOS device names, 8.3 short names.
- Deny globs (always): .env, .git/, keys, credentials; plus the run's own.
- Writes: only below the output folder; never code or hook files.
- Egress: every observation passes a secret scan (redacted before sending) and a per-run bytes-out budget.
"""
from __future__ import annotations

import fnmatch
import os
import re
from dataclasses import dataclass, field
from pathlib import Path, PureWindowsPath

DEFAULT_DENY = (".env", ".env.*", "*.pem", "*.key", "*.pfx", "*.p12", "id_rsa*", "id_ed25519*", "*.kdbx",
                "credentials*", "*secret*", ".git", ".git/*", "*/.git/*", ".ssh/*", "*/.ssh/*")
CODE_SUFFIXES = (".py", ".ps1", ".bat", ".cmd", ".exe", ".dll", ".sh", ".js", ".vbs", ".lnk", ".reg")
DOS_DEVICES = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(10)), *(f"lpt{i}" for i in range(10))}
SECRET_PATTERNS = [
    ("private-key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.DOTALL)),
    ("github-token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b")),
    ("gitlab-token", re.compile(r"\bglpat-[A-Za-z0-9_\-]{20,}\b")),
    ("aws-key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("slack-token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b")),
    ("bearer", re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-]{20,}")),
    ("password-assignment", re.compile(r"(?i)\b(password|passwd|pwd|secret|api[_-]?key|token)\s*[:=]\s*\S{6,}")),
    ("iban", re.compile(r"\b[A-Z]{2}\d{2}(?:\s?[A-Z0-9]{4}){3,7}\b")),
]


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
    bytes_out_budget: int = 400_000             # per run
    sent: int = 0
    redactions: list = field(default_factory=list)

    def __post_init__(self):
        self.root = Path(self.root).resolve()
        self.output = Path(self.output).resolve() if self.output else (self.root / "_copuppet_out")

    # ---------- paths ----------
    def resolve(self, rel: str, *, for_write: bool = False) -> Path:
        if not isinstance(rel, str) or not rel.strip():
            raise PolicyError("path", "a path is required")
        raw = rel.strip().replace("/", "\\")
        pw = PureWindowsPath(raw)
        if pw.drive or raw.startswith("\\\\") or raw.startswith("\\"):
            raise PolicyError("path-absolute", "paths are relative to the work folder")
        parts = [p for p in pw.parts if p not in ("", ".")]
        for part in parts:
            if part == "..":
                raise PolicyError("path-escape", "'..' is not allowed")
            if ":" in part:
                raise PolicyError("path-stream", "alternate data streams are not allowed")
            stem = part.split(".")[0].lower()
            if stem in DOS_DEVICES:
                raise PolicyError("path-device", f"{part} is a DOS device name")
            if re.fullmatch(r"[^.~]{1,6}~\d+(\.[^.]{0,3})?", part):
                raise PolicyError("path-shortname", "8.3 short names are not allowed")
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
        for g in self.deny:
            if fnmatch.fnmatch(relposix.lower(), g.lower()) or fnmatch.fnmatch(resolved.name.lower(), g.lower()):
                raise PolicyError("path-denied", f"{relposix or resolved.name} matches the deny rule {g!r}")
        if for_write and resolved.suffix.lower() in CODE_SUFFIXES:
            raise PolicyError("write-code", "writing code, scripts or links is not allowed")
        return resolved

    def allow_effect(self, effect: str) -> None:
        if effect not in self.effects:
            raise PolicyError("effect", f"actions with effect {effect!r} are not allowed in this run")

    # ---------- egress ----------
    def outbound(self, text: str) -> str:
        """Redact secrets and enforce the bytes-out budget before anything is sent to the service."""
        out = text
        for name, pat in SECRET_PATTERNS:
            out, n = pat.subn(f"[REDACTED:{name}]", out)
            if n:
                self.redactions.append((name, n))
        size = len(out.encode("utf-8"))
        if self.sent + size > self.bytes_out_budget:
            raise PolicyError("bytes-out", f"sending {size} more bytes would pass the run budget "
                                           f"({self.bytes_out_budget}); stopping")
        self.sent += size
        return out


def _is_reparse(path: Path) -> bool:
    try:
        st = os.lstat(path)
    except OSError:
        return False
    return bool(getattr(st, "st_file_attributes", 0) & 0x400)      # FILE_ATTRIBUTE_REPARSE_POINT
