"""What the Edge backend and tools/discover_edge.py share, so a fix lands once (#4): browser arguments, login hosts,
the clean-exit mark, text normalisation, visible-dialog reading and the profile lock. No Playwright import here."""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

BROWSER_ARGS = ["--hide-crash-restore-bubble", "--no-first-run", "--no-default-browser-check"]
DIALOG_SELECTOR = "[role='dialog'], [role='alertdialog'], [aria-modal='true']"
LOGIN_HOSTS = ("login.live.com", "login.microsoftonline.com", "login.microsoft.com", "account.microsoft.com")
LOCK_NAME = "copuppet.lock"
ZERO_WIDTH = re.compile("[\u200b\u200c\u200d\u2060\ufeff]")


class ProfileBusy(RuntimeError):
    """Another copuppet process holds the Edge profile."""


def mark_clean_exit(profile: Path) -> None:
    """Prevent Edge's 'Restore pages' bubble (browser UI, unclickable from Playwright) after an unclean exit."""
    pref = profile / "Default" / "Preferences"
    try:
        data = json.loads(pref.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    prof = data.setdefault("profile", {})
    if prof.get("exit_type") != "Normal" or prof.get("exited_cleanly") is not True:
        prof["exit_type"], prof["exited_cleanly"] = "Normal", True
        pref.write_text(json.dumps(data), encoding="utf-8")


def first_visible(locator, limit: int = 10):
    for i in range(min(locator.count(), limit)):
        if locator.nth(i).is_visible():
            return locator.nth(i)
    return None


def normalise(text: str) -> str:
    """Whitespace collapsed and zero-width characters removed: the chat editor inserts U+200B U+200C at line ends."""
    return re.sub(r"\s+", " ", ZERO_WIDTH.sub("", text or "")).strip()


def pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        if os.name == "nt":
            import ctypes
            h = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)   # PROCESS_QUERY_LIMITED_INFORMATION
            if not h:
                return False
            ctypes.windll.kernel32.CloseHandle(h)
            return True
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def acquire_lock(profile: Path) -> Path:
    """Take the profile lock (one copuppet process per Edge profile); returns the lock file to release."""
    profile.mkdir(parents=True, exist_ok=True)
    lock = profile / LOCK_NAME
    try:
        holder = int(lock.read_text(encoding="utf-8").strip() or 0)
    except (OSError, ValueError):
        holder = 0
    if holder and holder != os.getpid() and pid_alive(holder):
        raise ProfileBusy(f"another copuppet run (pid {holder}) is using {profile}; next: wait for it or stop it")
    lock.write_text(str(os.getpid()), encoding="utf-8")
    return lock


def release_lock(lock: Path | None) -> None:
    if lock is None:
        return
    try:
        if lock.read_text(encoding="utf-8").strip() == str(os.getpid()):
            lock.unlink()
    except OSError:
        pass


VISIBLE_DIALOGS_JS = r"""
(sel) => [...document.querySelectorAll(sel)].filter(el => {
    const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0 && getComputedStyle(el).visibility !== 'hidden';
  }).map(el => ({
    role: el.getAttribute('role') || '', aria_label: (el.getAttribute('aria-label') || '').slice(0, 80),
    testid: el.getAttribute('data-testid') || '', id: el.id || '',
    buttons: [...el.querySelectorAll("button, [role='button'], a")].map(b =>
      ((b.getAttribute('aria-label') || b.innerText || '').trim().replace(/\s+/g, ' ')).slice(0, 40)).filter(Boolean).slice(0, 8),
  }))
"""


def visible_dialogs(page) -> list:
    """Visible page modals, each with its role, label and the labels of its buttons (structure only)."""
    return page.evaluate(VISIBLE_DIALOGS_JS, DIALOG_SELECTOR)


