"""Skills (#151): instructions for Copilot plus copuppet's own code for one kind of work, after the Agent Skills
approach, adapted for an untrusted model.

A skill is a folder with SKILL.md (strict YAML frontmatter, then `## read`, `## write` or `## use` parts) and, for
shipped skills, worker code that runs only in the contained document worker (docgate). copuppet chooses which skill
to load (a file type, an action's first use, a switch); Copilot may ask for one from the offered list with
use_skill. Skill code is copuppet's own: Copilot never writes the code that reads or builds a file. A skill never
widens permissions: `requires` only narrows when it is offered. The brief carries one index line per offered skill;
a part travels with one step prompt.

Shipped files are hashed in MANIFEST.json (tools/skills_manifest.py); a mismatch disables shipped skills with a
reason. The YAML import is lazy so the worker can import its format module without PyYAML.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
MANIFEST = HERE / "MANIFEST.json"
NAME_RE = re.compile(r"^[a-z][a-z0-9-]{1,31}$")
PART_NAMES = ("read", "write", "use")
MAX_PART = 1500
MAX_SKILL = 4000
MAX_DESCRIPTION = 120
KEYS = {"name", "description", "version", "triggers", "requires", "license", "origin"}
TRIGGER_KEYS = {"extensions", "attach", "actions", "switches"}
REQUIRE_KEYS = {"actions", "switches", "extras", "office", "parts"}
_MARKERS = re.compile(r"<<<|>>>|CANARY-|ACK-|GOT-")
_ACTION_JSON = re.compile(r'"(action|nonce)"\s*:')
_HIDDEN = re.compile("[​-‏‪-‮⁠-⁤⁦-⁩﻿]")


class SkillError(ValueError):
    """A skill file that does not follow the format, with the line and the fix."""


@dataclass(frozen=True)
class Skill:
    name: str
    description: str
    version: str
    triggers: dict
    requires: dict
    parts: dict
    source: str                      # "package" or "user"
    sha: str
    origin: str = ""
    license: str = ""
    path: str = ""

    def index_line(self, parts=None) -> str:
        shown = list(parts if parts is not None else self.parts)
        return f"- {self.name}: {self.description}" + (f" (parts: {', '.join(shown)})" if shown else "")

    def part_offered(self, part: str, catalog) -> bool:
        """SK-2: a part that names actions (requires.parts) is offered only when one of them is in the run."""
        need = (self.requires.get("parts") or {}).get(part)
        return part in self.parts and (not need or any(a in catalog for a in need))


@dataclass
class Discovery:
    skills: list = field(default_factory=list)
    notices: list = field(default_factory=list)
    manifest_ok: bool = True


def _strip_comments(text: str) -> str:
    return re.sub(r"<!--.*?-->", "", text, flags=re.S)


def lint(text: str, *, shipped: bool) -> list:
    """Problems that keep a skill out: copuppet's marker shapes, hidden characters, action JSON (third-party only)."""
    problems = []
    if _MARKERS.search(text):
        problems.append("contains a marker shape copuppet uses (<<<, >>>, CANARY-, ACK-, GOT-); remove it")
    if _HIDDEN.search(text):
        problems.append("contains hidden characters; remove them")
    if not shipped and _ACTION_JSON.search(text):
        problems.append('contains action JSON ("action" or "nonce" keys); a skill may not script actions')
    if "\r" in text:
        problems.append("uses CR line endings; save it with LF")
    return problems


