# copuppet model: chat lifecycle, calibration, and driver mode (v4)

v3 (2026-11-29) folds in a second red team, after the first live multi-turn sessions. v2 fixed the first red team.
Every finding is either a rule below or listed under "Build next". Scope: how much a Copilot chat can hold, when to
rotate, and how to reverse roles so Copilot plans while Python executes.

## Principles
- **P1 Python owns all state**, including the plan and step ids. A chat is a disposable worker.
- **P2 Measure, do not assume.** Limits are calibrated (n >= 3, keep the minimum, dated, keyed) or marked as
  uncalibrated conservative defaults.
- **P3 Deterministic decisions.** Rotation, validation and stopping are rules over counted facts.
- **P4 Untrusted both ways.** Replies are untrusted input; everything sent leaves the machine.
- **P5 Fail closed, with a reason.** When a precondition cannot be proven, stop instead of continuing weaker.
- **P6 An incomplete or unbound reply is never usable.** Not for actions, not for canary checks, not returned as an
  answer.

## Backend contract
```
probe()             -> Probe{temporary, signed_in, model_label, display, busy, markers[], url}
new_chat(temporary) -> ChatHandle{chat_id, started_at, temporary, model_label, display}
send(chat, prompt)  -> Reply{text, code_blocks[], complete, bound, prompt_chars_accepted, prompt_lines,
                             type_s, first_token_s, gen_s, markers[], model_label, notes[]}
ask(prompt)         -> new temporary chat + send;   close()
```
- **Display** (`edge.display`): `auto` = headless, then offscreen, then visible. One-way, and **never on a challenge**:
  a challenge or throttle marker stops the run (it is not a display problem). A manual sign-in is only possible in
  `visible`; in headless and offscreen a sign-in that SSO cannot finish is an error naming `--display visible`.
  Live: headless works, including Windows single sign-on.
- **Input**: paste first (verified by read-back), typing as fallback; Shift+Enter between lines when typing.
  Read-back compares normalised text (whitespace, zero-width characters U+200B U+200C removed) AND the line count.
- **Preconditions before every send** (I7, I9, I11): signed in; temporary when asked; model label non-empty and equal
  to the chat's; **not busy**; no challenge marker. Notes from `new_chat` are kept, not reset.
- **Fail closed on state proofs**: temporary chat = toggle `aria-pressed=true`; signed in = account element; model =
  model selector label. An empty label is "unknown", which fails I9.

## Reply binding (new in v3, I10 and I11)
Before submitting, every existing reply node AND every existing user-message node is marked (`data-copuppet-seen`).
- **Submitted** = a new unmarked user-message node appears. Only then is the prompt counted as sent.
- **Resubmit (I10)** only when there is proof that nothing was sent: no new user-message node and no new reply node
  by `start_timeout`. An empty editor alone is not proof (it is also what a successful submit looks like).
- **First token** = busy marker appears, or a new unmarked reply node appears.
- **Bound reply (I11)**: exactly one new reply node, placed after THIS turn's user-message node in document order;
  busy was seen and is now gone (or the scoped `done` marker of that node is visible); its text is stable for
  `settle_seconds`. Otherwise the reply is not bound and P6 applies.
- **Earlier nodes may change** (live): Copilot re-renders an earlier reply as an identical, unmarked copy (matched by
  normalised text, not counted as new) and drops the oldest replies from the DOM as the chat grows (virtualised:
  noted, not a failure, because a vanished node cannot pose as new). Requiring "all marked nodes intact" caused a
  false rotation after every recall check.
- `done` is scoped to the new reply node, never page-global.

## Entities
| Entity | Holds |
|---|---|
| `Session` | backend, skin, Policy, Limits, Ledger, current Chat |
| `Chat` | chat_id, display, model_label, turns by kind, chars, canaries[], state |
| `Turn` | kind (`brief`, `work`, `canary`, `canary-plant`, `rule-probe`), prompt hash and length, Reply, timing |
| `Task` / `Plan` / `Action` / `Observation` / `Policy` | as in v2 (driver mode); step ids are issued by Python |
| `Limits` | keyed by (skin, signed_in, model_label, display, locale); samples[] {n, min, date} |
| `Ledger` | hash-chained JSONL, fsync per entry, in-memory step index, tolerant of a torn last line |