# ---------- notices (#3) ----------
# live 02/12/2026, M365: "You've used your daily chat limit. Please try again tomorrow."
THROTTLE = re.compile(r"(?i)(too many (requests|messages)|try again (later|tomorrow)|"
                      r"(reached|used( up)?|hit) (the|your) ((daily|message|chat|usage|monthly) )*limit|"
                      r"slow down|unusual activity|verify (that )?you are (a )?human|are you a robot|captcha)")
THROTTLE_I18N = re.compile(
    "(?i)(te veel (verzoeken|berichten)|probeer (het )?later (opnieuw|nog eens)|limiet bereikt|"
    "ongebruikelijke activiteit|geen robot|dagelijkse (chat)?limiet|morgen opnieuw|"
    "trop de (requ.tes|messages)|r.essayez plus tard|r.essayez demain|limite atteinte|limite quotidienne|"
    "activit. inhabituelle|pas un robot|"
    "zu viele (anfragen|nachrichten)|sp.ter erneut|morgen erneut|limit erreicht|tageslimit|"
    "ungew.hnliche aktivit.t|kein roboter)")
NOTICE_SELECTOR = "[role='alert'], [role='alertdialog'], [aria-live='assertive']"
NOTICES_JS = r"""
(sel) => [...document.querySelectorAll(sel)].filter(el => {
    const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0 && getComputedStyle(el).visibility !== 'hidden';
  }).map(el => ({
    role: el.getAttribute('role') || ('live:' + (el.getAttribute('aria-live') || '')),
    testid: el.getAttribute('data-testid') || '', aria_label: (el.getAttribute('aria-label') || '').slice(0, 80),
    text: (el.innerText || '').trim().replace(/\s+/g, ' ').slice(0, 160),
  })).filter(n => n.text || n.aria_label)
"""


def visible_notices(page) -> list:
    """Visible alerts, alert dialogs and assertive live regions (where challenge and limit notices would appear)."""
    return page.evaluate(NOTICES_JS, NOTICE_SELECTOR)


def classify_notices(notices: list, seen: set, ignore=(), extra=None) -> tuple[list, list]:
    """(markers, notes) for a list of notices. Throttle or challenge wording becomes `challenge_marker` (fail closed:
    the run stops); every notice not seen before becomes a note with its structure, so the skin can get a real
    selector once one has been observed. `seen` is updated."""
    markers, notes = [], []
    for n in notices:
        text = n.get("text") or n.get("aria_label") or ""
        hit = THROTTLE.search(text) or THROTTLE_I18N.search(text) or (extra is not None and extra.search(text))
        if hit and "challenge_marker" not in markers:    # checked before `ignore`: never muted
            markers.append("challenge_marker")
        if any(s in text.lower() for s in ignore):                          # skin edge.notices_ignore
            continue
        key = (n.get("role"), n.get("testid"), text)
        if key not in seen:
            seen.add(key)
            notes.append(f"page notice ({n.get('role')}{', testid ' + n['testid'] if n.get('testid') else ''}): "
                         f"{text[:120]}")
    return markers, notes


def no_start_reason(users_new: int | None, editor_chars: int, notices: list[str]) -> str:
    """#129: why no answer started after a submit, from what the page shows, with the next step that fits. Seen live:
    a file carrying instructions made Copilot take the message and never answer; the old message sent the person to
    re-probe the page, which cannot help there. Notice texts are Copilot's page text: cleaned and short."""
    said = [re.sub(r"\s+", " ", _CONTROL.sub(" ", _HIDDEN.sub("", n))).strip()[:160] for n in notices if n]
    shown = "; ".join(f'"{s}"' for s in said[:2] if s)
    page = f" The page showed (Copilot's text): {shown}." if shown else ""
    if users_new:
        return ("Copilot received the message but started no answer; it may have declined or blocked this content "
                f"(for example text in a file that tries to give it instructions).{page} Next: look at Copilot's "
                "window, then start a fresh chat or leave that content out; the page itself works, so a probe will "
                "not help")
    if users_new == 0 and editor_chars:
        return (f"the message was not sent: it is still in Copilot's editor.{page} Next: re-run "
                "tools/discover_edge.py --probe (the send control may have changed)")
    if users_new == 0:
        return (f"the editor was emptied but no message appeared in the chat.{page} Next: look at Copilot's window; "
                "if it repeats with ordinary prompts, re-run tools/discover_edge.py --probe")
    return (f"no answer started after submitting.{page} Next: look at Copilot's window (it may have declined the "
            "content); if it repeats with ordinary prompts, re-run tools/discover_edge.py --probe")


