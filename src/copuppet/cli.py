"""copuppet command line.

    copuppet check [--skin DIR] [--backend edge|winapp]   validate the skin and report what blocks each backend
"""
from __future__ import annotations

import argparse
import sys

from . import __version__
from .backend import BackendError
from .backends import make
from .skin import SkinError, load


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="copuppet", description=__doc__.splitlines()[0])
    ap.add_argument("--version", action="version", version=f"copuppet {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check", help="validate the skin and report readiness per backend")
    c.add_argument("--skin")
    c.add_argument("--backend", choices=("edge", "winapp"))
    a = ap.parse_args(argv)
    try:
        skin = load(a.skin)
    except SkinError as e:
        print(f"copuppet: {e}", file=sys.stderr)
        return 2
    names = [a.backend] if a.backend else sorted(skin.backends)
    worst = 0
    print(f"skin '{skin.name}' ({skin.path}): ok, backends {sorted(skin.backends) or 'none'}")
    for n in names:
        try:
            problems = make(n, skin).ready()
        except (BackendError, SkinError) as e:
            problems = [str(e)]
        print(f"  {n}: {'ready' if not problems else 'not ready'}")
        for p in problems:
            print(f"    - {p}")
        worst = max(worst, 1 if problems else 0)
    return worst


if __name__ == "__main__":
    sys.exit(main())