## Chat lifecycle
States: `NEW -> BRIEFING -> ACTIVE -> SUBMITTED -> ACTIVE ...`, side states `AWAITING_CONFIRM`, `PAUSED_HUMAN`
(visible display only), `ROTATING`, terminal `CLOSED`, `FAILED`.
- `BRIEFING`: the brief's acknowledgement is verified (it must echo the turn nonce), not assumed. Prompts never use
  imperative acknowledgement phrases such as "Reply OK." (consumer Copilot turned one into an email draft); they ask
  for a token instead.
- An **incomplete or unbound turn**: rotate, retry once in a new chat; a second failure stops (P6).
- A **failed recall check** taints every work reply since the last passed check (`suspect=true`); the driver must not
  act on a suspect reply.

**Rotation triggers** (first match wins): limit marker; recall failure; turns (all kinds count) near the cap; counted
characters (all kinds) >= recall_chars * 0.5; first-token latency, **per turn kind**, against a measured baseline;
model label changed (stop or recalibrate: Limits belong to a model). A rotation opens a new chat in the same browser;
the hand-over brief comes from the Ledger and Plan and must stay within 25% of the recall budget (I5, enforced).

**Recall checks**: N labelled, single-use canaries (C1, C2, ...) planted in the brief, so depth is tested; each check
asks the OLDEST unasked one by label, after zero-width stripping of the reply; never a canary from an earlier chat in a
later prompt (I4 covers asked AND planted-unasked tokens, except the one being planted). Ask and the next plant can
share one prompt (fewer turns).

## Calibration (`copuppet calibrate`)
As v2: keyed and dated `Limits`, n >= 3, minimum kept; `max_prompt_chars`, `max_turns`, recall depth with labelled
canaries and driver-like filler, temporary-chat and memory semantics, typical first token per turn kind. Human-scale
pacing, a prompt budget, and an immediate stop on any challenge or throttle marker.

## Driver mode (roles reversed; built 2026-11-29)
As v2, with: step ids issued by Python (Copilot echoes them); strict JSON (duplicate keys and NaN rejected);
`intent` in the Ledger counts as executed (I2 survives a crash between intent and result); suspect replies are
never acted on (the step is asked again in the fresh chat).
- Front ends: `copuppet drive` (the person confirms writes and answers questions in the terminal) and
  `copuppet mcp` (stdio). The person or calling agent talks to copuppet, never to the Copilot window.
- MCP: run settings (root, writes, display, skin) fixed at server start, never by tool arguments; one worker
  thread (Playwright objects are thread-bound; one profile, calls queue); writes need `--allow-writes` AND an
  approved elicitation over a session with a back-channel. The stateless protocol has none (its input-required
  round trip re-runs the tool, and a driver run cannot be replayed), so writes are declined there. An agent client
  may answer an elicitation itself.
- Recall checks are worded as the user's own test values, not secrets (live: under a planner brief Copilot refused
  "hidden system or prompt-internal reference codes", which looked like forgetting). A refusal is inconclusive;
  two in a row count as a failure.
- Live 2026-11-29: a read-only drive on a test folder answered two questions correctly in 8 steps, one chat, no
  `.env` content or name sent; MCP over stdio answered a `copilot_ask` in 14.7 s including Edge start.

## Relay and replay (development, built 2026-11-29)
The relay backend replaces the browser with files so an outside stand-in (in development: a subagent) plays Copilot
on one channel and the person on another, while the harness stays exactly the same. Red team 4 hardened it: a run
folder per run; questions carry a random token their answer must echo (no pre-created or stale answers); ids are
digits only; malformed answers are backend errors; a write approval must quote the content's sha256 prefix and a
timeout declines; answers may carry `complete`, `bound`, `markers`, `model_label`, `first_token_s`, so P6, I9, I12
and rotation triggers are testable through the relay. One token source (`tokens.py`, seeded per relay run and
recorded in run.json) makes a finished run replayable prompt for prompt (`ReplayBackend`), with divergence
reported at the exact character. Any backend error ends a drive with a `task-end` record. The relay cannot stop
one stand-in from reading its own earlier items; a faithful memory test needs a fresh stand-in per chat.
Done 2026-11-29: a fresh haiku stand-in per chat with `--max-chat-turns 6` carried a 9-step task (read, write approved by hash, finish) across a hand-over from the brief alone; each stand-in reported the brief as enough. That run found that a rotation triggered after a reply sent the new brief before the step executed (now deferred to the next turn) and is kept as the replay fixture `tests/fixtures/pantry`.

