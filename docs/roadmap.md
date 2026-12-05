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

## 0.1.8: documents, provenance, updates (released 2026-12-05)
What a fresh user expects of a modern assistant. The ideas come from prior art (opencode, Claude Code, GitHub, Fluent
2, Microsoft's markitdown), red-teamed twice: red team 18 on 2026-12-01, red team 19 and prior art 2 on 2026-12-03.
The work goes in this order. Each step's rules land with it (docs/model.md, Skills and documents; seam map v5).
1. **Word files** (#151 S4, PR #169; built). It merges only together with **#170, the red team 19 hardening**:
   - a complete read-back compared with the content (CM-84);
   - structure text neutralised (CM-81);
   - labels from the resolved path (CM-69);
   - full link targets on the card;
   - content errors that never end a run;
   - copuppet's guidance outside the data frame (CM-88).
2. **Excel, PowerPoint and PDF writers** (#151 S5; CM-83 for all four formats; built):
   - Excel:
     - every formula is listed on the card;
     - formulas that reach outside the file are flagged (external links, connections, WEBSERVICE, HYPERLINK, RTD,
       DDE, other workbooks);
     - strings are never turned into formulas.
   - PDF through Typst:
     - a pinned version;
     - content passed as one JSON string through `sys_inputs` and decoded in a fixed template;
     - no package downloads;
     - job object limits.
3. **Terminal and CLI** (S7), **extras, doctor and installer** (S8, CM-87): built. The docs (S11) follow. The
   drive's `--attach` waits for the app's attachment store (S6).
4. **The app** (S6, CM-86): attach, the cards, single-use downloads (built). Mark-of-the-Web on the downloaded
   copy depends on Edge; the file in the output folder always carries copuppet's own mark.
5. **User skills** (S9) in the Agent Skills format: copuppet's keys go under `metadata`, `requires` is per part, and
   scripts never run (CM-75, CM-90).
6. **The rest of 0.1.8:**
   - #149 diffs;
   - #150 chips;
   - #152 provenance;
   - #153 update notifications and `copuppet update`;
   - #154 a usage meter;
   - #155 undo;
   - #138 the live installer check: Windows Sandbox runs on 2026-12-04 found setup not waiting for sign-in
     (#198), setup questions hidden behind Edge (#202), documents failing under uv's launcher (#203) and the
     Start-menu app not starting (#206); the candidate passed on a second PC on 2026-12-05.
7. **Office automation** (S10, CM-85): built; Word to PDF recorded live on 2026-12-03 (#196).

**Golden path** (operator, 2026-12-03): onboarding ends in a GUI. The wizard recommends copuppet's app, offers
Open WebUI second and the terminal as the advanced choice.
- #178: the deployment state and a start-up check, so a bare `python -m copuppet` opens the chosen GUI (built).
- S6: documents in the app.
- #180: the wizard installs and locks down Open WebUI when it is chosen (CM-96; built, live 2026-12-03, #195).
- #182: documents in Open WebUI go through a copuppet tool. copuppet's worker and card do the checking, and Open
  WebUI's own extraction is off (CM-97; enforced, live 2026-12-03).
- #178 and S6 carry the default experience and are not deferrable. #180 and #182 may move to 0.1.9 if 0.1.8 runs
  long.

Deferral line if 0.1.8 runs long, last first: S10 Office, then #154, then #150, then S9 user skills, then PDF writing
(PDF stays read-only), then PowerPoint writing; each moves to 0.1.9. Not deferrable: steps 1, 2 (Excel), 3 and 4,
because they carry the containment, the approvals and the default experience.

Done when:
- the conformance gate is green;
- CM-83 and CM-84 are enforced for every format that ships;
- H-11 (Copilot's content JSON passes the schema) is measured in live runs (measured 2026-12-04, docs/evidence/h11-2026-12-04.md; open as #204);
- one live drive per format is recorded as evidence (docx, xlsx, pptx and pdf on 2026-12-04, same file).

## 0.1.9: contracts and seams
The seam map in docs/model.md (v5) lists each seam's contract and open gaps. 0.1.9 closes the gaps that are not
document-specific, contracts first. The decide loop follows them as their first real user. Ports, front ends and
knowledge moved to 0.1.12 on 2026-12-04 (operator), except #119, which triage in 0.1.10 needs.
- **Contracts:**
  - #171 a JSON Schema per action, MCP tool hints and refusals with a next step (CM-89);
  - #172 the contained worker behind an operating-system boundary (CM-78);
  - #173 deciding which actions policy may approve (CM-92);
  - #122 one ledger schema (CM-70);
  - #88 keying the ledger chain and anchoring its head outside copuppet's folder (CM-91).
- **#175 The decide loop** (CM-93, CM-95; operator, 2026-12-03). Decisions in the person's register are asked in
  dependency order, keystone first. Each question has cited context, what it unblocks, several options and a
  recommended path. Only the person records an answer. See docs/model.md, Work loops.
- **Evidence gaps:**
  - #204 document drives: strict-json envelope failures and runs that stop before writing (H-11);
  - #208 the app page test that flakes in CI (2 in 100 runs), kept open until CI runs clean;
  - #79 hidden memory checks in provider mode;
  - #6 replay fixtures from real runs;
  - #8 and #9 calibration.
- **Knowledge:**
  - #119 the knowledge read port (CM-66), because triage in 0.1.10 needs it.
- **Open WebUI:** #201 hide copilot-local from the model list, keeping titles local.

## 0.1.10: mail, read and triage
- #158 Outlook mail: read and triage. Classic Outlook first, Graph as the fallback; never sends.
- #176 The triage loop (CM-93, CM-94; operator, 2026-12-03). Triage is the reason to read mail, so they ship
  together. Mail, documents and attachments go into the todo register, one proposal per item (add context, new,
  supersede, no action), and the person accepts each line on one card. Needs #119 (0.1.9).

## 0.1.11: mail drafts
- #160 Reply drafts to the sender, plain text, never sent.

## 0.1.12: ports, front ends and knowledge
Moved from 0.1.9 on 2026-12-04 so that 0.1.9 holds the contracts and the evidence.
- **Ports and front ends:**
  - #127 the ports remainder (CM-60);
  - #125 the reference-client contract (CM-65);
  - #120 an ACP adapter (CM-67);
  - #105 tested front-end setups;
  - #106 CLI profiles;
  - #73 hand-over brief v2.
- **Knowledge:**
  - #107 and #108 notes;
  - #109 an MCP client;
  - #110 neurokeeper engines.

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
- #174 Per-value provenance labels (CaMeL and FIDES style) and Meta's Rule of Two, instead of taint per
  session. Research first.

## Release rule
Every release passes the full test suite (Windows and Linux, Python 3.10 and 3.13), including the replay
fixtures. The steps: a PR with the version and changelog, CI green, merge, tag; then the owner publishes the GitHub
Release (`gh release create vX.Y.Z`), and the release workflow publishes to PyPI through Trusted Publishing
(RELEASING.md). A release is always asked for first; it is never folded into another change.
