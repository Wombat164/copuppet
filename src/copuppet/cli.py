"""copuppet command line.

    copuppet check [--skin DIR] [--backend edge|winapp]   validate the skin and report what blocks each backend
    copuppet ask "PROMPT" [--skin DIR] [--backend edge] [--json]   send one prompt through the UI, print the reply
    copuppet drive "GOAL" --root DIR [--allow-writes]   Copilot plans, copuppet executes on DIR; you confirm writes
    copuppet mcp [--root DIR] [--allow-writes]          serve the same over MCP (stdio) for another agent
    copuppet serve [--print-config]                     experimental: Copilot as a local model for opencode
"""
from __future__ import annotations

import argparse
import os
import secrets
import sys
from pathlib import Path

from . import __version__, command
from .backend import BackendError
from .backends import make
from .skin import SkinError, load

PM = command()
EXAMPLES = {
    "check": [f"{PM} check", f"{PM} check --skin C:\\path\\to\\skin"],
    "ask": [f'{PM} ask "Summarise ITIL in one sentence."', f'{PM} ask "List three risks." --json'],
    "chat": [f"{PM}", f'{PM} chat --brief "You help with service management questions."'],
    "drive": [f'{PM} drive "Which notes mention the outage?" --root C:\\work\\notes',
              f'{PM} drive "Write a summary.md of the notes" --root C:\\work\\notes --allow-writes',
              f'{PM} drive "Fix the typos in guide.md" --root C:\\work\\docs --allow-edits',
              f'{PM} drive --resume %USERPROFILE%\\.copuppet\\runs\\20261130-101500-drive.jsonl '
              '--root C:\\work\\docs --allow-edits'],
    "mcp": [f"{PM} mcp --root C:\\work\\shared", "claude mcp add copuppet --scope user -- copuppet mcp --root DIR"],
    "calibrate": [f"{PM} calibrate", f"{PM} calibrate --budget 20"],
    "init-skin": [f"{PM} init-skin %USERPROFILE%\\.copuppet\\skins\\mine"],
    "config": [f"{PM} config show", f"{PM} config set skin %USERPROFILE%\\.copuppet\\skins\\m365",
               f"{PM} config unset skin"],
    "serve": [f"{PM} serve", f"{PM} serve --print-config", f"{PM} serve --port 18471 --per-minute 3"],
    "relay": [f"{PM} relay next --dir RELAYDIR", f"{PM} relay answer --dir RELAYDIR --id 1 < answer.txt"],
}


