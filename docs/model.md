# copuppet model: chat lifecycle, calibration, and driver mode (v2)

v2 (2026-11-29) folds in a red team of v1: every finding is either fixed below or listed under "Open". Scope: how
much a Copilot chat can hold, when to rotate, and how to reverse roles so Copilot plans while Python executes.

## Principles
- **P1 Python owns all state**, including the plan. A chat is a disposable worker.
- **P2 Measure, do not assume.** Limits are calibrated (n >= 3, keep the minimum, dated, keyed) or marked as
  uncalibrated conservative defaults.
- **P3 Deterministic decisions.** Rotation, validation and stopping are rules over counted facts.
- **P4 Untrusted both ways.** Replies are untrusted input; everything sent leaves the machine.
- **P5 Fail closed, with a reason.** When a precondition cannot be proven (temporary chat, signed in, same model),
  the harness stops instead of continuing in a weaker state.

## Backend contract (v2)
```
probe()                -> Probe{temporary, signed_in, model_label, markers[], reply_count, url}
new_chat(temporary)    -> ChatHandle{chat_id (local), started_at}       # fails closed if temporary not proven
send(chat, prompt)     -> Reply{text, code_blocks[], complete, prompt_chars_accepted,
                                type_s, first_token_s, gen_s, markers[], model_label}
close()
```
- **Fail closed (I7):** before every send, `probe()` must show temporary chat AND signed in AND the expected model
  label; otherwise stop (anonymous and normal chats are different tiers and are stored or memory-eligible).
- **Newline-safe input:** never `keyboard.type` a "\n" (it presses Enter and submits fragments). Lines are typed
  with Shift+Enter between them, or pasted; the editor content is read back and compared (normalised whitespace)
  before submitting; a mismatch stops the turn (`prompt_chars_accepted` records what the editor holds).
- **Timing split:** browser start and sign-in are session costs; per turn: `type_s`, `first_token_s` (busy marker
  appears), `gen_s` (busy gone to complete). The reply timeout starts after typing.
- **Reading code:** code blocks are read from the last reply's DOM (`pre code`, `text_content`), never from rendered
  `inner_text` (fences disappear, Copy labels appear, collapsed content is dropped). `code_blocks[]` is the count
  and content.
- **Mid-run sign-out** is its own error: "signed out; next: sign in in the copuppet window", not "re-run discovery".
- **One run per profile:** a lock file in the profile directory; a second run stops with the holder's pid.

## Entities
| Entity | Holds |
|---|---|
| `Session` | backend, skin, Policy, Limits, Ledger, current Chat |
| `Chat` | chat_id, started_at, turns, chars_in, chars_out, canaries[], model_label, state |
| `Turn` | prompt hash and length, Reply, markers, timing split |
| `Task` | goal, constraints, Plan, step budget, status |
| `Plan` | ordered steps held by Python; changed only through the `set_plan` action |
| `Action` | step_id, nonce, name, args, side-effect class, result reference |
| `Observation` | hash, bytes, redactions applied, source paths |
| `Policy` | file allowlist and deny globs, write root, side-effect classes allowed, bytes-out budget, egress allowlist |
| `Limits` | keyed by (skin, signed_in, model_label, locale); samples[] {n, min, date}; max_prompt_chars, max_turns, recall_turns, recall_chars |
| `Ledger` | hash-chained JSONL; intent written before execution, result after |

## Chat lifecycle
States: `NEW -> BRIEFING -> ACTIVE <-> AWAITING_CONFIRM / PAUSED_HUMAN / RETRYING -> ROTATING -> CLOSED`, and
`FAILED` (unrecoverable: UI changed, signed out without a person, model changed under the run).
- `BRIEFING`: the brief is sent; ACTIVE only after an acknowledgement that echoes the turn nonce and one rule.
- `PAUSED_HUMAN`: sign-in or a challenge; the run waits for a person and never retries through a challenge.
- `RETRYING`: at most once per turn, in a NEW chat (retrying in the same chat duplicates the prompt in context).

**Rotation triggers** (first match wins):
1. a limit marker (skin, per locale);
2. a recall check fails: **N single-use canaries** planted at different depths, each asked once (a correct answer
   re-plants the token, so a canary is never reused), plus a **rule probe** (ask back one output-contract rule);
3. `turns >= max_turns - margin`;
4. counted characters `>= recall_chars * 0.5` (chars are not tokens; JSON, code and Dutch are denser; hidden
   context such as the system prompt, web grounding and memory is uncounted);
5. `first_token_s` (not total seconds) above `factor * typical` for n consecutive turns;
6. the model label changed (I9).
**Rotate:** new temporary chat; hand-over brief from the Ledger and Plan (goal, constraints, plan, last N actions and
results); new canaries (never copied from the old chat, I4). The brief must stay within 25% of the recall budget (I5);
if it cannot, stop and say the task state is too large.
"Temporary chats are not listed in history" is what can be checked; whether the service stores them is not.

