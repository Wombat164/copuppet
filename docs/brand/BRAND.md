# copuppet brand

## Brief
- **What:** a deterministic Python harness that drives Microsoft Copilot through its own window, as a normal
  signed-in user. The harness owns the plan, the inputs, the checks and the record; Copilot is the co-harness.
- **Audience:** people on Windows who have Copilot but no API, and developers who wire Copilot into their tools.
- **Attributes:** in control (the harness pulls the strings), transparent (you see everything before it leaves),
  a little playful.
- **Must not look like:** Microsoft Copilot or any Microsoft mark (no multicolour ribbon, gradient or Microsoft
  colours); a robot head or an "AI sparkle"; a chat bubble on its own.

## Category map
From the marks people in this space already know (2026-12): Microsoft Copilot is a multicolour gradient ribbon;
ChatGPT a black and white knot; Ollama a black line llama; Open WebUI black and white letters; Chatbox a blue
bubble; LM Studio purple; opencode a black and white terminal; Playwright green and red theatre masks. Crowded:
blue, gradients, plain black, sparkles, chat bubbles, terminal chevrons. Puppets and marionettes: unused.

## The mark
A terminal prompt, `>_`, hanging from a marionette control by three crimson threads. The control is tilted the
way a puppeteer's hand holds it; the threads fan out to the prompt's tip, its point and the cursor. The prompt is
the puppet: copuppet's harness pulls the strings, Copilot moves.

Chosen by the operator on 2026-12-04 from three rounds of concepts (control bar with a chat bubble, strung
chevron, sock "c"; then threads, a dancing marionette, a prompt-headed marionette). Two independent reviews (design
and SVG) shaped round two: thicker strings at small sizes, a centred control, its own dark palette.

The geometry lives in `build.py` (one master; every file is derived from it). Run `python docs/brand/build.py`
after a change, then outline the wordmark again (see Wordmark).

| File | Use |
|---|---|
| `mark-light.svg`, `mark-dark.svg` | the mark on light or dark grounds (threads 2.25 units, for 48 px and up) |
| `icon.svg` | favicon and small sizes (threads 3.5 units); follows the viewer's light or dark theme |
| `lockup-light.svg`, `lockup-dark.svg` | mark and wordmark, wordmark outlined |
| `lockup-*-text.svg` | the same with live text, the source for outlining |
| `social-preview.png` | GitHub social preview, 1280x640 |

The app window carries `icon.svg` as its favicon (a `data:` URL in `src/copuppet/app/page.html`, which the page's
CSP already allows).

## Palette

| Role | Light | Dark |
|---|---|---|
| ink (control, puppet, wordmark) | `#2A2233` | `#E9E3EF` |
| thread (accent) | `#B0263F` | `#F0627A` |
| ground (reference) | `#FFFFFF` | `#0D1117` |

Contrast (WCAG 2.2): ink on ground 15.27:1 light, 15.05:1 dark; thread on ground 6.57:1 light, 6.07:1 dark, so
the thread colour may carry text too. Ink and thread stay apart under protan, deutan and tritan simulation (Delta E
25 or more). The light thread colour on the dark ground is only 2.88:1, which is why the dark palette has its own.

## Wordmark
`copuppet`, lower case, Geist SemiBold (SIL Open Font License 1.1), 40 units on the 64-unit mark, tracking -0.8.
Outlined with the brand-cycle `outline_text.py`, so no font is needed to show it. Re-outline whenever the text
changes.

## Social preview
GitHub has no API for it: upload `social-preview.png` in the repository's Settings, General, Social preview.

## Changelog
- 2026-12-04: first brand (concept D2).
