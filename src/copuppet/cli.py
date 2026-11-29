"""copuppet command line.

    copuppet check [--skin DIR] [--backend edge|winapp]   validate the skin and report what blocks each backend
    copuppet ask "PROMPT" [--skin DIR] [--backend edge] [--json]   send one prompt through the UI, print the reply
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
    q = sub.add_parser("ask", help="send one prompt through the UI and print the reply")
    q.add_argument("prompt")
    q.add_argument("--skin")
    q.add_argument("--backend", default="edge", choices=("edge", "winapp"))
    q.add_argument("--timeout", type=float)
    q.add_argument("--json", action="store_true")
    q.add_argument("--verbose", action="store_true", help="log each step to stderr")
    q.add_argument("--display", choices=("auto", "headless", "offscreen", "visible"),
                   help="override the skin's display mode for this run")
    a = ap.parse_args(argv)
    try:
        skin = load(a.skin)
    except SkinError as e:
        print(f"copuppet: {e}", file=sys.stderr)
        return 2
    if a.cmd == "ask":
        return ask(skin, a)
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


def ask(skin, a) -> int:
    import json
    if a.verbose:
        skin.backends.setdefault(a.backend, {})["_verbose"] = True
    if a.display:
        skin.backends.setdefault(a.backend, {})["display"] = a.display
    try:
        backend = make(a.backend, skin)
    except (BackendError, SkinError) as e:
        print(f"copuppet: {e}", file=sys.stderr)
        return 2
    try:
        r = backend.ask(a.prompt, timeout=a.timeout)
    except BackendError as e:
        print(f"copuppet: {e}", file=sys.stderr)
        return 2
    finally:
        backend.close()
    if a.json:
        print(json.dumps({"text": r.text, "complete": r.complete, "backend": r.backend, "seconds": r.seconds,
                          "type_s": r.type_s, "first_token_s": r.first_token_s, "gen_s": r.gen_s,
                          "model_label": r.model_label, "code_blocks": r.code_blocks, "markers": r.markers,
                          "notes": r.notes}, ensure_ascii=False))
    else:
        print(r.text)
        for n in r.notes:
            print(f"copuppet: {n}", file=sys.stderr)
    return 0 if r.complete else 1


if __name__ == "__main__":
    sys.exit(main())
