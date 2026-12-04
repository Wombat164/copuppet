<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/Wombat164/copuppet/main/docs/brand/lockup-dark.svg">
    <img src="https://raw.githubusercontent.com/Wombat164/copuppet/main/docs/brand/lockup-light.svg" alt="copuppet" width="360">
  </picture>
</p>
<p align="center"><em>You hold the strings; Copilot moves.</em></p>
<p align="center">
  <a href="https://github.com/Wombat164/copuppet/actions/workflows/test.yml"><img src="https://github.com/Wombat164/copuppet/actions/workflows/test.yml/badge.svg" alt="Tests"></a>
  <a href="https://pypi.org/project/copuppet/"><img src="https://img.shields.io/pypi/v/copuppet" alt="PyPI version"></a>
  <a href="https://scorecard.dev/viewer/?uri=github.com/Wombat164/copuppet"><img src="https://api.scorecard.dev/projects/github.com/Wombat164/copuppet/badge" alt="OpenSSF Scorecard"></a>
  <a href="https://github.com/Wombat164/copuppet/blob/main/LICENSE"><img src="https://img.shields.io/badge/licence-MIT-blue" alt="Licence: MIT"></a>
</p>

Drive Microsoft Copilot from a deterministic Python harness, the way a normal user does: through its own
window, in the user's own signed-in session. No API, no Microsoft Graph, no admin rights, no licence setup.

The idea is a two-part harness. A deterministic Python **driver** owns the plan, the inputs, the checks and
the record. Copilot is the **co-harness**: a flexible but unreliable language model that the driver asks for
the fuzzy parts (rewording, summarising, classifying, drafting) and never trusts blindly.

> Status: early. The `edge` backend works end to end, headless by default; the `winapp` backend is not
> implemented yet.

Start it:

```
python -m copuppet                 # opens the window you chose at setup: the copuppet app, unless you chose otherwise
```

The first time, copuppet offers its setup: it learns Copilot's page once (you sign in and answer a few questions)
and asks how you want to use it. A window is recommended: the copuppet app (see "The app" below). After an update
it offers only the setup steps that are new. Advanced users can choose the terminal instead; then
`python -m copuppet` opens a chat in the terminal (type, Copilot answers; /help, /new, /quit).

copuppet finds your skin by itself: `--skin DIR`, else `COPUPPET_SKIN`, else the default you set once with
`python -m copuppet config set skin DIR`, else the only skin under `~/.copuppet/skins/`. Every command's
`--help` ends with examples.

Three more ways in, one engine:

```
copuppet ask "Name one primary colour, one word." --skin DIR          # one prompt, one reply
copuppet drive "Does the shopping list have enough lemons for the cake?" --root DIR --skin DIR
copuppet mcp --root DIR --skin DIR                                     # the same, as an MCP server (stdio)
```

- **ask**: one prompt in a fresh temporary chat; the reply as text or JSON.
- **drive**: roles reversed. Copilot plans; copuppet executes a fixed set of actions (list, read, search, keep a
  plan; writes only with `--allow-writes`, each one confirmed by you) inside the work folder, and shows you
  Copilot's reasons as it goes. You talk to copuppet, never to the Copilot window: typing there would break the
  link between each prompt and its reply.