def _examples(name: str) -> str:
    lines = EXAMPLES.get(name, [])
    return ("examples:\n" + "\n".join("  " + x for x in lines)) if lines else ""


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["discover"]:                      # the discovery tool keeps its own options
        from .discover import main as discover_main
        return discover_main(argv[1:])
    if argv[:1] == ["setup"]:                         # the guided skin keeps its own options (#46)
        from .setup import main as setup_main
        return setup_main(argv[1:])
    ap = argparse.ArgumentParser(prog="copuppet", description=__doc__.splitlines()[0])
    ap.add_argument("--version", action="version", version=f"copuppet {__version__}")
    sub = ap.add_subparsers(dest="cmd")
    _add = sub.add_parser

    def add_parser(name, **kw):                       # every command shows examples in its help (#24)
        kw.setdefault("epilog", _examples(name))
        kw.setdefault("formatter_class", argparse.RawDescriptionHelpFormatter)
        return _add(name, **kw)
    sub.add_parser = add_parser
    ch = sub.add_parser("chat", help="talk to Copilot in this terminal (the default when no command is given)")
    ch.add_argument("--brief", default="", help="standing context for every chat of the session")
    ch.add_argument("--allow-kept-chats", action="store_true",
                    help="accept a Copilot without temporary chats (chats stay in your history)")
    ch.add_argument("--skin")
    ch.add_argument("--display", choices=("auto", "headless", "offscreen", "visible"))
    ch.add_argument("--verbose", action="store_true")
    cf = sub.add_parser("config", help="show or set copuppet's defaults (the default skin)")
    cf.add_argument("action", choices=("show", "set", "unset"))
    cf.add_argument("key", nargs="?", choices=("skin",))
    cf.add_argument("value", nargs="?")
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
    q.add_argument("--allow-kept-chats", action="store_true",
                   help="accept a Copilot without temporary chats (the chat stays in your history)")
    q.add_argument("--file", action="append", default=[], metavar="PATH",
                   help="a .md or .txt file Copilot reads first (sent in parts); repeatable")
    for name, helptext in (("drive", "driver mode: Copilot plans, copuppet executes on a work folder"),
                           ("mcp", "serve copuppet as an MCP server over stdio")):
        d = sub.add_parser(name, help=helptext)
        if name == "drive":
            d.add_argument("goal", nargs="?", default="")
            d.add_argument("--resume", metavar="LEDGER",
                           help="continue a stopped drive from its ledger (~/.copuppet/runs/*-drive.jsonl)")
            d.add_argument("--root", required=True, help="the work folder Copilot may read")
            d.add_argument("--max-steps", type=int, default=25)
            d.add_argument("--json", action="store_true")
        else:
            d.add_argument("--root", help="work folder for copilot_drive (without it, drive is unavailable)")
        d.add_argument("--allow-kept-chats", action="store_true",
                       help="accept a Copilot without temporary chats (chats stay in your history)")
        d.add_argument("--code", action="append", choices=("python", "powershell"), default=[],
                       help="python: short scripts that only compute over files Copilot names (run without asking); "
                            "powershell: short read-only scripts you approve one by one")
        d.add_argument("--docs", action="append", choices=("read", "write", "office"), default=[],
                       help="read: Copilot may read .docx, .pdf, .xlsx and .pptx files in the folder; you see each "
                            "document's exact text before it is sent. write: Copilot may make new Word files in the "
                            "output folder; you see the whole file's text before it is written")
        d.add_argument("--system-read", action="append", default=[],
                       choices=("services", "processes", "eventlog", "hotfixes", "network"),
                       help="let PowerShell code actions read this part of the system (local only); what they read "
                            "goes to Copilot")
        d.add_argument("--allow-edits", action="store_true",
                       help="let Copilot create or change .md/.txt files in ROOT, each change approved by you")
        d.add_argument("--allow-writes", action="store_true",
                       help="allow write_file into ROOT/_copuppet_out, each write confirmed")
        d.add_argument("--keep-text", action="store_true", help="keep prompt and reply text in the run ledger")
        d.add_argument("--keep-reply-links", action="store_true",
            help="leave links and images in Copilot's replies as they are (default: remote images removed, link queries stripped)")
        d.add_argument("--allow-web-search", action="store_true",
            help="run even when the skin shows Copilot's web search switched on")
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
    k.add_argument("--budget", type=int, default=30, help="hard cap on prompts sent per run")
    k.add_argument("--once", action="store_true", help="one run (the default: one run per day keeps Copilot's daily "
                                                       "allowance free; limits are used provisionally from the first)")
    k.add_argument("--more", action="store_true", help="repeat until the limits are adopted, at most 3 runs now")
    k.add_argument("--full", action="store_true", help="measure the longest prompt again even when it already has "
                                                       "its 3 samples")
    k.add_argument("--skin")
    k.add_argument("--backend", default="edge", choices=("edge",))
    k.add_argument("--display", choices=("auto", "headless", "offscreen", "visible"))
    k.add_argument("--verbose", action="store_true")
    sub.add_parser("discover", help="open Copilot in copuppet's Edge profile and record the page structure "
                                    "(selectors for a skin); `copuppet discover --help` for its options")
    sub.add_parser("setup", help="the guided way to a working skin: sign in once, answer a few yes/no questions "
                                 "(`copuppet setup --help`)")
    un = sub.add_parser("undo", help="put the files a task changed back as they were: shows everything first, "
                                     "skips files changed since")
    un.add_argument("ledger", help="the task's ledger (its record in ~/.copuppet/runs; the app shows it in History)")
    un.add_argument("--step", help="only this step (for example s4)")
    up = sub.add_parser("update", help="update copuppet to the newest release: shows the file and its hash, asks, "
                                       "keeps your settings, tests itself and goes back if the test fails")
    up.add_argument("--to", metavar="VERSION", help="a specific release instead of the newest")
    up.add_argument("--yes", action="store_true", help="do not ask")
    up.add_argument("--allow-downgrade", action="store_true", help="allow an older release (never below the "
                                                                   "oldest safe one)")
    ins = sub.add_parser("install", help="set copuppet up on this PC, or repair it: checks, asks, fixes (run it again "
                                         "any time)")
    ins.add_argument("--dry-run", action="store_true", help="only show what would be done")
    ins.add_argument("--change", action="store_true", help="choose the front end again")
    ins.add_argument("--uninstall", action="store_true", help="remove what this wizard created")
    ins.add_argument("--yes", action="store_true", help="with --uninstall: remove without asking")
    ins.add_argument("--revoke", metavar="APP", help="remove an app's key for serve (e.g. chatbox)")
    doc = sub.add_parser("doctor", help="check copuppet on this PC and say what to fix (changes nothing)")
    doc.add_argument("--json", action="store_true", help="machine-readable report (for IT)")
    doc.add_argument("--offline", action="store_true", help="do not look up the newest version")
    win = sub.add_parser("app", help="a small window to chat with Copilot and let it work on a folder, with your OK")
    win.add_argument("--skin", help="skin folder (default: the configured one)")
    win.add_argument("--display", choices=("auto", "headless", "offscreen", "visible"), default=None)
    win.add_argument("--verbose", action="store_true")
    sv = sub.add_parser("serve", help="experimental: Copilot as a local model for opencode (text only unless --allow-tool)")
    sv.add_argument("--port", type=int, default=18470)
    sv.add_argument("--allow-tool", action="append", metavar="NAME",
                    help="let Copilot call this opencode tool (repeatable; read-only = read, glob, grep, list); "
                         "nothing is offered unless named")
    sv.add_argument("--print-config", action="store_true", help="print the opencode provider and agent, then exit")
    sv.add_argument("--per-minute", type=int, default=6, help="turns sent to Copilot per minute (default 6)")
    sv.add_argument("--per-day", type=int, default=200, help="turns sent to Copilot per day (default 200)")
    sv.add_argument("--budget-day", type=int, default=6_000_000, help="characters sent to Copilot per day")
    sv.add_argument("--allow-kept-chats", action="store_true",
                    help="accept a Copilot without temporary chats (chats stay in your history)")
    sv.add_argument("--keep-text", action="store_true", help="keep prompt and reply text in the run ledger")
    sv.add_argument("--keep-reply-links", action="store_true",
        help="leave links and images in Copilot's replies as they are (default: remote images removed, link queries stripped)")
    sv.add_argument("--no-sources-line", action="store_true",
                    help="do not add the line '[web sources: ...]' to web-backed replies (the copuppet field stays)")
    sv.add_argument("--allow-web-search", action="store_true",
        help="run even when the skin shows Copilot's web search switched on")
    sv.add_argument("--skin")
    sv.add_argument("--display", choices=("auto", "headless", "offscreen", "visible"))
    sv.add_argument("--verbose", action="store_true")
    sub.add_parser("openwebui", help="start Open WebUI with copuppet (set up by copuppet install) and open it in "
                                     "your browser; this window is copuppet serve")
    ini = sub.add_parser("init-skin", help="copy the packaged example skin to DIR as the start of your own")
    ini.add_argument("dir")
    a = ap.parse_args(argv)
    interactive = sys.stdin.isatty() and sys.stdout.isatty()
    if a.cmd in (None, "chat", "app", "serve", "openwebui", "drive", "mcp", "ask", "calibrate"):
        from .deployment import gate                  # #178: setup missing or new steps after an update
        rc = gate(interactive=interactive, err=lambda s: print(s, file=sys.stderr))
        if rc is not None:
            return rc
        if interactive:                               # #153: tells, never installs; once a day at most
            from .update import check, notice
            newest = check()
            if newest:
                print(f"copuppet: {notice(newest)}", file=sys.stderr)
    if a.cmd is None:                                 # `python -m copuppet` alone: the front end the person chose
        if not interactive:
            ap.print_help()
            return 2
        from .skin import read_config
        front = read_config().get("frontend") or "none"
        a = ap.parse_args({"app": ["app"], "chatbox": ["serve"], "openwebui": ["openwebui"]}.get(front, ["chat"]))
        if front == "chatbox":
            print("copuppet: serving Copilot for Chatbox; open Chatbox and pick the model 'Copilot'. Ctrl+C stops.",
                  file=sys.stderr)
    if a.cmd == "config":
        return config_cmd(a)
    if a.cmd == "chat":
        return chat_cmd(a)
    if a.cmd == "init-skin":
        return init_skin(a.dir)
    if a.cmd == "relay":
        return relay_cmd(a)
    if a.cmd == "undo":
        from .undo import undo
        if not interactive:
            print("copuppet: undo needs your OK at a terminal or in the app", file=sys.stderr)
            return 2

        from .approvals import Broker, terminal

        def confirm(text: str) -> bool:               # the broker marks hidden characters before this is shown
            print(text)
            return input("Undo these changes? [y/N] ").strip().lower() in ("y", "yes", "j", "ja")
        broker = Broker([terminal(confirm, True)], run="undo")

        def approve(text: str) -> bool:
            return bool(broker.request("undo", text, capability="undo"))
        path = Path(a.ledger)
        if not path.exists():
            from .runner import RUNS
            path = RUNS / a.ledger
        return undo(path, approve, step=a.step)
    if a.cmd == "install":
        from .install import install
        return install(a)
    if a.cmd == "update":
        from .update import update
        return update(to=a.to, yes=a.yes, allow_downgrade=a.allow_downgrade)
    if a.cmd == "doctor":
        from .install import doctor
        return doctor(a)
    if a.cmd == "openwebui":                          # #180: serve here, Open WebUI in the background
        from .openwebui import launch
        return launch(ap.parse_args(["serve"]), out=lambda s: print(s, file=sys.stderr, flush=True))
    if a.cmd == "app":
        from .app.launch import main as app_main
        from .runner import RunConfig, Runner
        try:
            runner = Runner(RunConfig(skin=a.skin, display=a.display, verbose=a.verbose))
        except (SkinError, BackendError) as e:
            print(f"copuppet: {e}", file=sys.stderr)
            return 2
        return app_main(runner, out=lambda s: print(s, file=sys.stderr, flush=True))
    if a.cmd == "serve":
        from .serve import main as serve_main
        return serve_main(a)
    if a.cmd == "calibrate":
        return calibrate(a)
    if a.cmd in ("drive", "mcp"):
        return drive_or_serve(a)
    if a.cmd == "ask":
        return ask(None, a)                           # the runner resolves and loads the skin (#26)
    try:
        skin = load(a.skin)
    except SkinError as e:
        print(f"copuppet: {e}", file=sys.stderr)
        return 2
    names = [a.backend] if a.backend else sorted(skin.backends)
    worst = 0
    from .skin import resolve
    source = resolve(a.skin)[1]
    print(f"skin '{skin.name}' ({skin.path}, from {source}): ok, backends {sorted(skin.backends) or 'none'}")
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


