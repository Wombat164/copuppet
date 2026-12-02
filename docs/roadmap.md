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

## 0.1.6 (released 2026-12-01): rules and memory, opencode with tools, the app, the Windows installer
Personal rules and memory (#47, #48), project rules (#49), resume (#7), drive progress and cancel over MCP (#10),
tool calls for opencode (#66), code actions in Python and PowerShell (#95, #96, #97), structured approvals (#117),
the provider contract (#118), private and untrusted content kept apart (#121), the backend suite in real Edge
(#116), `copuppet app` (#113), and `install.ps1` with `copuppet install` and `copuppet doctor` (#136).

## 0.1.7 (released 2026-12-01): what the first clean installs and live runs found
Installer fixes from a Windows Sandbox run (#141), the approval card tested in a browser (#135), the binding page
script and the relay flake (#76), web-backed replies naming their sources (#132), aborted requests that cost no
turn and the right reason when no answer starts (#129), and the app redesigned after Claude Code (#147).

## 0.1.7.1 (released 2026-12-01)
Calibration finishes again on Microsoft 365 Copilot (#157), and setup asks which skin is the default.

## 0.1.7.2 (released 2026-12-02)
Calibration runs until done, stops at a daily chat limit and never counts a run measured under one (#167).

## 0.1.8: documents, provenance, updates
What a fresh user expects of a modern assistant, borrowed from prior art (opencode, Claude Code, GitHub, Fluent 2,
Microsoft's markitdown) after a red team of that prior art.
- #151 Office and PDF documents: read, attach, produce and download docx, xlsx, pptx and PDF, with no Office needed.
- #152 Data provenance: where each part of an answer came from, checked against the source; link warnings.
- #153 Updates: a daily release check (notify only) and `copuppet update` with migrate, test and roll back.
- #149 Diffs with word-level changes, split view and folded context. #150 Chips and badges on Fluent 2.
- #154 A usage meter (chat fill, turns and characters left). #155 Undo a task's changes.
- #138 The live end-to-end installer check, now with `copuppet update`.

## 0.1.9: hardening and seams
The evidence gaps and seam work carried from 0.1.6 and 0.1.7: #128 evidence gaps, #122 one ledger schema, #88 the
ledger chain's key, #79 hidden memory checks, #127 the ports remainder, #125 the reference-client contract, #105
tested front-end setups, #120 an ACP adapter, #119 the knowledge port, #106 CLI profiles, #107/#108 notes, #109 an
MCP client, #110 neurokeeper engines, #73 hand-over brief v2, #6 replay fixtures, #8/#9 calibration.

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
