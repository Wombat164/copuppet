"""copuppet command line.

    copuppet check [--skin DIR] [--backend edge|winapp]   validate the skin and report what blocks each backend
    copuppet ask "PROMPT" [--skin DIR] [--backend edge] [--json]   send one prompt through the UI, print the reply
    copuppet drive "GOAL" --root DIR [--allow-writes]   Copilot plans, copuppet executes on DIR; you confirm writes
    copuppet mcp [--root DIR] [--allow-writes]          serve the same over MCP (stdio) for another agent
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
    for name, helptext in (("drive", "driver mode: Copilot plans, copuppet executes on a work folder"),
                           ("mcp", "serve copuppet as an MCP server over stdio")):
        d = sub.add_parser(name, help=helptext)
        if name == "drive":
            d.add_argument("goal")
            d.add_argument("--root", required=True, help="the work folder Copilot may read")
            d.add_argument("--max-steps", type=int, default=25)
            d.add_argument("--json", action="store_true")
        else:
            d.add_argument("--root", help="work folder for copilot_drive (without it, drive is unavailable)")
        d.add_argument("--allow-writes", action="store_true",
                       help="allow write_file into ROOT/_copuppet_out, each write confirmed")
        d.add_argument("--keep-text", action="store_true", help="keep prompt and reply text in the run ledger")
        d.add_argument("--skin")
        d.add_argument("--backend", default="edge", choices=("edge", "winapp"))
        d.add_argument("--verbose", action="store_true")
        d.add_argument("--display", choices=("auto", "headless", "offscreen", "visible"))
    k = sub.add_parser("calibrate", help="measure prompt length and recall depth (paced, budgeted)")
    k.add_argument("--budget", type=int, default=45, help="hard cap on prompts sent")
    k.add_argument("--skin")
    k.add_argument("--backend", default="edge", choices=("edge",))
    k.add_argument("--display", choices=("auto", "headless", "offscreen", "visible"))
    k.add_argument("--verbose", action="store_true")
    a = ap.parse_args(argv)
    if a.cmd == "calibrate":
        return calibrate(a)
    if a.cmd in ("drive", "mcp"):
        return drive_or_serve(a)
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


def calibrate(a) -> int:
    from .calibrate import Calibrator, measured, save
    from .runner import RunConfig, Runner
    try:
        runner = Runner(RunConfig(skin=a.skin, backend=a.backend, display=a.display, verbose=a.verbose))
    except (SkinError, BackendError) as e:
        print(f"copuppet: {e}", file=sys.stderr)
        return 2
    try:
        res = Calibrator(runner.backend, budget=a.budget, skin_name=runner.skin.name,
                         log=lambda m: print(m, file=sys.stderr)).run()
    finally:
        runner.close()
    n = save(res)
    print(f"max prompt: {res.max_prompt_chars} chars {('(' + res.max_prompt_note + ')') if res.max_prompt_note else ''}")
    print(f"recall: passed at {res.recall_chars_passed} chars / {res.recall_turns_passed} turns; "
          f"failed at {res.recall_chars_failed}")
    print(f"prompts sent: {res.prompts}; stopped: {res.stopped or 'no'}; sample {n} for this key "
          f"(measured limits apply from 3: {measured(res.key) or 'not yet'})")
    return 0 if not res.stopped or "budget" in res.stopped else 1


def drive_or_serve(a) -> int:
    import json

    from .runner import RunConfig, Runner
    cfg = RunConfig(skin=a.skin, backend=a.backend, display=a.display, verbose=a.verbose, root=a.root,
                    allow_writes=a.allow_writes, keep_text=a.keep_text,
                    max_steps=getattr(a, "max_steps", 25))
    if a.cmd == "mcp":
        from .mcp_server import serve
        return serve(cfg)
    interactive = sys.stdin.isatty()

    def confirm(message: str) -> bool:
        if not interactive:
            print(f"copuppet: declined (no terminal to ask): {message}", file=sys.stderr)
            return False
        return input(f"{message}. Allow? [y/N] ").strip().lower() in ("y", "yes")

    def ask(question: str) -> str:
        if not interactive:
            return "(no person available; decide yourself)"
        return input(f"[Copilot asks] {question}"+chr(10)+"> ")

    def show(kind: str, text: str):
        print(f"[Copilot {kind}] {text}", file=sys.stderr)

    try:
        runner = Runner(cfg)
    except (SkinError, BackendError) as e:
        print(f"copuppet: {e}", file=sys.stderr)
        return 2
    try:
        res = runner.driver(a.goal, confirm=confirm, ask=ask, show=show).run()
    except (BackendError, PermissionError) as e:
        print(f"copuppet: {e}", file=sys.stderr)
        return 2
    finally:
        runner.close()
    if a.json:
        print(json.dumps({"status": res.status, "copilot_output": res.answer, "steps": res.steps, "plan": res.plan,
                          "reason": res.reason}, ensure_ascii=False))
    else:
        print(f"[{res.status} after {res.steps} steps{': ' + res.reason if res.reason else ''}]")
        if res.answer:
            print(res.answer)
    return 0 if res.status == "finished" else 1


if __name__ == "__main__":
    sys.exit(main())
