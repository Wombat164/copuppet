"""`copuppet setup`: a guided skin for a fresh user (#46, C5).

    python -m copuppet setup [--url URL] [--name NAME]

1. Opens Copilot in copuppet's own Edge profile, in a visible window, and waits for the person to sign in.
2. Finds the prompt box and the send button: seed hints first (public, never trusted unverified), then by
   accessibility role and name.
3. Sends one harmless probe ("reply with only this token") and finds the reply and the busy indicator from it.
4. Highlights its guesses for the two privacy proofs, the temporary-chat switch and the signed-in account, and
   asks the person yes or no. When it is unsure it stops and says why (P5).
5. Writes the skin to ~/.copuppet/skins/NAME/skin.yaml with no click actions, makes it the default when there is
   none, and confirms it with one real question.
"""
from __future__ import annotations

import re
import secrets
import sys
import time
from pathlib import Path

import yaml

from . import command
from .backends.edge_common import BROWSER_ARGS, ProfileBusy, acquire_lock, mark_clean_exit, release_lock

SEEDS = {   # public hints for consumer Copilot (C4 amended: hints only); every one is verified on the live page
    "input": ["#m365-chat-editor-target-element", "[role='textbox'][contenteditable='true']", "textarea"],
    "send": ["button[aria-label='Send']", "button[aria-label='Submit']", "button[type='submit']"],
    "busy": ["button[aria-label='Stop generating']", "button[aria-label='Stop']"],
    "reply": ["[data-testid='markdown-reply']"],
    "user_message": ["[data-testid='chatQuestion']"],
    "temporary_chat": ["button[aria-label='Temporary chat']"],
    "signed_in": ["[aria-label$=', Personal account']", "[aria-label$=', Work account']"],
    "model": ["button[aria-label$='Model Selector']"],
    "code": ["[role='group'][aria-label='Code Preview']"],
    "code_text": ["[role='textbox'][aria-label='Code editor']"],
    # #132: citation chips on the last answer (seen on consumer and Microsoft 365 Copilot, 2026-12-01); setup cannot
    # verify it (that needs a web answer), so it is written as a hint, like the code selectors
    "web_citation": ["[data-testid='lastChatMessage'] [aria-label^='Citation:']"],
}
ROLE_NAMES = {   # accessibility names by language (en, nl, fr, de), used when no seed matches
    "send": r"send|submit|verzend|verstuur|envoyer|senden|absenden",
    "busy": r"stop|annuleer|arr.ter|anhalten",
    "temporary_chat": r"temporary|tijdelijk|temporaire|vor.bergehend|incognito",
    "signed_in": r"account|profile|profiel|compte|konto",
    "model": r"model|mod.le|modell",
    "signin": r"^(sign in|log in|aanmelden|inloggen|se connecter|anmelden)$",
}
SELECTOR_JS = r"""
(el) => {
  const q = (s) => s.replace(/'/g, "\\'");
  const tag = el.tagName.toLowerCase();
  const tid = el.getAttribute('data-testid');
  if (tid) return `[data-testid='${q(tid)}']`;
  if (el.id && !/\d{3,}|[-_:][a-f0-9]{6,}/i.test(el.id)) return `#${CSS.escape(el.id)}`;
  const label = el.getAttribute('aria-label');
  if (label) return `${tag}[aria-label='${q(label)}']`;
  const role = el.getAttribute('role');
  if (role) return `${tag}[role='${q(role)}']`;
  return '';
}
"""
REPLY_JS = r"""
([token, promptStart]) => {
  const leaves = [...document.querySelectorAll('body *')].filter(e =>
      e.children.length === 0 && (e.textContent || '').includes(token));
  for (const leaf of leaves) {
    let n = leaf, inUser = false;
    for (let i = 0; i < 12 && n; i++, n = n.parentElement) {
      if ((n.textContent || '').includes(promptStart)) { inUser = true; break; }
    }
    if (inUser) continue;
    for (n = leaf; n && n !== document.body; n = n.parentElement) {
      if (n.getAttribute('data-testid') || ['article', 'listitem'].includes(n.getAttribute('role') || '')) {
        n.setAttribute('data-copuppet-setup', 'reply');
        return true;
      }
    }
  }
  return false;
}
"""


class SetupStop(Exception):
    """Setup cannot continue safely; the message says why and what to do."""


