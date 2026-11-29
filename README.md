# copuppet

Drive Microsoft Copilot from a deterministic Python harness, the way a normal user does: through its own
window, in the user's own signed-in session. No API, no Microsoft Graph, no admin rights, no licence setup.

The idea is a two-part harness. A deterministic Python **driver** owns the plan, the inputs, the checks and
the record. Copilot is the **co-harness**: a flexible but unreliable language model that the driver asks for
the fuzzy parts (rewording, summarising, classifying, drafting) and never trusts blindly.

> Status: early. The `edge` backend works end to end (`copuppet ask "..."` types into Copilot in Edge, waits for
> the answer and returns it as text); the `winapp` backend is not implemented yet.

```
copuppet ask "Reply with exactly three words: deterministic harness works" --skin DIR --json
{"text": "deterministic harness works", "complete": true, "seconds": 16.36}
```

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

## Use it responsibly

copuppet automates a product through its user interface. Check the terms of the Copilot service you use and,
on a work device, your organisation's acceptable-use policy before running it. It is meant for driving your own
session at human scale, not for scraping, bulk use or getting around limits.

## License

MIT, see [LICENSE](LICENSE).
