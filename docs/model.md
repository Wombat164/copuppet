# copuppet model: chat lifecycle, calibration, and driver mode (v3)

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

## Invariants (each a test on the fake backend)
I1 execute only when complete, bound, nonce match, exactly one code block. I2 at most once per step, keyed on intent.
I3 prompt logged before send. I4 no canary token from an earlier chat or an asked one in a later prompt. I5 brief
<= 25% of the recall budget, enforced. I6 paths inside the root. I7 temporary and signed in before each send.
I8 exactly one new reply node per turn (identity marks, not counts). I9 model label non-empty and unchanged.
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