def parse(text: str, folder: str, *, source: str) -> Skill:
    """One SKILL.md; strict: unknown keys, a wrong name, an oversized part or a lint finding is an error."""
    import yaml
    if not text.startswith("---\n") or "\n---\n" not in text[4:]:
        raise SkillError(f"{folder}/SKILL.md must start with a YAML block between --- lines")
    head, body = text[4:].split("\n---\n", 1)
    try:
        meta = yaml.safe_load(head) or {}
    except yaml.YAMLError as e:
        raise SkillError(f"{folder}/SKILL.md: the frontmatter is not valid YAML ({e})") from None
    if not isinstance(meta, dict):
        raise SkillError(f"{folder}/SKILL.md: the frontmatter must be a mapping")
    unknown = set(meta) - KEYS
    if unknown:
        raise SkillError(f"{folder}/SKILL.md: unknown keys {sorted(unknown)}; allowed: {sorted(KEYS)}")
    name = str(meta.get("name", ""))
    if not NAME_RE.match(name) or name != folder:
        raise SkillError(f"{folder}/SKILL.md: name must be the folder name in lower case letters, digits and hyphens")
    desc = str(meta.get("description", "")).strip()
    if not desc or "\n" in desc or len(desc) > MAX_DESCRIPTION or "://" in desc:
        raise SkillError(f"{folder}/SKILL.md: description must be one line of at most {MAX_DESCRIPTION} characters, "
                         "without links")
    version = str(meta.get("version", ""))
    if not re.fullmatch(r"\d+\.\d+", version):
        raise SkillError(f"{folder}/SKILL.md: version must look like 1.0")
    triggers, requires = meta.get("triggers") or {}, meta.get("requires") or {}
    if not isinstance(triggers, dict) or set(triggers) - TRIGGER_KEYS:
        raise SkillError(f"{folder}/SKILL.md: triggers may only have {sorted(TRIGGER_KEYS)}")
    if not isinstance(requires, dict) or set(requires) - REQUIRE_KEYS:
        raise SkillError(f"{folder}/SKILL.md: requires may only have {sorted(REQUIRE_KEYS)}")
    need = requires.get("parts") or {}
    if not isinstance(need, dict) or any(not isinstance(v, list) or not set(v) <= set(requires.get("actions") or [])
                                         for v in need.values()):
        raise SkillError(f"{folder}/SKILL.md: requires.parts maps a part to actions listed in requires.actions")
    if source == "user" and (set(triggers) - {"switches"} or set(requires) & {"extras", "office"}):
        raise SkillError(f"{folder}/SKILL.md: a skill of your own may only use triggers.switches and "
                         "requires.actions/switches")
    body = _strip_comments(body)
    problems = lint(body, shipped=source == "package")
    if problems:
        raise SkillError(f"{folder}/SKILL.md: " + "; ".join(problems))
    parts = {}
    for chunk in re.split(r"(?m)^## ", body)[1:]:
        title, _, text_ = chunk.partition("\n")
        title, text_ = title.strip().lower(), text_.strip()
        if title not in PART_NAMES:
            raise SkillError(f"{folder}/SKILL.md: part '## {title}' must be one of {', '.join(PART_NAMES)}")
        if len(text_) > MAX_PART:
            raise SkillError(f"{folder}/SKILL.md: part '{title}' has {len(text_)} characters (at most {MAX_PART})")
        parts[title] = text_
    if not parts:
        raise SkillError(f"{folder}/SKILL.md: needs at least one part (## read, ## write or ## use)")
    if sum(len(p) for p in parts.values()) > MAX_SKILL:
        raise SkillError(f"{folder}/SKILL.md: more than {MAX_SKILL} characters in its parts")
    return Skill(name=name, description=desc, version=version, triggers=dict(triggers), requires=dict(requires),
                 parts=parts, source=source, sha=hashlib.sha256(text.encode("utf-8")).hexdigest(),
                 origin=str(meta.get("origin", "")), license=str(meta.get("license", "")), path=folder)


# ---------- manifest ----------
def files() -> list:
    """Every shipped file the manifest covers, as POSIX paths relative to this folder."""
    out = []
    for p in sorted(HERE.rglob("*")):
        if p.is_file() and p != MANIFEST and "__pycache__" not in p.parts:
            out.append(p.relative_to(HERE).as_posix())
    return out


def file_sha(data: bytes) -> str:
    """sha256 over the bytes with CRLF read as LF, so a Windows checkout and a wheel hash the same."""
    return hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()


def compute_manifest() -> dict:
    return {"format": 1, "files": {rel: file_sha((HERE / rel).read_bytes()) for rel in files()}}


def verify() -> str:
    """'' when every shipped file matches MANIFEST.json, else the reason with the next step."""
    try:
        want = json.loads(MANIFEST.read_text(encoding="utf-8"))["files"]
    except (OSError, ValueError, KeyError):
        return "copuppet's skill manifest is missing or damaged; next: reinstall copuppet (install.ps1, or pip)"
    have = compute_manifest()["files"]
    for rel in sorted(set(want) | set(have)):
        if want.get(rel) != have.get(rel):
            return (f"copuppet's skill files differ from the release ({rel}); next: reinstall copuppet "
                    "(install.ps1, or pip install --force-reinstall copuppet)")
    return ""


def module_sha(fmt: str, op: str) -> str:
    """The manifest's hash of a worker module, which the worker checks before importing it."""
    want = json.loads(MANIFEST.read_text(encoding="utf-8"))["files"]
    return want.get(f"{fmt}/{op}.py", "")