def css_of(locator) -> str:
    try:
        return locator.evaluate(SELECTOR_JS) or ""
    except Exception:
        return ""


def first_match(page, selectors) -> str:
    for s in selectors:
        try:
            loc = page.locator(s)
            for i in range(min(loc.count(), 5)):
                if loc.nth(i).is_visible():
                    return s
        except Exception:
            continue
    return ""


def by_role(page, role: str, pattern: str) -> str:
    try:
        loc = page.get_by_role(role, name=re.compile(pattern, re.IGNORECASE))
        for i in range(min(loc.count(), 8)):
            if loc.nth(i).is_visible():
                return css_of(loc.nth(i))
    except Exception:
        pass
    return ""


def find(page, key: str, role: str = "button") -> str:
    return first_match(page, SEEDS.get(key, [])) or (by_role(page, role, ROLE_NAMES[key]) if key in ROLE_NAMES else "")


PICK_JS = r"""
() => {
  window.__copuppetPick = '';
  const sel = (el) => {
    const q = (s) => s.replace(/'/g, "\\'");
    for (let n = el; n && n !== document.body; n = n.parentElement) {
      const tag = n.tagName.toLowerCase();
      const tid = n.getAttribute('data-testid');
      if (tid) return `[data-testid='${q(tid)}']`;
      const label = n.getAttribute('aria-label');
      if (label) return `${tag}[aria-label='${q(label)}']`;
      if (n.id && !/\d{3,}|[-_:][a-f0-9]{6,}/i.test(n.id)) return `#${CSS.escape(n.id)}`;
    }
    return '';
  };
  const grab = (ev) => {
    ev.preventDefault(); ev.stopPropagation(); ev.stopImmediatePropagation();
    window.__copuppetPick = sel(ev.target) || '(none)';
    document.removeEventListener('click', grab, true);
  };
  document.addEventListener('click', grab, true);
}
"""


def candidates(page, key: str, role: str = "button", limit: int = 5) -> list:
    """Every visible guess for an element, seed hints first, then accessibility role and name, without repeats."""
    out = []
    for s in SEEDS.get(key, []):
        if first_match(page, [s]) and s not in out:
            out.append(s)
    if key in ROLE_NAMES:
        try:
            loc = page.get_by_role(role, name=re.compile(ROLE_NAMES[key], re.IGNORECASE))
            for i in range(min(loc.count(), 8)):
                if loc.nth(i).is_visible():
                    s = css_of(loc.nth(i))
                    if s and s not in out:
                        out.append(s)
        except Exception:
            pass
    if key == "signed_in":                         # field report: the Copilot logo was offered as "your account"
        out = [s for s in out if not re.search(r"(?i)copilot|logo|home|brand", s)]
    return out[:limit]


def pick_by_click(page, out, what: str, seconds: float = 90) -> str:
    """Let the person point at the element: their next click in the window is caught (nothing opens) and turned
    into a selector. Returns '' when nothing usable was clicked in time."""
    try:
        page.evaluate(PICK_JS)
    except Exception:
        return ""
    out(f"Click {what} in the Edge window now (the click is caught; nothing opens).")
    try:
        page.bring_to_front()
    except Exception:  # noqa: BLE001
        pass
    banner(page, f"copuppet setup: click {what} in this window (the click is caught; nothing opens).")
    end = time.time() + seconds
    try:
        while time.time() < end:
            try:
                got = page.evaluate("() => window.__copuppetPick || ''")
            except Exception:
                got = ""
            if got:
                return "" if got == "(none)" else got
            time.sleep(0.3)
        return ""
    finally:
        clear_banner(page)


def choose(page, key: str, question: str, what: str, confirm, out, role: str = "button") -> str:
    """Show each guess highlighted and ask; when none is right, let the person click it. '' when still nothing."""
    for s in candidates(page, key, role):
        highlight(page, s)
        yes = confirm(question)
        unhighlight(page, s)
        if yes:
            return s
    if confirm(f"None of those. Can you point at {what} yourself by clicking it?"):
        s = pick_by_click(page, out, what)
        if s:
            highlight(page, s)
            yes = confirm(f"Is the highlighted element {what}?")
            unhighlight(page, s)
            if yes:
                return s
    return ""


def highlight(page, selector: str) -> None:
    try:
        page.locator(selector).first.evaluate(
            "e => { e.scrollIntoView({block: 'center'}); e.style.outline = '4px solid #e8590c'; "
            "e.style.outlineOffset = '3px'; }")
    except Exception:
        pass


