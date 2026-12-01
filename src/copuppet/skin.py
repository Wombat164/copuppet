"""Skins: configuration as code for one environment (selectors, window paths, timings, sign-in, prompts).

The engine never hard-codes how a Copilot surface looks. A skin is a directory with `skin.yaml`; the path comes
from `--skin` or the COPUPPET_SKIN environment variable. A missing or malformed skin is an error that says what
to fix, never a silent default.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

import yaml

from . import command

FORMAT = 1
BACKENDS = ("edge", "winapp")
REQUIRED = {
    "edge": ("url", "selectors"),
    "winapp": ("window",),
}
EDGE_SELECTORS = ("input", "send", "reply", "busy")
# optional, but the backend refuses to send without the two proofs: temporary_chat, temporary_on, signed_in,
# model, done, code, limit_marker, error_marker, challenge_marker


UNSAFE = re.compile("(?i)javascript:|<script|^ *js=|^ *_react=|^ *_vue=")   # selectors only (#28)


class SkinError(ValueError):
    pass


@dataclass(frozen=True)
class Skin:
    path: Path
    name: str
    backends: dict
    prompts: dict

    def backend(self, name: str) -> dict:
        if name not in self.backends:
            raise SkinError(f"skin '{self.name}' has no '{name}' section; add one to {self.path / 'skin.yaml'}")
        return self.backends[name]


HOME = Path.home() / ".copuppet"
CONFIG = HOME / "config.yaml"
SKINS = HOME / "skins"


def read_config() -> dict:
    try:
        data = yaml.safe_load(CONFIG.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return {}
    return data if isinstance(data, dict) else {}


def write_config(data: dict) -> None:
    HOME.mkdir(parents=True, exist_ok=True)
    tmp = CONFIG.with_suffix(".tmp")
    tmp.write_text(yaml.safe_dump(data, sort_keys=True), encoding="utf-8")
    tmp.replace(CONFIG)


def resolve(explicit: str | None = None) -> tuple[Path, str]:
    """(skin folder, where it came from), in this order (#22): --skin, COPUPPET_SKIN, the default in
    ~/.copuppet/config.yaml (`copuppet config set skin DIR`), the only skin under ~/.copuppet/skins/."""
    if explicit:
        return Path(explicit).expanduser(), "--skin"
    if os.environ.get("COPUPPET_SKIN"):
        return Path(os.environ["COPUPPET_SKIN"]).expanduser(), "COPUPPET_SKIN"
    cfg = read_config().get("skin")
    if isinstance(cfg, str) and cfg.strip():
        return Path(cfg).expanduser(), f"default in {CONFIG}"
    found = sorted(p for p in SKINS.glob("*") if (p / "skin.yaml").is_file()) if SKINS.is_dir() else []
    if len(found) == 1:
        return found[0], f"the only skin in {SKINS}"
    if len(found) > 1:
        names = ", ".join(p.name for p in found)
        raise SkinError(f"several skins in {SKINS} ({names}); choose one: --skin DIR, or once: "
                        f"{command()} config set skin {found[0]}")
    raise SkinError(f"no skin found yet. The easy way: {command()} setup (sign in once, answer a few yes/no "
                    f"questions). Or pass --skin DIR, set COPUPPET_SKIN, or put one in {SKINS} (init-skin, discover).")


def locate(explicit: str | None = None) -> Path:
    return resolve(explicit)[0]


def load(path: str | Path | None = None) -> Skin:
    root = locate(str(path) if path else None)
    f = root / "skin.yaml"
    try:
        data = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
    except OSError as e:
        raise SkinError(f"cannot read {f}: {e.strerror}") from None
    except yaml.YAMLError as e:
        raise SkinError(f"{f} is not valid YAML: {e}") from None
    if data.get("format") != FORMAT:
        raise SkinError(f"{f}: format is {data.get('format')!r}, this copuppet reads format {FORMAT}")
    backends = data.get("backends") or {}
    unknown = sorted(set(backends) - set(BACKENDS))
    if unknown:
        raise SkinError(f"{f}: unknown backend(s) {unknown}; known: {list(BACKENDS)}")
    for name, section in backends.items():
        missing = [k for k in REQUIRED[name] if not (section or {}).get(k)]
        if missing:
            raise SkinError(f"{f}: backend '{name}' is missing {missing}")
        if name == "edge":
            sel = section["selectors"]
            gaps = [k for k in EDGE_SELECTORS if not sel.get(k)]
            if gaps:
                raise SkinError(f"{f}: edge selectors missing {gaps}")
            signin = section.get("signin") or {}
            if not isinstance(signin, dict):
                raise SkinError(f"{f}: edge.signin must be a mapping (click_button, button)")
            if "click_button" in signin and not isinstance(signin["click_button"], bool):
                raise SkinError(f"{f}: edge.signin.click_button must be true or false")
            if signin.get("click_button") and not signin.get("button"):
                raise SkinError(f"{f}: edge.signin.click_button is on, so edge.signin.button must name the element")
            if str(section.get("temporary") or "required") not in ("required", "unavailable"):
                raise SkinError(f"{f}: edge.temporary must be required or unavailable (#19)")
            hosts = section.get("hosts") or []
            if not isinstance(hosts, list) or not all(isinstance(h, str) and h.strip() and "/" not in h for h in hosts):
                raise SkinError(f"{f}: edge.hosts must be a list of host names (no scheme or path)")
            if section.get("account_kind", "") not in ("", "personal", "work"):
                raise SkinError(f"{f}: edge.account_kind must be personal or work (it keys calibrated limits)")
            phrases = section.get("throttle_phrases") or []
            if not isinstance(phrases, list) or not all(isinstance(x, str) and x.strip() for x in phrases):
                raise SkinError(f"{f}: edge.throttle_phrases must be a list of non-empty texts")
            texts = [*(section.get("selectors") or {}).values(), (section.get("signin") or {}).get("button") or ""]
            for rule in section.get("dismiss") or []:
                if isinstance(rule, dict):
                    texts += [rule.get("when") or "", rule.get("click") or ""]
            bad = [x for x in texts if isinstance(x, str) and UNSAFE.search(x)]
            if bad:
                raise SkinError(f"{f}: skin fields hold selectors, never script ({bad[0][:40]!r}) (#28)")
            ignore = section.get("notices_ignore") or []
            if not isinstance(ignore, list) or not all(isinstance(x, str) and x.strip() for x in ignore):
                raise SkinError(f"{f}: edge.notices_ignore must be a list of non-empty texts")
            for i, rule in enumerate(section.get("dismiss") or []):
                if not isinstance(rule, dict) or not rule.get("when") or not rule.get("click"):
                    raise SkinError(f"{f}: edge.dismiss[{i}] needs both 'when' (the modal) and 'click' (the button)")
    return Skin(path=root, name=str(data.get("name") or root.name), backends=backends,
                prompts=data.get("prompts") or {})