## Calibration (`copuppet calibrate`)
- Keyed and dated as `Limits`; **n >= 3** runs per measure on different occasions; keep the minimum; record variance.
- Measures, separately: `max_prompt_chars` (payload ladder, editor read-back by normalised content, not length);
  `max_turns` (tiny turns until a limit marker); `recall` (single-use canaries at depths, driver-like filler: JSON,
  code, prose, in the user's language); temporary-chat and memory semantics (does a fact told in a normal chat show
  up in a temporary chat, and the reverse); `typical first_token_s`.
- **Pacing and stop rules:** human-scale pauses between prompts; a hard prompt budget per run; stop immediately on any
  throttle, captcha or challenge marker and record it; never retry through it.

## Driver mode (roles reversed)
```
Python: brief (goal, rules, action catalog, output contract, turn nonce) --> Copilot
Copilot: exactly one code block: {"nonce": "...", "step_id": "...", "action": "...", "args": {...}, "why": "..."}
Python: complete? -> exactly one code block (DOM) -> strict JSON -> nonce matches -> schema -> Policy -> execute once
Python: observation (redacted, trimmed, wrapped as data) --> Copilot ... until finish or a stop rule
```
- **Catalog:** fixed functions with JSON schemas and side-effect classes: `read_file`, `list_dir`, `search_text`
  (read, allowlisted paths), `set_plan{steps}` (Python stores the plan, P1), `write_file{path,text}` (only inside the
  run's output folder, never code or hooks, confirm), `ask_user{question}`, `finish{answer}`.
- **Invariant gates:** I1 execute only when complete AND nonce matches AND exactly one code block; I2 a step_id
  executes at most once (Ledger); I3 every prompt is logged before it is sent; I8 reply count is exactly one more.
- **Paths (Windows):** resolve, then require inside the root; reject reparse points and junctions, alternate data
  streams (`name:stream`), UNC and device names, 8.3 aliases; writes only below the output folder (I6).
- **Exfiltration:** observations pass a secret scan and redaction before sending; deny globs (`.env`, `.git/`, keys,
  credentials); a bytes-out budget per run; Playwright routes block requests to non-allowlisted hosts (so images or
  links rendered in a reply cannot beacon out).
- **Social engineering:** `why`, `ask_user` and `finish` text is shown to the person labelled as Copilot output,
  never as instructions.
- **Loops:** stop on repeated action, A-B-A-B cycles, and N steps without plan progress.
- **Format refusal:** one corrective prompt naming the broken rule; the second failure stops the run.

## Invariants (each a test on a fake backend)
I1 no execute unless complete, nonce match and exactly one code block. I2 at-most-once per step. I3 prompt logged
before send. I4 a canary never appears in a later prompt. I5 brief <= 25% of the recall budget. I6 resolved paths
inside the root, no reparse points. I7 temporary chat and signed in asserted before each send. I8 reply count is
before + 1. I9 model label unchanged, else recalibrate or stop.

## Testing without the live service
`FakeBackend` (scripted replies, markers, failures) for the lifecycle, driver loop and invariants; recorded DOM
fixtures (HTML snapshots of real pages, with no message text) for selector and extraction tests; ledger replay.

## Build order
1. Backend contract: chat-scoped session, probes, fail-closed temporary and sign-in, newline-safe input with
   read-back, timing split, profile lock.
2. Ledger, FakeBackend, DOM fixtures, invariant tests.
3. DOM code-block extraction and the turn nonce.
4. Minimal calibration: prompt cap, temporary-chat and memory semantics, model label (n >= 3, minimum kept).
5. Lifecycle and rotation with single-use canaries and the rule probe.
6. Driver mode read-only (allowlist, secret scan, egress block), then writes with confirmation.

## Verified live (2026-11-29)
- The temporary-chat control is a toggle (`aria-pressed`); a second click switches it off, so it is clicked only when
  off and then proven on.
- Shift+Enter makes a newline without submitting; the editor adds zero-width characters (U+200B U+200C) at line ends,
  which the read-back comparison ignores.
- Switching temporary chat on re-renders the editor: keystrokes typed within ~2 s are lost (wait, then retype once).
- Code blocks are a component (`role=group`, "Code Preview") whose code sits in a "Code editor" textbox; read with
  `inner_text` (one div per line). The rendered reply text glues the language label to the code.
- Completion by "busy gone and text stable" works; first token typically under 0.1 s, generation ~4 s for short replies.

## Open (not verified)
Whether reply images auto-load; consumer memory across temporary chats; current per-message and turn limits;
whether long code blocks are virtualised (only visible lines in the DOM).
