# copuppet (public)

Public engine: drive Microsoft Copilot from a deterministic Python harness, as a normal user through its own UI.

- PUBLIC repository (identity Wombat164, MIT). Never commit environment details, real skins, selectors
  discovered in a session, screenshots, account names, tenant, employer or business references, or decisions.
  Those live in a private companion repository (decisions/, skins/); never name or link it here.
- Hard constraint: runs as a normal user. No Microsoft Graph, no Copilot APIs, no admin rights, no licence or
  tenant setup, no browser download (Playwright uses the installed Edge, channel "msedge").
- Primarily Python; every dependency must install in user space (`pip install --user`, pipx; Python via the
  per-user installer): no admin, no system installer, no service, no COM registration, no browser download.
  Check a new dependency against this before adding it.
- Every Copilot reply is untrusted text: the driver validates it, never executes it.
- Skins are config as code; a UI change is a skin change. A missing or malformed skin is an error with a next
  step, never a silent default.
- Tests: `python -m pytest -q`.
