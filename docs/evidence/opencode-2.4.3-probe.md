# opencode 2.4.3 against a stub provider (2026-11-30, #74)

Apparatus: `tools/opencode_probe.py`, a stub OpenAI-compatible server on 127.0.0.1 that logs every request and
answers with short fixed text (no Copilot). Client: `opencode-cli.exe run --standalone --archived` (opencode
v2.4.3, Windows), provider `@ai-sdk/openai-compatible`, model limit `context` set per experiment, `output` 4000.
Each experiment used a fresh session id.

| # | Setup | Observed |
|---|---|---|
| E1 | one message, defaults | two requests: a **title request** (own system prompt "You name conversations...", 1.9k characters, no tools, no max_tokens) and the turn (**33k-character system prompt**, 12 tools, max_tokens 4000, stream with include_usage). Headers carry `x-session-id` and `x-opencode-session` (same value) and `User-Agent: opencode/latest/2.4.3/cli`. |
| E1b | same, system prompt sources logged | the turn's system prompt holds opencode's own prompt, **the person's global instruction files** ("Instructions from: ..."), **a list of the person's skills** (also read from `~/.claude/skills`) and an environment block with local paths. |
| E2 | usage reported as 90,000 against context 100,000 | before turn 2 opencode sends a **compaction request** (one more user message: "You MUST summarize the conversation above into a structured summary...", with a fixed template: Objective, Requirements, Decisions, Work State with Completed/Active/Blocked, Next Move, Relevant Files, Important Context). A reply without the template gets one re-ask ("did not fill in the required summary template"), then the turn fails: "Compaction summary did not match the required template". |
| E2c | compaction answered with the template | accepted; the next request is a **rewritten transcript**: system plus one user message starting `<conversation-checkpoint>` (33.9k characters). A later compaction sends a second prompt: "Update the existing checkpoint ... into one consolidated summary". The session id is the same throughout, title request included. |
| E3 | the stub answers 400 `context_length_exceeded` above 40,000 characters | opencode **compacts (summary request without tools) and retries once** with the checkpoint transcript; when that is still too long the error goes to the person; no loop. |
| E4 | usage reported as zero; a 108k-character file attached; context 30,000 | opencode **compacts from its own estimate** before the file is ever sent in full (the summary transcript held 38k characters); then the checkpoint transcript, then the follow-up. |
| E5 | model `tool_call: false` | no effect: 12 tools still offered. |
| E6 | top-level `tools` map, the 12 core tools false | system prompt falls to 9.9k (the skill list goes with the skill tool), but 15 other built-in tools appear (automation, image and video generation, opencode session and worktree tools). |
| E7 | top-level `tools: {"*": false}` | **no tools**; system prompt 9.7k (opencode's prompt, the global instruction files, the environment block). |
| E8 | an agent `copuppet` (mode primary, model bound, `tools: {"*": false}`), run with `--agent copuppet` | no tools, 9.7k system prompt; other agents and providers keep their tools. |

**E9 (copuppet serve, fake Copilot, 2026-11-30).** opencode 2.4.3 with the printed config and `--agent copuppet`:
the token is read through `{file:~/.copuppet/serve-token}`; streaming answers arrive; no tools are offered; the
title request is answered locally (the fake Copilot saw two turns for two messages); the second turn sent only the
new message (9 characters) into the same chat; the console listed the instruction file and environment block and
asked before the first send.

**E10 (copuppet serve, real Copilot, 2026-11-30).** The 0.1.5 code (main at 4bb50b2), the calibrated private
skin (Microsoft Copilot, model label Auto, temporary chats), opencode 2.4.3 run from a scratch home folder and an
empty work folder (so no personal instruction files), the printed config with the token inline, `--agent
copuppet`, two `opencode run` turns in one session. Both answers came back from Copilot and were correct (the
second, asked for in Dutch, was in Dutch). The ledger shows one temporary chat; the first prompt held opencode's
instructions and the message (1,896 characters), the second only the new message (46 characters); both replies
bound and complete; the title request never reached Copilot. The egress question listed the environment block
(1,716 characters of opencode instructions); it was answered yes by the test wrapper, and that acknowledgement was
removed afterwards so a real first run still asks.

**E11 (serve after the red team fixes, real Copilot, 2026-11-30).** Main at 5bb9c48 (#86: per-render message
markers, egress keyed on the exact text, no brief rotation), the same setup as E10. Turn 1 (three primary colours)
and turn 2 ("which of those is the colour of the sky?", answered "blue" from the chat's own context) ran in one
temporary chat: 2,208 characters, then only the new message (50 characters); both replies bound and complete.
Copilot read the marker format without comment. The test acknowledgement was removed again.

**E12 (rung 2 tool calls, real Copilot, 2026-11-30).** `serve --allow-tool read-only` (opencode 2.4.3 offered
glob, grep and read), the same scratch setup, a README.md holding a test word. First wording of the contract: one
run answered "I don't have access" in plain text, a second called `read` and answered correctly. After the contract
said plainly that the coding tool runs each call and that Copilot should call a tool instead of claiming no access,
three of three runs used the tools (read; a folder listing; grep) and answered correctly, each in two turns of one
temporary chat (about 5,400 characters, then 580 to 730) with no repair prompt. Copilot's code block came back
labelled JSON and was parsed from the rendered block.

What this settles in the model (docs/model-rules.yaml): H-4 to H-7 verified; CM-20 to CM-22 refined; new rules
CM-24 (compaction template), CM-25 (title requests), CM-26 (the client's system prompt is egress), CM-27 (the rung 1
agent).