def read_text_file(path: str, limit: int = 2_000_000) -> tuple[str, str]:
    """(name, text) of a .md/.txt file the person hands to Copilot; refuses anything else with the reason."""
    f = Path(path).expanduser()
    if f.suffix.lower() not in (".md", ".txt", ".markdown"):
        raise ValueError(f"{f.name}: only .md and .txt files can be given to Copilot")
    if not f.is_file():
        raise ValueError(f"{f}: no such file")
    if f.stat().st_size > limit:
        raise ValueError(f"{f.name} is larger than {limit} bytes")
    try:
        return f.name, f.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        raise ValueError(f"{f.name} is not UTF-8 text") from None


def ask(skin, a) -> int:
    """One question on the safe path (#26): ledger, redaction, binding; an unusable reply exits 2 with the reason
    and prints no text (P6); --file sends files first (#42)."""
    import json

    from .runner import RunConfig, Runner
    from .attach import NO_TERMINAL, AttachError, approved_text, is_document, load
    try:
        files = [read_text_file(f) for f in a.file if not is_document(f)]
        docs = [f for f in a.file if is_document(f)]
        if docs and not sys.stdin.isatty():
            raise ValueError(NO_TERMINAL)
        if docs:                                          # #151 S7: the same card as in a drive, at this terminal
            from .approvals import Broker, terminal

            def confirm(text: str) -> bool:
                print(text, file=sys.stderr)
                return input("Send this to Copilot? [y/N] ").strip().lower() in ("y", "yes", "j", "ja")
            broker = Broker([terminal(confirm, True)], run="ask")
            from .provenance import Register
            register = Register()
            for n, f in enumerate(docs, 1):
                att = load(f, sid=f"s{n}", register=register)
                files.append((att.name, approved_text(att, broker, "one new Copilot chat")))
        runner = Runner(RunConfig(skin=a.skin, backend=a.backend, display=a.display, verbose=a.verbose,
                                  allow_kept_chats=a.allow_kept_chats))
    except (ValueError, AttachError, SkinError, BackendError) as e:
        print(f"copuppet: {e}", file=sys.stderr)
        return 2
    try:
        r = runner.ask(a.prompt, timeout=a.timeout, files=files)
    except BackendError as e:
        print(f"copuppet: {e}", file=sys.stderr)
        return 2
    finally:
        runner.close()
    for name, _ in files:
        print(f"copuppet: {name} was sent first", file=sys.stderr)
    from .trifecta import sources_line, web_of
    web = web_of(r)                                       # #132
    if a.json:
        print(json.dumps({"copilot_output": r.text, "complete": r.complete, "bound": r.bound,
                          "suspect": getattr(r, "suspect", False), "seconds": r.seconds,
                          "first_token_s": r.first_token_s, "model_label": r.model_label,
                          "code_blocks": r.code_blocks, "files": [n for n, _ in files], "notes": r.notes,
                          "web": bool(web), "sources": web["sources"] if web else []},
                         ensure_ascii=False))
    else:
        print(r.text)
        if web:
            print("\n" + sources_line(web["sources"]))
    return 0


