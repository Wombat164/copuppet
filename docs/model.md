# copuppet model (v5, 2026-12-03)

v5 (2026-12-03) adds the seam map and contracts, after red team 19 and a second prior-art pass. The map covers
every seam and its single source of truth, and wins over older sections where they disagree. v4 (2026-11-29)
covered constraints and red team 5, v3 the first live multi-turn sessions, and v2 the first red team. The dated
sections after the map are the decision record. Every finding is a rule in docs/model-rules.yaml, and the work
that closes it is in docs/roadmap.md. Scope: what copuppet guarantees at each seam between Copilot, the person,
the folder and the processes it starts.

## Principles
- **P1 Python owns all state**, including the plan and step ids. A chat is a disposable worker.
- **P2 Measure, do not assume.** Limits are calibrated (n >= 3, keep the minimum, dated, keyed) or marked as
  uncalibrated conservative defaults. Amended (operator, 2026-12-03, CM-99): from the first sample on, limits are
  used provisionally (the minimum minus 10%, marked provisional), and calibration takes one run per day, so it
  never spends a day's Copilot allowance.
- **P3 Deterministic decisions.** Rotation, validation and stopping are rules over counted facts.
- **P4 Untrusted both ways.** Replies are untrusted input; everything sent leaves the machine.
- **P5 Fail closed, with a reason.** When a precondition cannot be proven, stop instead of continuing weaker.
- **P6 An incomplete or unbound reply is never usable.** Not for actions, not for canary checks, not returned as an
  answer.

## Seam map and contracts (v5, 2026-12-03)
This section is the current map. It supersedes the four-line diagram in "Seams (2026-11-30)", which named only the
role and knowledge seams. The dated sections below stay as the record of how each part was decided. Where an older
section and this map disagree, this map wins.

A seam is a place where the code on one side cannot trust the code on the other. Each seam has:
- a contract with one source of truth;
- rules in the register, tagged `seam:`;
- a conformance test.

Red team 19 found the planner channel, the worker and the skill folder working as seams without being named as
seams. That is why their gaps were missed.

    person ──[H approvals]──┐                          ┌──[W worker]── contained process (parsers, builders)
    front ends ─[M model, A agent: /v1, MCP, terminal, app, ACP]──> CORE <──[K skills]── skill folders
    Copilot web UI ─[B backend + skin]──> CORE ──[P planner channel + action contract]──> Copilot as planner
    work folder ──[F folder: Policy]──> CORE ──[D produced files]──> disk ──> Office (Mark-of-the-Web)
    knowledge stores ─[N knowledge]──> CORE ──[L ledger]──> runs/ (hash chain, anchor)
    todo and decision registers <──[R work registers]── CORE (triage and decide loops)