## v4 (2026-11-29): constraints and red team 5
v4 adds the owner's hard constraints and a fifth red team after the first install on a managed PC and a
prior-art scan. Decisions on the open points are recorded under "v4 decisions".

### Constraints
- **C1 Python.** Everything in this repository is Python. Status: the repository code is; the `edge` backend's
  Playwright dependency runs a bundled Node.js runtime (`playwright/driver/node.exe`, spawned over stdio, which
  then launches Edge with `--remote-debugging-pipe`); pyyaml, greenlet and pydantic-core are compiled extension
  modules in ordinary wheels.
- **C2 User space.** pip `--user` or pipx, no admin, no services, no system-wide installs.
- **C3 A normal user, through the UI.** No API, no Microsoft Graph, no tenant setup, no internal endpoints. Amended 2026-11-30: the UI may be
  exposed as a local API to clients the person starts (provider mode), never through Copilot's internal endpoints.
- **C5 A fresh user, default settings** (added the same day). A non-technical person must be able to run
  everything in default settings: first run creates what it needs with safe defaults and plain explanations; no
  YAML editing or flags for the common path; optional tools are never required.
- **C4 Public engine, private skins.** Selectors live outside the repository. A skin can click (sign-in, dismiss)
  and mute notices, so it is trusted configuration: run only skins you wrote or reviewed.

### Red team 5 findings (verified in code)
1. C1 was stated as "primarily Python"; the Node.js runtime was not mentioned (now above).
2. **The `ask` path bypassed the model**: runner, CLI and MCP called `backend.ask` directly, without Session,
   Ledger (I3), redaction or the bytes-out budget (P4), and returned text from incomplete or unbound replies (P6).
3. **`signed_in` is a presence check**, not an account proof: a badge shown by any work account passes.
4. **I7 against surfaces without a temporary chat**: sessions hard-code `temporary=True`; the model had no rule for
   what replaces the privacy property (history kept, memory across chats, canary reuse under I4).
5. The README both said the edge backend cannot run when remote debugging is disabled and that it does not matter.
   Fact: a refused debugging port does not affect the pipe launch; a policy can still block the pipe or node.exe.
6. The Limits key in code (skin, model, display) is narrower than the model's (skin, signed_in, model, display,
   locale): a work and a consumer account on one skin name would share limits.
7. Throttle detection by notice text is English only; other UI languages depend on a skin `challenge_marker`.
8. "Each invariant a test on the fake backend" was overstated: I8, I10 and I11 live in DOM code and are verified
   live only (one day, one account).
9. The profile lock is a PID file with a read-then-write race; acceptable for one CLI, not for a daemon.
10. The task goal in the brief is not redacted.

### Guards for the proposed additions
- **Python API facade**: every call goes through Session and Ledger; unusable replies raise; results are typed and
  marked untrusted; run settings are fixed at construction.
- **`copuppet chat` REPL**: control characters stripped from replies; rotations and suspect marks shown; REPL input
  never changes policy.
- **Browser daemon with thin adapters**: user-started only (no autostart, C2); a per-user named pipe, never a TCP
  port; per-client session, root and write policy fixed at connect; an atomic lock; idle exit.
- **Collecting Copilot-generated files**: a quarantine folder inside the output folder, suffix allowlist, size cap,
  hash in the ledger, never opened or executed, the person confirms; Mark-of-the-Web kept.
- **Quota and limit notices**: recorded, and a limit stops the run (I12); never scheduled around.
- **Surfaces without a temporary chat**: an explicit skin capability plus a per-run flag; the ledger records the
  mode; stricter redaction; optional verified chat deletion.

