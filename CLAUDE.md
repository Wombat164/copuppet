# copuppet (public)

Public engine: drive Microsoft Copilot from a deterministic Python harness, as a normal user through its own UI.

- PUBLIC repository (identity Wombat164, MIT). Never commit environment details, real skins, selectors
  discovered in a session, screenshots, account names, tenant, employer or business references, or decisions.
  Those live in a private companion repository (decisions/, skins/); never name or link it here.
- Hard constraint: runs as a normal user. No Microsoft Graph, no Copilot APIs, no admin rights, no licence or
  tenant setup, no browser download (Playwright uses the installed Edge, channel "msedge").
- A fresh, non-technical user must be able to run everything in default settings (C5): zero-config first run,
  safe defaults, plain explanations, no YAML or flags for the common path, optional tools never required.
- Everything in this repository is Python (C1), and everything runs in user space (C2): pip --user or pipx,
  no admin, no services. Exception, documented and temporary: Playwright's bundled Node.js runtime, until the
  pure-Python pipe backend replaces it (docs/model.md v4).
- Every Copilot reply is untrusted text: the driver validates it, never executes it.
- Skins are config as code; a UI change is a skin change. A missing or malformed skin is an error with a next
  step, never a silent default.
- Tests: `python -m pytest -q`.