def config_cmd(a) -> int:
    from .skin import CONFIG, SkinError, load, read_config, resolve, write_config
    data = read_config()
    if a.action == "show":
        print(f"config file: {CONFIG}{'' if CONFIG.exists() else ' (not created yet)'}")
        print(f"default skin: {data.get('skin') or '(none)'}")
        try:
            path, source = resolve(None)
            print(f"skin in use without --skin: {path} (from {source})")
        except SkinError as e:
            print(f"skin in use without --skin: none ({e})")
        return 0
    if a.key != "skin":
        print("copuppet: config set|unset takes the key 'skin'", file=sys.stderr)
        return 2
    if a.action == "unset":
        data.pop("skin", None)
        write_config(data)
        print("default skin removed")
        return 0
    if not a.value:
        print("copuppet: config set skin needs a folder", file=sys.stderr)
        return 2
    folder = Path(a.value).expanduser().resolve()
    try:
        load(str(folder))                              # refuse a folder that is not a valid skin
    except SkinError as e:
        print(f"copuppet: not set: {e}", file=sys.stderr)
        return 2
    data["skin"] = str(folder)
    write_config(data)
    print(f"default skin: {folder}")
    return 0


def chat_cmd(a) -> int:
    from .chat import main as chat_main
    from .runner import RunConfig, Runner
    try:
        runner = Runner(RunConfig(skin=a.skin, display=a.display, verbose=a.verbose,
                                  allow_kept_chats=a.allow_kept_chats))
    except (SkinError, BackendError) as e:
        print(f"copuppet: {e}", file=sys.stderr)
        return 2
    return chat_main(runner, brief=a.brief)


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
    from .calibrate import RUNS, known_limits, until_calibrated
    from .runner import RunConfig, Runner
    try:
        runner = Runner(RunConfig(skin=a.skin, backend=a.backend, display=a.display, verbose=a.verbose))
    except (SkinError, BackendError) as e:
        print(f"copuppet: {e}", file=sys.stderr)
        return 2
    name = runner.skin.name
    try:
        results = until_calibrated(runner.backend, done=lambda: known_limits(name, provisional=False) is not None,
                                   skin_name=name,
                                   account=(runner.skin.backends.get("edge") or {}).get("account_kind", ""),
                                   budget=a.budget, runs=RUNS if getattr(a, "more", False) else 1, full=a.full,
                                   log=lambda m: print(m, file=sys.stderr))
    except KeyboardInterrupt:
        print("\ncalibrate stopped (Ctrl+C): the run in progress was not saved; finished runs were", file=sys.stderr)
        results = None
    finally:
        try:
            runner.close()
        except KeyboardInterrupt:                    # a second Ctrl+C while the browser closes
            pass
    if results is None:
        return 130
    for res in results:
        print(f"max prompt: {res.max_prompt_chars} chars "
              f"{('(' + res.max_prompt_note + ')') if res.max_prompt_note else ''}")
        if res.recall_chars_passed or res.recall_chars_failed:
            print(f"recall: passed at {res.recall_chars_passed} chars / {res.recall_turns_passed} turns"
                  + (f"; failed at {res.recall_chars_failed}" if res.recall_chars_failed else ""))
        else:
            print("recall: not measured" + (f" (stopped: {res.stopped})" if res.stopped else ""))
        print(f"prompts sent: {res.prompts}; stopped: {res.stopped or 'no'}")
        if res.suspect:
            print("not counted: " + ", ".join(n.replace("_chars", "").replace("_", " ") for n in res.suspect) +
                  " (the run was limited by Copilot, or the value is under half of the earlier ones); kept in "
                  "limits.yaml for the record")
    last = results[-1]
    print(calibrate_verdict(name, last, once=not getattr(a, "more", False)))
    return 0 if not last.stopped or "budget" in last.stopped else 1


