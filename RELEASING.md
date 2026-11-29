# Releasing

1. Bump `version` in pyproject.toml and `__version__` in src/copuppet/__init__.py; add a CHANGELOG.md entry; run
   the tests (`PYTHONPATH="src;tests" python -m pytest -q`).
2. Open a PR with the version and changelog; when CI is green, merge and tag `vX.Y.Z` on main, push the tag.
   The owner then publishes the GitHub Release for it (`gh release create vX.Y.Z`); a release is always asked for
   first and never folded into another change.
3. The `release` workflow builds and uploads to PyPI through Trusted Publishing (OIDC, no stored token). It runs
   only when both are set up once:
   - on PyPI: a (pending) Trusted Publisher for project `copuppet`, owner and repository of this GitHub repo,
     workflow `release.yml`, environment `pypi`;
   - on GitHub: the repository variable `PYPI_ENABLE=true` and an environment named `pypi`.
   Until then the job is skipped and the release stays green.
