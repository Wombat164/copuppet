"""`copuppet chat` (also `python -m copuppet` with no command): talk to Copilot from the terminal (#23).

Every message goes through a Session (memory checks, chat rotation, the ledger, P6), so a person gets the same
safeguards as a script. Reply text is untrusted: control and bidirectional characters are removed before it is
printed, so a reply cannot move the cursor, recolour the terminal or reorder text. Nothing typed here changes the
run settings.
"""
from __future__ import annotations

import re
import sys

from . import command
from .backend import BackendError

HELP = """commands:
  /file PATH  give Copilot a .md or .txt file to read (sent in parts); then ask about it
  /attach PATH [select]  give Copilot a PDF, Word, Excel or PowerPoint file: you see the exact text first
              (select: pages 3-7, slides 2-5, heading: words, Sheet or Sheet!A1:F40)
  /skills show the guides copuppet ships and where they come from
  /usage  how full this chat is (an estimate) and what went to Copilot today
  /new    start a fresh session (Copilot forgets this conversation)
  /rules  edit your personal rules (~/.copuppet/AGENTS.md), sent at the start of every chat
  /remember TEXT  add a line to your Always memory, sent at the start of every chat
  /memory show your Always memory
  /help   this list
  /quit   leave (also Ctrl+C or Ctrl+Z then Enter)
anything else is sent to Copilot."""

# C0 controls except tab and newline, DEL, C1 controls, ANSI escape sequences, bidirectional controls
_ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[@-_]")
_CTRL = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]")


FILES_HINT = "\n".join([
    "(about files: Copilot cannot see your computer. /file PATH gives it a .md or .txt file to read here,",
    " /attach PATH a PDF, Word, Excel or PowerPoint file, after you see its exact text.",
    " To let it create or change files, use driver mode, where you approve every change, for example:",
    f'   {command()} drive "Write a summary.md of my notes" --root C:\\path\\to\\folder --allow-edits)',
])
_FILE_WORDS = re.compile(r"(?i)\b(files?|folders?|bestand(en)?|map(pen)?|documents?|my computer|local disk|"
                         r"c:\\)|\.md\b|\.txt\b")      # file nouns only: "write two sentences" is not about files


def _is_doc(rest: str) -> bool:
    from .attach import is_document
    return is_document(_split_path(rest)[0])


def provenance_notes(text: str, register) -> list:
    """#152: what Copilot cited, checked against what it was given, and the links it wrote with their warning."""
    from .provenance import check, footer, links
    out = []
    f = footer(check(text, register))
    if f:
        out.append(f)
    risky = [x for x in links(text) if x["kind"] != "web"]
    if risky:
        out.append("Links to check before opening:\n" + "\n".join(f"  {x['url']}: {x['warning']}" for x in risky))
    return out


def safe_text(text: str) -> str:
    """Untrusted reply text made safe to print on a terminal."""
    return _CTRL.sub("", _ANSI.sub("", text or ""))


def personal_command(runner, line: str, out=print, edit=None) -> None:
    """/rules, /remember TEXT and /memory (#47). Changes apply from the next fresh chat (/new or a rotation)."""
    from .rules import RulesError, always_lines, sha, strip_comments
    from .session import Limits
    p = getattr(runner, "personal", None)
    if p is None:
        out("(personal rules and memory are off for this run)")
        return
    try:
        p.ensure()
        if line == "/rules":
            (edit or _edit)(p.agents_path)
            text = strip_comments(p.agents_path.read_text(encoding="utf-8"))
            out(f"(your rules: {len(text)} characters, sha256 {sha(text)}; sent from the next fresh chat: /new)")
        elif line == "/memory":
            mem = always_lines(p.memory_path.read_text(encoding="utf-8"))
            out(f"(Always memory in {p.memory_path}, sent at the start of every chat:)")
            out(mem or "(empty; add a line with /remember TEXT)")
        else:
            stored = p.remember(line[len("/remember"):], Limits().recall_chars)
            out(f"(remembered: {stored}; sent from the next fresh chat: /new)")
    except (RulesError, OSError) as e:
        out(f"copuppet: {safe_text(str(e))}")