def unhighlight(page, selector: str) -> None:
    try:
        page.locator(selector).first.evaluate("e => { e.style.outline = ''; e.style.outlineOffset = ''; }")
    except Exception:
        pass


def skin_yaml(name: str, url: str, selectors: dict, *, temporary: str, account_kind: str,
              signin_button: str = "") -> str:
    edge = {
        "url": url, "profile_dir": "~/.copuppet/edge-profile", "display": "auto", "input_mode": "auto",
        "selectors": {k: v for k, v in selectors.items() if v},
        "timeouts": {"reply_seconds": 120, "settle_seconds": 1.5},
        "signin": {"click_button": True, "button": signin_button} if signin_button else {"click_button": False},
        "dismiss": [], "temporary": temporary, "account_kind": account_kind,
    }
    head = ("# Written by `copuppet setup`. Selectors tell copuppet where things are on your Copilot page.\n"
            "# Run `python -m copuppet setup` again if Copilot's page changes and copuppet stops working.\n")
    return head + yaml.safe_dump({"format": 1, "name": name, "backends": {"edge": edge}}, sort_keys=False)


# Live #138, 2026-12-04: Edge stays in front while setup asks at its own window, so a new user saw the highlight,
# took Edge for the finished app and typed into Copilot. Edge now says where the question is, and the setup window
# comes to the front (or flashes in the taskbar when Windows refuses).
BANNER_JS = """(text) => {
  let b = document.getElementById('copuppet-setup-banner');
  if (!b) {
    b = document.createElement('div');
    b.id = 'copuppet-setup-banner';
    b.setAttribute('role', 'alert');
    b.style.cssText = 'position:fixed;left:0;right:0;top:0;z-index:2147483647;padding:14px 20px;' +
      'background:#2A2233;color:#fff;font:600 16px/1.45 system-ui,sans-serif;white-space:pre-line;' +
      'box-shadow:0 2px 12px rgba(0,0,0,.45);pointer-events:none';
    document.documentElement.appendChild(b);
  }
  b.textContent = text;
}"""
CLEAR_BANNER_JS = "() => { const b = document.getElementById('copuppet-setup-banner'); if (b) b.remove(); }"


def banner(page, text: str) -> None:
    """A bar across the top of the Edge window, as text (never HTML); it does not catch clicks."""
    try:
        page.evaluate(BANNER_JS, text)
    except Exception:  # noqa: BLE001
        pass


def clear_banner(page) -> None:
    try:
        page.evaluate(CLEAR_BANNER_JS)
    except Exception:  # noqa: BLE001
        pass