# ---------- discovery and selection ----------
def discover(user: bool = True) -> Discovery:
    """Shipped skills, then the person's own from ~/.copuppet/skills (S9; offered only once trusted)."""
    d = Discovery()
    problem = verify()
    if problem:
        d.manifest_ok = False
        d.notices.append(problem)
        return d
    for folder in sorted(p for p in HERE.iterdir() if p.is_dir() and (p / "SKILL.md").is_file()):
        try:
            d.skills.append(parse((folder / "SKILL.md").read_text(encoding="utf-8"), folder.name, source="package"))
        except SkillError as e:
            d.notices.append(str(e))
    if user:
        mine, notes = discover_user({s.name for s in d.skills})
        d.skills += mine
        d.notices += notes
    return d


def extras_available(modules) -> bool:
    import importlib.util
    try:
        return all(importlib.util.find_spec(m) is not None for m in modules)
    except (ImportError, ValueError):
        return False


def offered(skills, catalog, switches=frozenset(), office=frozenset()) -> list:
    """Skills whose requirements hold for this run; `requires` only narrows: at least one of `actions` is offered
    (a format's skill serves reading and writing), every switch is on, every extra installed."""
    out = []
    for s in skills:
        r = s.requires
        if r.get("actions") and not any(a in catalog for a in r["actions"]):
            continue
        if not all(w in switches for w in r.get("switches") or []):
            continue
        if not extras_available(r.get("extras") or []):
            continue
        if not all(o in office for o in r.get("office") or []):
            continue
        out.append(s)
    return out


def for_suffix(skills, suffix: str):
    """The offered skill that handles files with this suffix, or None."""
    suffix = suffix.lower()
    return next((s for s in skills if suffix in [str(x).lower() for x in s.triggers.get("extensions") or []]), None)


# ---------- the person's own skills (#151 S9; CM-75, CM-90) ----------
# A folder in ~/.copuppet/skills follows the Agent Skills format (agentskills.io): SKILL.md with name, description
# and optional license, compatibility and metadata; copuppet's own keys live under metadata. The body is one "use"
# part; references/*.md are further parts. Nothing in the folder is ever run: scripts/, assets/ and allowed-tools
# are ignored with a notice. A skill is offered only after a trusted person saw its full text, trusted by the hash
# of its folder path and every file in it; any change asks again; with nobody to ask it is not offered.
USER_KEYS = {"name", "description", "license", "compatibility", "metadata", "allowed-tools"}
USER_NAME_RE = re.compile(r"^[a-z0-9](?:[a-z0-9]|-(?=[a-z0-9])){0,63}$")
MAX_USER_PART = 4000
MAX_USER_SKILL = 12000
MAX_USER_DESCRIPTION = 1024


def user_dir() -> Path:
    from ..skin import HOME
    return HOME / "skills"


def folder_sha(folder: Path) -> str:
    """The hash of the folder's path and of every file in it (names and bytes), so any change asks again."""
    h = hashlib.sha256(str(folder.resolve()).encode("utf-8"))
    for f in sorted(p for p in folder.rglob("*") if p.is_file()):
        h.update(f.relative_to(folder).as_posix().encode("utf-8") + b"\0" + f.read_bytes() + b"\0")
    return h.hexdigest()