### Pure-Python alternatives to Playwright (C1)
| Route | Python only | Notes |
|---|---|---|
| CDP over a pipe from Python | yes (stdlib) | Inheritable pipe handles via `subprocess`, NUL-delimited JSON; the same Edge transport that worked on the managed PC; rewrite of the used Playwright surface (locators, waits, input, evaluate), about the size of `edge.py` |
| CDP over a port | yes | Refused on the managed PC; a localhost port exposes the signed-in browser to every local process |
| UI Automation (pywinauto) | Python + compiled pywin32/comtypes | No headless, takes focus, no DOM marks: I8/I10/I11 need a new binding proof |
| Selenium / WebDriver | no | Needs msedgedriver.exe matched to Edge: worse on C1 and C2 |
| Extension + native messaging | no | JavaScript; extension installs are policy-controlled |
| WebView2 via pythonnet | compiled .NET bridge | Separate profile, no headless |

### v4 decisions (2026-11-29, decide loop)
1. **C1**: Playwright stays for now, its Node.js runtime documented as a temporary exception; a pure-Python
   CDP-over-pipe backend is a milestone and becomes the default once it passes the same tests.
2. **Fallback**: node.exe blocked: the pure-Python pipe backend; the pipe itself blocked: un-park winapp.
3. **Account proof**: the presence check plus optional expected account or tenant text (private skin only; the
   ledger records match yes/no, never the text) plus a host pin for where copuppet may type.
4. **ask** goes through Session, Ledger, redaction and the bytes-out budget, always.
5. **Unusable replies** (incomplete, unbound) raise with the reason in the API, CLI and MCP; no text is returned;
   the raw text only in the ledger with keep_text (P6).
6. **Surfaces without a temporary chat**: skin capability `temporary: required | unavailable` plus an explicit
   per-run flag accepting kept chats; fail closed by default; the ledger records the mode; verified deletion later.
7. **Browser daemon**: deferred until two clients must share one browser (guards above).
8. **Generated files**: text formats and macro-free documents (docx, xlsx, pptx, pdf) into a quarantine folder in
   the output folder, Mark-of-the-Web kept, size cap, hash in the ledger, never opened or executed, each
   collection confirmed; macro-enabled formats refused.
9. **Limits key**: adds account kind and locale, as the model specifies.
10. **Skin trust**: schema limits (dismiss clicks only inside the matched dialog, sign-in click at most once, no
    script in any field, muting never hides a challenge) and the skin's hash in the ledger for every run.
11. **Human use** (operator, same day): copuppet must be easy to drive by hand: a default skin found
    automatically, `python -m copuppet` alone opens a chat, examples in every help text, and a Python facade
    (`copuppet.ask`, `copuppet.chat`, `copuppet.drive`) on the safe path.

## Coding profile (draft, red team 6, 2026-11-29)
Goal: a light, slower coding harness (in the spirit of Claude Code or opencode) where Copilot plans and Python
edits and runs, under the same rule as everything else: capable by policy, secure by default; every capability is
switched on by the person, never by Copilot.

**Tiers.** 0 read and 1 write text exist. Proposed: **2 edit code** in a git working tree, every change one commit
on a task branch, approved by the person; **3 run** named commands the person declares in a run profile.

**Prior art adopted.** aider (Apache-2.0): edits as exact SEARCH/REPLACE blocks rather than unified diffs, because
weaker models get diffs wrong, and an auto-commit per change with undo. SWE-agent (MIT): small purpose-built
actions, and an edit that breaks the syntax is refused with the reason. Codex CLI (Apache-2.0): approval and
sandbox modes; reference for running commands in a restricted sandbox on Windows. gantry (no license, ideas only):
snapshots before writes, duplicate-action skipping after a resend, chat switch with a summary on the length limit.

**Red team 6 findings** (verified items were run locally with git 2.56 and Python 3.14):
1. **Tier 2 followed by tier 3 is code execution chosen by Copilot.** A patch to an imported module, `conftest.py`,
   `pyproject.toml` (pytest `addopts`), a `.pth` or `sitecustomize.py`, then `run test`, executes it as the person.
   Verified: one planted `pytest.py` in the repo ran instead of pytest under `python -m pytest`; `python -P` ran the
   real one.
2. **Exfiltration through run output.** A test prints secrets the user can read; redaction misses encoded forms
   (hex-wrapped, reversed); only the bytes-out budget bounds it.
3. **Git runs repo code**: in-tree hook managers (pre-commit, husky via `core.hooksPath`) run on copuppet's own
   commits, so "tier 2 executes nothing" is false unless copuppet disables hooks.
