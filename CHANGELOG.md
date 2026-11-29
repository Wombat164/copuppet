# Changelog

## 0.1.2 (2026-11-29)

First run on a managed PC (#18).

- `python -m copuppet` works: neither the Scripts folder on PATH nor the unsigned launcher is needed.
- The example skin ships in the package; `copuppet init-skin DIR` copies it as the start of your own.
- The discovery tool is part of the package: `copuppet discover` (including `--probe`, which samples the page while
  a reply is written). `tools/discover_edge.py` remains as a shim.
- The no-skin error says how to start one.
- README: installing on a managed PC (`python -m pip`, `python -m copuppet`) and building a skin for your Copilot
  surface (consumer Copilot and Microsoft 365 Copilot Chat are different pages).
- README: the `signed_in` selector as an account guard; Edge refusing a debugging port does not affect copuppet.
- Verified on a managed PC against Microsoft 365 Copilot Chat with a work account (a skin built there).

## 0.1.1 (2026-11-29)

Fixes from the first live runs.

- Code blocks are read until two reads agree and every block appears in the reply's own text; a lasting
  difference is noted, never patched (#1).
- First-token time is measured at the new reply's first visible text, so the latency trigger has a real baseline
  (#2).
- Page notices (alerts, alert dialogs, assertive live regions) are recorded in the reply notes; throttle or
  challenge wording stops the run; skin option `edge.notices_ignore` mutes known harmless notices, never a
  challenge (#3).
- The Edge backend and the discovery tool share one helper module; the discovery tool now takes the profile lock
  and refuses a profile a copuppet run is using (#4).
- README: using copuppet as an MCP server (#5).
- The relay no longer fails when the drive consumes a question while the stand-in reads it.
- Test CI on pull requests: Windows and Linux, Python 3.10 and 3.13 (#14).

## 0.1.0 (2026-11-29)

First release.

- `edge` backend: drives Copilot in the installed Microsoft Edge with a persistent profile; headless by default with
  Windows single sign-on, then off-screen, then visible; paste-first input verified by read-back; reply binding
  (each reply tied to its own prompt); stops on challenge and limit markers.
- `ask`: one prompt in a fresh temporary chat.
- Sessions: memory checks with labelled codes, chat rotation on measured limits, a hand-over brief from Python's
  own state, suspect taint after a failed check.
- `calibrate`: measures the longest accepted prompt and recall depth; sessions use the measured limits after
  three runs of the current method.
- `drive`: driver mode, Copilot plans and copuppet executes a fixed catalog (list, read, search, plan, ask, finish,
  confirmed writes to an output folder) under a policy that confines paths, hides credentials and redacts secrets.
- `mcp`: the same as an MCP server over stdio (`copilot_ask`, `copilot_turn`, `copilot_drive`); run settings fixed
  at start.
- Hash-chained ledger of every step; relay and replay backends for development and regression tests.
- Verified live: a read-only drive, a drive with one confirmed write, an MCP call, three calibration runs.
