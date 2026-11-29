#!/usr/bin/env python3
"""Supervised selector discovery for the edge backend.

    python tools/discover_edge.py --out DIR [--url URL] [--profile DIR] [--wait-minutes 15]

Opens the page in the installed Microsoft Edge (Playwright channel "msedge", no browser download) with a
persistent profile, so the user signs in once, by hand, in that window. When a prompt box appears, it records the
page STRUCTURE around the interactive elements (tag, role, aria-label, placeholder, title, id, name, data-testid,
classes, a candidate selector) to DIR/edge-structure.json. It records no message text, no cookies, no account
details. The result is input for a person to choose selectors for a skin; nothing is chosen automatically.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

PROMPT_CANDIDATES = "textarea, [contenteditable='true'], [role='textbox'], input[type='text']"
INTERESTING = ("textarea, [contenteditable='true'], [role='textbox'], input, button, [role='button'], "
               "[aria-live], [role='log'], [role='article'], [role='status'], [data-testid], [aria-busy]")

DUMP_JS = r"""
(sel) => {
  const out = [];
  const seen = new Set();
  for (const el of document.querySelectorAll(sel)) {
    if (seen.has(el)) continue; seen.add(el);
    const r = el.getBoundingClientRect();
    const visible = r.width > 0 && r.height > 0 && getComputedStyle(el).visibility !== 'hidden';
    const a = (n) => (el.getAttribute(n) || '').slice(0, 120);
    const testid = a('data-testid');
    let cand = '';
    if (el.id) cand = '#' + CSS.escape(el.id);
    else if (testid) cand = `[data-testid="${testid}"]`;
    else if (a('aria-label')) cand = `${el.tagName.toLowerCase()}[aria-label="${a('aria-label')}"]`;
    else if (a('placeholder')) cand = `${el.tagName.toLowerCase()}[placeholder="${a('placeholder')}"]`;
    out.push({
      tag: el.tagName.toLowerCase(), role: a('role'), aria_label: a('aria-label'), placeholder: a('placeholder'),
      title: a('title'), id: el.id || '', name: a('name'), data_testid: testid, type: a('type'),
      aria_live: a('aria-live'), aria_busy: a('aria-busy'), contenteditable: a('contenteditable'),
      classes: (el.className && el.className.baseVal === undefined ? String(el.className) : '').slice(0, 160),
      label: (['button','a'].includes(el.tagName.toLowerCase()) || a('role') === 'button')
             ? (el.innerText || '').trim().replace(/\s+/g, ' ').slice(0, 40) : '',
      in_shadow: false, visible, x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width),
      h: Math.round(r.height), candidate: cand,
    });
  }
  return out;
}
"""


REPLY_JS = r"""
(word) => {
  // Find the element whose own text is the probe answer, and describe its ancestors (structure only).
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  let hit = null;
  while (walker.nextNode()) {
    const t = walker.currentNode.nodeValue.trim().replace(/[.!]$/, '').toLowerCase();
    if (t === word) { hit = walker.currentNode.parentElement; }
  }
  if (!hit) return null;
  const chain = [];
  for (let el = hit; el && el !== document.body && chain.length < 12; el = el.parentElement) {
    const a = (n) => (el.getAttribute(n) || '').slice(0, 120);
    chain.push({tag: el.tagName.toLowerCase(), role: a('role'), aria_label: a('aria-label'),
                data_testid: a('data-testid'), id: el.id || '', aria_live: a('aria-live'),
                classes: (typeof el.className === 'string' ? el.className : '').slice(0, 160)});
  }
  return chain;
}
"""


SIGNIN_TEXT = ("sign in", "log in", "aanmelden", "se connecter", "anmelden")
LOGIN_HOSTS = ("login.live.com", "login.microsoftonline.com", "login.microsoft.com", "account.microsoft.com")


def signin_needed(page) -> str:
    """Why the page wants a sign-in, or "" when it does not. Heuristics on purpose: the engine takes these markers
    from the skin; discovery only has to notice that a person must act."""
    host = page.url.split("/")[2] if "://" in page.url else ""
    if any(h in host for h in LOGIN_HOSTS):
        return f"on the Microsoft login page ({host})"
    for e in snapshot(page):
        if not e["visible"]:
            continue
        text = (e.get("label") or e["aria_label"]).lower()
        if e["tag"] in ("button", "a") and any(s == text or text.startswith(s) for s in SIGNIN_TEXT):
            return f"a visible '{e.get('label') or e['aria_label']}' {e['tag']}"
    return ""


BROWSER_ARGS = ["--hide-crash-restore-bubble", "--no-first-run", "--no-default-browser-check"]
DIALOG_SELECTOR = "[role='dialog'], [role='alertdialog'], [aria-modal='true']"


def mark_clean_exit(profile: Path) -> None:
    """Edge shows a 'Restore pages' bubble (browser UI, not page DOM, so unclickable from Playwright) after a run
    that did not close cleanly. Mark the profile as cleanly closed before launch; harmless when already clean."""
    pref = profile / "Default" / "Preferences"
    try:
        data = json.loads(pref.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    prof = data.setdefault("profile", {})
    if prof.get("exit_type") != "Normal" or prof.get("exited_cleanly") is not True:
        prof["exit_type"], prof["exited_cleanly"] = "Normal", True
        pref.write_text(json.dumps(data), encoding="utf-8")


def visible_dialogs(page) -> list:
    """Visible page modals, each with its role, label and the labels of its buttons (structure only)."""
    return page.evaluate(r"""
    (sel) => [...document.querySelectorAll(sel)].filter(el => {
        const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0 && getComputedStyle(el).visibility !== 'hidden';
      }).map(el => ({
        role: el.getAttribute('role') || '', aria_label: (el.getAttribute('aria-label') || '').slice(0, 80),
        testid: el.getAttribute('data-testid') || '', id: el.id || '',
        buttons: [...el.querySelectorAll("button, [role='button'], a")].map(b =>
          ((b.getAttribute('aria-label') || b.innerText || '').trim().replace(/\s+/g, ' ')).slice(0, 40)).filter(Boolean).slice(0, 8),
      }))
    """, DIALOG_SELECTOR)


def handle_dialogs(page, rules: list, reported: set) -> None:
    """Report each new modal once; dismiss only through explicit rules (skin edge.dismiss): when `when` matches a
    visible element, click the first visible match of `click`. Unknown dialogs are never clicked."""
    for d in visible_dialogs(page):
        k = (d["role"], d["aria_label"], d["testid"], tuple(d["buttons"]))
        if k not in reported:
            reported.add(k)
            print(f"discover_edge: MODAL {d['role'] or 'dialog'} '{d['aria_label'] or d['testid'] or d['id']}' "
                  f"buttons={d['buttons']}", flush=True)
    for r in rules:
        try:
            if page.locator(r["when"]).first.is_visible(timeout=300):
                m = page.locator(r["click"])
                b = next((m.nth(i) for i in range(min(m.count(), 10)) if m.nth(i).is_visible()), None)
                if b is not None:
                    b.click()
                    print(f"discover_edge: dismissed by rule ({r['when']} -> {r['click']})", flush=True)
                    time.sleep(1)
        except Exception:
            pass


DEFAULT_SIGNIN_BUTTON = "button:has-text('Sign in'), a:has-text('Sign in')"


DISMISS_RULES: list = []
REPORTED_DIALOGS: set = set()


def ensure_signed_in(page, minutes: float, click: bool, button: str) -> bool:
    """Wait until the page shows a prompt box and no sign-in marker. Reports a needed sign-in as soon as it is
    visible. With `click`, presses the site's own Sign in button ONCE; the login form that follows is always left
    to the person (nothing is ever typed into it)."""
    deadline = time.time() + minutes * 60
    told, clicked = False, False
    while time.time() < deadline:
        handle_dialogs(page, DISMISS_RULES, REPORTED_DIALOGS)
        why = ""
        try:
            why = signin_needed(page)
            if not why and page.locator(PROMPT_CANDIDATES).first.is_visible(timeout=1000):
                if told:
                    print("discover_edge: signed in, continuing.", flush=True)
                    time.sleep(2)
                return True
        except Exception:
            pass
        if why and click and not clicked:
            try:
                # the first VISIBLE match: pages often keep hidden copies of a button (mobile menus, templates)
                matches = page.locator(button)
                b = next((matches.nth(i) for i in range(min(matches.count(), 10)) if matches.nth(i).is_visible()),
                         None)
                if b is not None:
                    b.click()
                    clicked = True
                    print("discover_edge: clicked the site's Sign in button (setting click_signin); complete the "
                          "login in the Edge window yourself.", flush=True)
            except Exception as e:
                print(f"discover_edge: could not click the Sign in button ({e.__class__.__name__}); sign in by hand.",
                      flush=True)
                clicked = True
        if why and not told:
            print(f"discover_edge: SIGN-IN NEEDED ({why}). Complete it yourself in the Edge window.", flush=True)
            told = True
        time.sleep(2)
    return False


def wait_for_signin(page, minutes: float) -> bool:
    """If a sign-in is needed, ask the person to do it in the Edge window and wait until it is done. Never types
    anything into a login form."""
    why = signin_needed(page)
    if not why:
        return True
    print(f"discover_edge: SIGN-IN NEEDED ({why}). Sign in yourself in the Edge window; waiting up to {minutes:g} "
          f"min.", flush=True)
    deadline = time.time() + minutes * 60
    while time.time() < deadline:
        time.sleep(3)
        try:
            if not signin_needed(page) and page.locator(PROMPT_CANDIDATES).first.is_visible(timeout=1000):
                print("discover_edge: signed in, continuing.", flush=True)
                time.sleep(2)
                return True
        except Exception:
            pass
    return False


def snapshot(page):
    return [e for fr in page.frames for e in (fr.evaluate(DUMP_JS, INTERESTING) or [])]


def key(e):
    return (e["tag"], e["role"], e["aria_label"], e["data_testid"], e["id"])


def probe(page, out: Path, word="ready", wait_s=60):
    """Send one harmless prompt in a temporary chat and record what appears: send button, busy state, reply."""
    tmp = page.locator("button[aria-label='Temporary chat']")
    if tmp.count() and tmp.first.is_visible():
        tmp.first.click()
        time.sleep(2)
    if not wait_for_signin(page, 10):
        print("discover_edge: probe skipped, sign-in not completed", file=sys.stderr)
        return
    box = page.locator(PROMPT_CANDIDATES).first
    box.click()
    before = {key(e) for e in snapshot(page) if e["visible"]}
    page.keyboard.type(f"Reply with the single word: {word}", delay=20)
    time.sleep(1)
    typed = [e for e in snapshot(page) if e["visible"] and key(e) not in before]
    page.keyboard.press("Enter")
    t0, during, seen = time.time(), [], set()
    reply = None
    while time.time() - t0 < wait_s:
        now = [e for e in snapshot(page) if e["visible"]]
        for e in now:
            if key(e) not in before and key(e) not in seen:
                seen.add(key(e))
                during.append(dict(e, t=round(time.time() - t0, 1)))
        handle_dialogs(page, DISMISS_RULES, REPORTED_DIALOGS)
        why = signin_needed(page)
        if why:
            print(f"discover_edge: sign-in asked mid-probe ({why}); waiting for the person.", flush=True)
            if not wait_for_signin(page, 10):
                break
            t0 = time.time()
        reply = page.evaluate(REPLY_JS, word)
        if reply and time.time() - t0 > 3:
            busy_left = [e for e in now if "stop" in e["aria_label"].lower()]
            if not busy_left:
                break
        time.sleep(0.5)
    after = [e for e in snapshot(page) if e["visible"]]
    data = {"probe_word": word, "seconds": round(time.time() - t0, 1),
            "appeared_after_typing": typed, "appeared_while_answering": during,
            "reply_ancestors": reply, "after": after}
    f = out / "edge-probe.json"
    f.write_text(json.dumps(data, indent=1), encoding="utf-8")
    print(f"discover_edge: probe recorded to {f} (reply found: {bool(reply)})", flush=True)


STATE_JS = r"""
() => {
  const pick = (el) => ({tag: el.tagName.toLowerCase(), role: el.getAttribute('role') || '',
    aria_label: (el.getAttribute('aria-label') || '').slice(0, 80), aria_pressed: el.getAttribute('aria-pressed') || '',
    aria_checked: el.getAttribute('aria-checked') || '', aria_selected: el.getAttribute('aria-selected') || '',
    data_testid: el.getAttribute('data-testid') || '', id: el.id || '',
    label: ((el.innerText || '').trim().replace(/\s+/g, ' ')).slice(0, 60)});
  const vis = (el) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const out = [];
  for (const el of document.querySelectorAll("button, [role='button'], [role='switch'], [role='banner'], [role='status'], [data-testid], h1, h2, [aria-pressed], [aria-checked]")) {
    if (vis(el)) out.push(pick(el));
  }
  return {url: location.href.slice(0, 120), title: document.title.slice(0, 80), elements: out};
}
"""


def states(page, out: Path, tmp_selector="button[aria-label='Temporary chat']"):
    """Record what changes when temporary chat is switched on, and whether a second click switches it off."""
    def snap():
        return page.evaluate(STATE_JS)

    def k(e):
        return json.dumps(e, sort_keys=True)
    base = snap()
    result = {"base": base}
    for step in ("first_click", "second_click"):
        b = page.locator(tmp_selector)
        vis = [b.nth(i) for i in range(b.count()) if b.nth(i).is_visible()]
        if not vis:
            result[step] = {"error": "temporary-chat button not visible"}
            break
        vis[0].click()
        time.sleep(2.5)
        s = snap()
        before = {k(e) for e in (result.get("first_click", {}).get("state") or base)["elements"]}
        after = {k(e) for e in s["elements"]}
        result[step] = {"state": s, "url": s["url"],
                        "appeared": [json.loads(x) for x in sorted(after - before)],
                        "disappeared": [json.loads(x) for x in sorted(before - after)]}
    f = out / "edge-states.json"
    f.write_text(json.dumps(result, indent=1), encoding="utf-8")
    print(f"discover_edge: states recorded to {f}", flush=True)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", required=True)
    ap.add_argument("--url", default="https://copilot.microsoft.com/")
    ap.add_argument("--profile", default=str(Path.home() / ".copuppet" / "edge-profile"))
    ap.add_argument("--wait-minutes", type=float, default=15)
    ap.add_argument("--click-signin", action="store_true",
                    help="click the site's own Sign in button once (skin setting edge.signin.click_button); the "
                         "login form itself is always left to the person")
    ap.add_argument("--signin-button", default=DEFAULT_SIGNIN_BUTTON,
                    help="Playwright selector of that button (skin setting edge.signin.button)")
    ap.add_argument("--dismiss", action="append", default=[], metavar="WHEN=>CLICK",
                    help="dismiss rule (skin edge.dismiss): when selector WHEN is visible, click CLICK")
    ap.add_argument("--states", action="store_true",
                    help="record what changes when temporary chat is switched on and clicked again (no prompt sent)")
    ap.add_argument("--probe", action="store_true",
                    help="also send one harmless prompt in a temporary chat to find the send, busy and reply elements")
    a = ap.parse_args(argv)
    for rule in a.dismiss:
        when, _, click = rule.partition("=>")
        if not when.strip() or not click.strip():
            ap.error(f"--dismiss needs WHEN=>CLICK, got {rule!r}")
        DISMISS_RULES.append({"when": when.strip(), "click": click.strip()})
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print('discover_edge: Playwright is not installed; next: pip install --user "copuppet[edge]"', file=sys.stderr)
        return 2
    out = Path(a.out).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    Path(a.profile).expanduser().mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        mark_clean_exit(Path(a.profile).expanduser())
        ctx = p.chromium.launch_persistent_context(str(Path(a.profile).expanduser()), channel="msedge",
                                                   headless=False, viewport=None, args=BROWSER_ARGS)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.goto(a.url, wait_until="domcontentloaded")
        print(f"discover_edge: Edge is open on {a.url} (waiting up to {a.wait_minutes:g} min).", flush=True)
        if not ensure_signed_in(page, a.wait_minutes, a.click_signin, a.signin_button):
            print("discover_edge: not signed in in time; nothing recorded. Next: sign in in the Edge window and "
                  "run again.", file=sys.stderr)
            ctx.close()
            return 1
        time.sleep(3)                                    # let the page settle
        frames = []
        for fr in page.frames:
            try:
                frames.append({"url": fr.url[:200], "elements": fr.evaluate(DUMP_JS, INTERESTING)})
            except Exception as e:
                frames.append({"url": fr.url[:200], "error": str(e)[:200]})
        data = {"url": page.url[:200], "title": page.title()[:120], "time": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "playwright_channel": "msedge", "dialogs": visible_dialogs(page), "frames": frames}
        f = out / "edge-structure.json"
        f.write_text(json.dumps(data, indent=1), encoding="utf-8")
        n = sum(len(fr.get("elements", [])) for fr in frames)
        print(f"discover_edge: recorded {n} elements in {len(frames)} frame(s) to {f}", flush=True)
        if a.states:
            states(page, out)
        if a.probe:
            probe(page, out)
        ctx.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
