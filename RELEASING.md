# Releasing

1. Bump `version` in pyproject.toml and `__version__` in src/copuppet/__init__.py; add a CHANGELOG.md entry; run
   the tests (`PYTHONPATH="src;tests" python -m pytest -q`).
2. Open a PR with the version and changelog; when CI is green, merge and tag `vX.Y.Z` on main, push the tag.
   The owner then publishes the GitHub Release for it (`gh release create vX.Y.Z`); a release is always asked for
   first and never folded into another change.
   The Windows installer goes with every release: `install.ps1` at the tag carries the same version as the package
   (its `$Version` default), and the release attaches it with its SHA-256 in the notes:
   `(Get-FileHash -Algorithm SHA256 install.ps1).Hash` then `gh release create vX.Y.Z install.ps1 --notes-file ...`.
   When uv is bumped in install.ps1, copy each Windows zip's `digest` from the uv release's metadata
   (`gh api repos/astral-sh/uv/releases/tags/X.Y.Z`), never from a download of the file.
3. The `release` workflow builds and uploads to PyPI through Trusted Publishing (OIDC, no stored token). It runs
   only when both are set up once:
   - on PyPI: a (pending) Trusted Publisher for project `copuppet`, owner and repository of this GitHub repo,
     workflow `release.yml`, environment `pypi`;
   - on GitHub: the repository variable `PYPI_ENABLE=true` and an environment named `pypi`.
   Until then the job is skipped and the release stays green.

4. Every release carries three bills of materials (CycloneDX 1.6 JSON), made by the `release` workflow and attached to
   the GitHub Release, whether or not PyPI is enabled: `copuppet-X.Y.Z.sbom.cdx.json` (the wheel and its locked
   runtime dependency), `copuppet-X.Y.Z.cbom.cdx.json` (cryptography; none is used) and `copuppet-X.Y.Z.aibom.cdx.json`
   (runtime AI: Microsoft Copilot's web chat, from `docs/ai.toml`). They are kept out of `dist/`, which PyPI publishes
   whole. Keep `docs/ai.toml` true when a feature changes what is sent to Copilot: `python tools/bom.py check` runs in
   CI and fails on an AI use or cryptography the inventories do not cover. The locked installs are regenerated, never
   edited by hand: `uv pip compile pyproject.toml --universal --python-version 3.10 --generate-hashes --no-header
   -o requirements-runtime.txt`, the same with `--extra dev --extra mcp --extra edge --extra docs` for
   `requirements-ci.txt`, and for `requirements-release.txt` an input listing `build` and `cyclonedx-bom==9.0.2`.