# ---------- reply binding decisions (I8, I10, I11), pure so they are tested without a browser ----------
def bind_verdict(b: dict) -> tuple[bool, list[str]]:
    """From the page's binding counts (EdgeBackend._bind): bound or not, and the notes that explain it.
    I8: the reply is every new reply node after this turn's own user message. I11: bound only when that message is
    found, nothing new sits before it, and no second new user message appeared."""
    users_new = b.get("users_new", 1)
    bound = b["fresh"] >= 1 and b["before_anchor"] == 0 and b["anchored"] and users_new <= 1
    notes = []
    if b.get("copies"):
        notes.append(f"{b['copies']} earlier reply node(s) re-rendered as identical copies")
    if b.get("virtualised"):
        notes.append(f"{b['virtualised']} old reply node(s) left the page (virtualised)")
    if not b["anchored"]:
        notes.append("this turn's user message was not found; the reply cannot be anchored (I11)")
    if b["before_anchor"]:
        notes.append(f"{b['before_anchor']} unexplained new node(s) before this turn's message (I11)")
    if b["fresh"] == 0:
        notes.append("no new reply after this turn's message (I8)")
    elif b["fresh"] > 1:
        notes.append(f"the answer came as {b['fresh']} reply blocks; joined in page order")
    if users_new > 1:
        notes.append(f"{users_new} new user messages appeared; the reply cannot be bound (I11)")
    return bound, notes


MAX_SOURCES, MAX_SOURCE_CHARS = 10, 120
_URL = re.compile(r"(?i)\b(?:https?|ftp|file|data|javascript):\S*|\bwww\.\S+")
_HIDDEN = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff]")   # removed
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]")                                 # become a space


def parse_sources(labels: list[str]) -> list[str]:
    """#132: the web sources Copilot cited on a reply, from its citation chips ("Citation: <source> - <title>").
    Untrusted page text, so: names and titles only (no URLs), no hidden or control characters, short, at most ten,
    each once, in page order."""
    out: list[str] = []
    for label in labels:
        s = re.sub(r"(?i)^\s*citation\s*:\s*", "", label or "")
        s = _URL.sub("", _CONTROL.sub(" ", _HIDDEN.sub("", s)))
        s = re.sub(r"\s*[\u2013\u2014]\s*", " - ", s)         # "europa \u2014 Monetary policy" (M365)
        s = re.sub(r"\s+", " ", s).strip(" -|")
        if len(s) > MAX_SOURCE_CHARS:
            s = s[:MAX_SOURCE_CHARS - 3].rstrip() + "..."
        if s and s not in out:
            out.append(s)
        if len(out) == MAX_SOURCES:
            break
    return out


def join_blocks(parts: list[str]) -> str:
    """I8: the answer's blocks in page order; empty blocks dropped, an exact duplicate block shown once."""
    texts: list[str] = []
    for part in parts:
        if part and part not in texts:
            texts.append(part)
    return "\n\n".join(texts)


def may_resubmit(attempt: int, new_user_messages: int | None, new_replies: int) -> bool:
    """I10: resubmit once, only with proof that nothing was sent: no new user message (None means user messages
    cannot be seen, which is no proof) and no new reply."""
    return attempt == 1 and new_user_messages == 0 and new_replies == 0