def calibrate_verdict(name: str, last, once: bool = False) -> str:
    """One line: adopted, or what is missing and the one command that completes it."""
    from .calibrate import calibration_gap, known_limits
    lim = known_limits(name)
    if lim is not None and not lim.provisional:
        return f"calibrated: serve can start (skin '{name}')"
    if lim is not None:
        return (f"provisional limits in use: serve can start ({calibration_gap(name)}). One more run on another day "
                f"completes it: {command()} calibrate (serve offers it once a day)")
    if once and (not last.stopped or "budget" in last.stopped):
        return (f"not calibrated yet ({calibration_gap(name)}). Next: {command()} calibrate again (tomorrow keeps "
                "today's Copilot allowance free; --more runs now)")
    if last.stopped and "budget" not in last.stopped:
        return (f"not calibrated yet ({calibration_gap(name)}): the run stopped ({last.stopped}). Next: wait, then "
                f"{command()} calibrate again")
    return (f"not calibrated yet ({calibration_gap(name)}): a measure failed or the runs saw different models or "
            f"displays. Next: {command()} calibrate again")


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
                    allow_writes=a.allow_writes, allow_edits=a.allow_edits, code=tuple(a.code), docs=tuple(getattr(a, "docs", []) or []),
                    keep_text=a.keep_text,
                    keep_links=a.keep_reply_links, allow_web=a.allow_web_search,
                    system_read=tuple(getattr(a, "system_read", []) or []),
                    allow_kept_chats=a.allow_kept_chats,
                    max_steps=getattr(a, "max_steps", 25), max_chat_turns=a.max_chat_turns)
    if a.cmd == "mcp":
        from .mcp_server import serve
        return serve(cfg)
    if cfg.system_read:                       # CM-46: say what leaves the PC before anything runs
        print(f"copuppet: PowerShell code actions may read {', '.join(cfg.system_read)} on this PC (local only); "
              "what they read goes to Copilot, so to Microsoft. Each script still needs your OK.", file=sys.stderr)
    if bool(a.goal) == bool(a.resume):
        print("copuppet: give a GOAL for a new drive, or --resume LEDGER to continue a stopped one "
              "(a resumed drive keeps its goal)", file=sys.stderr)
        return 2
    interactive = sys.stdin.isatty()

    def confirm(message: str) -> bool:
        if not interactive:
            print(f"copuppet: declined (no terminal to ask): {message}", file=sys.stderr)
            return False
        return input(f"{message}. Allow? [y/N] ").strip().lower() in ("y", "yes")

    term_confirm = confirm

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
    from .approvals import Question, terminal
    from .ports import AgentRun
    approvers = [terminal(term_confirm, interactive)]
    if relay is not None and a.person == "relay":           # CM-61: the relay stand-in is not a trusted person
        approvers.insert(0, Question(confirm, {"approve", "exact", "hidden"}, "relay"))
    res = None
    try:
        res = AgentRun(runner, approvers, ask=ask, show=show).run(a.goal, resume=a.resume)
    except (BackendError, PermissionError) as e:
        print(f"copuppet: {e}", file=sys.stderr)
        return 2
    finally:
        runner.close()
        if relay is not None:
            relay.end(res.status if res is not None else "error")
    if a.json:
        print(json.dumps({"status": res.status, "copilot_output": res.answer, "steps": res.steps, "plan": res.plan,
                          "reason": res.reason, "files": list(getattr(res, "files", None) or []),
                          "sources": list(getattr(res, "sources", None) or []),
                          "links": list(getattr(res, "links", None) or [])},
                         ensure_ascii=False))
    else:
        print(f"[{res.status} after {res.steps} steps{': ' + res.reason if res.reason else ''}]")
        for f in getattr(res, "files", None) or []:       # #151 S7: produced files by their path
            print(f"wrote {f}")
        if res.answer:
            print(res.answer)
            for note in getattr(res, "notes", None) or []:      # #152: cited sources and links, checked
                print(note)
    return 0 if res.status == "finished" else 1


