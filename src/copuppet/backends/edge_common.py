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