4. **A hunk lands elsewhere.** Verified: a unified-diff hunk meant for `a()` changed `c()` ("succeeded at 11, offset
   9 lines") and git reported a clean apply; the hunk heading is attacker text. `.gitattributes` can hide a file's
   diff as binary.
5. **Persistent and config files in the tree** (`conftest.py`, CI workflows, `.gitattributes`, `pyproject.toml`,
   `.pth`, `sitecustomize.py`, pre-commit and editor configs, agent instruction files) are reachable today; a
   rename can move a file onto one of them.
6. **Argument injection**: on Windows a `.bat`/`.cmd` target with `shell=False` still runs injected commands
   (BatBadBut, verified by the red team); options such as `-p`, `-c`, `--rootdir`, `--config`, `--index-url`, `-r`
   or an `@argsfile` redirect a declared command.
7. **Executable resolution**: a planted `ruff.exe` in the working folder can win the lookup unless
   `NoDefaultCurrentDirectoryInExePath` is set and paths are resolved absolutely outside the root.
8. **Patch paths**: git refuses `a/../x` and `.git/`, but turns a drive-letter target into a relative path inside the
   tree; modes, symlinks, binary and submodule entries need explicit refusal.
9. **Timeouts** kill only the direct child; grandchildren survive without a job object.
10. **Branch tricks**: a branch switch mid-run, a hostile ref name, free git arguments (`--no-index`, `--output`).
11. **Supply chain**: a declared `pip install` plus a patched requirements file is remote code.
12. **Approval fatigue**.

**Trust boundary.** Tier 3 runs repository code as the person. In user space without a sandbox copuppet cannot
guarantee the confidentiality of anything that user can read, integrity outside the worktree (Run keys, Startup
folder, user site-packages, global git config), or the absence of network. "Reversible via git" covers tier 2
only. Feasible in pure Python: a job object via ctypes (kill on close, process, memory and time caps), an
allowlisted environment, a separate worktree; a low-integrity token is possible but heavy and blocks writes, not
reads; no-network needs admin or a brittle AppContainer.

**Decisions (decide loop, 2026-11-29).**
1. **Tier 3 is allowed in 0.x**; with tier 3 on there is no auto-approve, and every edit is approved before
   anything runs.
2. **Auto-approve** only in tier-2-only runs, per path pattern the person configures, with a built-in never-list
   that configuration cannot widen: build, test and run configuration (`conftest.py`, `pyproject.toml`,
   `setup.py`, `setup.cfg`, `tox.ini`, `noxfile.py`), `*.pth`, `sitecustomize.py`, `usercustomize.py`, CI
   workflows, hook configs, `.gitattributes`, agent instruction files, copuppet's run profile, skin and config.
3. **Edit engine**: exact search/replace (exactly one match, else refused with the reason) plus `create_file`; a
   syntax gate before approval; no binary files, modes, symlinks or submodules.
4. **What is approved**: the diff Python renders from the applied result, with control and bidirectional
   characters made visible; never Copilot's own edit text.
5. **Where**: a dedicated git worktree on a Python-issued branch `copuppet/<slug>`; HEAD checked against the
   ledger before each commit; one commit per approved edit; `undo` reverts the last; no amend, rebase or push.
6. **Hooks**: copuppet's git calls run with hooks disabled and without external diff, textconv, fsmonitor, pager
   or signing; the person's hooks run when they merge or push the branch themselves.
7. **Run arguments**: named commands from a run profile outside the work folder (hashed in the ledger), resolved
   to absolute paths outside the root, never `.bat` or `.cmd` targets, Python tools run with `-P`, and only typed
   argument slots (a test node id by pattern, a path through `Policy.resolve`) after `--`.
8. **Run output to Copilot**: the exit code plus the failing-test summary by default; a profile may opt a command
   into clipped output under a small budget; everything redacted.
9. **Containment**: an allowlisted environment (no tokens or secrets) and a Windows job object via ctypes (kill on
   close, process, memory and CPU-time caps). Writes outside the worktree and network access remain outside the
   boundary, stated plainly to the person when tier 3 is switched on.
10. **Package installs** only from a hash-pinned lockfile kept outside the work folder (`pip --require-hashes`, no
    index override); no other install command may be declared.

## Rules and memory (red team 7 and decisions, 2026-11-29; AGENTS.md adopted)
Personal rules and memory that every Copilot chat starts with, within C1-C5, following the AGENTS.md open format
(agentsmd/agents.md, MIT; supported by Codex, Cursor, opencode, Aider, Gemini CLI, VS Code and others): plain
Markdown, no required fields; the nearest AGENTS.md in the directory tree wins; explicit chat prompts override.

**Files.** `~/.copuppet/AGENTS.md` (the person's rules, global, as Codex does with `~/.codex/AGENTS.md`), the work
folder's own `AGENTS.md` (project rules; root of the work folder in v1, nested files later), and
`~/.copuppet/MEMORY.md` (`## Always`, sent at every chat start; `## On request`, read through `recall`; the
AGENTS.md format has no memory part). First run creates the personal files with plain explanations only (in
comments, stripped before sending); the defaults live in code (answer in the language the person writes in), so
upgrades never collide with edited files (C5). Chat commands `/rules` (opens the personal AGENTS.md in Notepad,
reports size and hash afterwards), `/remember <text>`, `/memory`. neurokeeper may maintain the files; it is never
required.

**Precedence.** copuppet's protocol (enforced in Python whatever the text says), then the person's chat message,
then the project AGENTS.md, then the personal AGENTS.md, as the format specifies (nearest wins).

**Deviations from the format, on purpose.** (1) copuppet never runs commands found in an AGENTS.md (the format
expects agents to run listed tests); tier 3 runs only commands the person declares in a run profile outside the
work folder, so a cloned repository cannot choose what runs. (2) The AGENTS.md that copuppet reads cannot be
edited by Copilot (replace_in_file and create_file refuse it), so Copilot cannot rewrite its own future rules.

**Red team 7, verified:** `.copuppet/` was readable and listed by driver actions (only edits were refused), and
the session brief was sent unredacted. Both are fixed regardless of the decisions below.

**Decisions.**
1. **Project rules** (the work folder's `AGENTS.md`): trust on first use per content hash (full text shown with
   invisible characters visible), sent as fenced DATA preferences, never in the rules slot; asked again on any
   change.
2. **In the brief**: copuppet's protocol first; the AGENTS.md rules as wording preferences that never change the action
   format; Always memory as nonce-fenced DATA facts; the protocol restated after both. An invariant test runs a
   hostile rules file on the fake backend.
3. **remember**: Copilot may propose lines; proposals wait until the end of the run, at most three, linted (no URLs,
   no always/never/ignore commands, no marker or token shapes, clean under redaction), default answer No, shown
   with the files read in that run. The person adds lines with `/remember`.
4. **Budgets**: a share of the I5 brief budget with a floor, checked at load and at `/remember` with a clear
   message; never truncated silently.
5. **Flagged content**: refused at `/remember` with the reason; at load sent redacted with a visible warning. The
   file header says plainly that everything in it goes to Microsoft in every chat.
6. **recall(topic)**: by heading in `## On request` only (no paths or globs); the person confirms the first use of
   each topic per run; per-run cap; redacted, charged, clipped and logged; topic names are not listed unprompted.
7. **Defaults**: in code; the created files hold explanations only.
8. **Surfaces without a temporary chat**: Always memory only with an explicit per-run yes.
9. **File safety**: a lock file plus atomic replace in copuppet; a hash re-check before writing.
10. **Skins for a fresh user (C5 vs C4)**: a guided `copuppet setup` (detects elements by accessibility role and
    name first, then CSS: input and send; a harmless probe for
    reply and busy; the person confirms the two privacy proofs on highlighted elements in the visible window;
    stops when unsure; no click actions in a generated skin) plus public seed hints for consumer Copilot, never
    trusted without the probe and the person's confirmation. C4 is amended only to allow published hints.

## Provider mode (2026-11-30): copuppet as an OpenAI-compatible endpoint for opencode
Goal: opencode (and other OpenAI-compatible clients) uses Copilot through copuppet as its model. This reverses the
driver-mode split: **the client executes tools** (shell, edits) under its own permissions; copuppet's job is to be
a trustworthy local endpoint whose model is Copilot through its UI (C3), within C1, C2 and C5.

**Prior art** (GitHub pass and READMEs, 2026-11-30):

| Project | What it does | Learned |
|---|---|---|
| sums001/Windows-Copilot-API (Python, MIT) | copilot.com as a local OpenAI server; Playwright only for sign-in, then copilot.com's internal SignalR protocol | API shape (`/v1`, `conversation_id` threads, a session pool, rate limits); its transport is ruled out by C3 |
| ericc-ch/copilot-api (TS, MIT) | GitHub Copilot as OpenAI and Anthropic API | server shape, streaming; warns that automated use can trigger abuse detection; rate limit and wait options |
| Oct4Pie/toolbridge (TS, MIT) | tool calling for models without it, by prompt (XML), with a tolerant parser | re-inject the tool definitions in long conversations; parse streamed fragments; pass-through switch |
| BinaryBeastMaster/chat-relay (AGPL) | Cline/RooCode to web chat UIs via an OpenAI server and a browser extension over WebSocket | the relay split (server, browser side); ideas only (license) |
| syntaxsurge/chatgpt_web_automator (MIT) | one browser for many clients behind a lock; no streaming | the queue; a counter-example for internal endpoints |
| opencode docs and the owner's config | custom provider: `npm: @ai-sdk/openai-compatible`, `options.baseURL: http://127.0.0.1:PORT/v1`; per-model capabilities, tools can be off | a tools-off model is a safe first rung; streaming is expected (`chunkTimeout`) |

**Design draft.**
- `copuppet serve`: `POST /v1/chat/completions` (streaming and non-streaming), `GET /v1/models`; standard-library
  HTTP server, one worker owning the browser (calls queue), started by the person, never a service (C2).
- **Local trust**: bind 127.0.0.1 only; a random bearer token created on first run in `~/.copuppet` and required
  on every request; requests with a browser `Origin` or a non-local `Host` are refused (DNS rebinding, a web page
  calling the port); the printed opencode snippet reads the token from an environment variable.
- **Stateless to stateful**: a conversation is keyed by the hash of its system prompt and first user message; a
  request whose messages extend the stored transcript sends only the new tail into the same session; anything else
  starts a fresh session with the history fed as data (Session.feed).
- **Two rungs for tools**: (1) tools off: Copilot answers as text, opencode only chats and plans; (2) tools
  emulated: the request's tool schemas become a strict contract (nonce, exactly one JSON block, known names and
  arguments, parsed by the protocol gate), returned as OpenAI `tool_calls`; `tool` results go back as fenced DATA;
  tool definitions are re-sent after every chat switch (toolbridge's lesson).
- **Honest replies**: an unusable reply (incomplete, unbound) returns an HTTP error with the reason, never partial
  text (P6); a challenge or throttle notice returns 429 and stops (I12); streaming emits the complete, bound reply
  as chunks only after it is complete.
- **Size**: opencode's system prompt and tool schemas are large; the first chat gets them in parts within
  `max_prompt_chars`; a request that cannot fit is refused with the reason.
- **Pacing**: human-scale gaps between turns and a per-minute cap, because an agent loop sends many turns.

**Red team 8 (verified items run locally):** the protocol gate proves form, not intent: once the client executes
tools, a file it reads can steer Copilot into a harmful shell call; the AI SDK retries 429 and 5xx, so a throttle
answer gets retried; Python's http.server allows a second process to bind the same loopback port by default
(allow_reuse_address) and is single-threaded without timeouts (one slow request blocks all, a 200 MB body is read
into memory); it passes forged Host and Origin headers through; `localhost` resolves to ::1 first on Windows; an
environment-variable token is inherited by the client's shell tool; a silent 30-60 s turn trips the client's chunk
timeout; conversation keys from the opening alone collide and break on compaction.

**Decisions (decide loop, 2026-11-30).**
1. **Rung 1 ships first**: text only (the opencode model has tools off); rung 2 (tool calls) follows.
2. **Tools**: nothing is emitted unless named at start (`--allow-tool NAME`), also on a managed PC; the opted-in
   tools are printed and logged; the gate's limits (form, not intent) are stated plainly.
3. **Token**: a random token in a file under `~/.copuppet`, rotated at every start, read by opencode through file
   substitution (never an environment variable); live check of `{file:}` on opencode 2.4.3 before relying on it.
4. **Conversation identity**: a hash chain over the whole normalised transcript, exact prefix match; issued tool-call
   ids verified; anything else is a fresh session; in memory only.
5. **Throttle and challenge**: a latch plus a non-retryable 403 until the person clears it at the console (I12).
6. **Streaming**: empty-delta heartbeats while Copilot types; errors as in-stream events; a client abort rotates the
   session.
7. **Pacing**: 6 turns per minute and 200 per day by default, configurable; a cap hit is a clear non-retryable error.
8. **Egress**: budgets per conversation and per day, feeds charged; tool-call arguments with redaction markers are
   refused; temporary chats required; a first-run statement of what leaves the machine.
9. **Hosts**: bind the literal 127.0.0.1 with exclusive address use; Host must equal `127.0.0.1:PORT`; any Origin
   refused; no CORS or OPTIONS; threading server with socket timeouts, a connection cap and Content-Length limits;
   refuse to start when other users' interactive sessions are active.
10. **Packaging**: core command `copuppet serve` (standard library only), off until started, marked experimental.
    **C3 amended**: Copilot is still driven only through its UI; that UI may be exposed as a local API to clients the
    person starts.

## Invariants (each a test on the fake backend)
I1 execute only when complete, bound, nonce match, exactly one code block. I2 at most once per step, keyed on intent.
I3 prompt logged before send. I4 no canary token from an earlier chat or an asked one in a later prompt. I5 brief
<= 25% of the recall budget, enforced. I6 paths inside the root. I7 temporary and signed in before each send.
I8 the reply is every new reply node after this turn's own user message, joined in page order (identity marks, not
counts; revised 2026-11-29 after Microsoft 365 Copilot rendered one answer as two blocks). I9 model label non-empty and unchanged.
**I10** resubmit only with proof of no new user message. **I11** a reply is bound only as defined above.
**I12** a challenge marker stops the run; no display fallback, no retry.

## Verified live (2026-11-29)
Temporary chat is an `aria-pressed` toggle; Shift+Enter newline; zero-width characters at line ends; the editor
re-renders after a chat switch (keystrokes within ~1-2 s lost; a marked node stable for 1 s is ready); code blocks
are a "Code Preview" component with a "Code editor" textbox (read with inner_text); reply counts flicker while a
placeholder is swapped (identity marks needed); earlier replies are re-rendered or virtualised away as the chat grows;
user messages are `data-testid=chatQuestion` nodes; headless with SSO works; a plain turn ~4.6 s, a turn with a merged
recall check ~9 s (two-prompt checks were ~15 s); "Reply OK." triggered an email draft (briefs now ask for a token).

## Build next (red team 2, in order; items 1-5 built 2026-11-29)
1. Reply binding I10, I11: mark user messages too; precondition "not busy"; scoped `done`; busy seen then gone;
   marked-node check at the end; read-back line count.
2. Session: incomplete or unbound means rotate and retry once, else stop; suspect taint after a failed recall;
   I4 over all planted tokens; I5 enforced; latency baseline per turn kind; I9 fails closed on empty labels.
3. Display fallback: no fallback on challenge (I12); headless sign-in error names `--display visible`; keep
   `new_chat` notes.
4. Ledger: in-memory step index, intent counts as executed, fsync, torn-tail tolerance.
5. Protocol: reject duplicate keys and NaN; Python-issued step ids; acknowledgements by token, not "Reply OK.".
6. Calibration, driver mode and MCP: built. First calibration sample (2026-11-29, headless, model label "Auto", 45
   prompts, no throttle): prompts up to ~32,000 characters accepted intact (the largest probe); a turn-1 code still
   recalled after 36 turns / ~89,000 characters (budget reached before any failure). Both are lower bounds; the
   defaults (8,000 / 20,000) stay until 3 samples exist. Method 2 (three runs, identical): prompt cap between 127,960 (answered) and 135,885 (never submitted); recall >= 378,000 characters / 21 turns. Adopted live: max_prompt_chars 115,164 (90%), recall_chars 377,998 (rotation at half).
   The first-token median (0.03 s) only shows that the busy marker appears at once; it is not a latency measure.

## Open (not verified)
Whether reply images auto-load; consumer memory across temporary chats; current per-message and turn limits; long
code blocks virtualised; the user-message node selector (to discover).
