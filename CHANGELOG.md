# Changelog

## Unreleased

- Bills of materials (#215): every release now carries an SBOM, a CBOM and an AIBOM (CycloneDX 1.6) attached to the
  GitHub Release. The AIBOM states the one AI service copuppet uses, Microsoft Copilot's web chat, and what text goes
  to it (`docs/ai.toml`); `tools/bom.py check` keeps that list complete in CI.
- Faster CI (#215): tests run in parallel, a pull request runs the Windows and Linux jobs once on the newest Python
  plus the oldest on Linux, and the full matrix runs on main and weekly.
- Supply chain (#212): CI installs hash-locked requirements, CodeQL scans every pull request, Dependabot proposes
  weekly updates, every job has a timeout, and SECURITY.md says how to report a weakness privately.
- Python 3.11 or newer is now required. Python 3.10 no longer gets security fixes, and Pillow, which the `docs`
  extra brings in, publishes its own only for 3.11 and newer. An `install.ps1` install brings its own Python and is not
  affected. With pip on Python 3.10, install a newer Python first, then copuppet again.

## 0.1.8 (2026-12-05)

Documents, a window first, and calibration that spares Copilot's daily allowance.

Upgrading: `py -m pip install --user -U copuppet` (or `python -m pip ...`), or run the new `install.ps1`. A first
start after the update offers only the setup steps that are new; from now on `copuppet update` does this for you.

- Documents (#151): copuppet reads and makes PDF, Word, Excel and PowerPoint files with no Office needed, in a
  contained process. You see the exact text before any of it goes to Copilot, and all of a produced file's text,
  its fingerprint and its links before it is written. In the app: Attach or drop. In the terminal: `/attach`,
  `ask --file`, `drive --docs read|write`. Excel formulas are listed and flagged when they reach outside the file;
  PDF files are made with Typst. `doctor` checks each format.
- The window first (#178, operator decision): setup recommends the copuppet app; `python -m copuppet` opens the
  window you chose; a first start or an update offers only the setup steps that are missing or new.
- Calibration (#184): one run a day by default, about 6 to 10 prompts, used provisionally from the first run, so
  `serve` starts the same day and your daily Copilot allowance stays free.
- Office on this PC (#151 S10): with the new switch (`drive --docs office`, or in the app's Settings) Copilot can
  have Word, Excel or PowerPoint make a PDF with Office's own layout, or recalculate a workbook. You OK starting
  Office, then the new file. Macros stay disabled, files open read-only, and Office is closed after at most two
  minutes. `doctor` reports whether Office and PowerShell allow it.
- Open WebUI as a second window (#180, #182): setup can install Open WebUI 0.13.4 in copuppet's folder, checked
  against shipped hashes, and lock it down (this PC only, sign-in on, no code execution, tools or web search, one
  Copilot turn per message). Start it with 'copuppet (Open WebUI)' or `copuppet openwebui`. A file you attach there
  goes to copuppet, which shows you its exact text on a page of its own before any of it goes to Copilot.
- README badges (tests, PyPI, OpenSSF Scorecard, licence) and the repo-kit Scorecard workflow, weekly and on main.
- A brand (docs/brand): a terminal prompt on a marionette's strings, in the README, as the app's icon and as
  the GitHub social preview.
- The Start-menu 'copuppet' shortcut opens the app again (#138, live): started without a console it crashed
  before showing anything; now its output goes to `~\.copuppet\logs\window.log` and an error shows a message box.
- Documents and Python code actions work when copuppet is installed with install.ps1 (#138, live): the
  contained worker starts the real Python, not uv's launcher, which the one-process job refused.
- During setup, Edge says when a question waits in the setup window (#138, live), and that window comes to the
  front or flashes in the taskbar; when you must click in Edge, Edge comes to the front instead.
- Setup waits while you sign in to Copilot (#138, live): Copilot shows a prompt box before you are signed in,
  so setup stopped before you could finish; it now waits up to ten minutes for the model choice to appear.
- A Start-menu window stays open after an error until you press Enter, so the error can be read; a terminal you
  opened yourself, a clean exit and Ctrl+C close as before.
- Hardening from red team 19 (#170): a produced file's read-back must be complete and equal to its content;
  copuppet's guidance travels outside the data Copilot reads; folder labels follow the real path.

## 0.1.7.2 (2026-12-02)

Upgrading: `py -m pip install --user -U copuppet` (or `python -m pip ...`), or run the new `install.ps1`. Then run
`copuppet calibrate` once: it measures only what is still missing.

- Calibration runs until it is done (#167). `copuppet calibrate` repeats itself (at most 3 runs) instead of asking
  you to run it three times, and `copuppet serve` offers to calibrate when the limits are missing. A measure that
  already has its 3 samples is not measured again (`--full` measures it anyway; `--once` runs one pass).
- Calibration stops at Copilot's daily chat limit ("You've used your daily chat limit. Please try again
  tomorrow.", also in Dutch, French and German) instead of reading it as a prompt that is too long. A run measured
  under a limit, or a value under half of the earlier samples, is kept in limits.yaml but not counted.
- The recall brief is tried twice, each time in a new chat, and a stop quotes what Copilot answered.
- A reply that Microsoft 365 Copilot re-renders while it is being read no longer ends a turn with a Playwright
  traceback; a browser error becomes one line with a next step. Ctrl+C during calibrate ends with one line.

## 0.1.7.1 (2026-12-01)

Upgrading: as for 0.1.7. If calibration stopped for you on 0.1.7, run `copuppet calibrate` three times again.

- Calibration finishes again (#157). In 0.1.7 it stopped at the step where Microsoft 365 Copilot does not send a
  very long prompt, so recall was never measured and `serve` kept asking for calibration. The summary now says
  what is measured and what is still missing, and `serve` names the skin, the samples it still needs and how to
  use another skin. `copuppet setup` asks whether a new skin should become the default, and says which skin your
  commands use.

## 0.1.7 (2026-12-01)

Upgrading: run the new `install.ps1` (it upgrades in place), or `py -m pip install --user -U "copuppet[edge,mcp]"`.
Then run `copuppet install` once: if your skin was made by `copuppet setup`, it offers to add the line that lets
copuppet recognise answers Copilot built from the web.

- Installer fixes from a clean run in Windows Sandbox (#141): next steps now name the command that works on your PC
  (`copuppet ...` after `install.ps1`, where there is no `python`); `install.ps1 -Uninstall` removes copuppet, its
  Python and uv, and its PATH entry (your settings and sign-in stay in `~\.copuppet`); no more uv warnings during
  the install; the profile-lock check says "free" or "in use".
- The app's approval card is tested in a real browser (#135). The test found that a card arriving while you were on
  the chat screen could enable Allow without ever being on screen; it now counts only while it is on screen, and the
  "Work on a folder" tab says when a card waits for your OK.
- Web-backed replies name their sources (#132): Copilot's citation chips are read as names and titles (never links),
  shown as a badge in the app, as a line `[web sources: ...]` in the terminal, `copuppet serve` and MCP, as a
  `copuppet` field on serve's completion, and in the run ledger. The source name no longer leaks into the answer.
- Findings of the live red team of 2026-12-01 (#129): a client that hangs up while its request waits (opencode's
  abort) no longer spends a Copilot turn: the request is dropped before anything is paced, charged or sent, and the
  ledger records it. When Copilot takes a message but starts no answer (seen with instructions hidden in a file), the
  stop says so, quotes any notice the page showed, and no longer sends you to re-probe the page.
- The app, redesigned after how Claude Code shows agent work (#147): one transcript where each step is a compact
  row (what Copilot did, on what, and the result), Copilot's plan beside it, approvals inline at the step that needs
  them with a real diff (coloured lines, line numbers, +/- counts) and keys 1 (Allow once) and 2 (Deny), decisions
  kept in the transcript, a status line with elapsed time and Stop (Esc), and a line under the input saying what is
  allowed. Settings explain each switch and confirm risky ones inside the page; History shows dates; empty screens
  say how to start. Every safety rule of the approval card is unchanged and tested in a browser.

## 0.1.6 (2026-12-01)

- Windows installer and wizard: `install.ps1` gets everything in your user account and starts `copuppet install`,
  which checks, asks and repairs (run it again any time), lets you choose the terminal, the app or Chatbox, and
  connects Chatbox with its own key. `copuppet doctor` reports what is wrong and how to fix it, and changes nothing
  (#136).
- `copuppet app`: a small window (Microsoft Edge in app mode, nothing to install) to chat with Copilot and let it
  work on a folder you pick. You see each step, answer Copilot's questions and approve every change on a card that
  shows the whole content; everything Copilot may do starts switched off in Settings (#113).
- A backend test suite runs the Edge backend for real against a simulated Copilot page in CI: reply binding,
  resubmits, code blocks and the safety preconditions are now tested on every change, not only live. It found
  that `serve` did not pause when a Copilot challenge was already visible before sending; it now does (#116).
- Copilot's replies can no longer leak data through what renders them: remote images are removed and links lose
  their query string before any app sees the reply (`--keep-reply-links` to keep them). A reply Copilot built from
  a web search counts as untrusted; if the run already holds your private data, it stops. You can label folders
  private or untrusted in `~/.copuppet/config.yaml`; copuppet asks before mixing the two in one task (#121).
- Security fixes from three red teams (one against live Copilot): a malformed request or a hostile Copilot reply
  now always gets a final error instead of a dropped connection that clients would retry; hidden characters and
  terminal escape sequences are shown as `<U+XXXX>` in every approval and in Copilot text shown to you, and are
  refused in memory proposals; diffs show line separators; a `developer` message needs the same OK as a system
  message; new files are written byte for byte as approved; PowerShell approvals show the whole script; and a
  drive no longer offers actions nobody present can approve.
- `copuppet serve` follows OpenAI's contract more closely: unsupported request fields (more than one answer, JSON
  response formats, audio, web search...) are refused with a clear 400 that names the field, every error has
  OpenAI's shape, and `/v1/models/{id}` answers. A client is told to retry (429 with Retry-After) only when
  nothing reached Copilot yet, so a retry never repeats a Copilot turn; everything else is final. Title requests
  from opencode, Chatbox and Copilot for Obsidian are answered locally only when they match the exact recorded
  request, and a second model `copilot-local` answers title requests locally for clients that can route them
  there (#118).
- Approvals are structured: every OK copuppet asks for (writes, edits, scripts, memory, project rules, resume)
  carries an id and the hash of exactly what you were shown, expires after ten minutes, on cancel, when the PC
  slept or when the run ends, and is recorded in the ledger. Each front end states what it can guarantee: scripts
  and memory need a person at a terminal, so the relay stand-in and MCP clients cannot approve them. Writes in
  the output folder now show the whole text, not a preview (#117).
- Code actions, PowerShell: `drive --code powershell` lets Copilot propose short read-only PowerShell scripts over
  the work folder. PowerShell's own parser checks each script against strict rules (literal paths only, no
  recursion, no environment variables, no .NET calls, no remote parameters...); you see a one-line summary and
  approve each script; it runs contained, under your PC's execution policy (never bypassed). `--system-read
  services|processes|eventlog|hotfixes|network` lets scripts read that part of this PC, local only (#97).
- Code actions, Python edits: with `--code python --allow-edits`, Copilot can change several .md or .txt files in
  one script. The script only returns the new texts; you see every diff in one approval, and copuppet writes them
  (with backups) only after your yes. One invalid path, or a file changed meanwhile, and nothing is written (#96).
- Code actions, Python: `drive --code python` lets Copilot run one short script instead of many steps. The script
  only computes: copuppet reads the files Copilot names (through the usual checks, secrets redacted) and hands
  them over; the script cannot open files, run commands or reach the network, and runs in its own contained
  process with time, memory and output limits. Refused scripts say why; two refusals switch it off for the run
  (#95).
- `copuppet serve --allow-tool NAME` (repeatable; `read-only` for read, glob, grep, list): Copilot can ask opencode
  to run those tools, and only those. Calls are checked strictly (this turn's code, a named tool, valid
  arguments); one retry, then a clear error; tool results go back to Copilot as data. `--print-config` with the
  same flags enables the same tools in the opencode agent. Tested live with real Copilot (#66).
- Memory from drives: Copilot may propose up to three short facts with `remember`; at the end of the drive you
  see each one, with the files Copilot read, and only a yes adds it to your Always memory (never over MCP).
  Links, instructions and secrets are refused. Copilot can `recall` a topic you keep under `## On request` in
  MEMORY.md (`### topic`), after your OK (#48).
- Project rules: a drive sends the work folder's own `AGENTS.md` to Copilot as project preferences once you
  approve it in the terminal (the full text is shown, hidden characters made visible). Approval holds until the
  file changes; over MCP it is never sent. Copilot cannot edit that file (#49).
- A long plan no longer stops a drive when it moves to a fresh chat: the notes Copilot wrote (plan and recent
  steps) shrink to fit the opening, oldest steps first, and every plan step stays (#87).
- `copilot_drive` over MCP reports progress after every step (step, action, outcome, Copilot's reason) and honours
  a cancel from the client: the drive stops before its next prompt or action and records `cancelled` (#10).
- `drive --resume LEDGER`: continue a stopped drive from its ledger, in a fresh chat with the goal, plan and steps
  done; no recorded step runs again, a step started but never confirmed is shown as unknown and its change is not
  repeated. The ledger now keeps each step's arguments as the brief shows them (clipped, redacted) and the plan
  (#7).
- Your personal rules (`~/.copuppet/AGENTS.md`) and Always memory (`~/.copuppet/MEMORY.md`) go to Copilot at the
  start of every chat and drive, read fresh each time. Chat commands `/rules`, `/remember TEXT`, `/memory`. Rules
  are wording preferences inside a marked block, after copuppet's own rules and restated after them; a file over
  its budget is refused with the reason, never cut; secrets are redacted with a warning; on a Copilot that keeps
  chats, memory goes out only after your yes for the run. `/remember` refuses secrets and writes safely (#47).

## 0.1.5 (2026-11-30)

Copilot as a local model for opencode, and the design model is now checked by the tests.

- Security and correctness fixes from a red team review, each with a test: serve asks about every system
  message and again whenever the instructions' content changes; a request that waited during a Copilot challenge
  is never sent; long conversations move to a fresh chat with the whole transcript instead of failing; message
  text cannot imitate a turn boundary; the token file is private and rotated only after the port is bound.
  Driver: an edit never writes through a planted link; a private key read page by page is always redacted; every
  edit keeps its own backup; the same change spelled with another path runs once; writing an AGENTS.md-like file
  carries the instruction-file warning.
- `python -m copuppet serve` (experimental): Copilot as a text-only model for opencode on 127.0.0.1, behind a
  token. `--print-config` prints the opencode provider and a `copuppet` agent with tools off. A continued
  conversation sends only the new message to the same Copilot chat; an edited one starts a fresh chat. Titles are
  answered locally. The first time your instruction files would go to Copilot, copuppet shows them and asks once.
  Pacing (6 a minute, 200 a day) and a character budget; a challenge or a stopped session pauses serving until you
  type `clear` at the console. It refuses to start when other users are signed in or the skin has no calibrated
  limits (#65).
- Large tool results keep their start and end, with a note on which lines were left out and how to read them
  (before, everything after the cut-off was dropped) (#71).
- A drive never makes the same change twice, also after a chat switch or a restart (#72).
- Two malformed replies within six steps, or the same action twice in a row, move the work to a fresh chat (#70).
- `docs/model-rules.yaml`: every rule and invariant of the design model has an id and a status; the tests claim the
  rules they check, and CI fails when the code, the tests and the model disagree (#68, #69).
- opencode 2.4.3 measured against a stub provider: compaction, usage, overflow and its extra requests
  (`tools/opencode_probe.py`, docs/evidence) (#74).

## 0.1.4.1 (2026-11-29)

From the first `copuppet setup` on Microsoft 365 Copilot Chat.

- When a highlighted guess is not right, setup shows its other guesses one by one, and then lets you point at the
  element yourself: your next click in the Edge window is caught (nothing opens) and confirmed. Before, the first
  "no" stopped setup.
- The Copilot logo and other branding are no longer offered as "your account".

## 0.1.4 (2026-11-29)

A fresh user gets started on their own, and copuppet is safe by default from Python too.

- `python -m copuppet setup [--url URL]`: a guided skin. An Edge window opens, you sign in if asked, copuppet finds
  the elements itself (seed hints, then accessibility roles), sends one harmless test message, asks you yes or no
  about the temporary-chat switch and your account, stops when unsure, and writes a validated skin as your default
  (#46).
- Python API: `copuppet.ask(...)`, `copuppet.Copilot()` with `ask`, `chat` and `drive`; answers are strings with
  the full reply in `.reply`; an unusable reply raises `copuppet.CopilotError` (#25).
- `ask` (CLI, MCP, Python) takes the safe path: ledger, redaction, binding; an unusable reply exits with the
  reason and no text (#26).
- Account proof (`account_text`) and a host pin: copuppet types only on the Copilot host of the run (#27).
- Copilot surfaces without a temporary chat: `temporary: unavailable` in the skin plus `--allow-kept-chats` (#19).
- Skins: dismiss clicks only inside the matched dialog, no script in selectors, the skin hash in every ledger
  (#28); calibrated limits per account kind and page locale (#29); throttle wording in Dutch, French and German
  plus your own phrases (#30).

## 0.1.3.1 (2026-11-29)

From Microsoft 365 Copilot Chat in use.

- An answer rendered as several blocks is now one reply: every new reply block after your message, joined in page
  order, exact duplicates once (I8 revised). Before, copuppet refused such answers as unbound and stopped (#55).
- The chat says what copuppet can do with files: at the start, and once when a message is about files (`/file` to
  give Copilot a file to read; `drive --allow-edits` to create or change files) (#56).
- Ctrl+C no longer ends the chat with a traceback. On Windows it also stops the browser driver; closing is now best
  effort (the profile lock is always released), and Ctrl+C during an answer drops the browser so the next message
  starts a fresh session.

## 0.1.3 (2026-11-29)

Easy to drive by hand, and Copilot can read and edit your markdown files.

- `python -m copuppet` alone opens a chat in the terminal: type, Copilot answers, through the safe session path
  (memory checks, chat switching, ledger); `/file PATH`, `/new`, `/help`, `/quit`; reply text stripped of control,
  escape and bidirectional characters (#23).
- The skin is found automatically: `--skin`, `COPUPPET_SKIN`, a default set once with
  `python -m copuppet config set skin DIR`, or the only skin under `~/.copuppet/skins/` (#22).
- Every command's help ends with examples (#24).
- Give Copilot a markdown or text file to read: `ask --file notes.md`, or `/file notes.md` in the chat; sent in
  acknowledged parts under the measured prompt size, redacted (#42).
- Let Copilot create or edit markdown and text files: `drive ... --allow-edits`; you approve the diff copuppet
  renders from the result; exact search found exactly once; backup first; no overwrite (#43).
- copuppet's own folder is hidden from Copilot and a work folder containing it is refused; the session brief and
  goal are redacted (#45, #31).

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
