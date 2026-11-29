"""Skins: configuration as code for one environment (selectors, window paths, timings, sign-in, prompts).

The engine never hard-codes how a Copilot surface looks. A skin is a directory with `skin.yaml`; the path comes
from `--skin` or the COPUPPET_SKIN environment variable. A missing or malformed skin is an error that says what
to fix, never a silent default.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

import yaml

FORMAT = 1
BACKENDS = ("edge", "winapp")
REQUIRED = {
    "edge": ("url", "selectors"),
    "winapp": ("window",),
}
EDGE_SELECTORS = ("input", "send", "reply", "busy")
# optional, but the backend refuses to send without the two proofs: temporary_chat, temporary_on, signed_in,
# model, done, code, limit_marker, error_marker, challenge_marker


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


def locate(explicit: str | None = None) -> Path:
    raw = explicit or os.environ.get("COPUPPET_SKIN")
    if not raw:
        raise SkinError("no skin given: pass --skin DIR or set COPUPPET_SKIN; to start one: copuppet init-skin DIR, "
                        "then copuppet discover (also as python -m copuppet ...)")
    return Path(raw).expanduser()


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
            ignore = section.get("notices_ignore") or []
            if not isinstance(ignore, list) or not all(isinstance(x, str) and x.strip() for x in ignore):
                raise SkinError(f"{f}: edge.notices_ignore must be a list of non-empty texts")
            for i, rule in enumerate(section.get("dismiss") or []):
                if not isinstance(rule, dict) or not rule.get("when") or not rule.get("click"):
                    raise SkinError(f"{f}: edge.dismiss[{i}] needs both 'when' (the modal) and 'click' (the button)")
    return Skin(path=root, name=str(data.get("name") or root.name), backends=backends,
                prompts=data.get("prompts") or {})
