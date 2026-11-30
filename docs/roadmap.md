# Roadmap

Tracked as GitHub milestones and issues; this page says why each release contains what it does.

## 0.1.0 (released 2026-11-29)
Edge backend (headless with single sign-on), `ask`, sessions with memory checks and rotation, `calibrate`,
`drive` (driver mode under a policy), `mcp`, the hash-chained ledger, relay and replay backends. Verified live: a
read-only drive, a drive with one confirmed write, an MCP call, three calibration runs.

## 0.1.1 (released 2026-11-29)
What the first live runs found: #1 stable code-block read-back, #2 first-token timing, #3 page notices,
#4 shared helpers, #5 MCP docs, #14 CI.

## 0.1.2 (released 2026-11-29): first run on a managed PC
Brought forward after a first install on a managed PC: #18 `python -m copuppet`, the packaged example skin with
`init-skin`, and discovery in the package.

## 0.1.3 (released 2026-11-29): easy to drive by hand
#22 skin found automatically, #23 `python -m copuppet` opens a chat, #24 examples in help, #42 give Copilot
markdown files to read, #43 create and edit markdown files after approval, #45/#31 copuppet's folder hidden and
the brief redacted.

## 0.1.4 (released 2026-11-29): a fresh user, safe by default
#46 guided setup, #25 Python facade, #26 safe ask path, #27 account proof and host pin, #19 kept-chat surfaces,
#28 skin limits, #29 limits key, #30 throttle wording; 0.1.3.1 before it: #55 multi-block answers, #56 files hint,
clean Ctrl+C. 0.1.4.1 after it, from the first setup run on Microsoft 365 Copilot Chat: #62 setup shows its other
guesses and lets the person click the element; branding is never offered as the account.

## 0.1.5 (2026-11-30): opencode provider (text), the model as code
Cut lean: #65 `copuppet serve`, Copilot as a text model for opencode (docs/model.md, Provider mode); #68/#69 the
rule register and conformance gate; #74 the opencode 2.4.3 probe; context rules #70 rot signals, #71 head-and-tail
observations, #72 duplicate-change guard. The rest moved to 0.1.6.

## 0.1.6: rules and memory, real runs become tests, opencode with tools
- #47 Personal rules (`~/.copuppet/AGENTS.md`) and Always memory in every chat (`/rules`, `/remember`, `/memory`).
- #48 `remember` proposals (queued, capped, linted) and `recall` by topic (confirmed).
- #49 Project rules from the work folder's `AGENTS.md`: trust on first use, sent as data; never run its commands.
- #6 Record real runs as replay fixtures. #7 Resume a stopped drive from its ledger.
- #8 The real recall ceiling. #9 Calibrate the off-screen and visible display modes.
- #10 Progress and cancel for `copilot_drive` over MCP.
- #66 Provider mode rung 2: tool calls for opencode, read-only by default, any other tool only when named at start.
- #73 Hand-over brief v2. #79 Hidden memory checks. #76 The binding page script in CI, and the relay test flake.

## 0.2.0: Python end to end
- #32 An own Edge backend over a CDP pipe, standard library only, replacing Playwright and its bundled Node.js;
  the default once it passes the same tests and live checks.

## 0.3.0: coding profile
Copilot plans; copuppet edits code in a git worktree (tier 2) and runs commands the person declares (tier 3).
Decisions and the trust boundary: docs/model.md, Coding profile.
- #36 Tier 2: edit code in a git worktree (exact search/replace, one commit per approved edit, hooks off).
- #37 Approve the rendered diff, with auto-approve rules and a never-list.
- #38 Tier 3: run declared commands (typed slots, -P, allowlisted environment, job object, minimal output).
- #39 Install dependencies only from a hash-pinned lockfile.

## Later
- #33 Collect files Copilot generates (quarantined, confirmed).
- #34 A browser daemon shared by several clients (deferred until needed).
- #11 winapp backend: parked until a PC blocks Edge automation.
- #12 Edge on macOS and Linux.

## Release rule
Every release passes the full test suite (Windows and Linux, Python 3.10 and 3.13), including the replay
fixtures. The steps: a PR with the version and changelog, CI green, merge, tag; then the owner publishes the GitHub
Release (`gh release create vX.Y.Z`), and the release workflow publishes to PyPI through Trusted Publishing
(RELEASING.md). A release is always asked for first; it is never folded into another change.