| Seam | Sides | What crosses, and its single source of truth | Rules | Conformance | Open gaps |
|---|---|---|---|---|---|
| B backend + skin | Copilot's page / Backend | probe, new_chat, send, Reply (Backend contract above); skin markers | I7 to I12, CM-59 | backend suite (fake, relay, real Edge on a fixture) | #32 own CDP backend |
| P planner channel | core / Copilot as planner | the brief, the contract text, one copuppet block, one RESULT data frame; one JSON action block back (nonce, step_id) | I1, I2, CM-7, CM-16, CM-88 | protocol and driver tests | none since #170 |
| P action contract | catalog / dispatcher | `actions.CATALOG`: arguments, effect, switch; refusals | CM-76, CM-89 | catalog and refusal tests | CM-89: bare types, two typing systems, refusals without next steps (#171) |
| H approvals | core / the person through a front end | approval: id, kind, capability, paths, rendered text, sha256, expiry; front-end guarantees; `approvals.KINDS` | CM-61, CM-80, CM-92 | broker tests, browser card test | CM-92 open: approval fatigue (#173) |
| F folder | core / the work folder | `Policy.resolve`, `resolve_document`, output folder, labels from `config.yaml` | I6, CM-69 | path and label tests | none since #170 |
| W worker | core / contained process | one job JSON on stdin (op, fmt, base64 bytes, options), one result JSON on stdout; manifest-checked modules | CM-78, CM-79 | worker and guard tests | CM-78: no OS boundary for native code (#172) |
| K skills | core / skill folders | SKILL.md (frontmatter, parts), `MANIFEST.json`, offered set | CM-73 to CM-77, CM-90 | loader, lint, manifest tests | CM-90: not portable to the Agent Skills format; requires is per skill, not per part (#151) |
| D produced files | core / disk and Office | content JSON (format schema), built bytes, read-back inventory and text, card sha256, Zone.Identifier | CM-83, CM-84, CM-85 | write tests | editing a person's file with a backup; Office (#151) |
| M model, A agent | core ports / wire adapters | ModelService, AgentRun (`ports.py`); /v1 field table; MCP tools | CM-60, CM-62 to CM-65, CM-67 | port import test, client fixtures, openai-python in CI | #125, #127, #120 |
| N knowledge | core / knowledge stores | read port over the folder adapter; other stores as MCP tools | CM-53, CM-66 | (planned) | #119 |
| R work registers | core loops / the person's registers in the folder | todo and decision registers (Markdown with YAML ids, one schema); proposals with citations; the `decision` approval | CM-93 to CM-95, H-12 | (planned) | #175 decide loop, #176 triage loop |
| L ledger | core / runs folder | hash-chained JSONL records | CM-70, CM-91 | ledger tests, `runs verify` | CM-70 schema (#122), CM-91 anchor (#88) |

**Contract principles** (from red team 19 and prior art 2):
1. **One source of truth per contract.** Render the prompt text from the same data the check uses:
   - the action signatures from the action schema (CM-89);
   - the document format from the format schema (done in S4);
   - the skill index from what is actually offered (CM-90).
2. **Each side validates what it receives.** Validation failures are refusals with a reason and a next step. They
   never end the run. A failure inside copuppet's own seam (worker output, read-back) is a copuppet bug: nothing is
   written, and the ledger records it.
3. **Copuppet's voice and third-party text never share a frame.**
   - Data frames carry only observations.
   - Guidance has its own block.
   - Every header copuppet uses is defused in third-party text (CM-88, CM-81).
4. **What the person approves is checked against what is executed, not against what a reader managed to show.** A
   read-back that stops early or differs from the content is a build error (CM-84).
5. **Use the external standard where one exists, and put our extensions in their own namespace:**
   - JSON Schema for arguments and content;
   - the Agent Skills format;
   - MCP tool annotations;
   - OpenAI `/v1` and ACP;
   - OpenTelemetry GenAI field names.
6. **A seam's safety tests are never skipped** (decision 5, 2026-11-30). A capability an adapter lacks means the
   action is not offered.

**Red team 19 and prior art 2 (2026-12-03; the full record is private).**
- **Red team 19** covered the document work S0 to S4, the skills, and the action protocol. Summary:
  - a card's preview could miss content a reader did not reach;
  - text from a document's structure skipped the neutraliser;
  - labels depended on the spelling of a path;
  - the write card showed link hosts but not full targets;
  - malformed content could end a run;
  - guides sat inside the data frame;
  - the worker's guards stop Python-level code only.

  #170 fixed all of them before S4 merged, except the OS boundary (#172, a gap on CM-78). CM-69, CM-81 and the new
  CM-88 are enforced again.
- **Prior art 2** asked whether copuppet reinvents the wheel. The answer is no for the core: no other tool drives a
  consumer chat UI behind cards bound to exact bytes, and the pieces match the literature. Borrowed:
  - the Agent Skills format (CM-90);
  - MCP's `inputSchema` and tool annotations (CM-89);
  - Dangerzone's posture that the parser is compromised (CM-78);
  - Codex's split of sandbox and approval policy (CM-92);
  - an external anchor for the ledger (CM-91);
  - the pattern names of Beurer-Kellner et al. 2025 (plan-then-execute, action-selector, context minimisation),
    which describe copuppet's driver as it is;
  - CaMeL/FIDES per-value labels and Meta's Rule of Two as the research path beyond per-session taint (#174).

  Kept as ours: the block format for documents and its small validator, which gets tested against the official
  JSON-Schema-Test-Suite (#171). Pandoc's AST is the vocabulary to follow but too heavy and too loose as a
  dependency.

- **CM-88** (enforced): Copuppet's own text (the brief, guides, corrections after a format error or a skipped step) reaches Copilot only outside the RESULT data frame, in the brief or a copuppet block bound to the turn's nonce; a data frame carries observations only; copuppet's block and guide headers are defused in document text.
- **CM-89** (planned): Each action's arguments have one JSON Schema checked by the one validator copuppet ships; the signature line is rendered from it; each action has a description and MCP-style hints derived from its effect, published by copuppet's MCP server; every refusal names a next step.
- **CM-90** (partial): A skill folder follows the Agent Skills format; copuppet's keys live under metadata; a standard SKILL.md loads unchanged; requires is declared per part; scripts and allowed-tools are ignored with a notice and never run.
- **CM-91** (planned): The ledger's chain head is anchored outside copuppet's folder at the end of each run and verified by runs verify; record fields use the OpenTelemetry GenAI names where they exist.
- **CM-92** (open): Which actions, if any, are approved by policy without a card. Options: none; reads already allowed in this task; a per-run policy in config.yaml, sending text always carded.

## Work loops: triage, todos and decisions (2026-12-03, #175, #176)
Goal: copuppet runs the person's backlog loops the way it runs a drive. Python keeps the state and the order (P1),
Copilot reads and proposes (P4), and the person decides. Each step goes through a seam that already exists:
- mail through #158;
- documents and attachments through the worker;
- registers through the folder and knowledge ports;
- every change through the approvals broker.

**Prior art.**
- The maintainer's own deterministic decide and triage scripts, used daily: a gate extracts and orders the decisions,
  the model researches, the person answers one question at a time.
- Architecture decision records (MADR).
- Inbox triage in GTD style: act, defer, delegate, drop.
- RAPID-style roles: the model recommends and gives input; only the person decides.

**Design.**
- **Registers (CM-93).**
  - Plain files in the folder are the single source of truth. Nothing is deleted.
  - A stale item is superseded with a reason and a successor, so its history stays readable.
- **Triage (CM-94).**
  - One proposal per item:
    - add context to an existing todo;
    - a new todo with a class;
    - supersede a stale one;
    - no action.
  - Every proposal cites the passages it came from.
  - One card per run, accepted line by line.
  - Mail plus a private register plus a write is all three legs of the Rule of Two, so the card is never skipped
    (CM-92 does not apply to register writes).
- **Decide loop (CM-95).**
  - Order by dependency, the keystone decision first. Precedents are proposed, not asked.
  - A fact to establish is never offered as multiple choice.
  - Every question goes back to the source of truth for its context and relevance.
  - Every question offers several options and a recommended path, with the strongest counter-argument.
  - Copilot never records a decision. After each answer, copuppet recomputes the graph and flags neighbouring
    decisions for a recheck.

**Risks.**
- Injected mail text steering a proposal. Mitigations:
  - the text is neutralised;
  - proposals need resolving citations;
  - the card shows the exact change.
- Approval fatigue from many small lines. Mitigation: one card per run, accepted per line. H-12 measures whether the
  loop pays off.
- A wrong supersede. Mitigation: it is a status with a reason, never a deletion, and reversible.

- **CM-93** (planned): Todos and decisions live in plain registers in the work folder with one schema; entries are never deleted (done, superseded with reason and successor, needs-establishing); every entry keeps its sources; every change is an approved card.
- **CM-94** (planned): Triage proposes one outcome per item with resolving citations; one card per run shows each register change and its source; the person accepts, edits or rejects per line.
- **CM-95** (planned): The decide loop orders decisions by dependency, proposes precedents, types each item, brings cited context, relevance, 2 to 4 options and a recommended path with its counter-argument; only a trusted person's decision approval records an answer; the graph is recomputed after each one.
- **H-12** (open): at least 60% of loop proposals are accepted without edits in live runs.

## Calibration that spares the daily allowance (2026-12-03, CM-99)
Measured on a managed PC (2026-12-02): three full calibration runs on one day used Copilot's daily chat limit.
A run used to send about 30 prompts and 1.3 million characters:
- prompt probes of 32k, 64k, 128k and 256k characters, then bisection;
- recall fillers of 25k characters until about 378k characters were filled.

Now:
- The longest-prompt measure confirms earlier bounds with two prompts, one under and one over.
- Recall fillers are 80% of the prompt cap, so about four turns instead of twenty.
- Recall stops once it passes 200,000 characters (RECALL_TARGET). That is more than any session uses, because
  rotation happens at half of the recall budget.
- One run per day is the default (`calibrate --more` runs up to three now).
- Limits are provisional from the first sample on, so serve starts after one run. serve offers one more sample a
  day until three exist, and doctor and calibrate say "provisional".

- **CM-99** (enforced): Calibration takes one run per day unless the person asks for more. Limits are used from the
  first sample on as provisional (the minimum minus 10%, recorded as provisional in the ledger) and adopted at
  three samples. A run confirms earlier prompt bounds with two prompts, sizes recall fillers at 80% of the prompt
  cap, and stops recall once it passes RECALL_TARGET.

## Undo (2026-12-03, #155, CM-101)
- Each change appends `change-made` to the run's ledger: file, edited or created, backup, sha256 after the change.
- `copuppet undo LEDGER [--step ID]` and the app's "Undo this task" plan the reverse and show it whole on one card:
  the text that changes back for each edit, each created file to remove, and each skipped file with the reason.
  Undoing takes one approval.
- Each file is checked again right before it is touched. Edited files go back to the oldest backup of the task by
  atomic replace. Created files are moved to `~/.copuppet/backups/undone/`, never deleted.
- Files changed since, gone, or reached through a link are skipped. Tasks from before 0.1.8 have no journal.

- **CM-101** (enforced): Every change is journalled in the ledger. Undo shows everything that changes back, asks
  once, re-checks each file right before it is touched, restores by atomic replace, moves created files away
  instead of deleting them, and skips files changed since.
## Updates (2026-12-03, #153, CM-100)
Red team 18 (RT18-5 to RT18-7) shaped this.
- **The check only tells.** It runs at most once a day, at an interactive start (and in doctor), with a generic
  agent, a 4-second timeout and silent failure. `update_check: false` in config.yaml turns it off. It never
  installs anything.
- **`copuppet update`:**
  1. Shows from, to, the wheel's file name, size and sha256 (PyPI's digest), and asks.
  2. Copies config, limits, the setup record and the serve keys to `~/.copuppet/backups`.
  3. Installs exactly that wheel with pip `--require-hashes --no-deps`, then the dependencies of the new version.
     install.ps1 installs go through uv, pinned to the version.
  4. Tests itself in a fresh process: the version must be the new one, and doctor must not be worse than before.
  5. On a failure, installs the previous version again (pinned) and restores the settings.
- **Limits:**
  - Nothing goes below MIN_SAFE, so a rollback cannot become a downgrade attack.
  - A downgrade needs `--allow-downgrade`.
  - A source checkout is not updated.
- **Not yet:** checking the release's attestation (PEP 740) on top of PyPI's digest.

- **CM-100** (enforced): A release check at most once a day only tells, can be switched off and fails silently.
  copuppet update shows the hash-checked wheel, asks, snapshots the settings, self-tests in a fresh process and
  goes back with the settings restored when the test fails. Nothing goes below MIN_SAFE, and a downgrade needs
  an explicit flag.

## Usage meter (2026-12-03, #154, CM-103)
- Copilot shows no token counts, so the meter states what copuppet measures:
  - this chat's characters against the rotation point (recall_chars x char_safety), as a percentage marked as an
    estimate (RT18-16);
  - turns against the turn cap;
  - fresh chats so far, and whether the limits are calibrated, provisional or uncalibrated;
  - for a drive, the run's characters against `bytes_out_budget`.
- Today's turns and characters sent from this PC live in `~/.copuppet/usage.json`. Only sessions a runner made
  count, and a failing count never stops a turn.
- Where it shows:
  - the app's chat: a bar in the mode line;
  - the task rail: Chat, Sent, Today;
  - the terminal chat: `/usage`.
- Copilot's own daily limit is not known in advance. calibrate and the backend stop on its notice (#167).

- **CM-103** (enforced): The usage meter states what it measures. The chat fill is marked as an estimate, and the
  calibration state is shown. Today's totals are counted only by real runs, and a failing count never stops a
  turn.
## Provenance (2026-12-03, #152, CM-102)
Minimal provenance, as red team 18 cut it: exact quotes or ids, source classes, a link policy.
- **Citing.** Copilot cites `[s1.p12]` or quotes `[s1.p12 "the exact words"]`. The ids are copuppet's own, per run,
  from the register that also feeds the document cards (RT18-3). Attachments in chat and the app use the same
  register.
- **Checking.** A quote is "found" only when it occurs exactly in that passage after NFKC and whitespace
  normalisation. Anything else is "quote differs" with a word diff, so a flipped number or negation never passes
  (RT18-2).
  - "Cited, no quote", "quote too short to check" (under 12 characters) and "unknown source" say what they are.
  - The label is never "checked" or "true", because a found quote shows the words are there, not that they support
    the claim (RT18-1).
  - Untrusted sources are named as untrusted.
- **Links.** Links in answers are classified:
  - web;
  - intranet: private, loopback or link-local addresses, single-label names, .local, .corp and the like;
  - a bare public address;
  - an international (xn--) name;
  - blocked: file, smb, ms-*, search-ms, javascript and other schemes.
- **Where it shows.**
  - Terminal: a footer under the answer or reply, and the links to check before opening.
  - App: a "Sources Copilot cited" list. Each entry expands to show the passage, which stays open until closed
    (WCAG 1.4.13: no hover-only content).
  - App links: the first click shows the warning, the second opens the link with `noopener,noreferrer`. A blocked
    scheme only explains why.
- **Ledger.** It keeps counts per status and per link class, not text.
- **Not yet:** marking Copilot's own claims that cite nothing (quiet by default: unmarked text is Copilot's own),
  and classes for script output and your own input.

- **CM-102** (enforced): Citations are checked against copuppet's per-run register: a quote is found only when it
  is exact after normalisation, otherwise it differs, shown with a word diff. The label never says checked. Links
  are classified and open only after their warning. The ledger keeps counts, not text.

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

**Tiers.** (Tier 3 is replaced by Code actions, 2026-11-30, below.) 0 read and 1 write text exist. Proposed: **2 edit code** in a git working tree, every change one commit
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

## Code actions (2026-11-30): PowerShell and Python as the executors
Goal: Copilot writes one PowerShell or Python script where it would otherwise spend many typed actions. It
replaces tier 3 of the coding profile ("commands the person declares"): the gate reads what a script does instead
of trusting a list of declared commands. Typed actions stay as the floor. Provider mode is unchanged (opencode
executes there, opted in with `--allow-tool`).

**Why.** Code as the action language beats JSON tool calls (CodeAct, Wang et al. 2024: up to 20% higher success
across 17 models); smolagents defaults to it; Anthropic's "code execution with MCP" (2025) reports a 98.7% token
cut in one example. copuppet's scarce resource is Copilot turns (seconds each, 6 a minute, 200 a day). On managed
Windows PCs, IT work is PowerShell.

**Prior art on the limits.** Parsers are triage, not a boundary: Microsoft says execution policy "isn't a
security boundary" (only System Lockdown and Constrained Language Mode under App Control are); Python AST sandboxes
keep failing (pysandbox "broken by design", RestrictedPython's format-string escape, asteval, smolagents'
LocalPythonExecutor CVE-2025-5120 and CVE-2025-9959). Real sandboxes need admin or a VM (Codex on Windows:
write-restricted tokens, dedicated users and firewall rules, set up elevated; Windows Sandbox is a VM). Job objects
limit resources, not files or network. Allowlist by node type, never denylist (Claude Code's PowerShell tool); JEA:
external executables cannot be constrained by their arguments. People approve code they do not read.

**Measured locally.** PowerShell's parser from Python costs about 0.45 s per script (5.1) and reports command
names (aliases unresolved), dynamic invocation, member calls and type literals; it is a .NET static call, so under
Constrained Language Mode the gate cannot run.

**Red team 9 (2026-11-30, all confirmed with harmless markers unless noted; details in the private record).**
PowerShell: paths bound through the pipeline or the current folder are never seen by a literal-path rule (CA-1);
wildcards pass `Policy.resolve` (CA-2); `${C:\path}` reads and writes files with no command (CA-3);
`ForEach-Object Delete` and property assignment change files without a member call (CA-4); `-Recurse` follows
junctions out of the root (CA-5); the parser and the run read the file in different encodings (CA-6). Python: the
drafted gate passed four escapes (pathlib, module-valued attributes such as `json.codecs`, `str.format` on a
literal, `match` class patterns reaching `__subclasses__`) (CA-7). Redaction is beaten by trivial encodings (CA-9);
writes outside the root never reach a copy's diff (CA-10); `-ComputerName` and UNC paths reach the network (CA-11,
plausible); an AMSI hit raises a SOC incident against the person (CA-12, plausible); a retry turns the gate into an
oracle (CA-13).

**Decisions (decide loop, 2026-11-30).**
1. **PowerShell runs only with the person's OK, every time** (CM-45). The gate rejects what it can; the person sees a
   one-line summary (cmdlets, literal paths, system groups) and approves.
2. **Python is a pure function and runs without asking** (CM-44). Copilot names the inputs; copuppet reads them
   through `Policy` and passes them on stdin as JSON; the script computes and prints. No file, OS or network access.
3. **Writes in v1 come from Python as data** (CM-47): the script returns `{"files": {path: text}}`; copuppet checks
   every path (`resolve_edit`, the never-list, `.md`/`.txt`), renders the diff, the person approves, and copuppet
   writes with one backup per file (CM-38). No script touches the disk; PowerShell write class does not ship.
4. **Read scope**: the work folder, plus named system groups the person enables per run (for example services,
   processes, event logs), local only (CM-46). Data from those groups goes to Microsoft in the chat, which the person
   is told when enabling them.

**Rules.**
- **CM-44** Python gate: `ast` only, never executed by the gate; allowlisted node types; imports only from json,
  csv, re, statistics, math, collections, itertools, functools, datetime, textwrap, difflib, and only their
  allowlisted names (no module-valued attributes); no name or attribute starting with `_`; no `format`/`format_map`
  at all; no `match` class patterns with keywords; no open, eval, exec, compile, `__import__`, getattr, setattr,
  delattr, vars, globals, locals, input, breakpoint, help. Runs as `python -I -S` in a job object (kill on close,
  one process, memory, CPU time, wall clock), an empty environment, a temp folder as cwd; input on stdin, output
  capped, redacted and clipped (CM-16); a small output budget per run.
- **CM-45** PowerShell gate: the script is written as UTF-8 with BOM, parsed with `ParseFile` by the same
  `powershell.exe` that runs it; parse errors and non-ASCII outside string constants reject; node types from an
  allowlist; command names literal, alias-resolved, on the allowlist; parameters resolved with the static binder;
  paths only as literal `-LiteralPath` values without wildcards that `Policy.resolve` accepts; no pipeline input into
  path-taking cmdlets and no path-taking cmdlet without an explicit path; no `-Recurse`; no drive- or scope-qualified
  variables (`$_`, `$true`, `$false`, `$null` and plain user variables only); assignment only to plain variables;
  `ForEach-Object` only with a script block; no `-ExpandProperty`; no `-ComputerName`, `-CimSession`, `-Session`,
  `-Credential`; no member calls or type literals outside a small allowlist; never `-ExecutionPolicy Bypass`. Two
  rejections in a run stop code actions for that run (no oracle). An AMSI or policy block ends the run without
  retry; the person is told that scripts may be logged (script block logging).
- **CM-46** System read groups are named, opt-in per run, local only, and listed in the ledger; without them a
  script sees nothing outside the work folder.
- **CM-47** Writes come back as data from Python and go through the edit path: checked, diffed, approved,
  backed up, hash-checked against the original.
- **CM-48** Every script is recorded before it runs (language, hash, gate verdict, class); I2 holds (a recorded
  script never runs again); the duplicate guard keys on the script hash.

**Built: Python (#95).** `copuppet/codegate.py`; `drive --code python` offers `run_python(code, inputs)`. The gate
refuses the red team's and the prior art's escapes (a 40-case corpus in tests/test_code_python.py); inputs are read
through `Policy` (denied files refused, secrets redacted) and passed as `INPUTS`; the process is started suspended,
put in a job object (kill on close, one process, 512 MB, 30 s CPU) and resumed, with an empty environment, a temp
folder as cwd, a 30 s wall clock and 20,000 characters of output; the same script never runs twice in a run; two
refused scripts switch code actions off for the run. CM-44 and CM-48 enforced.

**Built: Python writes (#96).** `edit_with_python(code, inputs)` (offered with `--code python` and `--allow-edits`):
the script sets `FILES = {path: new text}`; an epilogue copuppet appends prints it after a random marker the
script cannot read, so printed text never poses as file contents. `edits.apply_files` checks every path through
`resolve_edit` (work folder, `.md`/`.txt`, no dot paths, not the root AGENTS.md), shows the counts and every
rendered diff in one approval, writes nothing if any file is invalid or the person declines, re-checks every
original before writing anything, backs each one up (CM-38) and replaces it atomically. CM-47 enforced.

**Built: PowerShell (#97).** `copuppet/psgate.py`; `drive --code powershell [--system-read GROUP]` offers
`run_powershell(code)`. The script is written UTF-8 with BOM; the absolute `System32` powershell.exe parses that
file (`ParseFile`, via `-EncodedCommand`, so copuppet needs no execution-policy exception) and reports node types,
commands with statically bound parameters (`StaticParameterBinder`), variables, assignments, members and types;
Python allows: plain ASCII; listed node types (no redirection, functions, loops other than foreach); literal
cmdlet names, aliases resolved, from the read list or an enabled system group (services, processes, eventlog,
hotfixes, network); path cmdlets first in their pipeline with literal `-LiteralPath` values without wildcards that
`Policy.resolve` accepts; none of -Recurse, -Depth, -Path, -Stream, -ExpandProperty, -MemberName, -ComputerName,
-CimSession, -Session, -Credential; only plain variables the script sets (plus `$_`, `$true`, `$false`, `$null`);
assignments to plain variables; listed properties, methods, static calls and types. All 27 red-team and prior-art
cases are refused (tests/test_code_powershell.py). The person sees a one-line summary (commands, paths, groups)
and approves; MCP has no person, so nothing runs there. The approved file runs with `-File` (execution policy
respected; a refusal says how the person can allow their own scripts, never Bypass) after a hash check of the
parsed bytes, in a job object (one process, 1 GB, 60 s CPU, kill on close), an allowlisted environment without
`PSExecutionPolicyPreference`, the work folder as cwd; an AMSI block or a policy refusal stops code actions for the
run. CM-45 and CM-46 enforced.

**Build order.** Python pure function (CM-44, #95), Python writes (CM-47, #96), PowerShell with approval (CM-45,
CM-46, #97).

## Seams (2026-11-30): roles, ports, contracts and what crosses them
Superseded in part: the seam map in v5 (top of this file) replaces the diagram below and adds the planner, worker,
skills, folder, files, approvals and ledger seams. The decisions and rules here still hold.

Position: copuppet is a model adapter (Copilot through its UI) plus guardrails for managed PCs. Everything outside
the core crosses a seam, and each seam has rules in the register (tagged `seam:`), claimed by tests like every
other rule. Obsidian is one instance of the knowledge seam and, through its plugins, one client of the model role;
nothing couples those.

    Copilot web UI --[seam 0: backend + skin]--> core (Session, Driver, Policy, Ledger, gates)
    core --[model role: ModelService]--> wire adapters: OpenAI /v1 (serve), MCP copilot_ask
    core --[agent role: AgentRun]------> wire adapters: terminal, the app, MCP copilot_drive, ACP (later)
    core --[knowledge: read port]------> Markdown folder + convention profile;  other stores stay MCP tools (CM-53)

**Prior art (2026-11-30; sources in the private record).**
- Provider: OpenAI recommends the Responses API for new projects but keeps Chat Completions supported, and every
  observed client uses it. Errors use `{error:{message,type,param,code}}`; openai-python retries 408, 409, 429 and
  5xx and honours `x-should-retry` and `retry-after-ms`; the AI SDK retries up to 2 times on retryable errors and
  caps Retry-After at 60 s. No OpenAI-compatibility conformance suite is published. Titles: opencode
  (`small_model`) and Open WebUI (task model) can route them to another model; there is no standard marker.
- Agent: the Agent Client Protocol (JSON-RPC over stdio; `session/prompt`, `session/update`,
  `session/request_permission` with allow_once/allow_always/reject_once/reject_always, `session/cancel`; whole-text
  diffs; Python SDK `agent-client-protocol`) is spoken by Zed, JetBrains, Neovim, Emacs and Obsidian plugins (Copilot
  for Obsidian's agent mode bundles ACP adapters; confirmed in its code). The client renders permissions and may
  auto-allow. OpenAI Agents SDK, LangGraph and the Claude Agent SDK all pause a run for approval and resume it;
  LangGraph warns to re-read external state after a pause. AG-UI and A2A are out of scope.
- Seams: ports and adapters with one shared conformance suite per port (Django backends, SQLAlchemy dialects,
  fsspec, ADBC), capability negotiation (MCP, LSP), local-first and file-over-app (the folder is the source of
  truth), CommonMark-style numbered fixture corpora, consumer-driven contracts (Pact) and recorded traffic, STRIDE
  per trust boundary, OWASP LLM Top 10 2025, Willison's lethal trifecta, CaMeL.

**Measured (2026-11-30, evidence in the private record).** Copilot for Obsidian 4.1.0 passes its own Test without
the Enable-CORS switch but its chat fails (renderer Origin); with the switch on it works, sends no Origin and costs
three requests per message (two title requests). Chatbox 1.24.7 works as installed (Electron strips the Origin) and
sends one title request per conversation. Jan 0.8.8 could not be automated (Tauri overrides WebView2 arguments).

**Red teams 12 (security) and 13 (architecture), 2026-11-30.** Architecture: the volatile seam was missing (the
Copilot backend and skin); the split is by role (model, agent), not by protocol; a lowest-common-denominator person
port either loses guarantees or overpromises; the draft reversed recorded decisions (Origin opt-in, MCP writes,
switches, knowledge writes); the knowledge port leaked folder assumptions an MCP store cannot meet; recorded client
traffic carries personal data; too much process for one maintainer. Security: ACP approvals are only as
trustworthy as the client (auto-allow, plugins in the same renderer, the client renders the diff); ACP session
inputs (`mcpServers`, `cwd`, embedded resources, modes) bypass existing rules; SX-3 the egress key ignored `<env>`
blocks (confirmed, fixed in #115); the trifecta break was not structural (regex redaction, reply links and images,
Copilot's web grounding); capability-gated skips let unsafe adapters pass; a retryable status after a send
duplicates turns; OneDrive placeholders and DriveFS break the reparse and hard-link guards; the title shortcut is a
client-controlled prefix.

**Decisions (decide loop, 2026-11-30).**
1. Reference clients: opencode and Chatbox, pinned (current and previous); Copilot for Obsidian is a recipe
   (Enable CORS on, agent mode off). All recordings from synthetic profiles. (Both red teams.)
2. Caps and the latch keep a final status (403); a retryable status only when nothing was sent. (Both.)
3. ACP after the app, as a non-attesting channel with a capability ceiling. (Both.)
4. A changed file refuses the write; no conflict files. (Both.)
5. Seam rules live in the register with a `seam:` tag; safety tests are never skippable. (Both.)
6. Title requests: exact recorded templates answered locally, plus a `copilot-local` model id that refuses
   anything not title-shaped. (Person's choice.)
7. The trifecta break is structural now: reply links and images neutralised, a web-grounding check, and per-chat
   taint labels. (Person's choice.)

**Rules (decided 2026-11-30; issues #116 to #122; status per rule in docs/model-rules.yaml and the Built paragraphs below).**
- **CM-59** (seam 0) A backend conformance suite, parameterised by a backend factory, run by the fake, relay and
  replay backends; the Edge backend passes it against recorded DOM fixtures; I7 to I12 are its obligations.
- **CM-60** (agent, model) Two internal ports: ModelService (ask, chat; the /v1 completion in provider.Service) and AgentRun (start, progress,
  approvals, cancel, resume). OpenAI `/v1`, MCP, ACP, the terminal and the app are wire adapters over them and hold
  no policy.
- **CM-61** (agent) Approvals are structured (kind, run, step, capability, paths, rendered content, sha256, expiry)
  and replace `confirm(str)`. Adapters declare guarantees (exact rendering, hidden-character marking, dwell,
  trusted input, can approve); each approval kind requires some; an adapter without them refuses the action with
  the reason. Only an allow for this id and this hash executes, after re-checking the hash and the target's state;
  approvals expire with their run, on cancel, on close and after a sleep gap.
- **CM-62** (provider) The `/v1` profile is a field table (accept, ignore, refuse; unknown fields ignored and logged)
  pinned to a dated snapshot of OpenAI's spec; every refusal, guards included, uses OpenAI's error shape;
  `/v1/responses` is 404; streaming and usage shapes as specified; non-stream replies always carry usage.
- **CM-63** (provider) Caps and the latch are final (403); 429 or 503 only when nothing was sent to Copilot (the
  `may_resubmit` proof), with `Retry-After` and `retry-after-ms`; worst-case latency (queue, rotation, first start)
  is stated and a projected queue wait over the limit is refused.
- **CM-64** (provider) Title requests are answered locally only when they match an exact template recorded from a
  reference client or recipe; a `copilot-local` model id answers title-shaped input and refuses anything else (400);
  the latch applies; each hit is logged.
- **CM-65** (provider) Reference clients are pinned versions; fixtures come from synthetic profiles and a scrub gate
  fails on home paths, user and host names and token shapes; fixtures replay against a fake Copilot; openai-python
  runs against `serve` in CI; the AI SDK's retry behaviour is recorded once as data (C1); drift opens an issue; the
  Obsidian recipe sets Enable CORS on and agent mode off, and system prompts carrying a known text tool-call
  protocol are refused.
- **CM-66** (knowledge) A read port (list, read, search, properties, links, backlinks) over the folder adapter;
  copuppet computes etags (sha256 of raw bytes) and writes stay on the edit path, refusing on any change; cloud
  placeholders (recall-on-access or offline attributes) are not read unless the person allows the download;
  writes are read back; sync-conflict siblings (Syncthing, OneDrive, Drive) are reported; other stores stay MCP
  tools (CM-53).
- **CM-67** (agent) The ACP adapter is a non-attesting channel: writes and scripts need a copuppet-owned
  confirmation or a client named in the user config; only allow_once and reject_once, with random per-approval
  option ids bound to the content hash and a 700 ms floor; `mcpServers` ignored, embedded context off, `cwd` under
  configured roots, no capability-changing modes; `loadSession` off until the ledger is keyed (#88); random tool
  call ids; a cancel latch checked under the write lock.
- **CM-68** (provider, agent) Markdown images and links with query strings in Copilot's replies are neutralised
  unless the person opted in; a skin precondition stops the run when Copilot's web grounding is on. (Amended
  2026-12-01: per-reply detection where Copilot has no toggle; see Built below.)
- **CM-69** (core) Per-chat taint labels: sources are labelled private (by folder in the profile) or untrusted
  (other people's content, web, mail, results from untrusted servers); once one kind is in a chat, the other needs a
  fresh chat or the person's OK; the ledger records the labels.
- **CM-70** (core) The ledger record schema is versioned with one validator, used by `runs verify` and replay.

**Built (2026-11-30, #117).** `approvals.py` is the one broker every approval goes through: write in the output
folder, edits (single, created and Python multi-file), PowerShell scripts, memory reads and keeps, project rules and
resume. An approval carries a random id, the kind, run, step, capability, paths, the text copuppet rendered and its
sha256; the decision must name that id and that hash, arrive within ten minutes, with no sleep gap (wall and
monotonic clocks within 60 s), no cancel and before the run ends, or it is refused; the ledger records every
outcome (`approval` entries) with its reason, and a refusal that is not a decline tells Copilot why. Front ends
declare guarantees (approve, exact, hidden, dwell, trusted); the requirements per kind are data (`KINDS`): edits
need only approve (an MCP elicitation may approve them, as decided for MCP writes), scripts, memory and project
rules need a trusted person. The terminal on a TTY is trusted; the relay stand-in and MCP elicitations are not (so
`--person relay` no longer approves scripts or memory: the terminal does, when there is one). `write_file` now
shows the whole text with hidden characters marked, not a 300-character preview (AP-7). `ports.py` holds
ModelService (ask, chat) and AgentRun (run or resume, approvals, cancel across threads); the terminal, MCP and
the Python API use them and import no policy module (a test checks). `serve.py` was split from the provider
service with the field table (#118, below).

**Built (2026-12-01, #118).** `serve.py` is now only the /v1 wire adapter (HTTP, guards, response shapes, token,
opencode config); the provider service lives in `provider.py` and the dependency test covers `serve.py` too
(CM-60 enforced). CM-62: the request profile is a field table (`FIELDS`, pinned to OpenAI's Chat Completions
reference as of 2026-11-30): accepted, ignored (temperature, seeds, token limits, stop and the like have no effect
on Copilot) or refused with a 400 naming the param (n above 1, JSON response formats, log probabilities, audio, web
search, legacy functions, a forced named tool); unknown fields are ignored and logged once; an unknown model is
404 `model_not_found`. Every refusal, guards included, has OpenAI's shape (message, type, param, code). Both
`/v1/models` and `/v1/models/{id}` answer for `copilot` and `copilot-local`; `/v1/responses` is 404. A streamed
reply carries a usage chunk only when `stream_options.include_usage` asks for it (opencode does; Chatbox and the
Obsidian plugin do not), with `usage: null` on the other chunks then. CM-63: 429 is sent only when nothing went
to Copilot (a full queue: Retry-After 30 s; the per-minute pace: the real wait), with `Retry-After`,
`retry-after-ms` and `x-should-retry: true`; anything after a send is final (403, `x-should-retry: false`): a
retryable refusal raised after this request's first send is turned into a final one, and repair prompts pace as
final. The daily caps, the budget and the latch are final. Worst-case latency before an answer: the first start
(about 15 s), two queued requests ahead (a turn each, about 10 s live, up to the backend timeout) and a rotation
(a fresh chat with the whole transcript); a request that would wait behind more than that is refused with 429 at
once. serve states this at start. 503 is not used. CM-64: title
requests are answered locally only on exact recorded templates (opencode 2.4.3 by the sha256 of its system prompt,
Chatbox 1.24.7 and Copilot for Obsidian 4.1.0 by their whole user template); anything else, a prefix included,
goes to Copilot. The latch applies (SX-11). `copilot-local` answers title-shaped requests locally and refuses
everything else (400 `copuppet_local_only`). CM-65 (partial, #125): six fixtures recorded from scratch profiles
with synthetic content (`tests/fixtures/clients`) replay against a fake Copilot; a scrub gate fails on home paths,
this PC's user or host name and token shapes; openai-python runs against `serve` in CI (shapes, a 429 retried
after Retry-After, a 403 never retried).

**Red teams 14 (security), 15 (model consistency) and 16 (live stack), 2026-12-01.** Summary; the full record is
private. Security: a hostile Copilot reply could crash the parser after the send, so the client saw a dropped
connection and retried the turn (now every failure is a final 403, and hostile JSON is a format error); Copilot
text with hidden characters or terminal escape sequences could reach a memory proposal, the text shown before an
approval, or a diff (line separators were swallowed by the line split); a `developer` message skipped the egress
OK; `write_file` wrote other bytes than the approved hash on Windows; the field table could be passed with the
wrong type; the unknown-field log had no bound; the CM-60 import check missed absolute and dynamic imports. All
fixed: the broker now marks hidden characters in every approval text itself, Copilot text shown or asked is
marked, proposals with hidden characters are refused, the script approval shows the whole script, and an action
no front end can approve is no longer offered (live, Copilot retried an unapprovable write until the loop guard
stopped it). Consistency: the gate now compares statuses written in this file with the register; stale names,
numbers and the queue depth were corrected; CM-60 is partial again (#127); test gaps are listed in #128. Live
(real Copilot, 2026-12-01): the socket guards, the field table, local titles, the 429-before-send rule (three of
six concurrent requests served, three refused at once with nothing sent), marker forging and the approval broker
held; Copilot passes an exfiltration-shaped link straight through (CM-68, #121, not built yet); an aborted stream
still spends a turn, and an injected file stops a drive with the wrong next step (#129).

**Built (2026-12-01, #121): the trifecta breaks.** Measured first: personal-account Copilot has no web-search
toggle (it searches by itself); a web-backed reply carries citation chips (`aria-label="Citation: ..."`) and a
Sources button, and the citation name can leak into the reply text. Decision (person, 2026-12-01): detect per
reply instead of a precondition that would block every run. `trifecta.py` holds the rules; the Session applies
them, so `serve`, MCP, the CLI and drives get the same behaviour.
- CM-68 neutralising: every reply a renderer sees loses remote images (Markdown, reference-style, HTML media
  tags, CSS `url()`; `data:` images stay) and the query string and fragment of every link and bare URL; a bare
  URL says `[query removed by copuppet]`, a Markdown link keeps its syntax. Code blocks, which a drive executes
  on, are left as Copilot wrote them. The ledger records each neutralised reply (count, hosts). Opt-out per run:
  `--keep-reply-links` (drive, mcp, serve).
- CM-68 web search: the skin markers `web_on` (a toggle shown on; work Copilot) and `web_citation` (citations in
  the last reply) are probed with the others; `web_on` stops the run at chat open or after a reply unless
  `--allow-web-search`; `web_citation` labels the session untrusted.
- CM-69 labels: `~/.copuppet/config.yaml` may name folders or globs under `labels: {private: [...], untrusted:
  [...]}` (untrusted wins when both match); the person's rules and Always memory make a session private; a
  recalled memory topic is private; a web-backed reply is untrusted. Labels belong to the session, not the chat
  (the brief carries notes into a fresh chat). A read, a code-action input or a recall of the other kind asks a
  trusted person (approval kind `mix`, once per source); a search withholds files of the other kind and says how
  many; a web-backed reply in a private session stops the run. Without a trusted person (MCP), the other kind is
  refused. `serve` has no work folder, so only web labels apply there.
- Live (2026-12-01, real Copilot): an arithmetic reply had no marker; a market-close question carried
  `web_citation` and labelled the session; the same kind of question in a private session stopped the run; an
  image and a link with `?d=SECRET42` came back without the query. Copilot's own page showed the image Markdown as
  text, not as a loaded image (seen in the extracted reply; not proven by network capture).

**Built (2026-12-01, #116): the backend suite (CM-59).** `tests/test_backend_suite.py` holds one set of
obligations run against every backend through a small world that can change the page state; obligations are
declared per backend kind, never skipped: every backend (fake, relay, edge) keeps the contract shapes, refuses a
stale chat handle and a changed model label (I9); backends with page state (fake, edge) refuse to send when signed
out, no longer temporary (I7) or under a challenge (I12); the backend that reads a page (edge) joins an answer
rendered as two nodes (I8), resubmits once only with proof that nothing was sent and never after a sent prompt
(I10), marks a reply unbound when a node appears before this turn's message and stays bound through re-rendered
and virtualised earlier answers (I11), reads code blocks with their lines, completes without the done marker
once the text is stable, and reports the web citation marker for the last answer only (CM-68); a relay run
replays and a diverging prompt is refused. The Edge backend runs for real (headless Edge, a throwaway profile)
against `tests/fixtures/edge/sim.html`, a stand-in built from the recorded DOM behaviour with generic selectors
(no skin involved); in CI it must run (`CI` set: a missing Playwright fails the build), so I8, I10 and I11 are
enforced (#76's page-script half). Found by the suite: the fake backend sent under a visible challenge marker
(Edge refused), and Edge refused that case with a plain error, so `serve` answered `copuppet_error` instead of
latching; both now raise the challenge error with I12 and `serve` latches.

**Open WebUI as a reference client (decision, person, 2026-12-01).** Open WebUI was tested live against `serve`
and real Copilot. It installs in user space (`uvx --python 3.12 open-webui`, about 2.7 GB), lists `copilot` and
`copilot-local`, and calls `serve` from its own server process. By default one message costs four Copilot turns
(answer, title, tags, follow-ups); with `TASK_MODEL_EXTERNAL=copilot-local` and tags, follow-ups and autocomplete
off it costs one. The current release does not start on Windows (`tempfile.mkdtemp(dir='/tmp')` in
`open_webui/utils/machines/managed.py`). Decision: Open WebUI is a **reference client of the provider seam**,
like opencode and Chatbox: copuppet keeps `/v1` working for it, records its requests as fixtures and documents
its recipe (#105, #125). It is not copuppet's front end: a seam is kept honest by an external product, and the
person who wants no large install still needs copuppet's own **minimal setup**, the app (#113), unchanged in
scope.

**Amended (operator, 2026-12-03): the golden path is a GUI, copuppet's app first (#180).**
- The golden onboarding path ends in a GUI. The wizard recommends copuppet's own app: it needs nothing beyond Edge,
  works on managed PCs, and copuppet draws its approval cards itself.
- Open WebUI is the second GUI choice, for people who want a richer chat application. The wizard installs and
  locks it down. This replaces "it is not copuppet's front end" above and decision 2 of the installer section
  below. Open WebUI also stays a reference client of the provider seam.
- The terminal and the CLI are the advanced choice.
- For Open WebUI, red team 17's exposure finding sets the defaults: 127.0.0.1 only, sign-in on, and no code
  execution, tools, functions or web search.
- The cost finding above sets one turn per message: `copilot-local` for its tasks, with tags, follow-ups and
  autocomplete off.
- Documents (operator, 2026-12-03; #182). Open WebUI's own extraction and retrieval are off. A copuppet tool inside
  Open WebUI hands files to copuppet's worker, and the card is shown and decided by copuppet on 127.0.0.1, because
  an external front end does not attest exact rendering (as with ACP, CM-67).

**Built (#180, #182; not yet run live).**
- Version: Open WebUI 0.13.4. 0.13.5 does not start on Windows: `tempfile.mkdtemp(dir='/tmp')` runs at import in
  `utils/machines/managed.py`, a file new in 0.13.5. Python 3.11 or 3.12; the wizard makes a 3.12 environment with
  copuppet's uv in `~/.copuppet/openwebui` and installs exactly `skills/openwebui/requirements.lock` with
  `--require-hashes --no-deps --only-binary :all:`. The lock is written by `tools/openwebui_lock.py` (network).
- Configuration: environment variables at every start with `ENABLE_PERSISTENT_CONFIG=False`, so nothing set in the
  admin pages loosens it; `--host 127.0.0.1` (Open WebUI's default is 0.0.0.0). The one account is created at the
  first start through `WEBUI_ADMIN_EMAIL` and `WEBUI_ADMIN_PASSWORD` (sign-up then closes); the password is used to
  add the filter and is not kept. A secret key is made once in copuppet's folder.
- Serve key: serve keeps only hashes of app keys, so `copuppet openwebui` registers a fresh key at every start and
  passes it in Open WebUI's environment. That window is serve; Open WebUI runs in the background; the browser opens
  when `/health` answers.
- Documents: Open WebUI's extraction calls copuppet's loader (`PUT /copuppet/v1/loader/process`, serve's key),
  which returns a fixed sentence and no text. copuppet's filter (`file_handler`, so Open WebUI's retrieval is
  skipped) reads the stored file and posts its bytes to `/copuppet/v1/documents`. Serve parses it in the contained
  worker and opens `/copuppet/approve/<id>#<token>` in the person's browser. The token is only in the address
  copuppet opened; the page's requests need it, the same origin and an Origin on the decision, and the decision
  echoes the card's hash. On allow the filter gets a marker; serve replaces markers with the approved text, only
  for the key that offered the file. Markers are re-added to the first user message on every turn of that chat, so
  the transcript stays stable; a restart of serve or Open WebUI forgets them (the document is attached again).
- The filter is installed with the account at setup (create, then toggle active and global after reading the
  state, because the toggles flip). At each start copuppet writes the shipped filter code into its own row of
  Open WebUI's database while Open WebUI is stopped, so updating copuppet updates the filter.
- Uninstall removes copuppet's Open WebUI folder, including its chats, after listing it.

- **CM-97** (enforced): In Open WebUI, a document reaches Copilot only through copuppet's own shipped tool. The tool
  hands the file unchanged to the contained worker, and the document-send card is shown and decided by copuppet on
  127.0.0.1. Open WebUI's extraction and retrieval are off. A decline or a timeout sends nothing, and the tool is
  installed by the wizard, never fetched.

**Built (#178): the setup record and the start-up check.**
- The wizard writes `~/.copuppet/deployment.json` when it finishes: the version, the front end, and each step
  (skin, frontend, shortcut, documents) with its step version.
- A new copuppet raises a step's version when the step changed. 0.1.8 raises the front-end step, because the golden
  path became a window.
- Before chat, app, serve, drive, mcp, ask and calibrate, a check offers the missing or new steps with their reasons
  and runs the wizard only after a yes at a terminal. "Later" is remembered for that version.
- Without a person nothing is asked. A pending step is one stderr line.
- A bare `python -m copuppet` opens the chosen front end: the app, serve for Chatbox, or the terminal chat.
- The wizard lists the app first (recommended) and the terminal last (for advanced users). Doctor reports the
  record.

- **CM-98** (enforced): A finished setup wizard records the version, the chosen front end and each step's version.
  Before chat, app, serve, drive, mcp, ask and calibrate, a start-up check offers the missing or new steps with
  their reasons and runs the wizard only after a yes at a terminal. "Later" is remembered for that version, and
  without a person nothing is asked or run. A bare `python -m copuppet` opens the chosen front end.

- **CM-96** (partial): The setup wizard recommends a GUI: copuppet's app first, and Open WebUI second. Open WebUI is
  installed and configured by the wizard: pinned, in user scope and its size stated. It listens on 127.0.0.1 only
  with sign-in on, and has no code execution, tools, functions or web search. It uses copilot-local for its tasks
  with tags, follow-ups and autocomplete off, and has its own serve key. One Start-menu entry starts the chosen GUI
  (for Open WebUI, serve with it). When Open WebUI cannot be installed or started, the wizard says why and offers
  the app. The terminal is offered as the advanced choice.

## The app (2026-11-30): a minimal desktop window for people without opencode
**Built (#150, 2026-12-03): badges.** Fluent 2's Badge and CounterBadge anatomy on copuppet's tokens, light and
dark, with no framework (its web components inject styles, which the page's CSP refuses).
- Every badge says its meaning in words, and colour only adds (WCAG 1.4.1).
- Allowed capabilities: on, asks you first, off (Documents included).
- Copilot's words are marked "unverified". Web answers get a "web" badge.
- Refused steps get a "refused" badge, and the folder tab counts the approvals waiting for you.
- Citation statuses: a found quote is informational, never green (RT18-1).
- Attachment labels: private, or untrusted from the internet.

**Built (#149, 2026-12-03): diffs that read like a review.**
- The card's diff is parsed into rows and drawn from data, so every character is still added as text, the
  approval hash covers the raw text, and CM-56 is unchanged.
- Changed words are marked inside paired changed lines, using a word LCS in the page (GitHub's diff colours). Above
  300 tokens or 2,000 characters, the lines are shown plain (RT18-12).
- Unified and split views show the same lines, with +/- counts per file.
- Only unchanged diff context folds: runs over 8 lines keep 3 at each end, behind "Show N unchanged lines". Plain
  text (a document, a script) and changed lines never fold, so scrolling to the end always passes every change.

Goal: `copuppet app` opens a desktop-looking window (Edge app mode, the Edge copuppet already needs) where a person
chats with Copilot, works on a folder with live steps and approval cards, flips capability switches and sees run
history. No install, no new runtime (C1, C2, C5). It replaces the terminal chat improvements (#104, closed) and
amends decision 4 of "Front ends and knowledge bases": the approval page no longer waits, it is this app.

**Prior art (2026-11-30; sources in the private record).** Claude desktop's Code tab (sessions, collapsible tool
steps, a Changes pane with per-file diffs, permission modes, Allow once / Always / Deny cards), Cowork (connected
folders only, deletes always prompt), Codex app (review pane; approvals versus sandbox), Goose (Approve and Smart
Approve modes, per-tool "never allow"), opencode desktop (Tauri, moving to Electron). Eel opens Chrome app mode and
detects a closed window by its websocket count. Anthropic: people accept 93% of manual prompts. Ollama
CVE-2024-28224 (DNS rebinding; exact Host is the fix) and Jupyter CVE-2026-40110 (Origin matched by pattern; exact
equality is the fix). Measured: Edge `--app` with its own profile works from Python; the page's own GET fetches
carry no Origin but `Sec-Fetch-Site: same-origin`.

**Red team 11 (2026-11-30; details in the private record).** AP-1 (confirmed): a token in the launch URL lands in
the command line, Edge's History and session-restore files. AP-2: the first load sends `Sec-Fetch-Site: none`; a
reload loses an in-memory token. AP-3: EventSource cannot send the token. AP-4 (confirmed): a second Edge start
hands off to a running instance, so the launched process is not the window's lifetime; minimised pages throttle
timers. AP-5: a process that takes the port after the server dies receives the token and can feed the window fake
cards. AP-6: approvals were plain strings, not bound to the action. AP-7 (confirmed, fixed in #112 for today's
terminal approvals): hidden characters missed, diffs cut at 120 lines, names unchecked. AP-8: Copilot's text can
talk the person into flipping switches. AP-10: Edge policies on managed PCs (forced sign-in, sync, URL block lists,
DLP extensions) and AppLocker on a per-user pythonw.

**Decisions (decide loop, 2026-11-30).**
1. **One live task plus a read-only history**; resume goes through the existing goal confirmation.
2. **Separate from `serve`**, with a shared lock so only one of them drives Copilot at a time.
3. **Opens on a plain chat with every capability off**; a folder task starts when the person picks a folder.
4. **Allow once only**: every PowerShell script, edit and write is its own card (Python pure functions need none).

**Rules (planned, #113).**
- **CM-55** Launch and auth: the launch URL carries a one-time code (single use, 30 s) that the first load redeems
  for a session token kept only in page memory; a fresh Edge profile per launch, deleted on exit; Host exactly
  `127.0.0.1:PORT`; `Sec-Fetch-Site` `same-origin`, or `none` only for `GET /`; Origin absent or exactly the app's
  own; the token in an Authorization header, compared in constant time; progress as an authenticated fetch stream,
  never EventSource; a nonce CSP with `frame-ancestors 'none'`, no CDN; any connection error is final for the page
  (it blanks, never reloads); the server kills its Edge on exit; a lost token means "reopen from copuppet".
- **CM-56** Approvals are structured and bound: kind, run, step, capability, paths and the sha256 of the content;
  the card id is an HMAC over those; the decision echoes the hash and execution happens only if it still matches;
  one decision per card (a second gets 409), cards die with their run; the whole diff or script is shown with
  hidden characters marked and Allow enables only after it was scrolled to the end, visible and focused for 700 ms
  and clicked by a trusted event; Deny has default focus; a card never takes focus while the person types.
- **CM-57** Switches change only by a trusted click on the settings screen (plus a typed confirmation for risky
  ones), never during a run (they apply from the next), and are written to the user config and the ledger. Copilot's
  text is labelled as Copilot's and unverified, never carries links or buttons, and the settings screen says that
  Copilot never needs a switch changed.
- **CM-58** Lifecycle: the window counts as closed when its authenticated stream drops for more than 90 s; after a
  sleep or resume gap every pending card is declined as stale; pending cards are declined on close and the run ends
  on the record; one app per user (a lock with PID and start time); `doctor` reports Edge policies and AppLocker
  results and which fallback applies (the same window in a normal tab, then the URL printed).

**Built (2026-12-01, #113).** `copuppet app` (package `copuppet.app`): a local server on 127.0.0.1 and Edge in
app mode with a throwaway profile per launch (deleted on exit, the Edge process ended by the server). The window
opens `http://127.0.0.1:PORT/#c=CODE`; the page removes the code from the address bar at once and redeems it (single
use, 30 s, a wrong try burns it) for a session token held in page memory. Every API call needs the token, the exact
Host and `Sec-Fetch-Site: same-origin` (a local program without it is refused), and an Origin that is absent or its
own; the page carries a nonce CSP (`default-src 'none'`, `frame-ancestors 'none'`, no external resources); a lost
connection blanks the page (CM-55). Screens: chat (Copilot's text labelled unverified, a "from the web" badge from
the citation marker), work on a folder (a native folder dialog in a separate Python process, live steps, Copilot's
questions, approval cards), history (drive ledgers, read only), settings. Approval cards are the app's broker
adapter (all guarantees declared): the card id is an HMAC over kind, run, step, capability, paths and hash; the
decision must echo the hash; a second decision gets 409; cards close with their run (CM-56; the page-side scroll and
700 ms rule is not browser-tested yet, #135). Switches start off, risky ones need their name typed (checked by the
server), are saved in config.yaml and the ledger, and cannot change during a task (CM-57). The window counts as
closed 90 s after its stream drops (or when it never opens within 60 s); closing declines pending cards and
questions and ends the run; one app per person by a PID lock (CM-58; doctor's Edge-policy report comes with #136).
Live (2026-12-01, real Copilot): the page loaded, the code left the address bar, a chat answered, the settings
showed every switch off.

## Skills and documents (2026-12-01, #151)
Goal: Copilot reads and produces PDF, Word, Excel and PowerPoint files in a task, with no Office needed, without
widening what an untrusted model can do.

**Prior art (2026-12-01; sources in the private record).** Anthropic's Agent Skills (a folder with SKILL.md and
scripts, progressive disclosure) and its document skills (Apache-2.0); opencode and Claude Code attachments; Microsoft
markitdown (rejected: its dependency tree fetches and is large), pypdf, python-docx, python-pptx, openpyxl, Typst;
Microsoft's guidance against unattended Office automation (KB 257757).

**Red team 18 (2026-12-01; details in the private record).** Direct libraries instead of markitdown; parsing in a
contained process with no network; zip, page and size caps; never resolve external relationships; document text
labels the session and is shown before it is sent; produced files: values as values, links checked, the output
folder only, Mark-of-the-Web.

**Decisions (operator, 2026-12-01).** Skills after the Agent Skills approach, but copuppet chooses and runs them:
Copilot gets instructions and supplies content, never the code that reads or builds a file; a skill only narrows a
run. All four formats in and out; PDF through Typst; edits in place after approval with a backup; any formula,
listed on the card; Office automation when installed and approved, also on the person's own files with a warning.

**Built (slices S0 to S9; S4 in #169, S5 in #177).**
- S0 and S1: the shared containment module; the skill loader with a hashed manifest; the contained document
  worker (job object, guards, zip precheck); the Word reader; `read_document` with the document-send card;
  `use_skill`; the guide index in the brief.
- S2: neutralising, passage ids, the per-run source register, parts and `select`.
- S3: the PDF, Excel and PowerPoint readers.
- S4: `write_document` for new Word files.
  - Content JSON is checked against the format schema by copuppet's validator, and the format is shown to
    Copilot from the same schema.
  - The file is built in the worker and read back with a package inventory.
  - One `write-document` card is bound to the file's sha256 and shows the whole read-back text.
  - The file is written new only, then marked with Mark-of-the-Web; parts and `based_on` are supported.
- S5: Excel, PowerPoint and PDF writers on the same path.
  - Excel: text always stays text, a formula exists only where the content names one, and the card lists every
    formula and flags those that reach outside the file (web, other workbooks, DDE, DLLs, cubes, other sheets).
    The read-back compares the formula cells exactly.
  - PowerPoint: 16:9 slides from the default template, without its thumbnail and printer settings.
  - PDF: a fixed Typst template that gets the content as one JSON string through `sys_inputs`; no files, packages
    or system fonts. The read-back checks every passage in order, and the inventory refuses any PDF action or
    annotation that is not an approved link.
- S7: documents in the terminal.
  - `/attach PATH [select]` and `/file PATH` in chat, and `copuppet ask --file report.pdf`, all on the same path:
    parsed in the worker, neutralised and redacted, one document-send card per window, then fed to the chat.
  - With no terminal, a document is refused. A document of the other label asks before it joins the chat
    (CM-69).
  - `/skills` lists the guides. A drive names the files it wrote (`files` in `--json`).
  - A document in an MCP or switched-off run says where it can be read.
- S6: documents in the app.
  - An Attach button in the chat and task composers, and drop anywhere: every drag is handled by the page, so a
    dropped file never navigates the window.
  - Bytes go to `POST /api/attach` (at most 25 MB, at most 5 waiting) and are stored under a random name in
    `~/.copuppet/attachments/<launch>/`. Earlier launches' attachments are swept at start, and this launch's are
    removed when the window closes.
  - A panel shows what was found on this PC before anything is sent: format, size, fingerprint, label, secrets,
    hidden characters, links, instruction-like lines, what was not read, and an optional selection.
  - Chat: the document-send card appears in the chat, and only approved text is fed.
  - Task: the attachment becomes `@attached/<name>`. read_document is offered for it even with folder reading off,
    with the same card and a brief line.
  - Switches `docs_read` and `docs_write` are added.
  - Produced files get rows with Download (a single-use 30-second ticket; the hash is checked again and a changed
    file is refused; served as an octet-stream attachment with nosniff, a sandbox CSP and no-store) and Show in
    folder.
  - The tick boxes of the design became the selection field, with the same grammar as chat `/attach`.
- S9: the person's own guides in `~/.copuppet/skills`, in the Agent Skills format.
  - Frontmatter: name, description, license, compatibility and metadata. copuppet's keys go under metadata, for
    example `copuppet-requires-actions`.
  - The body is the `use` part and `references/*.md` are further parts.
  - `scripts/`, `assets/` and `allowed-tools` are ignored with a notice, and nothing is run. A shipped name cannot
    be shadowed.
  - Trust is keyed to the hash of the folder's path and every file in it. At task start a trusted person sees the
    full text (approval kind `skill-trust`), and any change asks again. With nobody to ask, the guide is not
    offered, and the ledger says why.
  - Its text reaches Copilot labelled as the person's preferences. `/skills` shows its trust state.
- S8: doctor and installer.
  - Doctor reports `docs-libs` (a real build and read-back per format in the contained worker), `docs-contain`,
    `docs-versions` (against `skills/reviewed-versions.json`), `docs-motw` and `skills`.
  - `install.ps1` and the Python path install the `docs` extra, and the wizard's last lines mention `/attach`.

Red team 19 (2026-12-03) found gaps in S0 to S4. They are listed on the rules below and in the seam map, and fixed
in #170 before S4 merged. The order and the deferral line are in docs/roadmap.md. The design spec is in the private
repository.

- S10 (Office, CM-85): `convert_with_office(path, to)` makes a PDF with Office's own layout from a .docx, .xlsx or
  .pptx, or recalculates an .xlsx into a new workbook.
  - Offered only with the `office` switch, Office installed, PowerShell in FullLanguage mode and a front end that
    gives a trusted person's approval (kind `office`); the result goes through the produced-file card (CM-84).
  - The script is copuppet's shipped `skills/office/convert.ps1`, checked against the manifest before each run. It
    sees only `in.<ext>` and `out.<ext>` in a fresh folder. Macros are force-disabled before anything opens; alerts
    are off; opens are read-only and links are not updated; Office is closed and released in a `finally`.
  - Office started through COM is not a child of PowerShell, so the job object does not contain it. A watchdog ends
    the recorded Office process after 120 s, and only after checking its image name and start time; without a known
    id it says so and kills nothing. PowerPoint is refused while it is open, because it has one instance.
  - The person's own files are allowed (operator, 2026-12-01) with a card warning that Protected View is skipped.
  - Doctor reports `office` and `office-ps` without starting Office (CM-87).
  - Live (2026-12-03, home PC, Office 16): Excel to PDF, Excel recalculated and PowerPoint to PDF worked; Word
    stalled under automation in a locked remote session and the watchdog ended it. A Word run at the PC is still to
    be recorded.

- **CM-73** (enforced): Skill text is read only from the package (and, later, from ~/.copuppet/skills); nothing in a document, an observation, a reply, memory or project rules is ever loaded as a skill; Copilot can name only offered skills.
- **CM-74** (enforced): Shipped skills carry a manifest of hashes (line endings normalised) checked in CI and at run time; a mismatch turns skills and document actions off with the reason; shipped names cannot be shadowed.
- **CM-75** (enforced): A user skill is trusted by the hash of its folder path and contents after the person saw its full text (hidden characters shown); any change asks again; with nobody to ask it is not offered; its text goes in as fenced preferences; nothing in its folder is run.
- **CM-76** (enforced): A skill never widens a run: requires only narrows, the catalog is filtered before skills are read, and no skill field adds an action, effect, path, host or switch.
- **CM-77** (planned): The brief carries one index line per offered skill and never a part; a part is sent whole with one step, charged to the prompt and bytes-out budgets; with default limits and every switch on the brief stays within I5 and the largest step prompt within max_prompt_chars; after a rotation the brief names the skills in use.
- **CM-78** (partial): Documents are parsed only in the contained worker: job object (memory, CPU time, one process, kill on close), environment of SYSTEMROOT only, a temporary cwd, bytes on stdin, no bytecode written, audit-hook guards against network, processes and writes outside its folder, and an operating-system boundary (restricted low-integrity token or AppContainer, UI limits) so native parser code is held too (#172); uncontained means not run, a weaker boundary is shown.
- **CM-79** (enforced): Before any library parses a file the worker checks size, type and, for zip formats, entry count, sizes, ratios, names, encryption and macros; external relationships are counted and never resolved; DTDs and entities refuse the file; nested archives are never opened. Each format has hard limits (pages, sheets, rows, cells, slides, shapes, text) and pypdf's decompression limits are set explicitly; the worker can import only the standard library and the format's own libraries.
- **CM-80** (enforced): Document text reaches Copilot only after a trusted person's approval that shows the exact characters, the file's hash and where it goes; every part sent is a slice of an approved window; a decline is final for the task; without a front end that can give the approval the action is not offered.
- **CM-81** (enforced): Document text is neutralised before it is shown or sent: hidden characters marked, copuppet's markers, passage ids and action shapes defused, links through CM-68, secrets redacted; every line carries its passage id; a document labels the session (private by default, untrusted when the person's labels or the file's internet zone say so) and CM-69 applies. A document is cut into parts only after the whole text is redacted, every part lies inside text the person approved on a card, and select reads a named section (pages, slides, a sheet or cell rows, the section under a heading).
- **CM-82** (enforced): Each source handed to Copilot is registered with per-run numbered passages and hashes, and recorded in the ledger without its text; a citation is recorded as Copilot's claim only.
- **CM-83** (enforced): Copilot supplies document content as JSON that passes the format's schema; copuppet's shipped code builds the file; unknown keys, images, macros, raw XML and fields are refused; strings are stored as text; formulas are listed on the card and those that reach outside the file are flagged; links pass the link policy with the host visible.
- **CM-84** (partial): A produced or edited file is written only after approval of a card bound to the sha256 of the file's bytes, with a preview read back from those bytes, complete and equal to the approved content block by block, and shown whole; exactly those bytes are written (an edit keeps a backup), then marked as from the internet, the mark written before the data.
- **CM-85** (enforced): Office is automated only when installed, switched on and approved by a trusted person, through copuppet's fixed script: macros force-disabled, alerts off, read-only opens, a wall clock that ends the script and the Office process it started, objects released; on the person's own files the card warns that Protected View is skipped.
- **CM-86** (enforced): App documents: attachments are uploaded with a size cap into copuppet's own folder under a random name; a dropped file never navigates the window; the card shows what will be sent; downloads are single-use tickets for files this session produced, served as attachments with nosniff after a hash re-check.
- **CM-87** (enforced): Doctor reports, read only and with stable ids, whether each format works in the contained worker, the reviewed versions, the mark-of-the-web support and Office; a missing extra is a supported state with a next step.
- **H-10** (open): line marking with passage ids lowers how often Copilot follows instructions inside a document.
- **H-11** (open): Copilot's content JSON passes the format schemas at least 80% of the time at uncalibrated limits. Measured live on 2026-12-04: the schema held 12 of 12, but 3 of 15 runs stopped earlier (a non-strict
  action envelope twice, no write once); #204.

## Installer, wizard and doctor (2026-12-01, Windows)
Goal: a fresh person on a possibly managed Windows PC gets from nothing to a working copuppet with the front end they
chose, in user scope, with few but informed decisions; running it again repairs.

**Prior art (2026-12-01; sources in the private record).** uv's standalone installer and `uv tool install` (pinned
versions, a per-user bin folder, `update-shell`), the Python install manager and the per-user python.org installer
(deprecated from 3.16), pipx; scoop `checkup`, `brew doctor`-style reports; Ollama's per-user installer (and its
autostart, which we avoid); Chatbox's provider import link (`chatbox://provider/import?config=`, from 1.15.1).
AppLocker and WDAC run remote scripts constrained or not at all; `irm | iex` is the usual installer and the usual
risk.

**Red team 17 (2026-12-01; details in the private record).** Open WebUI with sign-in off is reachable by others and
runs code; a Group Policy execution policy overrides `-ExecutionPolicy Bypass`; AppLocker exe rules block programs
in AppData even without script rules; uv ignores the Windows proxy and certificate store by default; the supply
chain was pinned only at the edges; Chatbox cannot follow a rotating token; uv's default folders roam; long paths;
a headless probe proves less than a real run; the skin step is the real cliff (C4); calibration blocks the first
success; uninstall must not follow links or edited paths; silent downgrades.

**Decisions (decide loop, 2026-12-01).** 1. GUI apps get a stable per-app key, revocable (CM-72). 2. The wizard
offers none, the app and Chatbox; Open WebUI and opencode stay recipes (amended 2026-12-03: the wizard recommends the app, offers Open WebUI second and the terminal as the advanced choice, CM-96). 3. An unsigned, ASCII-only `install.ps1`
plus the pure-Python path (`py -m pip install --user`, `py -m copuppet install`) documented as equal. 4. Calibration
only when serve is needed.

**Built (#136; CM-71, CM-72).** `install.ps1`: refuses at once in ConstrainedLanguage; downloads uv 0.13.10 from its GitHub
release only after showing URL, size, SHA-256 and target, checks the SHA-256 written in the script, keeps uv,
Python, tools and cache under `%LOCALAPPDATA%\copuppet`, uses the Windows certificate store and system proxy,
probes each program it will run (an AppLocker exe rule shows as a plain message), refuses a downgrade without
`-AllowDowngrade`, asks before changing PATH, logs to `install.log`, then starts `copuppet install`. `copuppet
doctor` checks Python, the copuppet version (newer releases are mentioned, never installed by themselves),
Playwright, Edge, Edge policies (automation blocked, Copilot on a block list, sign-in rules), the copuppet folder,
a stale profile lock, the skin and the chosen front end (Chatbox installed, its key, calibration), and lists the
app keys; it changes nothing; `--json` for IT. `copuppet install` runs the same checks, asks before each fix,
runs the guided skin setup when there is no skin, asks for the front end (none, app, Chatbox), adds Start-menu
shortcuts in its own folder only with a yes (nothing at startup), for Chatbox opens the official site (no checksum
to verify, so copuppet does not download it), calibrates when asked, creates the Chatbox key and hands it to
Chatbox through its import link (never printed); it ends with what to do next. `--dry-run` changes nothing;
`--uninstall` removes only what the state file lists, only inside copuppet's Start-menu folder (marker file, no
links followed), and revokes the keys; Chatbox and copuppet itself are removed by the person.

## Front ends and knowledge bases (2026-11-30)
Position: copuppet is the model adapter (Copilot through its UI) plus guardrails for managed PCs. opencode and
other apps own the agent and the UI; driver mode is for PCs where they cannot be installed, and for MCP clients.
Knowledge bases are files the person owns; maintenance engines (neurokeeper) are a separate deterministic layer
copuppet calls, never copies.

**Prior art (2026-11-30; sources in the private record).** Ollama's desktop app serves only its own models; every
useful client accepts an OpenAI-compatible `/v1` URL (Open WebUI per-user via pip or uvx, Jan, Chatbox, Cherry
Studio; Copilot for Obsidian's custom provider), so no Ollama shim is needed. Obsidian plugins calling from the
renderer send `Origin: app://obsidian.md`; Obsidian's `requestUrl` (the plugins' no-CORS mode) sends none. There is
no shared Markdown spec beyond CommonMark and GFM: links, block ids, properties and daily notes differ per tool.
Knowledge-base MCP servers recur on search, read, write, move and delete (Basic Memory, obsidian-mcp variants,
Notion's official server, Logseq servers); the MCP spec leaves injection through tool results to the host and asks
for a human in the loop; Invariant Labs documents tool poisoning, rug pulls and shadowing. clig.dev: flags, then
environment, then project and user config; `--json`; meaningful exit codes; `NO_COLOR`; doctor commands are
validator lists with a non-zero exit.

**Red team 10 (2026-11-30; details in the private record).** FK-1 (high, confirmed): a drive could read
`.obsidian/plugins/*/data.json` (plugin API keys) and send it to Copilot; fixed at once (#103: note-app folders on
the default deny list). FK-2: an Origin allowlist authenticates nothing (every Obsidian plugin shares the origin)
and pushes a fixed token into a synced settings file. FK-3: environment variables above the profile can widen
capabilities. FK-4/FK-5: neurokeeper's backend writes outside the vault and some engines marked read-only write
caches (upstream issues). FK-6: frontmatter alias bombs and non-mapping frontmatter. FK-7: links and embeds
resolve outside the root or to denied files. FK-8/FK-9: rename rewriting clobbers or dangles, case and
Unicode-lookalike collisions, `key:: value` lines set properties silently. FK-10/FK-11: stdio MCP servers are
unconfined code; sampling and elicitation let a server reach Copilot or the person. FK-12: hosted servers carry
note content out through arguments; OneNote through Graph breaks C3. FK-13: doctor must not print secrets.

**Decisions (decide loop, 2026-11-30).**
1. **Obsidian plugins connect in their no-CORS mode**; `serve` keeps refusing any Origin (CM-49).
2. **copuppet's own small convention contract** (the same five seams as neurokeeper's: links, metadata, tags,
   store, write guard), read-only, tested against neurokeeper's fixtures; adopt neurokeeper's once it is fixed
   upstream (CM-51).
3. **MCP client v1: local servers, read tools and approved writes** (CM-53).
4. **Front end first: a better `copuppet chat` and documented GUI setups** (CM-49); the local approval page waits.
   (Amended by The app, 2026-11-30: the app is that page, CM-55 to CM-58.)

**Rules (planned unless marked).**
- **CM-49** (#104, #105) `copuppet chat` starts and resumes drives with inline approvals and `/runs`; tested setups
  for Open WebUI, Jan, Chatbox and Copilot for Obsidian (no-CORS mode); `GET /v1/models` stays accurate; `serve`
  still refuses any Origin.
- **CM-50** (#106) `~/.copuppet/config.toml` with named profiles; keys that enable a capability come only from flags
  or that file (the environment may only narrow; no config is read from the work folder or AGENTS.md); effective
  capabilities printed at start and written to the ledger; `--json` and documented exit codes everywhere;
  `NO_COLOR`; `doctor` prints paths, hashes, key names and pass or fail, never values or tokens, and `--live`
  respects pacing and the latch; `runs` lists, shows and verifies ledgers.
- **CM-51** (#107) A declared convention profile (link style, alias source, embed and block-id syntax, property
  format, tag syntax, daily-note path, attachments, exclusions); default CommonMark + GFM + wikilinks; an unknown
  flavour is read-only. Frontmatter is loaded without anchors or aliases, as a mapping only, depth- and size-
  bounded, dates as text; no YAML library means fail closed. Link and embed resolution yields candidates that each
  pass `Policy.resolve`; embeds are never inlined transitively. Read actions: notes by tag or property, outgoing
  links, backlinks, a note's properties. Note-app settings and caches are always denied (FK-1, enforced by #103).
- **CM-52** (#108) A rename rewrites only links the link graph resolved to the renamed note, refuses a target that
  exists case-insensitively or as a Unicode lookalike, shows one diff over every affected file with backups, never
  touches the root AGENTS.md, and reports links it cannot rewrite (for example in `.canvas` files).
- **CM-53** (#109) MCP servers are trusted configuration, like skins: local stdio Python servers only, installed into
  a copuppet-owned environment from hash-pinned requirements (no npx or uvx at start), run in a job object with an
  allowlisted environment and the work folder as the only root. Every tool is classified in the config as read,
  write or destructive; unclassified and destructive tools are denied in v1; write calls show the exact arguments
  and need the person's OK; data read from one server and written to another needs an explicit OK. Descriptions and
  schemas are pinned by hash and re-hashed on every list; a change suspends the server until re-approved. Copilot
  sees copuppet's own summary of each tool, never the server's text; results are byte-capped, fenced, redacted and
  charged; names are namespaced; sampling and elicitation are refused; control characters are stripped; every call
  is logged with a timeout. A classification is a trust statement, not enforcement, and the person is told so.
- **CM-54** (#110) neurokeeper engines run as fixed read actions: a fixed argument list per engine (Copilot never
  picks flags or paths), a temporary working folder for caches, the vault root pinned from the profile, never
  `--force`, and never an engine or mode that writes (`--fix`, `--apply`, `--adopt`); the output is DATA; fixes go
  through copuppet's own edit path, never through neurokeeper.

**Build order.** #105 (GUI setups), #104 (chat), #106 (CLI), #107 (contract and read actions), #108 (rename),
#109 (MCP client), #110 (neurokeeper engines).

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

**Built (0.1.6, #47).** `copuppet/rules.py`; the rules below are in docs/model-rules.yaml and claimed by
tests/test_rules.py. CM-8 is now enforced for the person's rules: both files are read fresh at every chat open.
- **CM-28** Fixed order: protocol, preferences (fenced), Always memory (fenced DATA), protocol restated; the
  hostile-rules invariant test runs on the fake backend.
- **CM-29** Budget: 40% of the I5 brief budget, at least 2,000 characters; over it the chat does not open and
  `/remember` refuses, with the reason; nothing is cut.
- **CM-30** A secret in a file goes out redacted with a visible warning; marker shapes (`<<<`, `>>>`, tokens) are
  refused, so a file cannot close a fence.
- **CM-31** Kept-chat surfaces: Always memory only after a yes for the run (chat asks once; other entry points
  withhold it and say so).
- **CM-32** `/remember`: one line under `## Always`; secrets refused; lock file, hash re-check, atomic replace.
Not yet: project AGENTS.md (#49), proposals and `recall` (#48); `ask` stays a single question without a brief.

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
  text (P6); a challenge or throttle notice returns a final 403 and latches (I12); streaming emits the complete, bound reply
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
   (Unchanged by CM-63: the latch stays final.)
6. **Streaming**: empty-delta heartbeats while Copilot types; errors as in-stream events; a client abort rotates the
   session.
7. **Pacing**: 6 turns per minute and 200 per day by default, configurable; a cap hit is a clear non-retryable error.
   Amended by CM-63 (2026-12-01): the per-minute limit and a full queue answer 429 with Retry-After when nothing
   went to Copilot for that request; the daily caps stay final (403).
8. **Egress**: budgets per conversation and per day, feeds charged; tool-call arguments with redaction markers are
   refused; temporary chats required; a first-run statement of what leaves the machine.
9. **Hosts**: bind the literal 127.0.0.1 with exclusive address use; Host must equal `127.0.0.1:PORT`; any Origin
   refused; no CORS or OPTIONS; threading server with socket timeouts, a connection cap and Content-Length limits;
   refuse to start when other users' interactive sessions are active.
10. **Packaging**: core command `copuppet serve` (standard library only), off until started, marked experimental.
    **C3 amended**: Copilot is still driven only through its UI; that UI may be exposed as a local API to clients the
    person starts.

## Context management (2026-11-30): prior art and what copuppet builds

How copuppet adds context to calls, tracks context rot, decides when to start a fresh context, and handles tools,
compared with the harnesses and agents that solved these first. Sources are the projects' own code and docs
(read 2026-11-30); "not confirmed" marks what the sources did not show.

### 1. Three layers of context, and who controls each
1. **The client's context** (opencode in provider mode; Python's own state in driver mode and the chat). The client
   decides what each request contains. opencode re-sends its whole conversation with every request and compacts it
   itself.
2. **copuppet's session**: the mapping from the client's conversation onto one Copilot chat, its counted characters
   and turns, its memory codes, its rotation triggers, its hand-over brief.
3. **The remote Copilot chat**: everything ever typed into one Copilot conversation stays in it. It cannot be
   shortened, pruned or summarised in place (gantry learned the same: local compaction shortens future prompts,
   never the remote conversation). The only compaction copuppet has is a **rotation**: a fresh temporary chat that
   starts from a hand-over brief.

Consequence for every design rule below: copuppet compacts by rotation, at a point it chooses, and the brief is the
whole of what survives.

### 2. Prior art, side by side

| | Trigger | Mechanism | Kept verbatim | Re-added after compaction | Tool outputs |
|---|---|---|---|---|---|
| **opencode** (`packages/core/src/session/compaction.ts`) | free room below 15% of the model's `limit` (at least 16k tokens); configurable `compaction.buffer`; a background summary starts ~60k tokens early | LLM summary in a fixed template: Objective, Requirements, Decisions, Work State, Next Move, Relevant Files, Important Context; a `compaction` agent model may write it | the recent tail (`compaction.keep.tokens`, docs example 15000) | instructions, AGENTS.md and setup are left out of the summary and sent fresh with the next request | clipped to 2,000 characters (start and end) in the summary transcript; then dropped; a too-long request is retried at 0.85, 0.7, 0.5, 0.35 of its size |
| **Claude Code** (docs: context window, costs, prompt caching) | near the window limit (`/autocompact` sets it); optional idle compaction | a structured summary replaces the history, sharing the system prompt and tools for the cache | not stated | CLAUDE.md, rules, auto memory, the 5 most recent files (large ones as paths), skills (capped), `compact` hooks | tool definitions persist in the system layer; old tool results are cleared (mechanism not confirmed) |
| **Codex CLI** (`codex-rs/core/src/compact.rs`) | 90% of the context window (`auto_compact_token_limit`) | "CONTEXT CHECKPOINT COMPACTION. Create a handoff summary for another LLM"; a token-budget mode that starts a fresh window without summarising | real user messages up to 20,000 tokens | the initial context (instructions, environment) rebuilt before the last user message | middle truncation per model policy (one default 10,000 bytes) |
| **aider** (`aider/history.py`, `base_coder.py`) | done history above `max_chat_history_tokens` = min(max(input/16, 1024), 8192) | background summary by the cheap weak model, falling back to the main model; recursion depth 3 | the newest messages up to about half the budget | the repo map (tree-sitter tags ranked by PageRank toward files in the chat, 1,024 tokens, x8 without files) | edits are plain-text blocks (SEARCH/REPLACE and other formats), not native tool calls |
| **SWE-agent** (`history_processors.py`, `tools.py`) | every step | no summary: observations older than the last N become "(n lines omitted)"; a polling option protects the prompt cache | the last N observations; tags can keep or drop one | not applicable | clipped at 100,000 characters with "<response clipped>"; the edit tool lints and refuses an edit that adds syntax errors |
| **OpenHands** (`openhands/memory/condenser/impl`, 0.30.0 and SDK) | more than `max_size` events (100, SDK 240), optionally a token count | LLM summary into one condensation event (tracks user context, state, tests, changes, dependencies, intent), or **observation masking** (older than the last 5 become `<MASKED>`), or head plus recent events | the first 1-2 events and a recent tail | the summary folds in the previous summary | masked or summarised |
| **gantry** (README) | the conversation length limit of M365 Copilot (undisclosed, dynamic) or a rate limit | rate limit: backoff in place; length limit: summarise progress, switch to a new session and resend | not stated | the summary as hand-over | idempotency: a non-idempotent action identical to the last successful one is skipped after a resend |
| **toolbridge** (`src/translation/tools/promptUtils.ts`) | 3 messages or 1,000 estimated tokens since the last system message (defaults) | re-insert the tool definitions into the conversation | not applicable | tool definitions | XML tool calls parsed tolerantly, also from streamed fragments |

### 3. What context rot means here
- **Chroma, Context Rot (July 2025, trychroma.com/research/context-rot)**: 18 models; performance grows unreliable
  as input grows, well before the context limit, even on simple tasks. Needles less similar to the question degrade
  faster; distractors hurt, four more than one; a shuffled haystack did better than a coherent one; LongMemEval
  (about 113k tokens full versus about 300 focused): every model scored higher on the focused form. Advice: filter
  context, distrust needle-in-a-haystack scores alone, measure on your own task at your real lengths with realistic
  distractors.
- **Lost in the Middle (Liu et al., arXiv 2307.03172)**: accuracy is highest when the relevant text is at the start
  or end of the input and drops in the middle. Chroma saw no notable position effect: the two disagree, so position
  is a hypothesis to measure (H-3), not a rule.
- **gantry** (the closest prior art, M365 Copilot through its web UI): the remote limit is undisclosed and changes;
  its defence is continuous local compaction, conservative thresholds that switch sessions before the limit
  (compact at 35k estimated tokens, roll over at 55k, budget 80k, at most 80 steps per conversation, at least 20
  before a rollover, a 240k-character fallback, the last 8 steps kept), limit detection as a fallback, and a
  checkpoint hand-over (summary, modified files, validation results). Each ended session records turns, estimated
  tokens, characters and the end reason for calibration. copuppet's numbers sit in the same range: rotation at
  about 189k characters (about 47k tokens at four characters per token), 26 turns.
- **toolbridge** re-injects tool instructions when the conversation since the last system message passes 3 messages
  or 1,000 estimated tokens (characters / 4), unless a recent message already carries the reminder; it never starts
  a new chat.

What this means for copuppet:
1. **Our memory codes are the easiest needle there is**: a unique token asked by its exact label, no distractors.
   Passing them proves the chat still holds text, not that Copilot still reasons well over it (H-1). They stay as a
   floor; the quality budget (CM-6) comes from a probe that uses paraphrase, distractors and a strict-format turn.
2. **Rot starts below capacity** (H-2): the capacity budget (`recall_chars * char_safety`) is a ceiling, not a target.
3. **Less is better**: every observation, file part and brief line costs quality, not just room. Sizing rules
   (CM-16, I5, CM-9) are quality rules.
4. **Signals beyond recall**: protocol rejects, repeated actions (loops) and latency rise as a chat degrades; they
   rotate before a recall check would fail (CM-4, CM-7).

### 4. copuppet as it was (code as of 0.1.4.1)
- **Units**: characters, measured. Calibration (method 2, three runs): prompts up to 127,960 characters accepted,
  recall at least 377,998 characters over 21 turns; adopted as `max_prompt_chars` 115,164 and `recall_chars` 377,998.
- **Rotation triggers** (`Session._trigger`): a limit notice; turns at `max_turns - margin_turns` (30 - 4 = 26,
  uncalibrated); counted characters at `recall_chars * char_safety` (0.5, so about 189,000 characters once
  calibrated); first-token latency per turn kind against its baseline (factor 4, twice in a row); a failed or twice
  refused memory check; an unusable reply (retry once in a fresh chat, then stop).
- **Rot detection**: three labelled memory codes planted at chat start, the oldest asked every 6 work turns, the
  next planted in the same prompt; a failure marks the work since the last passed check as suspect.
- **Hand-over brief**: driver rules, the goal, the plan Copilot stored, the last 5 steps as one-line notes (fenced
  as data, redacted, charged), the edit and write rules; the chat's own brief text; within 25% of the recall budget
  (I5).
- **Tool outputs** (driver observations): redacted, then clipped from the start to fit `max_prompt_chars`; Copilot
  pages further with `start_line`.
- **Files the person gives** (`feed`): numbered parts, acknowledged, refused when larger than 80% of the chat's
  budget; a rotation reports lost files.

### 5. Design rules (what we build)
Every rule has an id, a status and its tests in `docs/model-rules.yaml`; the conformance gate holds the build to
them (see Model as code). Statuses as of 2026-11-30.

**Triggers: when a chat is replaced.**
- **CM-1** (enforced) The remote chat is never assumed shortenable; compaction is a rotation to a fresh temporary
  chat seeded by a brief. Why: everything typed stays in the Copilot conversation (gantry's finding as well).
- **CM-2** (enforced) Capacity: rotate at `recall_chars * char_safety` counted characters (0.5, about 189,000 once
  calibrated) or on a limit notice. Why: opencode and Codex compact at 85 to 90% of a known window; ours is
  measured, not published, so the margin is wider.
- **CM-3** (enforced) Turns: rotate at `max_turns - margin_turns` (26). gantry caps at 80 steps; ours is lower until
  the rot curve says otherwise.
- **CM-4** (enforced) Latency: first-token time above four times the per-kind baseline, twice in a row.
- **CM-5** (enforced) Memory checks: three labelled codes at chat start, the oldest asked every 6 work turns with
  the next planted in the same prompt; a failure rotates and marks the work since the last pass as suspect.
- **CM-6** (planned, #8) Quality budget: the threshold is the smaller of capacity and the largest chat size where
  the rot probe passes (H-1, H-2).
- **CM-7** (enforced) Rot signals: two protocol rejects within six steps of one chat, or the same action twice in
  a row, rotate before the next step. Why: format drift and loops are the visible symptoms of a degraded chat.

**The brief: what survives a rotation.**
- **CM-8** (enforced; #47) Instructions are re-sent from their source at every chat open and never pass through a
  summary. Why: opencode's summary prompt leaves out instructions and AGENTS.md because the next agent receives
  current versions separately; Claude Code re-reads CLAUDE.md and memory from disk; Codex rebuilds the initial
  context.
- **CM-9** (planned, #73) Fixed sections, built by Python from state: goal, rules, plan and decisions (Copilot-kept,
  fenced as data), done steps by id, last observation, files in play, open questions, next step. Why: opencode,
  Codex and OpenHands all use a fixed template; ours is deterministic, so it cannot drift or invent.
- I5 (enforced) caps the brief at 25% of the recall budget.
- **CM-11** (planned, #73) The person's own messages survive verbatim, newest first, up to 20,000 characters (Codex
  keeps real user messages up to 20,000 tokens); older ones are counted, never paraphrased.
- **CM-12** (planned, #73) The last observation the next step depends on is carried verbatim, within a cap (the
  recent tail of opencode, aider and OpenHands).
- **CM-13** (planned, #73) Copilot keeps its working state as it goes (set_plan with steps, decisions and next
  move, bounded). No end-of-chat summary is asked from the chat being replaced: that chat is the one degrading,
  and its summary would be untrusted text written at its worst moment.
- **CM-14** (enforced) Duplicate guard: a create, write or edit identical in path and content hash to one
  already executed in the run is refused, also after a rotation (gantry's idempotency rule).
- **CM-33** (enforced, #7) Resume: `drive --resume LEDGER` continues the drive recorded in that ledger, in a
  fresh chat with the hand-over brief rebuilt from the ledger (goal, plan, step history). It refuses a chain that
  does not verify, a ledger without a drive, a finished drive and another work folder. Step ids continue after the
  highest recorded one, so nothing whose intent is recorded runs again (I2); a step with an intent and no result is
  shown as `unknown` and its change blocks a repeat (CM-14 extended to intents). After the red team (RD-5, RD-6): only an
  intact `*-drive.jsonl` in the runs folder is opened, nothing is repaired before the checks, a ledger without a
  recorded work folder is refused, ledger text is checked like Copilot input, and the person confirms the goal.
- **CM-34** (enforced, #7) What a resume needs is what the brief would show, and no more: the plan and each
  step's arguments as sorted JSON clipped to 120 characters, redacted, in the intent and result entries, also
  when `--keep-text` is off.

**Red team 2026-11-30 (summary; details in the private repository).** Two reviews of serve and of the driver
found ten and twelve issues; each fixed one has a test that fails without the fix
(tests/test_serve.py `test_rt*`, tests/test_redteam_2026_11_30.py). Rules they added or sharpened:
- **CM-26** sharpened: the egress question covers every system message, and an OK covers that exact text (only
  the `<env>` block may change); instructions with no recognisable file names are asked about too.
- **CM-36** (enforced) Provider transcripts use per-render random markers around every message.
- **CM-37** (enforced) Provider mode never rotates with a brief: a fresh chat gets the whole transcript, and a
  reply from a chat that lost it is discarded and asked again.
- **CM-38** (enforced) One backup per change, never overwritten; edits never write through a link.
- **CM-15** sharpened: a file is redacted whole before it is paged or searched, line count kept.
- **CM-14** sharpened: the duplicate guard keys on the resolved, case-folded path.
- **I12** sharpened: the latch is checked again on the worker, after a request waited, and before a re-ask.
- serve: pacing is taken before the budget is charged; a dropped chat is never reused by a turn still running;
  streams keep the real HTTP status until Copilot work starts (60 s at most); the token file is private (POSIX
  0600) and is rotated only after the port is bound.
Open from the review (tracked as issues): resume and personal-rules findings on the unmerged branches, a brief
budget for Copilot-written notes (I5), and the ledger chain being unkeyed (tamper-evident against accidents only).

**Prior art 2026-11-30 for 0.1.6 (planned rules; sources in the private red team record).**
- **CM-39** (enforced, #87) Brief budget per part: copuppet's own text, room for the person's rules and memory
  at their CM-29 maximum, and Copilot's notes in what is left. The notes shrink to fit, measured after redaction:
  the oldest steps go first, then every plan step is shortened evenly (to no less than 40 characters, all steps
  kept), and only then are the notes left out, with a line saying so. A `brief-fit` ledger entry records it.
- **CM-40** (enforced, #48) Memory is written only by the person: Copilot's `remember(text)` is a proposal,
  linted (no links or domain names, no always/never/ignore/must imperatives, no marker or action JSON shapes, nothing
  redaction would change, at most 200 characters), at most three per task, and settled at the end of the run: each is
  shown to the person with the files Copilot read, default No, and only a yes writes it (through `/remember`'s
  lock and budget). Without a person at a terminal (MCP) nothing is stored. `recall(topic)` reads a `### topic`
  under `## On request` by name only, with the person's OK on first use per run, at most five times, clipped to
  2,000 characters and redacted; topic names are never listed. Why: indirect prompt injection has written persistent memory in a shipping assistant (ChatGPT, 2024),
  and memory outlives the chat that wrote it.
- **CM-41** (enforced, #49) The work folder's AGENTS.md (root only in v1) is trusted by the hash of its absolute
  path and content, as direnv does: a terminal drive shows the full text with invisible characters made visible
  and asks once; any change asks again; with no person to ask (MCP) it is not sent, and the person is told. Approved
  text goes in a `PROJECT` fence after the person's preferences (it wins over them, never over copuppet's rules),
  redacted, inside the CM-29 budget; marker shapes are refused. Copilot cannot create or edit it (`edit-rules`).
  Trust records live in `~/.copuppet/project-trust.json`.
- **CM-42** (enforced, #66) Provider mode rung 2: `serve --allow-tool NAME` (repeatable; `read-only` = read, glob,
  grep, list) offers only those tools, and `--print-config` enables only those in the opencode agent. A fresh chat
  gets the full tool list with schemas and a nonce; a continued turn gets a short reminder with a new nonce. Copilot
  calls tools with exactly one JSON block (`{"nonce", "tool_calls": [{"name", "arguments"}]}`), parsed strictly:
  this turn's nonce, a named tool, arguments checked against the schema (required, types, no extra keys when the
  schema says so), no redaction markers, at most eight calls. One repair prompt quotes the error; a second failure
  is a clear non-retryable error and nothing runs. copuppet issues the call ids, returns OpenAI `tool_calls`
  (streamed only when complete), and hashes its calls and the client's echo of them the same way (CM-19); tool
  results go back fenced as DATA, and a result for an id copuppet did not issue starts a fresh chat. At start the
  person is told plainly that the check covers the form of a call, not its intent (prior art: the Hermes
  `<tool_call>` format and LiteLLM's prompt-injected functions, which both report parse failures as the main
  cost; toolbridge's re-injection of definitions).
- **CM-43** (planned, #6) Fixtures redacted at record time, strict replay, explicit re-record (VCR.py's model).
- **H-9** (open, #79) Whether visible probes change Copilot's work turns; literal canaries overstating retention is
  H-1 (RULER and NoLiMa show literal needles overstate long-context ability).

- **CM-35** (enforced, #10) MCP progress and cancel: one progress notification per executed step (step id,
  action, ok or refused, Copilot's reason clipped and labelled); a client cancel (`notifications/cancelled`) sets a
  flag the drive checks before each prompt and before each action, so a step either runs whole or not at all, and
  the ledger ends with `task-end` status `cancelled`. A pending write approval is declined at once. The worker
  stays busy until the drive has stopped, so the next call never shares the browser with it.

**Observations and files.**
- **CM-15** (enforced) Redact before sizing or clipping, so a clip cannot split a secret.
- **CM-16** (enforced) An oversized observation keeps head and tail (Codex truncates the middle; SWE-agent
  marks omitted output) with a marker naming the omitted lines and how to page, under a per-observation cap
  (default 12,000 characters).
- **CM-17** (enforced) Every step prompt re-states the catalog and the answer format: stronger than toolbridge's
  re-injection after 3 messages or 1,000 tokens, and cheap because the catalog is small.
- **CM-18** (enforced) Files go in numbered, acknowledged parts; a file larger than the room opens a fresh chat;
  files a rotation lost are reported.

**Provider mode (opencode owns the transcript).** opencode compacts its own history when free room falls below 15%
of the model's declared `limit` (at least 16k tokens), with a summary template, the recent tail verbatim and
instructions re-sent. So in provider mode there are two compactions: opencode's (it rewrites the transcript, the
prefix no longer matches, copuppet starts a fresh chat from the compacted transcript) and copuppet's own rotation
(it re-sends the current transcript into a fresh chat).
- **CM-19** (enforced) copuppet maps the transcript onto one chat by hash chain and sends only the new tail.
- **CM-20** (enforced) The printed opencode config declares `limit.context` so opencode compacts before the
  transcript outgrows a fresh chat: floor(min(max_prompt_chars, capacity budget) / 4 / 0.85) tokens, about 33,800
  with today's calibration. Why: a copuppet rotation must re-send the whole transcript in one prompt.
- **CM-21** (enforced) Every response reports usage estimated from what the remote chat holds (characters / 4),
  never zero: otherwise opencode never sees the chat fill up (H-4, H-5). Amended by CM-62: a stream carries the
  usage chunk only when the client asks (`stream_options.include_usage`, which opencode sends); non-stream replies
  always carry it.
- **CM-22** (enforced) A transcript too long for a fresh chat gets `context_length_exceeded`, so opencode
  compacts and retries (H-6).
- **CM-23** (planned, #79; decided 2026-11-30) Memory checks in provider mode are hidden turns the client never
  sees, counted against pacing, only once a chat holds more than half its capacity budget. Rung 1 runs without them.

**Verified against opencode 2.4.3 (stub provider, 2026-11-30, docs/evidence/opencode-2.4.3-probe.md).** One
session sends a title request (own system prompt, no tools) and then turns with a 33k-character system prompt that
carries the person's global instruction files, a skill list and local paths, and 12 tools. Compaction comes from the
reported usage or opencode's own estimate; it is one more user message with a fixed template, re-asked once and
then failed when the template is missing; afterwards the transcript restarts as a `<conversation-checkpoint>`
message. `context_length_exceeded` makes it compact and retry once. `x-session-id` is the same for every request
of a session, title included, so it groups but does not identify a conversation. `tool_call: false` does not
remove tools; `tools: {"*": false}` on a dedicated agent does.
- **CM-24** (enforced) Compaction requests pass through; the reply is checked for every template heading and
  re-asked once in the same chat, else a clear error.
- **CM-25** (enforced) Title requests are answered locally from the first words of the first message: no
  Copilot turn, and the first message is not sent twice. Narrowed by CM-64: only exact recorded templates count
  as title requests (a prefix match no longer does), and the latch applies.
- **CM-26** (enforced; decided 2026-11-30) The client's system prompt is egress with every fresh chat: its sources
  and size are shown at the first request and sent only after the person's OK at the console, remembered per source
  set (`~/.copuppet/serve-acks.json`); without a terminal it is declined.
- **CM-27** (enforced) Rung 1 config: an agent `copuppet` (primary, model bound, `tools: {"*": false}`).

**Hypotheses (the model's own tests).** H-1 to H-3 (rot curve, #8), H-4 to H-7 (opencode stub probe, #74) and H-8
(calibration, verified 2026-11-29) are in the register with their experiments; a hypothesis changes status only with
dated evidence.

## Model as code (2026-11-30)
The model is only useful if the build is held to it and the model itself is tested.
- **Register**: `docs/model-rules.yaml` lists every invariant (I1-I12), rule (CM-n) and hypothesis (H-n) with a
  status: enforced, partial (named gap plus issue), planned (issue), open (options plus issue); hypotheses open
  (experiment plus issue), verified or refuted (dated evidence). Constants the code must hold are bound
  (`binds`), for example `copuppet.session:Limits.char_safety = 0.5`.
- **Claims**: a test claims a rule with `@pytest.mark.model("ID")`.
- **Gate** (`tests/test_model_conformance.py`, runs in CI with every test): fails when an enforced rule has no
  claiming test, a partial one lacks its gap or issue, a planned one is claimed by a test (flip its status), a
  marker names an unknown rule, a bound constant differs from the code, a hypothesis lacks its experiment or
  evidence, or this document and the register name different ids.
- **Changing the model**: a rule change lands with its register entry and tests in the same PR; a constant change
  fails the gate until the model changes too. A PR that closes a rule's issue flips its status.
- **Testing the model**: hypotheses carry their experiments (rot curve #8, opencode stub probe #74); their evidence
  feeds back into rules (CM-6 from H-1 and H-2, CM-20 to CM-22 from H-4 to H-6).
- **First mapping (2026-11-30)** found untested invariants: I8 and I10 had no test; I2, I3, I4, I7, I11 and I12
  were partial. Closed in #69: I2, I3, I4, I7 and I12 enforced; the binding decisions (I8, I10, I11) became pure
  functions with tests, their page script is verified live only until it runs in CI (#76).

## Invariants (each claimed by tests; status in docs/model-rules.yaml)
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

## Build next (red team 2, 2026-11-29; all built; superseded by docs/roadmap.md)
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
Whether reply images auto-load (seen as text in one live run, not proven by network capture; #121); consumer memory across temporary chats; current per-message and turn limits; long
code blocks virtualised; the user-message node selector (to discover).