def own_console() -> bool:
    """True when this process is alone in its console window: Windows opened the window for it (a Start-menu
    shortcut or a double-click), so the window closes the moment copuppet ends. False in a terminal someone opened."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        ids = (ctypes.c_uint32 * 4)()
        return ctypes.windll.kernel32.GetConsoleProcessList(ids, 4) == 1
    except Exception:  # noqa: BLE001
        return False


WINDOW_LOG = Path.home() / ".copuppet" / "logs" / "window.log"


def windowless_streams(log: Path | None = None):
    """A start without a console (pythonw: the Start-menu 'copuppet' shortcut) has no stdin, stdout or stderr, so
    the first isatty() or print to stderr crashed copuppet before it could show anything (live #138, 2026-12-04).
    Give such a start real streams: stdin reads nothing, stdout and stderr go to a log. Returns the log's path, or
    None when the streams were all there."""
    if sys.stdin is not None and sys.stdout is not None and sys.stderr is not None:
        return None
    log = log or WINDOW_LOG
    try:
        log.parent.mkdir(parents=True, exist_ok=True)
        sink = open(log, "a", encoding="utf-8", buffering=1)   # noqa: SIM115 - lives as long as the process
    except OSError:
        sink = open(os.devnull, "w", encoding="utf-8")          # noqa: SIM115
    if sys.stdin is None:
        import io
        sys.stdin = io.StringIO("")                  # never a terminal (Windows' NUL device claims to be one)
    if sys.stdout is None:
        sys.stdout = sink
    if sys.stderr is None:
        sys.stderr = sink
    return log


def message_box(text: str) -> None:
    """A Windows message box: the only way a windowless start can say that it failed. Best effort."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, text, "copuppet", 0x10 | 0x40000)   # MB_ICONERROR | MB_TOPMOST
    except Exception:  # noqa: BLE001
        pass


def run(argv=None, *, own=own_console, wait=input, streams=windowless_streams, notify=message_box) -> int:
    """`copuppet` and `python -m copuppet`: main(), but a window Windows opened just for copuppet stays open after an
    error until Enter, so the error can be read (live 2026-12-03: the Start-menu window closed before it could be).
    Ctrl+C is a choice, not an error: it closes at once. Started without a console (the Start-menu 'copuppet'
    shortcut runs pythonw), the output goes to a log and an error is shown in a message box."""
    log = streams()
    try:
        rc = main(argv) or 0
    except KeyboardInterrupt:
        return 130
    except SystemExit as e:
        if e.code in (None, 0):
            return 0
        if isinstance(e.code, int):
            rc = e.code
        else:
            print(e.code, file=sys.stderr)
            rc = 1
    except Exception:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        rc = 1
    if rc and log is not None:
        notify(f"copuppet stopped with an error (exit code {rc}).\n\nWhat it said is in {log}.\n\n"
               f"To watch it as it happens, open a terminal and run: {command()} app")
        return rc
    if rc and own():
        print("\ncopuppet stopped with the error above. Press Enter to close this window.", file=sys.stderr,
              flush=True)
        try:
            wait()
        except (EOFError, KeyboardInterrupt):
            pass
    return rc


if __name__ == "__main__":
    sys.exit(run())