def parse_user(folder: Path) -> tuple:
    """(Skill, notices) for one folder in the person's skills folder, or SkillError with the line to fix."""
    import yaml
    name_dir = folder.name
    text = (folder / "SKILL.md").read_text(encoding="utf-8")
    if not text.startswith("---\n") or "\n---\n" not in text[4:]:
        raise SkillError(f"{name_dir}/SKILL.md must start with a YAML block between --- lines")
    head, body = text[4:].split("\n---\n", 1)
    try:
        meta = yaml.safe_load(head) or {}
    except yaml.YAMLError as e:
        raise SkillError(f"{name_dir}/SKILL.md: the frontmatter is not valid YAML ({e})") from None
    if not isinstance(meta, dict):
        raise SkillError(f"{name_dir}/SKILL.md: the frontmatter must be a mapping")
    unknown = set(meta) - USER_KEYS
    if unknown:
        raise SkillError(f"{name_dir}/SKILL.md: unknown keys {sorted(unknown)}; the Agent Skills format allows "
                         f"{sorted(USER_KEYS)}; put copuppet's own keys under metadata")
    name = str(meta.get("name", ""))
    if not USER_NAME_RE.match(name) or name != name_dir:
        raise SkillError(f"{name_dir}/SKILL.md: name must be the folder name: lower case letters, digits and single "
                         "hyphens, at most 64")
    desc = " ".join(str(meta.get("description", "")).split())
    if not desc or len(desc) > MAX_USER_DESCRIPTION:
        raise SkillError(f"{name_dir}/SKILL.md: description is required, at most {MAX_USER_DESCRIPTION} characters")
    md = meta.get("metadata") or {}
    if not isinstance(md, dict) or any(not isinstance(v, (str, int, float)) for v in md.values()):
        raise SkillError(f"{name_dir}/SKILL.md: metadata must map keys to plain values")
    actions = str(md.get("copuppet-requires-actions", "")).split()
    switches = str(md.get("copuppet-requires-switches", "")).split()
    notices = []
    if meta.get("allowed-tools"):
        notices.append(f"{name}: allowed-tools is ignored (copuppet decides what Copilot may do)")
    for sub in ("scripts", "assets"):
        if (folder / sub).exists():
            notices.append(f"{name}: {sub}/ is not used; copuppet never runs or sends files from a skill")
    parts = {}
    for title, raw in [("use", body)] + [(f"ref-{re.sub(r'[^a-z0-9-]', '-', p.stem.lower())[:40]}",
                                          p.read_text(encoding="utf-8"))
                                         for p in sorted((folder / "references").glob("*.md"))
                                         if (folder / "references").is_dir()]:
        t = _strip_comments(raw).strip()
        problems = lint(t, shipped=False)
        if problems:
            raise SkillError(f"{name_dir}/{'SKILL.md' if title == 'use' else 'references'}: " + "; ".join(problems))
        if len(t) > MAX_USER_PART:
            raise SkillError(f"{name_dir}: part '{title}' has {len(t)} characters (at most {MAX_USER_PART})")
        if t:
            parts[title] = t
    if not parts:
        raise SkillError(f"{name_dir}/SKILL.md: the body is empty")
    if sum(len(p) for p in parts.values()) > MAX_USER_SKILL:
        raise SkillError(f"{name_dir}: more than {MAX_USER_SKILL} characters in all")
    short = desc if len(desc) <= MAX_DESCRIPTION else desc[:MAX_DESCRIPTION - 3] + "..."
    requires = ({"actions": actions} if actions else {}) | ({"switches": switches} if switches else {})
    return Skill(name=name, description=short, version=str(md.get("version", "1.0")), triggers={},
                 requires=requires, parts=parts, source="user", sha=folder_sha(folder),
                 origin="your skills folder", license=str(meta.get("license", "")), path=str(folder)), notices


def discover_user(shipped_names) -> tuple:
    """([Skill], [notice]) from ~/.copuppet/skills; a shipped name cannot be shadowed (CM-74)."""
    skills, notices = [], []
    root = user_dir()
    if not root.is_dir():
        return skills, notices
    for folder in sorted(p for p in root.iterdir() if p.is_dir() and (p / "SKILL.md").is_file()):
        if folder.name in shipped_names:
            notices.append(f"{folder.name}: a guide copuppet ships has this name; yours is ignored (rename it)")
            continue
        try:
            s, n = parse_user(folder)
            skills.append(s)
            notices += n
        except (SkillError, OSError, UnicodeDecodeError) as e:
            notices.append(str(e))
    return skills, notices


def _trust_file() -> Path:
    from ..skin import HOME
    return HOME / "skills-trust.json"


def is_trusted(skill) -> bool:
    try:
        return json.loads(_trust_file().read_text(encoding="utf-8")).get(skill.name) == skill.sha
    except (OSError, ValueError):
        return False


def trust(skill) -> None:
    import os
    p = _trust_file()
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    data[skill.name] = skill.sha
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    os.replace(tmp, p)


def trust_card(skill, notices=()) -> str:
    """The full text the person reads before a guide of their own is offered (hidden characters are marked by the
    approval broker)."""
    head = (f"Use your guide '{skill.name}' from {skill.path}?\n"
            "When Copilot asks for it, copuppet sends its text to Copilot as your preferences. It never changes what "
            "copuppet allows, and nothing in the folder is run. Any change to the folder asks again.\n"
            + "".join(f"Note: {n}\n" for n in notices)
            + f"Description: {skill.description}\n")
    return head + "\n".join(f"--- part {k} ---\n{v}" for k, v in skill.parts.items())
