"""Copilot in Microsoft Edge, via Playwright on the installed Edge (channel "msedge": no browser download) with a
persistent profile (sign-in once, or through Windows single sign-on).

Contract v2 (docs/model.md): probe(), new_chat(temporary), send(chat, prompt), ask(), close(). Fail closed: a send
only happens when the page proves a temporary chat (when one was asked for), a signed-in session and the chat's
model label. Everything page-specific comes from the skin.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

from ..backend import BackendError, ChatHandle, NotStarted, Probe, Reply
from .edge_common import (
    BROWSER_ARGS,
    DIALOG_SELECTOR,
    LOGIN_HOSTS,
    ZERO_WIDTH,
    ProfileBusy,
    acquire_lock,
    bind_verdict,
    classify_notices,
    first_visible,
    join_blocks,
    mark_clean_exit,
    may_resubmit,
    no_start_reason,
    normalise,
    parse_sources,
    release_lock,
    visible_notices,
)


class ChallengeError(BackendError):
    """A challenge or throttle marker: stop; no display fallback, no retry (I12)."""


class EdgeBackend:
    name = "edge"

    def __init__(self, config: dict):
        self.config = config
        self.sel = config["selectors"]
        t = config.get("timeouts") or {}
        self.reply_timeout = float(t.get("reply_seconds", 120))
        self.start_timeout = float(t.get("start_seconds", 15))
        self.settle = float(t.get("settle_seconds", 1.5))
        self.rerender = float(t.get("rerender_seconds", 2.5))
        self.signin = config.get("signin") or {}
        self.dismiss = config.get("dismiss") or []
        self.notices_ignore = [s.lower() for s in config.get("notices_ignore") or []]   # #3: known harmless notices
        import re as _re
        phrases = config.get("throttle_phrases") or []                                   # #30: the skin's own words
        self.throttle_extra = _re.compile("(?i)" + "|".join(_re.escape(x) for x in phrases)) if phrases else None
        self.locale = ""                                                                # #29: the page language
        self.account_text = str(config.get("account_text") or "").strip().lower()        # #27: expected account
        self.allowed_hosts = [str(h).lower() for h in config.get("hosts") or []]          # #27: where to type
        self.pinned_host = ""                                                           # #27: pinned at first use
        self.temporary_mode = str(config.get("temporary") or "required")                 # #19
        self.profile = Path(str(config.get("profile_dir") or "~/.copuppet/edge-profile")).expanduser()
        self.type_delay = int(config.get("type_delay_ms", 5))
        self.display = str(config.get("display", "auto"))           # auto | headless | offscreen | visible
        self.input_mode = str(config.get("input_mode", "auto"))     # auto (paste, then type) | paste | type
        self.mode_used = ""
        self._pw = self._ctx = self.page = None
        self._lock = None
        self._chat_seq = 0
        self.notes: list[str] = []
        self.chat_notes: list[str] = []
        self._notices_seen: set = set()          # page notices already reported (#3)          # notes from new_chat, carried into the next send's Reply
        self.verbose = bool(config.get("_verbose"))

    def log(self, msg: str) -> None:
        if self.verbose:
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
        need = ("signed_in",) if self.temporary_mode == "unavailable" else ("temporary_on", "signed_in")   # #19
        missing = [k for k in need if not self.sel.get(k)]
        if missing:
            problems.append(f"the skin has no {missing} selector(s), so the page state cannot be proven (fail closed); "
                            "next: run tools/discover_edge.py --states")
        return problems

    # ---------- lock + browser lifecycle ----------
    def _acquire_lock(self) -> None:
        try:
            self._lock = acquire_lock(self.profile)
        except ProfileBusy as err:
            raise BackendError(str(err)) from None

    DISPLAY_ARGS = {
        "headless": [],
        "offscreen": ["--window-position=-32000,-32000", "--window-size=1280,900"],
        "visible": [],
    }

    def _launch(self, mode: str) -> None:
        from playwright.sync_api import sync_playwright
        mark_clean_exit(self.profile)
        if self._pw is None:
            self._pw = sync_playwright().start()
        self._ctx = self._pw.chromium.launch_persistent_context(
            str(self.profile), channel="msedge", headless=(mode == "headless"),
            viewport=None if mode != "headless" else {"width": 1280, "height": 900},
            args=BROWSER_ARGS + self.DISPLAY_ARGS[mode])
        self.page = self._ctx.pages[0] if self._ctx.pages else self._ctx.new_page()
        self.mode_used = mode
        self.log(f"Edge started ({mode}) with profile {self.profile}")

    def _relaunch(self, mode: str) -> None:
        if self._ctx is not None:
            self._ctx.close()
        self._ctx = self.page = None
        self._launch(mode)

    def _open(self) -> None:
        if self.page is not None:
            return
        problems = self.ready()
        if problems:
            raise BackendError("; ".join(problems))
        self._acquire_lock()
        self._launch("headless" if self.display == "auto" else self.display)

    def _fallback_modes(self) -> list[str]:
        """Display modes still to try after the current one failed (auto only): headless -> offscreen -> visible.
        Visible is last because it is the only mode in which a person can finish a login by hand."""
        order = ["headless", "offscreen", "visible"]
        if self.display != "auto" or self.mode_used not in order:
            return []
        return order[order.index(self.mode_used) + 1:]

    def close(self) -> None:
        """Best effort: on Windows, Ctrl+C reaches every process on the console, so the Playwright driver may
        already be gone; closing must then still release the lock and not crash (field report)."""
        import logging
        gone = False
        try:
            if self._ctx is not None:
                self._ctx.close()                 # graceful: no 'Restore pages' next time
        except Exception:
            gone = True                           # the browser or its driver already ended
        try:
            if self._pw is not None:
                self._pw.stop()
        except Exception:
            gone = True
        finally:
            release_lock(self._lock)
            self._pw = self._ctx = self.page = self._lock = None
        if gone:                                  # silence "Future exception was never retrieved" at exit
            logging.getLogger("asyncio").setLevel(logging.CRITICAL)

    # ---------- page state ----------
    def _visible(self, key: str) -> bool:
        s = self.sel.get(key)
        return bool(s) and first_visible(self.page.locator(s)) is not None

    def _text_of(self, key: str) -> str:
        s = self.sel.get(key)
        el = first_visible(self.page.locator(s)) if s else None
        return normalise(el.inner_text()) if el is not None else ""

    def _signed_in(self) -> bool:
        """The signed-in proof (#27): the skin's element is visible and, when the skin names an expected account
        text, that element's label or text contains it (case-insensitive). Only yes or no is ever recorded."""
        s = self.sel.get("signed_in")
        el = first_visible(self.page.locator(s)) if s else None
        if el is None:
            return False
        if not self.account_text:
            return True
        try:
            label = ((el.get_attribute("aria-label") or "") + " " + (el.inner_text() or "")).lower()
        except Exception:
            return False
        if self.account_text in label:
            return True
        if "account does not match" not in " ".join(self.notes):
            self.notes.append("the signed-in account does not match the skin's account_text (#27)")
        return False

    def _check_host(self) -> None:
        """Host pin (#27): copuppet types only on the skin's allowed hosts, or, without a list, on the host of the
        first usable page of this run (Copilot may redirect once at start; never to another host mid-run)."""
        host = self._host().lower()
        if self.allowed_hosts:
            if not any(host == h or host.endswith("." + h) for h in self.allowed_hosts):
                raise BackendError(f"the page is on {host}, not on the skin's hosts {self.allowed_hosts}; "
                                   "refusing to type (#27)")
            return
        if not self.pinned_host:
            self.pinned_host = host
        elif host != self.pinned_host:
            raise BackendError(f"the page moved from {self.pinned_host} to {host} during the run; refusing to type "
                               "(#27)")

    def _host(self) -> str:
        return self.page.url.split("/")[2] if "://" in self.page.url else ""

    def probe(self) -> Probe:
        self._open()
        markers = [k for k in ("limit_marker", "error_marker", "challenge_marker", "web_on", "web_citation")
                   if self._visible(k)]
        if any(h in self._host() for h in LOGIN_HOSTS):
            markers.append("login_page")
        try:
            found, notes = classify_notices(visible_notices(self.page), self._notices_seen,  # #3
                                            ignore=self.notices_ignore, extra=self.throttle_extra)
            if not self.locale:
                self.locale = (self.page.evaluate("document.documentElement.lang || ''") or "")[:20]   # #29
        except Exception:                          # a notice scan must never break a probe
            found, notes = [], []
        markers += [m for m in found if m not in markers]
        self.notes += notes
        return Probe(temporary=self._visible("temporary_on"), signed_in=self._signed_in(),
                     model_label=self._text_of("model"), markers=markers,
                     reply_count=self.page.locator(self.sel["reply"]).count(), url=self.page.url[:120])

    def _dismiss_modals(self) -> None:
        for rule in self.dismiss:
            try:
                dialog = self.page.locator(rule["when"]).first
                if dialog.is_visible(timeout=300):
                    b = first_visible(dialog.locator(rule["click"]))      # #28: only inside the matched dialog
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

    def _signin_button_visible(self) -> bool:
        button = self.signin.get("button")
        return bool(button and first_visible(self.page.locator(button)) is not None)

    def _wait_usable(self, seconds: float) -> None:
        """Until the prompt box is visible AND the session is proven signed in; clicks the site's Sign in button
        once when the skin allows it. Raises with a next step otherwise."""
        deadline, clicked, said = time.time() + seconds, False, set()

        def once(key, msg):
            if key not in said:
                said.add(key)
                self.log(msg)
        while time.time() < deadline:
            self._dismiss_modals()
            if self._visible("challenge_marker"):
                raise ChallengeError("a challenge or throttle marker is visible; stopping, never retrying through "
                                     "it (I12)")
            if self._visible("input") and self._signed_in():
                once("ready", f"signed in, prompt box visible ({self.page.url[:60]})")
                return
            if any(h in self._host() for h in LOGIN_HOSTS):
                once("login", f"on the login page ({self._host()}); waiting for single sign-on or the person")
            elif self._signin_button_visible():
                if self.signin.get("click_button") and not clicked:
                    first_visible(self.page.locator(self.signin["button"])).click()
                    clicked = True
                    self.notes.append("clicked the site's Sign in button (skin signin.click_button)")
                    self.log("clicked the site's Sign in button")
                else:
                    once("signin", "sign-in needed; waiting for the person to sign in in the Edge window")
            else:
                once("wait", f"waiting for a signed-in prompt box ({self.page.url[:60]})")
            time.sleep(1)
        modal = self._unknown_modal()
        if modal:
            raise BackendError(f"a page modal blocks the chat ('{modal}'); next: add an edge.dismiss rule to the skin")
        if self._signin_button_visible() or any(h in self._host() for h in LOGIN_HOSTS):
            if self.mode_used != "visible":
                raise BackendError(f"not signed in ({self.mode_used}: single sign-on did not complete); next: run "
                                   "once with --display visible and sign in by hand")
            raise BackendError("not signed in; next: sign in in the copuppet Edge window (or enable "
                               "edge.signin.click_button in the skin)")
        raise BackendError("no signed-in prompt box appeared; next: re-run tools/discover_edge.py --states")

    # ---------- chats ----------
    def new_chat(self, *, temporary: bool = True) -> ChatHandle:
        """Fresh page, signed in, and (by default) a PROVEN temporary chat: the toggle is clicked only when it is
        off, then aria-pressed must read true (P5)."""
        self._open()
        while True:
            try:
                self.page.goto(self.config["url"], wait_until="domcontentloaded")
                self._wait_usable(self.reply_timeout if self.mode_used == "visible" else 45)
                break
            except ChallengeError:
                raise                                   # I12: a challenge is not a display problem
            except BackendError as e:
                rest = self._fallback_modes()
                if not rest:
                    raise
                self.log(f"{self.mode_used} mode failed ({e}); falling back to {rest[0]}")
                self.notes.append(f"display fallback {self.mode_used} -> {rest[0]}: {e}")
                self._relaunch(rest[0])
        if temporary:
            if not self._visible("temporary_on"):
                toggle = first_visible(self.page.locator(self.sel["temporary_chat"]))
                if toggle is None:
                    raise BackendError("the temporary-chat control is not visible; refusing a normal chat (fail "
                                       "closed); next: re-run tools/discover_edge.py --states")
                toggle.click()
                deadline = time.time() + 10
                while time.time() < deadline and not self._visible("temporary_on"):
                    time.sleep(0.3)
            if not self._visible("temporary_on"):
                raise BackendError("temporary chat could not be proven after switching it on; refusing to send")
            self._wait_usable(30)
            if not self._wait_editor_stable():          # the toggle re-renders the editor once more
                self.notes.append("the editor did not settle within 6 s after the chat switch")
        self._chat_seq += 1
        p = self.probe()
        self.log(f"new {'temporary ' if temporary else ''}chat #{self._chat_seq} (model '{p.model_label}')")
        self.chat_notes = list(self.notes)
        return ChatHandle(chat_id=self._chat_seq, started_at=time.time(), temporary=temporary,
                          model_label=p.model_label)

    def _assert_preconditions(self, chat: ChatHandle) -> Probe:
        p = self.probe()
        self._check_host()
        if "login_page" in p.markers or not p.signed_in:
            raise BackendError("signed out mid-run; next: sign in in the copuppet Edge window, then rerun")
        if chat.temporary and not p.temporary:
            raise BackendError("the chat is no longer temporary; refusing to send (fail closed)")
        if not p.model_label:
            raise BackendError("the model label is unknown (empty); refusing to send (I9)")
        if chat.chat_id != self._chat_seq:
            raise BackendError(f"chat #{chat.chat_id} is no longer the open chat (#{self._chat_seq}); refusing to "
                               "send into another chat")
        deadline = time.time() + 10
        while self._visible("busy") and time.time() < deadline:     # I11: never send while an answer is running
            time.sleep(0.3)
        if self._visible("busy"):
            raise BackendError("an earlier answer is still running; refusing to send into it (I11)")
        if p.model_label != chat.model_label:
            raise BackendError(f"the model changed under the chat ('{chat.model_label}' -> '{p.model_label}'); "
                               "next: start a new chat and recalibrate (I9)")
        if "challenge_marker" in p.markers:              # suite CM-59: serve latches on this (I12)
            raise ChallengeError("a challenge or throttle marker is visible; stopping, never retrying through it "
                                 "(I12)")
        return p

    def _wait_editor_stable(self, seconds: float = 6.0, hold: float = 1.0) -> bool:
        """The editor is re-rendered some time after a chat switch; text entered before that is silently dropped.
        Mark the current editor node and wait until the SAME node has survived `hold` seconds."""
        deadline = time.time() + seconds
        mark = f"cp{int(time.time() * 1000)}"
        marked_at = None
        while time.time() < deadline:
            el = first_visible(self.page.locator(self.sel["input"]))
            if el is None:
                time.sleep(0.2)
                continue
            present = self.page.locator(f"[data-copuppet-mark='{mark}']").count() > 0
            if not present:
                try:
                    el.evaluate(f"e => e.setAttribute('data-copuppet-mark', '{mark}')")
                except Exception:
                    pass
                marked_at = time.time()
            elif time.time() - marked_at >= hold:
                return True
            time.sleep(0.2)
        return False

    def _editor_text(self) -> str:
        el = first_visible(self.page.locator(self.sel["input"]))
        return normalise(el.inner_text()) if el is not None else ""

    def _type_prompt(self, prompt: str) -> None:
        """Newline-safe: a newline in keyboard.type presses Enter and would submit fragments, so lines are typed
        with Shift+Enter between them."""
        lines = prompt.replace("\r\n", "\n").split("\n")
        for i, line in enumerate(lines):
            if line:
                self.page.keyboard.type(line, delay=self.type_delay)
            if i < len(lines) - 1:
                self.page.keyboard.press("Shift+Enter")

    def _clear_editor(self, box) -> None:
        box.click()
        self.page.keyboard.press("Control+A")
        self.page.keyboard.press("Delete")

    def _enter_text(self, prompt: str) -> tuple[str, str]:
        """Fast path first: insert the whole text at once (like a paste), read back, compare. Fallback: real
        keystrokes. Lost input (the editor re-rendered under us: empty read-back) is retried with a short backoff
        up to `rerender_seconds`, instead of a fixed wait before every send."""
        want = normalise(prompt)
        modes = {"auto": ["paste", "type"], "paste": ["paste"], "type": ["type"]}.get(self.input_mode, ["paste", "type"])
        deadline = time.time() + self.rerender
        accepted = ""
        for mode in modes:
            delay = 0.2
            while True:
                box = first_visible(self.page.locator(self.sel["input"]))
                if box is None:
                    raise BackendError("the prompt box is gone; next: re-run tools/discover_edge.py")
                self._clear_editor(box)
                if mode == "paste":
                    self.page.keyboard.insert_text(prompt.replace("\r\n", "\n"))
                else:
                    self._type_prompt(prompt)
                accepted = self._editor_text()
                if accepted == want:
                    return accepted, mode
                if accepted or time.time() >= deadline:
                    break                     # wrong but not empty: this method changes the text; try the next one
                time.sleep(delay)             # empty: input lost during a re-render; back off and retry
                delay = min(delay * 2, 1.0)
        return accepted, ""

    def _last_reply(self):
        replies = self.page.locator(self.sel["reply"])
        return replies.nth(replies.count() - 1) if replies.count() else None

    def _code_blocks(self, reply) -> list[str]:
        """Code blocks of one reply, read from its DOM: each `code` element's `code_text` part via inner_text (one
        div per line, so text_content would drop the line breaks; the block's own text also holds the language
        label and button labels)."""
        if reply is None or not self.sel.get("code"):
            return []
        out = []
        for block in reply.locator(self.sel["code"]).all():
            part = block.locator(self.sel["code_text"]).first if self.sel.get("code_text") else block
            out.append(ZERO_WIDTH.sub("", part.inner_text() if part.count() else "").strip("\n"))
        return out

    def _stable_code_blocks(self, reply, reply_text: str) -> list[str]:
        """Read the code blocks until two reads agree and every block appears in the reply's own text (issue #1:
        live, a block was once read with an extra line the reply text did not contain, during the editor's last
        re-render). After the retries the last read is returned with a note, never silently patched."""
        flat = " ".join(normalise(reply_text).split())
        prev = None
        for _ in range(6):
            cur = self._code_blocks(reply)
            contained = all(" ".join(normalise(b).split()) in flat for b in cur)
            if cur == prev and contained:
                return cur
            prev = cur
            time.sleep(0.25)
        if not all(" ".join(normalise(b).split()) in flat for b in prev or []):
            self.notes.append("a code block read back differs from the reply text (issue #1)")
        return prev or []

    def _mark_seen(self, mark: str) -> list:
        """Give every existing reply and user-message node its own id mark; returns [id, text] of the reply nodes
        that held text (I11)."""
        sels = [self.sel["reply"]] + ([self.sel["user_message"]] if self.sel.get("user_message") else [])
        return self.page.evaluate(
            """([sels, replySel, m]) => {
                let i = 0;
                sels.forEach(s => document.querySelectorAll(s).forEach(e => e.setAttribute('data-copuppet-seen', m + '-' + (i++))));
                const norm = (s) => (s || '').replace(/[\\u200b\\u200c\\u200d\\u2060\\ufeff]/g, '').replace(/\\s+/g, ' ').trim();
                return [...document.querySelectorAll(replySel)]
                    .map(e => [e.getAttribute('data-copuppet-seen'), norm(e.innerText)])
                    .filter(x => x[1].length > 0);
            }""", [sels, self.sel["reply"], mark])

    def _bind(self, kept: list) -> dict:
        """I11 binding after the answer, from live behaviour: Copilot re-renders earlier reply nodes (an identical,
        unmarked copy replaces one) and drops the oldest from the DOM as the chat grows (virtualisation). So:
        - a missing marked node with an identical unmarked copy is a re-render (the copy is not new);
        - a missing marked node without a copy is virtualised away (noted, not a failure: it cannot pose as new);
        - a node that is NEW must come after this turn's own user message in document order;
        Bound means exactly one new node, after this turn's user message (when user messages are known)."""
        return self.page.evaluate(
            """([replySel, userSel, kept]) => {
                const norm = (s) => (s || '').replace(/[\\u200b\\u200c\\u200d\\u2060\\ufeff]/g, '').replace(/\\s+/g, ' ').trim();
                document.querySelectorAll('[data-copuppet-fresh]').forEach(e => e.removeAttribute('data-copuppet-fresh'));
                const unmarked = [...document.querySelectorAll(replySel)].filter(e => !e.hasAttribute('data-copuppet-seen'))
                                    .map(e => ({el: e, text: norm(e.innerText), used: false}));
                const missing = kept.filter(([id]) => !document.querySelector(`[data-copuppet-seen='${id}']`));
                let copies = 0;
                for (const [, text] of missing) {
                    const copy = unmarked.find(u => !u.used && u.text === text);
                    if (copy) { copy.used = true; copies++; }
                }
                let anchor = null, usersNew = 0;
                if (userSel) {
                    const mine = [...document.querySelectorAll(userSel)].filter(e => !e.hasAttribute('data-copuppet-seen'));
                    usersNew = mine.length;
                    anchor = mine.length ? mine[mine.length - 1] : null;
                }
                const after = (el) => !anchor || (anchor.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_FOLLOWING);
                const candidates = unmarked.filter(u => !u.used);
                const fresh = candidates.filter(u => after(u.el));
                fresh.forEach((u, i) => u.el.setAttribute('data-copuppet-fresh', String(i)));
                return {missing: missing.length, copies, virtualised: missing.length - copies,
                        fresh: fresh.length, before_anchor: candidates.length - fresh.length,
                        anchored: !!anchor || !userSel, users_new: usersNew};
            }""", [self.sel["reply"], self.sel.get("user_message", ""), kept])

    def _newest_text(self, fresh) -> str:
        """The newest reply's text while it streams, or "" when it is not readable right now. M365 renders one
        answer as two nodes and then merges them: nth(count - 1) could name a node that is gone a moment later,
        and Playwright waited 30 s for it and raised (live, a managed PC). `.last` is resolved at read time, the
        read waits 2 s at most, and a poll that misses simply reads again 0.3 s later."""
        from playwright.sync_api import Error as PlaywrightError
        try:
            return normalise(fresh.last.inner_text(timeout=2000)) if fresh.count() else ""
        except PlaywrightError:
            return ""

    def send(self, chat: ChatHandle, prompt: str, *, timeout: float | None = None) -> Reply:
        """One turn. A browser-level failure (a node gone, a page that stopped answering) becomes a BackendError
        that says what happened and what to do, never a Playwright traceback."""
        from playwright.sync_api import Error as PlaywrightError
        try:
            return self._turn(chat, prompt, timeout=timeout)
        except PlaywrightError as e:
            what = str(e).splitlines()[0][:160] if str(e) else type(e).__name__
            raise BackendError(f"the Copilot page did not respond as expected ({what}); next: run the command "
                               "again; if it repeats, report it with this line") from None

    def _turn(self, chat: ChatHandle, prompt: str, *, timeout: float | None = None) -> Reply:
        timeout = timeout or self.reply_timeout
        self.notes = list(self.chat_notes)
        self.chat_notes = []
        self._assert_preconditions(chat)
        t_type = time.time()
        accepted, method = self._enter_text(prompt)
        type_s = time.time() - t_type
        if method:
            self.notes.append(f"input via {method}")
        want = normalise(prompt)
        if accepted != want:
            i = next((n for n, (x, y) in enumerate(zip(accepted, want)) if x != y), min(len(accepted), len(want)))
            raise BackendError(f"the editor holds {len(accepted)} characters where {len(want)} were typed; first "
                               f"difference at {i}: typed {want[max(0, i - 15):i + 15]!r}, editor has "
                               f"{accepted[max(0, i - 15):i + 15]!r}; not submitting")
        # reply binding (model v3, I10/I11): identity marks on every existing reply and user message
        mark = f"cp{int(time.time() * 1000)}"
        kept = self._mark_seen(mark)
        fresh_sel = f"{self.sel['reply']}:not([data-copuppet-seen])"
        user_sel = f"{self.sel['user_message']}:not([data-copuppet-seen])" if self.sel.get("user_message") else ""
        # `started` = the service took the prompt (busy marker or a new reply node); `first_token` = the new reply
        # first shows text (#2: the busy marker appears at once, so it says nothing about latency)
        started, first_token, t_sent, busy_seen = None, None, time.time(), False
        for attempt in (1, 2):
            self.page.keyboard.press("Enter")
            t_sent = time.time()
            self.log(f"prompt submitted ({len(prompt)} chars, entered in {type_s:.1f}s, attempt {attempt})")
            while time.time() - t_sent < self.start_timeout:
                busy = self._visible("busy")
                busy_seen = busy_seen or busy
                if busy or self.page.locator(fresh_sel).count() > 0:
                    started = time.time()
                    break
                time.sleep(0.2)
            if started is not None:
                break
            # I10: resubmit only with proof that nothing was sent (no new user message, no new reply)
            users_new = self.page.locator(user_sel).count() if user_sel else None
            if may_resubmit(attempt, users_new, self.page.locator(fresh_sel).count()):
                self.notes.append("nothing was sent (no new user message); re-entered and resubmitted once")
                self._wait_editor_stable()
                accepted, _ = self._enter_text(prompt)
                if accepted != want:
                    break
                continue
            break
        if started is None:
            reason, sent = self._no_start(user_sel)
            raise NotStarted(reason, sent)
        complete, last_text, stable_since = False, None, None
        done_sel = f"{fresh_sel} {self.sel['done']}" if self.sel.get("done") else ""
        while time.time() - t_sent < timeout:
            self._dismiss_modals()
            busy = self._visible("busy")
            busy_seen = busy_seen or busy
            fresh = self.page.locator(fresh_sel)
            if first_token is None and self._newest_text(fresh):
                first_token = time.time()
            if not busy and fresh.count() > 0:
                if done_sel and first_visible(self.page.locator(done_sel)) is not None:
                    complete = True                                  # done marker scoped to the new reply
                    break
                current = self._newest_text(fresh)
                if current and current == last_text and busy_seen:
                    if time.time() - stable_since >= self.settle:
                        complete = True
                        break
                elif current and current != last_text:   # an unreadable poll keeps the settle clock
                    last_text, stable_since = current, time.time()
            else:
                last_text, stable_since = None, None
            time.sleep(0.3)
        t_done = time.time()
        if first_token is None:
            first_token = t_done                  # no text was ever seen: generation time 0, the reply is empty
        after = self.probe()
        b = self._bind(kept)
        # I8 (revised after M365 rendered one answer as two nodes): the reply is every new reply node after THIS
        # turn's own message; bound when anchored, nothing new before the anchor, no second new user message
        bound, bind_notes = bind_verdict(b)
        self.notes += bind_notes
        if not busy_seen:
            self.notes.append("the busy marker was never seen")
        new_nodes = self.page.locator(f"{self.sel['reply']}[data-copuppet-fresh]")
        labels = self._hide_citations()                  # #132: the chips' text is not part of the answer
        parts, code = [], []
        for i in range(new_nodes.count()):                # every block of this turn's answer, in page order
            node = new_nodes.nth(i)
            part = ZERO_WIDTH.sub("", node.inner_text(timeout=5000)).strip()
            if part and part not in parts:                # code of an exact duplicate block is read once
                code += self._stable_code_blocks(node, part)
            parts.append(part)
        text = join_blocks(parts)                          # I8: page order, empty dropped, duplicates once
        self._show_citations()
        sources = parse_sources(labels)
        if not complete:
            self.notes.append(f"stopped waiting after {timeout:g}s; the reply may be partial")
        self.log(("reply complete" if complete else "reply incomplete") + ("" if bound else ", UNBOUND") +
                 f" (first token {first_token - t_sent:.1f}s, generation {t_done - first_token:.1f}s)")
        return Reply(text=text, backend=self.name, complete=complete and bool(text), bound=bound,
                     seconds=round(t_done - t_type, 2), notes=list(self.notes), code_blocks=code,
                     prompt_chars_accepted=len(accepted), type_s=round(type_s, 2),
                     first_token_s=round(first_token - t_sent, 2), gen_s=round(t_done - first_token, 2),
                     markers=after.markers, model_label=after.model_label, sources=sources)

    def _no_start(self, user_sel: str) -> tuple[str, bool | None]:
        """#129: what the page shows when no answer started, and the next step that fits."""
        try:
            users_new = self.page.locator(user_sel).count() if user_sel else None
            editor = len(self._editor_text())
            notices = [n.get("text") or n.get("aria_label") or "" for n in visible_notices(self.page)]
        except Exception:  # noqa: BLE001 - the reason must never hide the stop itself
            users_new, editor, notices = None, 0, []
        reason = no_start_reason(users_new, editor, notices)
        self.log("no answer started: " + reason)
        return reason, (None if users_new is None else users_new > 0)

    def _hide_citations(self) -> list[str]:
        """#132: the citation chips inside this turn's reply nodes: their labels (or text), and hidden while the
        reply is read so a source name does not end up in the answer's text."""
        sel = self.sel.get("web_citation")
        if not sel:
            return []
        try:
            return self.page.evaluate(
                """(sel) => [...document.querySelectorAll(sel)]
                    .filter(e => e.closest('[data-copuppet-fresh]'))
                    .map(e => { e.setAttribute('data-copuppet-cite', e.style.display || '');
                                e.style.display = 'none';
                                return e.getAttribute('aria-label') || e.textContent || ''; })""", sel)
        except Exception:  # noqa: BLE001 - a source list must never break a reply
            return []

    def _show_citations(self) -> None:
        try:
            self.page.evaluate("""() => document.querySelectorAll('[data-copuppet-cite]').forEach(e => {
                e.style.display = e.getAttribute('data-copuppet-cite'); e.removeAttribute('data-copuppet-cite'); })""")
        except Exception:  # noqa: BLE001, S110 - restoring the chips must never break a reply
            pass

    def ask(self, prompt: str, *, timeout: float | None = None) -> Reply:
        chat = self.new_chat(temporary=True)
        return self.send(chat, prompt, timeout=timeout)
