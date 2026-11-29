"""copuppet command line.

    copuppet check [--skin DIR] [--backend edge|winapp]   validate the skin and report what blocks each backend
    copuppet ask "PROMPT" [--skin DIR] [--backend edge] [--json]   send one prompt through the UI, print the reply
    copuppet drive "GOAL" --root DIR [--allow-writes]   Copilot plans, copuppet executes on DIR; you confirm writes
    copuppet mcp [--root DIR] [--allow-writes]          serve the same over MCP (stdio) for another agent
"""
from __future__ import annotations

import argparse
import os
import secrets
import sys
from pathlib import Path

from . import __version__
from .backend import BackendError
from .backends import make
from .skin import SkinError, load


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["discover"]:                      # the discovery tool keeps its own options
        from .discover import main as discover_main
        return discover_main(argv[1:])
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
        d.add_argument("--max-chat-turns", type=int, help="development: move to a fresh chat after N turns")
        d.add_argument("--skin")
        d.add_argument("--backend", default="edge", choices=("edge", "winapp", "relay"))
        d.add_argument("--relay", help="relay folder (with --backend relay): an outside stand-in answers")
        d.add_argument("--person", choices=("terminal", "relay"), default="terminal",
                       help="who confirms writes and answers Copilot's questions")
        d.add_argument("--verbose", action="store_true")
        d.add_argument("--display", choices=("auto", "headless", "offscreen", "visible"))
    r = sub.add_parser("relay", help="the stand-in's side of a relay run: read the next item, answer it")
    rs = r.add_subparsers(dest="relay_cmd", required=True)
    rn = rs.add_parser("next", help="print the oldest unanswered item; waits until one exists or the run ends")
    rn.add_argument("--dir", required=True)
    rn.add_argument("--wait", type=float, default=300)
    rn.add_argument("--channel", choices=("copilot", "person"), help="only this channel (one stand-in per role)")
    ra = rs.add_parser("answer", help="answer an item; the text comes from --file or stdin")
    ra.add_argument("--dir", required=True)
    ra.add_argument("--id", required=True)
    ra.add_argument("--file")
    ra.add_argument("--meta", help='optional reply fields as JSON, e.g. {"bound": false, "markers": ["limit_marker"]}')
    k = sub.add_parser("calibrate", help="measure prompt length and recall depth (paced, budgeted)")
    k.add_argument("--budget", type=int, default=30, help="hard cap on prompts sent")
    k.add_argument("--skin")
    k.add_argument("--backend", default="edge", choices=("edge",))
    k.add_argument("--display", choices=("auto", "headless", "offscreen", "visible"))
    k.add_argument("--verbose", action="store_true")
    sub.add_parser("discover", help="open Copilot in copuppet's Edge profile and record the page structure "
                                    "(selectors for a skin); `copuppet discover --help` for its options")
    ini = sub.add_parser("init-skin", help="copy the packaged example skin to DIR as the start of your own")
    ini.add_argument("dir")
    a = ap.parse_args(argv)
    if a.cmd == "init-skin":
        return init_skin(a.dir)
    if a.cmd == "relay":
        return relay_cmd(a)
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


def init_skin(target: str) -> int:
    import shutil
    from importlib.resources import files
    dest = Path(target).expanduser()
    if (dest / "skin.yaml").exists():
        print(f"copuppet: {dest / 'skin.yaml'} already exists; not overwriting it", file=sys.stderr)
        return 2
    dest.mkdir(parents=True, exist_ok=True)
    src = files("copuppet") / "example_skin" / "skin.yaml"
    with src.open("rb") as fh, (dest / "skin.yaml").open("wb") as out:
        shutil.copyfileobj(fh, out)
    print(f"wrote {dest / 'skin.yaml'} (the example: every REPLACE value still has to be filled in).")
    print(f"next: copuppet discover --out {dest / 'discovery'}   (sign in once in the window that opens)")
    print(f"then: fill in the selectors and run  copuppet check --skin {dest}")
    return 0


def relay_cmd(a) -> int:
    import json
    import time

    from .relay import Relay, render
    try:
        rl = Relay.attach(a.dir)
    except BackendError as e:
        if a.relay_cmd == "next":
            print(f"nothing pending yet ({e}); run `relay next` again")
            return 1
        print(f"copuppet: {e}", file=sys.stderr)
        return 2
    if a.relay_cmd == "answer":
        try:
            raw = Path(a.file).read_bytes() if a.file else sys.stdin.buffer.read()
            text = raw.decode("utf-8-sig")
            meta = json.loads(a.meta) if a.meta else None
            if meta is not None and not isinstance(meta, dict):
                raise BackendError("--meta must be a JSON object")
            print(f"answered {rl.answer(a.id, text, meta)}")
        except (BackendError, UnicodeDecodeError, ValueError, OSError) as e:
            print(f"copuppet: {e}", file=sys.stderr)
            return 2
        return 0
    deadline = time.monotonic() + a.wait
    while time.monotonic() < deadline:
        items = rl.pending(a.channel)
        if items:
            print(render(items[0]))
            return 0
        if rl.ended():
            print(f"END: the run is over ({rl.ended()})")
            return 3
        try:
            fresh = Relay.attach(a.dir)                 # a new run may have started meanwhile
            if fresh.run != rl.run:
                rl = fresh
        except BackendError:
            pass
        time.sleep(0.3)
    print("nothing pending yet; run `relay next` again")
    return 1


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
    if a.backend == "relay" and not a.relay:
        print("copuppet: --backend relay needs --relay DIR", file=sys.stderr)
        return 2
    if a.person == "relay" and a.backend != "relay":
        print("copuppet: --person relay is for development runs with --backend relay only", file=sys.stderr)
        return 2
    cfg = RunConfig(skin=a.skin, backend=a.backend, display=a.display, verbose=a.verbose, root=a.root,
                    allow_writes=a.allow_writes, keep_text=a.keep_text,
                    max_steps=getattr(a, "max_steps", 25), max_chat_turns=a.max_chat_turns)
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
    relay = None
    if a.backend == "relay":
        from .relay import Relay, person
        relay = Relay.start(a.relay, seed=int(os.environ.get("COPUPPET_SEED") or secrets.randbits(32)))
        runner.skin.backends.setdefault("relay", {})["_relay"] = relay     # one writer: backend and person share it
        if a.person == "relay":
            confirm, ask = person(relay)
    res = None
    try:
        res = runner.driver(a.goal, confirm=confirm, ask=ask, show=show).run()
    except (BackendError, PermissionError) as e:
        print(f"copuppet: {e}", file=sys.stderr)
        return 2
    finally:
        runner.close()
        if relay is not None:
            relay.end(res.status if res is not None else "error")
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
