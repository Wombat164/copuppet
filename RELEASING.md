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
