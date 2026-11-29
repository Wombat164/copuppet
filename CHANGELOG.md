# Changelog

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
