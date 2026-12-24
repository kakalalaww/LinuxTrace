# Release checklist

Releases are produced only from a clean, tagged commit on `main`. The repository uses SemVer and keeps the full history in [CHANGELOG.md](../CHANGELOG.md).

1. **Update version in one commit.** Bump `src/linuxtrace/__init__.py` and `pyproject.toml` together, add the dated CHANGELOG entry, and record user-visible rule/schema/contract changes. Keep `analysis.rule_version` separate from the package version and bump it whenever weights, thresholds or window semantics change.
2. **Collect evidence before tagging.** Run `make check`, `make coverage`, both browser E2E suites (when the frontend changed), and the live VM acceptance for rule/collector changes. Keep the raw artifacts and record the commit they were run on. Never rewrite old run artifacts to make a later version look earlier.
3. **Check packaging.** Build the wheel and sdist, then confirm the wheel contains `linuxtrace/py.typed`, web assets and fonts, and that tag == `v` + package version. `scripts/check_repo.py` checks the version pair and the tracked acceptance/evidence files.
4. **Tag and publish.** Create an annotated tag on the reviewed commit (`git tag -a vX.Y.Z -m ...`), push `main` first and then the tag. `.github/workflows/release.yml` builds artifacts, exports the sanitized submission bundle, writes SHA256SUMS and creates the GitHub Release.
5. **Post-release checks.** Confirm release assets and checksums exist; record the workflow run/Release URL in `docs/development/PROGRESS.md`; keep the previous release tag/release available for reproducibility. Do not move or force-push published tags.

### Versioning notes

- Patch releases fix correctness without changing rule semantics; minor releases may add outputs, UI behavior or rule versions; breaking schema/API changes require a new major version.
- `__version__` is the package/UI version; `analysis.rule_version` is the evidence-semantics version. Both are emitted by the API and stored per incident.
- Public release assets must not contain VM credentials, private keys, `.env` files or personal data. Run `scripts/check_repo.py` and inspect the export manifest before publishing.