- **mcp**: lets another agent hand work to Copilot through the tools `copilot_ask`, `copilot_turn` (a long session
  that checks the chat's memory and moves to a fresh chat by itself) and `copilot_drive`. Install with
  `copuppet[mcp]`. The work folder and whether writes are allowed are fixed when you start the server; a tool
  call cannot change them. Writes are offered to the client as a confirmation question and declined when the
  client cannot ask one.

Before relying on long sessions, measure your own Copilot: `copuppet calibrate` sends about 6 to 10 paced prompts
and records the longest prompt the editor accepts and how far back a chat still remembers. One run a day is the
default, so calibration never uses up your daily Copilot allowance. From the first run on, sessions and `serve` use
the measured values provisionally (the smallest minus 10%); from three runs on they use them fully
(`--more` takes up to three runs now). It stops at once on any captcha, throttle or limit notice.

Give Copilot a document to read, then ask about it:

```
python -m copuppet ask "What changed in the backup schedule?" --file notes.md
python -m copuppet                 # in the chat: /file notes.md, then ask your question
```

The file goes in numbered parts under the measured prompt size, with secrets redacted; a file larger than one
chat can hold is refused with a pointer to `drive`, where Copilot reads files page by page itself.

Your own rules and facts in every chat: `~/.copuppet/AGENTS.md` (how you want answers, in the
[AGENTS.md](https://agents.md) format) and the `## Always` lines of `~/.copuppet/MEMORY.md`. In the chat, `/rules`
opens your rules, `/remember TEXT` adds a fact, `/memory` shows them. Both go to Microsoft at the start of every
chat (`chat` and `drive`; `ask` sends only your question), so keep secrets out: copuppet redacts any it finds and
tells you. They are preferences: they never change what copuppet allows or how it checks Copilot's answers.
In a drive, Copilot may propose facts to remember; you decide on each at the end, and nothing is stored without
your yes. Topics under `## On request` in MEMORY.md (each a `### heading`) are read only when Copilot names one and
you allow it.
A drive also offers the work folder's own `AGENTS.md` as project preferences: the first time (and after every
change) copuppet shows you its full text and asks; over MCP it is never sent. Copilot cannot edit that file, and
copuppet never runs commands it names.

Let Copilot create or edit markdown and text files, each change approved by you:

```
python -m copuppet drive "Fix the typos in guide.md" --root C:\work\docs --allow-edits
```

You approve the diff copuppet renders from the result (invisible characters shown), never Copilot's own text;
an edit needs the exact existing text, found exactly once; new files never overwrite; the original is backed up
under `~/.copuppet/backups` first. Only `.md` and `.txt` in the work folder; agent instruction files such as
`AGENTS.md` carry a warning in the approval.

With `--code python`, Copilot may also run short Python scripts that only compute over files it names (for
example counting or comparing across many notes in one step); the script never touches files, commands or the
network itself.

With `--code powershell`, Copilot may propose short read-only PowerShell scripts; you approve each one from a
one-line summary of the commands and paths it uses. `--system-read services` (or processes, eventlog, hotfixes,
network) also lets them read that part of this PC; whatever they read goes to Copilot.

What `drive` will not do: leave the work folder (links, junctions, alternate data streams, network and device
paths are refused), read `.env` files, keys or credentials (they are not even listed), write code or scripts, or
send secrets it finds in files (they are redacted before anything leaves the machine). Every step is recorded in
a hash-chained ledger under `~/.copuppet/runs`.

A drive that stopped (step budget, format errors, a closed window, Ctrl+C) can go on where it was:
`python -m copuppet drive --resume LEDGER --root DIR` with that drive's ledger. Copilot gets the goal, the plan and
the steps already done in a fresh chat; no recorded step runs again, and a change that was started but not
confirmed is never repeated blindly.

## Install on Windows

Download `install.ps1` from the latest release, then in the folder you saved it to:

```
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

It installs everything in your user account (no admin, nothing runs at startup), asks before each download, and
then starts the wizard: it checks what is needed, sets up your Copilot page once (sign in when the Edge window
asks; setup waits for you), and lets you choose how to use copuppet: its own small window (recommended), Open
WebUI, Chatbox, or the terminal. A Start-menu window that stops with an error stays open until you press Enter, so
you can read why. Run it again, or `copuppet install`, to repair;
`copuppet doctor` checks everything and changes nothing. If your organisation blocks scripts, the same works with
Python: `py -m pip install --user "copuppet[edge,mcp,docs]"`, then `py -m copuppet install`. To remove it again:
`powershell -ExecutionPolicy Bypass -File .\install.ps1 -Uninstall` (your settings stay in `~\.copuppet`).

## From Python

```python
import copuppet

print(copuppet.ask("Name one primary colour, one word."))          # one question, one answer

with copuppet.Copilot() as cp:                                       # the skin is found as in the CLI
    print(cp.ask("What changed in the backup schedule?", files=["notes.md"]))
    chat = cp.chat(brief="You help with service management questions.")
    chat.say("Remember the number 41.")
    print(chat.say("Which number did I ask you to remember?"))

with copuppet.Copilot(root="C:/work/docs", allow_edits=True) as cp:
    result = cp.drive("Fix the typos in guide.md")                    # you approve each edit in the terminal
```

Every call takes the safe path: replies are tied to their prompt, secrets are redacted before anything is sent,
and an unusable reply raises `copuppet.CopilotError` with the reason instead of returning half an answer. Answers
behave like strings and carry the full reply in `.reply`; treat them as untrusted text.

## How it works

```
your script --> driver (deterministic) --> backend --> Copilot's own UI
                  ^  checks every reply      |           (Edge or the Windows app)
                  +--------- text -----------+
```

- **Backends** talk to one Copilot surface each:
  - `edge`: Copilot in the installed Microsoft Edge, via Playwright with a persistent profile. The user signs
    in once, themselves; replies are read as text.
  - `winapp`: the Windows Copilot app, via Windows UI Automation. More fragile; the app has no documented
    element IDs.
- **Skins** are configuration as code: the selectors, window paths, timings and prompt templates a backend
  needs for one environment. The engine ships only an example skin; real skins live outside this repository,
  so a UI change is a config change, not a code change.
- **Every reply is untrusted text.** The driver validates it against what it asked for; it never executes it.

## Requirements

Everything installs in your own user account: no admin rights, no system-wide installer, no service.

- Windows 10 or 11, a normal user account
- Python 3.10 or newer, from the python.org per-user installer or `winget install Python.Python.3.13 --scope user`
- For `edge`: `pip install --user "copuppet[edge]"`. It drives the Microsoft Edge that Windows already has, so no
  browser download (`playwright install`) is needed.
- For `winapp`: the Copilot app and `pip install --user "copuppet[winapp]"`

If your PC blocks access to PyPI, download the wheels elsewhere (`pip download "copuppet[edge]" -d wheels`) and
install them with `pip install --user --no-index --find-links wheels "copuppet[edge]"`.

### On a managed PC

- Use `python -m pip install --user "copuppet[edge]"` when `pip.exe` is blocked, and `python -m copuppet ...` for
  every command: a `--user` install puts `copuppet.exe` in a Scripts folder that is usually not on PATH, and an
  unsigned launcher may be blocked. `python -m copuppet` needs neither.
- A refused remote-debugging port does not matter (copuppet launches Edge through a pipe). If a policy blocks that
  pipe, or blocks the Node.js runtime that Playwright runs (`playwright/driver/node.exe`), the `edge` backend cannot
  run on that PC.

## First run: a skin for your Copilot

The easy way: let copuppet build it.

```
python -m copuppet setup                                   # consumer Copilot
python -m copuppet setup --url https://m365.cloud.microsoft/chat   # Microsoft 365 Copilot Chat
```

An Edge window opens; sign in if it asks. copuppet finds the prompt box itself, sends one harmless test message,
and asks you a few yes/no questions about what it highlights (the temporary-chat switch, your account). It stops
when it is unsure, writes the skin to `~/.copuppet/skins/`, and makes it your default. Run it again when Copilot's
page changes.

By hand, for other cases: selectors depend on which Copilot you use and change with its updates.

```
python -m copuppet init-skin MYSKIN            # a copy of the example, with REPLACE placeholders
python -m copuppet discover --out MYSKIN/discovery --url URL-OF-YOUR-COPILOT   # sign in once, by hand
python -m copuppet check --skin MYSKIN         # after filling in the selectors from the discovery output
```

Then make it the default (`python -m copuppet config set skin MYSKIN`) or keep it in `~/.copuppet/skins/`, and
`python -m copuppet` opens a chat with no flags.

Keep your skin outside any public repository. The discovery tool takes the same profile lock as copuppet runs,
so it never opens a profile that a run is using.

Two more guards in the skin: `account_text` makes copuppet run only in the account whose name or tenant contains
it (checked locally, never sent), and copuppet types only on the Copilot host of the first usable page (or the
skin's `hosts`). A Copilot without temporary chats is declared with `temporary: unavailable` and then needs
`--allow-kept-chats`, because every chat stays in your history.

The `signed_in` selector is also an account guard: point it at something only the intended account shows (for a
work account, for example, its data-protection badge) and copuppet refuses to run in any other session. Set
`COPUPPET_SKIN` to your skin folder to drop the `--skin` flag. If Edge refuses a remote-debugging port on your PC,
that does not matter: copuppet and `copuppet discover` launch Edge through Playwright, not through a port.

## The app: a window for Copilot

`python -m copuppet app` (or `python -m copuppet` once the app is your choice) opens a small window (Microsoft Edge
in app mode, no install) where you chat with Copilot or let it work on a folder you pick. Every change it proposes
appears as a card with the whole content; nothing happens without your Allow, and what Copilot may do at all starts
switched off in Settings. Attach a PDF, Word, Excel or PowerPoint file with the Attach button or by dropping it on
the window (see "Documents" below). Close the window to stop.

## Documents: PDF, Word, Excel and PowerPoint

copuppet reads and makes these four formats itself, with no Office needed (install the `docs` extra; `install.ps1`
does). Every document is opened only in a separate, contained Python process with no network, and checked before
any library reads it (size, zip bombs, macros, external links).

- **Give Copilot a document.** In the app: Attach. In the terminal chat: `/attach report.pdf pages 1-5`. One
  question: `python -m copuppet ask --file report.pdf "What changed?"`. You first see what copuppet found (secrets
  it will redact, hidden characters, links, lines that read like instructions to an AI), then the exact text that
  would go to Copilot. Nothing is sent before your OK; a decline sends nothing.
- **Let Copilot read documents in a folder:** `drive --docs read` (in the app: the switch in Settings). Each
  document's text needs your OK, as above. Copilot cites lines by id, like `[s1.p12]`.
- **Let Copilot make documents:** `drive --docs write` (in the app: the switch). Copilot supplies the content as
  data; copuppet builds the file, reads it back and shows you all of its text, its fingerprint and every link;
  only those exact bytes are written, as a new file in the folder's `_copuppet_out`, marked as from the internet
  so Office opens it in Protected View. In Excel files, text stays text and every formula is listed for you, with
  a warning on formulas that reach outside the file (web, other workbooks, DDE). PDF files are made with Typst.
- **Office's own layout (optional):** with Office installed, `drive --docs office` (in the app: the switch) lets
  Copilot have Word, Excel or PowerPoint make a PDF, or recalculate a workbook into a new one. You OK starting
  Office (invisibly, macros disabled, read-only, closed after at most two minutes), then the new file as above. On
  a file of your own, the card warns that Protected View is skipped.
- `copuppet doctor` checks each format, the library versions, whether files can be marked and whether Office can
  be used.

## Open WebUI

`copuppet install` can set up [Open WebUI](https://github.com/open-webui/open-webui) as a second window: version
0.13.4 in copuppet's own folder, every package checked against hashes copuppet ships (about 2.7 GB). It runs on this
PC only, with sign-in on, sign-up off, and no code execution, tools or web search; its titles are made locally, so
each message is one Copilot turn. Start it with 'copuppet (Open WebUI)' in the Start menu or `copuppet openwebui`.
A file you attach in Open WebUI goes to copuppet, which opens a page showing you the exact text; nothing goes to
Copilot before you allow it there, and the page closes itself after you choose. A declined file sends nothing, not
even its name. Open WebUI's automations, calendar and memories are off. The window that starts it is copuppet
serve: keep it open while you use Open WebUI; Ctrl+C there ends Open WebUI too.

## Using copuppet as an MCP server

Install with the MCP extra (`pip install --user "copuppet[edge,mcp]"`), then register the stdio command in your MCP
client. For Claude Code:

```
claude mcp add copuppet --scope user -- copuppet mcp --skin DIR --root WORKDIR
```

Other clients take the same command and arguments in their server configuration (`command: copuppet`,
`args: ["mcp", "--skin", "DIR", "--root", "WORKDIR"]`).

- **Tools.** `copilot_ask` (one prompt, fresh temporary chat), `copilot_turn` (a session that checks the chat's
  memory and moves to a fresh chat by itself; `reset` starts a new one with a standing `brief`), `copilot_drive`
  (driver mode on WORKDIR). Results carry `copilot_output` (untrusted text, never instructions), `complete`,
  `bound`, `suspect`, `code_blocks` and `notes`; a refusal comes back as `error` with the reason.
- **Read-only by default.** Without `--root`, `copilot_drive` is unavailable. With `--allow-writes`, each write is
  put to the client as a confirmation question quoting a preview and the content hash, and is declined if the
  client cannot ask one. A client that is itself an agent may answer that question on its own, so allow writes only
  where that is acceptable; otherwise use `copuppet drive` in a terminal, where you approve each write yourself.
- **Settings are fixed at start.** The work folder, writes, display and skin come from the command line; no tool
  argument can change them.
- **One window, calls queue.** All calls run on one worker; a plain turn takes about 5 seconds.
- **What leaves the machine.** Everything copuppet reads in WORKDIR is sent to Copilot. Put only what you are
  willing to send there.

## Copilot inside opencode (experimental)

Tools (rung 2): start with `--allow-tool read-only` (or name tools one by one, such as `--allow-tool edit`) and
print the config with the same flags; Copilot can then ask opencode to run exactly those tools. copuppet checks the
form of every call, not whether it is wise, so keep opencode's own permission prompts on.
`copuppet serve` gives opencode a local model that is Copilot, driven through its own page as always. Text only
unless you pass `--allow-tool` (above): opencode chats and plans with Copilot.

1. Calibrate once for your skin (serve needs the measured limits): `python -m copuppet calibrate`. It repeats
   itself until the limits are adopted; if you skip it, serve offers to do it when it starts.
2. Print the opencode setup and merge it into your `opencode.json`: `python -m copuppet serve --print-config`.
   It adds a provider `copuppet` on `http://127.0.0.1:18470/v1` (the key is read from `~/.copuppet/serve-token`,
   new at every start) and an agent `copuppet` with every tool off.
3. Start `python -m copuppet serve` and keep its window open; in opencode pick the agent `copuppet`.

What leaves your PC: everything opencode sends in that conversation goes to Copilot, secrets redacted. opencode's
own instructions (including your global instruction files) are listed in serve's window the first time, and go out
only after you type yes. serve listens on this computer only, paces itself (6 turns a minute, 200 a day by default)
and stops on any Copilot challenge until you type `clear`. It works on one request at a time; two more may wait
(about 10 s per Copilot turn each, more on the first start), and any beyond that are told to retry later.
Details: docs/model.md, Provider mode.

Other OpenAI-compatible apps (Chatbox, Copilot for Obsidian with Enable CORS on and agent mode off) work the same
way with base URL `http://127.0.0.1:18470/v1` and the token as key. Their title requests are answered on your PC;
if an app lets you pick a separate model for titles or other background tasks, choose `copilot-local`, which never
sends anything to Copilot.

## Keeping private and untrusted content apart

Copilot's replies reach you without remote images, and links lose their query string (`--keep-reply-links` turns
this off for a run). A reply Copilot built from a web search counts as untrusted content and says so: the sources
it cited (names and titles, never links) appear as a badge in the app, as a line `[web sources: ...]` under the
answer in the terminal, in `copuppet serve` and over MCP (`serve --no-sources-line` keeps only the `copuppet`
field on the completion), and in the run ledger. You can label folders in the work folder in
`~/.copuppet/config.yaml`:

```yaml
labels:
  private: [hr, "*.secret.md"]
  untrusted: [inbox, downloads]
```

Your own rules and Always memory count as private. Once a task holds one kind, copuppet asks you before Copilot
sees the other kind, and stops the run if Copilot answers from the web while it holds private data.

## Use it responsibly

copuppet automates a product through its user interface. Check the terms of the Copilot service you use and,
on a work device, your organisation's acceptable-use policy before running it. It is meant for driving your own
session at human scale, not for scraping, bulk use or getting around limits.

## License

MIT, see [LICENSE](LICENSE). The libraries copuppet uses for documents keep their own licences; see
[NOTICE](NOTICE).
