"""Skins: configuration as code for one environment (selectors, window paths, timings, prompt templates).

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
        raise SkinError("no skin given: pass --skin DIR or set COPUPPET_SKIN (see config.example/ for the format)")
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
    return Skin(path=root, name=str(data.get("name") or root.name), backends=backends,
                prompts=data.get("prompts") or {})
