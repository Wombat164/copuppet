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

## 0.1.4: a fresh user, rules and memory, safe by default
A fresh user gets started without help, chats start with personal rules and memory, and the remaining red team 5
fixes land. Decisions: docs/model.md v4, Rules and memory.
- #46 `copuppet setup`: a guided skin for a fresh user (C5).
- #25 Python facade: `copuppet.ask`, `copuppet.chat`, `copuppet.drive`.
- #26 `ask` through Session, Ledger and redaction; unusable replies raise.
- #27 Account proof: expected account text and a host pin.
- #28 Skin schema limits and the skin hash in the ledger.
- #29 Limits keyed by account kind and locale.
- #30 Throttle and challenge wording beyond English.
- #19 Surfaces without a temporary chat: skin capability plus a per-run opt-in.
- #6 Record real runs as replay fixtures. #7 Resume a stopped drive. #8 The real recall ceiling.
  #9 Other display modes. #10 Progress and cancel over MCP.
- #47 Personal rules (`~/.copuppet/AGENTS.md`) and Always memory in every chat (`/rules`, `/remember`, `/memory`).
- #48 `remember` proposals (queued, capped, linted) and `recall` by topic (confirmed).
- #49 Project rules from the work folder's `AGENTS.md`: trust on first use, sent as data; never run its commands.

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
A release is a tag plus a GitHub Release; the release workflow publishes to PyPI through Trusted Publishing
(RELEASING.md). Every release passes the full test suite, including the replay fixtures.