def _edit(path) -> None:
    import os
    import subprocess
    if os.name == "nt":
        subprocess.run(["notepad.exe", str(path)], check=False)        # waits until Notepad is closed
    elif os.environ.get("EDITOR"):
        subprocess.run([os.environ["EDITOR"], str(path)], check=False)
    else:
        print(f"(edit {path} in your editor, then come back)")


def ask_memory_ok(runner, out=print, read=input) -> None:
    """CM-31: on a Copilot that keeps chats, Always memory goes out only with a yes for this run."""
    need = getattr(runner, "memory_needs_ok", None)
    try:
        if need is None or not need():
            return
    except BackendError:
        return                                          # the kept-chat refusal itself comes with the first message
    try:
        answer = read("Your Always memory would be stored in your Copilot history (this Copilot keeps chats). "
                      "Send it in this run? [y/N] ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        answer = ""
    runner.personal.memory_ok = answer in ("y", "yes")


def _split_path(rest: str) -> tuple:
    """'"C:\\a b\\x.pdf" pages 1-2' -> (path, select); an unquoted path ends at the first space."""
    rest = rest.strip()
    if rest.startswith('"'):
        end = rest.find('"', 1)
        if end > 0:
            return rest[1:end], rest[end + 1:].strip()
    path, _, sel = rest.partition(" ")
    return path, sel.strip()


def list_skills(out=print) -> None:
    from .skills import discover
    d = discover()
    if not d.manifest_ok:
        out("copuppet's guides are off: " + "; ".join(d.notices[:2]))
        return
    from .skills import is_trusted, user_dir
    for s in d.skills:
        where = "shipped with copuppet" if s.source == "package" else \
            "yours, " + ("trusted" if is_trusted(s) else "asks you before its first use or after a change")
        out(f"  {s.name} ({where}, version {s.version}): {s.description} Parts: {', '.join(s.parts)}.")
    if not any(s.source == "user" for s in d.skills):
        out(f"  Your own guides go in {user_dir()} (one folder per guide with a SKILL.md, the Agent Skills format).")
    for n in d.notices[:5]:
        out(f"  note: {n}")


def attach_document(runner, session, line: str, *, brief: str, out, read, interactive: bool, count: int,
                    register=None):
    """/attach or /file with a document: card per window, then fed to the chat. Returns the session."""
    from .approvals import Broker, terminal
    from .attach import AttachError, approved_text, load, usage
    cmd, _, rest = line.partition(" ")
    path, sel = _split_path(rest)
    if not path:
        out(usage())
        return session

    def confirm(text: str) -> bool:
        out(text)
        return read("Send this to Copilot? [y/N] ").strip().lower() in ("y", "yes", "j", "ja")
    try:
        att = load(path, sel if cmd == "/attach" else "", sid=f"s{count}", register=register)
        if session is None:
            out("(starting Copilot; the first message takes a few seconds longer)")
            session = runner.session(reset=True, brief=brief)
        broker = Broker([terminal(confirm, interactive)], ledger=session.ledger, run="chat")
        if not session.admit(att.label, att.name):
            held = next(iter(session.labels.items()), ("", ""))
            ok = broker.request("mix", f"{att.name} is {att.label}, and this chat already holds {held[0]} data "
                                       f"({held[1]}). With both in one chat, text in the untrusted one could steer "
                                       "Copilot to send the private one out. Allow it in this chat",
                                paths=[att.name], capability="labels")
            if not ok:
                out(f"(not sent: {att.name} stays out of this chat; /new starts a fresh one)")
                return session
            session.mark(att.label, att.name, allowed_by_person=True)
        text = approved_text(att, broker)
        session.mark(att.label, att.name)
        n = session.feed(att.name, text)
        first = att.lines[0].split(" ", 1)[0].strip("[").split(".")[0]
        out(f"(sent {att.name} to Copilot in {n} part(s); ask your question about it; Copilot cites lines like "
            f"[{first}.p3])")
    except (AttachError, ValueError, BackendError) as e:
        out(f"copuppet: {safe_text(str(e))}")
    return session


def run(runner, *, brief: str = "", out=print, read=input, interactive: bool | None = None) -> int:
    skin_note = getattr(runner, "skin_source", "")
    out(f"copuppet chat: skin '{runner.skin.name}'{f' ({skin_note})' if skin_note else ''}. /help for commands.")
    out("Copilot answers here as text; /file PATH gives it a file to read. Creating or editing files: "
        f"{command()} drive --help")
    session = None
    ask_memory_ok(runner, out, read)
    hinted = False
    rotations = 0
    attached = 0
    interactive = sys.stdin.isatty() if interactive is None else interactive
    from .provenance import Register
    register = Register()                              # #152: the sources this chat was given
    while True:
        try:
            line = read("you> ").strip()
        except (EOFError, KeyboardInterrupt):
            out("")
            return 0
        if not line:
            continue
        if line in ("/quit", "/exit", "/q"):
            return 0
        if line == "/help":
            out(HELP)
            continue
        if line == "/rules" or line == "/memory" or line.startswith("/remember"):
            personal_command(runner, line, out)
            continue
        if line == "/new":
            session, rotations = None, 0
            register = Register()
            out("(a fresh session starts with your next message)")
            continue
        if line == "/skills":
            list_skills(out)
            continue
        if line == "/usage":                                       # #154
            from .session import meter_line, usage_today
            if session is not None and hasattr(session, "meter"):
                out(meter_line(session.meter()))
            else:
                t = usage_today()
                out(f"No chat yet. Today from this PC: {t['turns']} turns, {t['chars']:,} characters sent to Copilot.")
            continue
        if line.startswith("/attach") or (line.startswith("/file ") and _is_doc(line[6:])):
            attached += 1
            session = attach_document(runner, session, line, brief=brief, out=out, read=read,
                                      interactive=interactive, count=attached, register=register)
            rotations = session.rotations if session is not None else 0
            continue
        if line.startswith("/file"):
            path = line[5:].strip().strip('"')
            if not path:
                out("usage: /file PATH")
                continue
            from .cli import read_text_file
            try:
                name, text = read_text_file(path)
                if session is None:
                    out("(starting Copilot; the first message takes a few seconds longer)")
                    session = runner.session(reset=True, brief=brief)
                    rotations = session.rotations
                n = session.feed(name, text)
                rotations = session.rotations
                out(f"(sent {name} to Copilot in {n} part(s); ask your question about it)")
            except (ValueError, BackendError) as e:
                out(f"copuppet: {safe_text(str(e))}")
            continue
        if line.startswith("/"):
            out(f"unknown command {line.split()[0]}; /help for the list")
            continue
        try:
            if session is None:
                out("(starting Copilot; the first message takes a few seconds longer)")
                session = runner.session(reset=True, brief=brief)
                rotations = session.rotations
            reply = session.turn(line)
        except KeyboardInterrupt:
            # Ctrl+C also stops the browser driver on Windows: drop it; the next message starts a fresh one
            runner.close()
            session, rotations = None, 0
            out("\n(interrupted; Copilot's window was closed; your next message starts a fresh session)")
            continue
        except BackendError as e:
            out(f"copuppet: {safe_text(str(e))}")
            out("(/new starts a fresh session, /quit leaves)")
            continue
        if session.rotations != rotations:
            out("(copuppet moved to a fresh Copilot chat; the conversation brief was carried over)")
            lost = getattr(session, "lost_files", [])
            if lost:
                out(f"(the new chat no longer has {', '.join(lost)}; /file it again if you need it)")
            rotations = session.rotations
        out("copilot> " + safe_text(reply.text))
        for note in provenance_notes(reply.text, register):       # #152
            out(safe_text(note))
        if "web_citation" in (getattr(reply, "markers", None) or []):      # #132
            from .trifecta import sources_line
            out(safe_text(sources_line(list(getattr(reply, "sources", None) or []))))
        if not hinted and _FILE_WORDS.search(line):      # #56: say what copuppet can do with files, once
            out(FILES_HINT)
            hinted = True
        if getattr(reply, "suspect", False):
            out("(warning: Copilot failed a memory check; treat this answer with extra care)")


def main(runner, brief: str = "") -> int:
    try:
        return run(runner, brief=brief)
    finally:
        runner.close()
        sys.stdout.flush()
