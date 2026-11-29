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

## 0.1.3: real runs become tests
Builds on 0.1.1: once read-back and timing are right, real runs are worth recording.
- #6 Record real runs in the relay format, so they replay as regression tests.
- #7 Resume a stopped drive from its ledger, never repeating a recorded step.
- #8 Find the real recall ceiling (today only a lower bound of 378,000 characters).
- #9 Calibrate the off-screen and visible display modes.
- #10 Progress and cancel for `copilot_drive` over MCP.
- #19 Copilot surfaces without a temporary chat (an explicit skin capability instead of failing closed).

## Later
- #11 winapp backend: parked until a PC blocks Edge automation.
- #12 Edge on macOS and Linux.

## Release rule
A release is a tag plus a GitHub Release; the release workflow publishes to PyPI through Trusted Publishing
(RELEASING.md). Every release passes the full test suite, including the replay fixtures.
