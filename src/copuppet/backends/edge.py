"""Copilot in Microsoft Edge, via Playwright on the installed Edge (channel "msedge": no browser download) with a
persistent profile, so the sign-in happens once (or through Windows single sign-on) and stays in the profile.

Everything page-specific comes from the skin: selectors (input, send, busy, done, reply, temporary_chat), the
sign-in setting (signin.click_button, signin.button) and dismiss rules for page modals. The backend never types
into a login form and never clicks a modal no rule names.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

from ..backend import BackendError, Reply

BROWSER_ARGS = ["--hide-crash-restore-bubble", "--no-first-run", "--no-default-browser-check"]
DIALOG_SELECTOR = "[role='dialog'], [role='alertdialog'], [aria-modal='true']"
LOGIN_HOSTS = ("login.live.com", "login.microsoftonline.com", "login.microsoft.com")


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


class EdgeBackend:
    name = "edge"

    def __init__(self, config: dict):
        self.config = config
        self.sel = config["selectors"]
        t = config.get("timeouts") or {}
        self.reply_timeout = float(t.get("reply_seconds", 120))
        self.settle = float(t.get("settle_seconds", 1.5))
        self.signin = config.get("signin") or {}
        self.dismiss = config.get("dismiss") or []
        self.profile = Path(str(config.get("profile_dir") or "~/.copuppet/edge-profile")).expanduser()
        self._pw = self._ctx = self.page = None
        self.notes: list[str] = []
        self.verbose = bool(config.get("_verbose"))

    def log(self, msg: str) -> None:
        if self.verbose:
            import sys
            print(f"copuppet[edge] {time.strftime('%H:%M:%S')} {msg}", file=sys.stderr, flush=True)

    # ---------- readiness ----------
    def ready(self) -> list[str]:
        problems = []
        try:
            import playwright  # noqa: F401
        except ImportError:
            problems.append('Playwright is not installed; next: pip install --user "copuppet[edge]"')
        if any(str(v).startswith(("TODO", "REPLACE")) for v in self.sel.values()):
            problems.append("the skin's edge selectors are placeholders; next: run tools/discover_edge.py")
        return problems

    # ---------- browser lifecycle ----------
    def _open(self) -> None:
        if self.page is not None:
            return
        problems = self.ready()
        if problems:
            raise BackendError("; ".join(problems))
        from playwright.sync_api import sync_playwright
        self.profile.mkdir(parents=True, exist_ok=True)
        mark_clean_exit(self.profile)
        self._pw = sync_playwright().start()
        self._ctx = self._pw.chromium.launch_persistent_context(
            str(self.profile), channel="msedge", headless=False, viewport=None, args=BROWSER_ARGS)
        self.page = self._ctx.pages[0] if self._ctx.pages else self._ctx.new_page()
        self.log(f"Edge started with profile {self.profile}")
        self.page.goto(self.config["url"], wait_until="domcontentloaded")
        self.log(f"opened {self.config['url']}")
        self._wait_usable(self.reply_timeout)

    def close(self) -> None:
        try:
            if self._ctx is not None:
                self._ctx.close()                 # graceful: no 'Restore pages' next time
        finally:
            if self._pw is not None:
                self._pw.stop()
            self._pw = self._ctx = self.page = None

    # ---------- page state ----------
    def _dismiss_modals(self) -> None:
        for rule in self.dismiss:
            try:
                if self.page.locator(rule["when"]).first.is_visible(timeout=300):
                    b = first_visible(self.page.locator(rule["click"]))
                    if b is not None:
                        b.click()
                        self.notes.append(f"dismissed a modal by rule ({rule['when']})")
                        time.sleep(0.5)
            except Exception:
                pass

    def _unknown_modal(self) -> str:
        try:
            for d in self.page.locator(DIALOG_SELECTOR).all():
                if d.is_visible():
                    return (d.get_attribute("aria-label") or d.get_attribute("data-testid") or "unnamed dialog")[:60]
        except Exception:
            pass
        return ""

    def _signin_needed(self) -> bool:
        host = self.page.url.split("/")[2] if "://" in self.page.url else ""
        if any(h in host for h in LOGIN_HOSTS):
            return True
        button = self.signin.get("button")
        return bool(button and first_visible(self.page.locator(button)) is not None)

    def _wait_usable(self, seconds: float) -> None:
        """Until the prompt box is visible and no sign-in is pending; clicks the site's Sign in button once when
        the skin allows it. Raises with a next step when the page stays unusable."""
        deadline, clicked, said = time.time() + seconds, False, set()

        def once(key, msg):
            if key not in said:
                said.add(key)
                self.log(msg)
        while time.time() < deadline:
            self._dismiss_modals()
            # the prompt box decides: visible means usable, whatever else the page shows
            if first_visible(self.page.locator(self.sel["input"])) is not None:
                if self._signin_needed():
                    self.notes.append("a Sign in control is still visible; chatting as the page allows")
                once("ready", f"prompt box visible ({self.page.url[:60]})")
                return
            host = self.page.url.split("/")[2] if "://" in self.page.url else ""
            if any(h in host for h in LOGIN_HOSTS):
                once("login", f"on the login page ({host}); waiting for single sign-on or the person")
            elif self._signin_needed():
                if self.signin.get("click_button") and not clicked:
                    b = first_visible(self.page.locator(self.signin["button"]))
                    if b is not None:
                        b.click()
                        clicked = True
                        self.notes.append("clicked the site's Sign in button (skin signin.click_button)")
                        self.log("clicked the site's Sign in button")
                else:
                    once("signin", "sign-in needed; waiting for the person to sign in in the Edge window")
            else:
                once("wait", f"waiting for the prompt box ({self.page.url[:60]})")
            time.sleep(1)
        modal = self._unknown_modal()
        if modal:
            raise BackendError(f"a page modal blocks the chat ('{modal}'); next: add an edge.dismiss rule to the skin")
        if self._signin_needed():
            raise BackendError("not signed in; next: sign in once in the copuppet Edge window (or enable "
                               "edge.signin.click_button in the skin)")
        raise BackendError("the prompt box never appeared; next: re-run tools/discover_edge.py, the page may have "
                           "changed")

    # ---------- the one operation ----------
    def ask(self, prompt: str, *, timeout: float | None = None) -> Reply:
        timeout = timeout or self.reply_timeout
        self.notes = []
        t0 = time.time()
        self._open()
        page = self.page
        tmp = self.sel.get("temporary_chat")
        if tmp and self.config.get("temporary_chat", True):
            b = first_visible(page.locator(tmp))
            if b is not None:
                b.click()
                self.log("switched to a temporary chat")
                time.sleep(self.settle)
                self._wait_usable(30)
        before = page.locator(self.sel["reply"]).count()
        box = first_visible(page.locator(self.sel["input"]))
        if box is None:
            raise BackendError("the prompt box disappeared before typing; next: re-run discovery")
        box.click()
        # real keystrokes: the chat editor ignores text inserted in one go (insert_text left it empty)
        page.keyboard.type(prompt, delay=int(self.config.get("type_delay_ms", 5)))
        time.sleep(0.3)
        page.keyboard.press("Enter")
        self.log(f"prompt typed and submitted ({len(prompt)} chars)")
        # the answer must visibly start (busy marker, or a new reply) within start_seconds, else fail fast
        start_by = time.time() + float((self.config.get("timeouts") or {}).get("start_seconds", 15))
        while time.time() < start_by:
            if (first_visible(page.locator(self.sel["busy"])) is not None
                    or page.locator(self.sel["reply"]).count() > before):
                break
            time.sleep(0.3)
        else:
            raise BackendError("the prompt was not submitted (no answer started); next: re-run "
                               "tools/discover_edge.py --probe, the editor or the send action may have changed")
        self.log("answer started; waiting for it to finish")
        # complete = busy marker gone AND (the optional done marker is visible, OR the last reply's text has not
        # changed for settle_seconds). The text rule does not depend on decorative buttons that may only show on hover.
        complete, last_text, stable_since = False, None, None
        done_sel = self.sel.get("done")
        while time.time() - t0 < timeout:
            self._dismiss_modals()
            if first_visible(page.locator(self.sel["busy"])) is None and page.locator(self.sel["reply"]).count() > before:
                if done_sel and first_visible(page.locator(done_sel)) is not None:
                    complete = True
                    break
                replies = page.locator(self.sel["reply"])
                current = replies.nth(replies.count() - 1).inner_text().strip()
                if current and current == last_text:
                    if time.time() - stable_since >= self.settle:
                        complete = True
                        break
                else:
                    last_text, stable_since = current, time.time()
            else:
                last_text, stable_since = None, None
            time.sleep(0.4)
        self.log("reply complete" if complete else "stopped waiting for the reply")
        replies = page.locator(self.sel["reply"])
        text = replies.nth(replies.count() - 1).inner_text().strip() if replies.count() else ""
        if not complete:
            self.notes.append(f"stopped waiting after {timeout:g}s; the reply may be partial")
        return Reply(text=text, backend=self.name, complete=complete and bool(text),
                     seconds=round(time.time() - t0, 2), notes=list(self.notes))