def raise_console() -> None:
    """Bring the setup's own window to the front; when Windows refuses, flash it in the taskbar. Best effort."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        user32 = ctypes.windll.user32
        hwnd = ctypes.windll.kernel32.GetConsoleWindow()
        if not hwnd:
            return
        user32.ShowWindow(hwnd, 9)                                   # SW_RESTORE
        if not user32.SetForegroundWindow(hwnd):
            class FLASHWINFO(ctypes.Structure):
                _fields_ = [("cbSize", ctypes.c_uint), ("hwnd", ctypes.c_void_p), ("dwFlags", ctypes.c_uint),
                            ("uCount", ctypes.c_uint), ("dwTimeout", ctypes.c_uint)]
            info = FLASHWINFO(ctypes.sizeof(FLASHWINFO), hwnd, 3 | 12, 5, 0)   # FLASHW_ALL | FLASHW_TIMERNOFG
            user32.FlashWindowEx(ctypes.byref(info))
    except Exception:  # noqa: BLE001
        pass


def attended(page, confirm, *, show=banner, clear=clear_banner, front=raise_console):
    """`confirm`, but Edge says that the question waits in the setup window, and that window comes forward."""
    def ask(question: str) -> bool:
        show(page, f"copuppet setup has a question for you in its own window:\n{question}\n"
                   "Switch to the copuppet setup window and answer there. Do not type in Copilot yet: "
                   "setup is not finished.")
        front()
        try:
            return confirm(question)
        finally:
            clear(page)
    return ask


def wait_for_model(page, until: float, out, pressed: str = "", *, sleep=time.sleep, now=time.time) -> str:
    """The model selector, waiting while the person signs in. Copilot without an account also shows a prompt box,
    but no model selector (live #138, 2026-12-04: setup stopped while the person was still signing in). The site's
    own Sign in button is pressed at most once; the person completes any form themselves."""
    model = find(page, "model")
    if model:
        return model
    if not pressed:
        pressed = by_role(page, "button", ROLE_NAMES["signin"]) or by_role(page, "link", ROLE_NAMES["signin"])
        if pressed:
            try:
                page.locator(pressed).first.click()
            except Exception:  # noqa: BLE001
                pass
    out(f"Copilot is open without your account, so it shows no model choice yet. Sign in in the Edge window; "
        f"copuppet waits up to {max(1, round((until - now()) / 60))} minutes (it never types your password).")
    banner(page, "Sign in to Copilot in this window. copuppet setup continues by itself once you are signed in, "
                 "then asks a few questions in its own window.")
    try:
        while now() < until:
            sleep(2)
            model = find(page, "model")
            if model:
                out("Signed in: found the model choice.")
                return model
        return ""
    finally:
        clear_banner(page)


def run(url: str, name: str, *, confirm, out=print, minutes: float = 10, profile: Path | None = None,
        skins: Path | None = None, headless: bool = False) -> Path:
    from playwright.sync_api import sync_playwright
    profile = profile or Path.home() / ".copuppet" / "edge-profile"
    skins = skins or Path.home() / ".copuppet" / "skins"
    try:
        lock = acquire_lock(profile)
    except ProfileBusy as e:
        raise SetupStop(str(e)) from None
    try:
        with sync_playwright() as p:
            mark_clean_exit(profile)
            ctx = p.chromium.launch_persistent_context(str(profile), channel="msedge", headless=headless,
                                                       viewport=None, args=BROWSER_ARGS)
            try:
                page = ctx.pages[0] if ctx.pages else ctx.new_page()
                confirm = attended(page, confirm)    # every question: Edge points at the setup window
                page.goto(url, wait_until="domcontentloaded")
                out("An Edge window shows Copilot. Sign in there if it asks (copuppet never types your password).")
                sel = {}
                signin_button = ""
                deadline = time.time() + minutes * 60
                while time.time() < deadline and not sel.get("input"):
                    sel["input"] = find(page, "input", role="textbox") or by_role(page, "textbox", r".")
                    if not sel["input"] and not signin_button:
                        # the site's own Sign in button, pressed once (the person completes any form themselves)
                        signin_button = (by_role(page, "button", ROLE_NAMES["signin"])
                                         or by_role(page, "link", ROLE_NAMES["signin"]))
                        if signin_button:
                            out("Pressed the site's own Sign in button; finish any sign-in in the window.")
                            try:
                                page.locator(signin_button).first.click()
                            except Exception:
                                signin_button = ""
                    if not sel["input"]:
                        time.sleep(2)
                if not sel.get("input"):
                    raise SetupStop("no prompt box appeared; sign in in the Edge window and run setup again")
                out("Found the prompt box.")
                time.sleep(2)
                sel["model"] = wait_for_model(page, time.time() + minutes * 60, out, signin_button)
                if not sel["model"]:
                    raise SetupStop("no model selector was found; Copilot shows it only when you are signed in, and "
                                    "copuppet needs it to prove which model answers (I9). Sign in in the Edge window "
                                    "and run copuppet install again")
                # signing in can reload the page: find the prompt box and send button on the page as it is now
                sel["input"] = find(page, "input", role="textbox") or by_role(page, "textbox", r".") or sel["input"]
                sel["send"] = find(page, "send")
                temporary = "required"
                sel["temporary_chat"] = choose(page, "temporary_chat",
                                               "Is the highlighted button the switch for a temporary chat "
                                               "(not kept in history)?", "the temporary-chat switch", confirm, out)
                if sel["temporary_chat"]:
                    t = page.locator(sel["temporary_chat"]).first
                    if t.get_attribute("aria-pressed") != "true":
                        t.click()
                        time.sleep(1.5)
                    if t.get_attribute("aria-pressed") != "true":
                        raise SetupStop("the temporary-chat switch did not report itself as on; setup stops")
                    sel["temporary_on"] = sel["temporary_chat"] + "[aria-pressed='true']"
                if not sel.get("temporary_on"):
                    if not confirm("This Copilot seems to have no temporary chat, so chats stay in your history. "
                                   "Continue with that?"):
                        raise SetupStop("no temporary chat could be proven; setup stops (nothing was written)")
                    temporary = "unavailable"
                sel["signed_in"] = choose(page, "signed_in",
                                          "Is the highlighted element your account (it shows you are signed in)?",
                                          "your account (your picture or name)", confirm, out)
                if not sel["signed_in"]:
                    raise SetupStop("the element showing your account could not be confirmed; setup stops (nothing "
                                    "was written). Next: run setup again in the visible window and click your "
                                    "account when asked")
                account_kind = "work" if confirm("Is this a work or school account (not a personal one)?") else "personal"
                token = f"PROBE-{secrets.token_hex(3).upper()}"
                prompt = f"Reply with only this token: {token}"
                box = page.locator(sel["input"]).first
                box.click()
                page.keyboard.insert_text(prompt)
                time.sleep(0.8)                               # the send button often appears only once there is text
                sel["send"] = sel.get("send") or find(page, "send")
                if not sel["send"]:
                    out("note: no send button was found; copuppet submits with Enter, as a person would.")
                    sel["send"] = SEEDS["send"][0]
                page.keyboard.press("Enter")
                out("Sent one harmless test message to learn where answers appear.")
                end = time.time() + 90
                while time.time() < end and not sel.get("reply"):
                    if not sel.get("busy"):
                        sel["busy"] = find(page, "busy")
                    if page.evaluate(REPLY_JS, [token, "Reply with only this token"]):
                        hit = page.locator("[data-copuppet-setup='reply']").first
                        seed = first_match(page, SEEDS["reply"])
                        sel["reply"] = seed or css_of(hit)
                    time.sleep(0.3)
                if not sel.get("reply"):
                    raise SetupStop("the test answer could not be located on the page; setup stops")
                sel["user_message"] = first_match(page, SEEDS["user_message"])
                sel["code"], sel["code_text"] = SEEDS["code"][0], SEEDS["code_text"][0]
                sel["web_citation"] = SEEDS["web_citation"][0]
                if not sel.get("busy"):
                    out("note: no 'stop' indicator was seen; copuppet will rely on the answer settling.")
                    sel["busy"] = SEEDS["busy"][0]
                final_url = page.url.split("?")[0]
            finally:
                ctx.close()
    finally:
        release_lock(lock)
    folder = skins / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "skin.yaml").write_text(skin_yaml(name, final_url, sel, temporary=temporary, account_kind=account_kind,
                                                signin_button=signin_button), encoding="utf-8")
    return folder


def choose_default(folder, ask=input) -> str:
    """#157: a new skin becomes the default when there is none, or when the person says so; otherwise say which
    skin commands keep using and how to switch."""
    from .skin import read_config, write_config
    cfg = read_config()
    current = cfg.get("skin")
    if current and current != str(folder):                # commands kept using the old default silently
        a = ask(f"Your default skin is {current}. Use the new one by default? [Y/n] ").strip().lower()
        if a in ("", "y", "yes", "j", "ja", "o", "oui"):
            current = None
    if not current:
        cfg["skin"] = str(folder)
        write_config(cfg)
    if cfg.get("skin") == str(folder):
        return f"skin written to {folder} and made the default"
    return (f"skin written to {folder}; the default stays {cfg.get('skin')} "
            f"(switch: {command()} config set skin {folder})")


def main(argv=None) -> int:
    import argparse

    from .skin import SkinError, load
    ap = argparse.ArgumentParser(prog="copuppet setup", description="a guided skin for your Copilot")
    ap.add_argument("--url", default="https://copilot.microsoft.com/", help="your Copilot's address")
    ap.add_argument("--name", default="", help="name of the skin folder (default: from the address)")
    a = ap.parse_args(argv)
    name = a.name or re.sub(r"[^a-z0-9]+", "-", a.url.split("//")[-1].split("/")[0].lower()).strip("-")

    def confirm(question: str) -> bool:
        return input(f"{question} [y/N] ").strip().lower() in ("y", "yes", "j", "ja", "o", "oui")
    try:
        folder = run(a.url, name, confirm=confirm)
        load(str(folder))
    except (SetupStop, SkinError) as e:
        print(f"copuppet setup: {e}", file=sys.stderr)
        return 2
    except ImportError:
        print('copuppet setup: Playwright is not installed; next: python -m pip install --user "copuppet[edge]"',
              file=sys.stderr)
        return 2
    print(choose_default(folder))
    print(f"next: {command()}   (a chat with your Copilot)")
    return 0
