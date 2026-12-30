# PyPI Trusted Publishing

The release-candidate workflow builds and tests the project, preserves existing GitHub release assets, verifies the exact wheel and sdist SHA-256 digests, and publishes them using OpenID Connect. It does not store a PyPI password or API token in GitHub.

## One-time maintainer setup

Open the existing `sqlcountercase` project in PyPI and select **Manage → Publishing → Add a new publisher → GitHub Actions**. Enter:

| Field | Value |
| --- | --- |
| Owner | `MOULAYID` |
| Repository name | `sqlcountercase` |
| Workflow name | `release-candidate.yml` |
| Environment name | `pypi` |

Use the GitHub `pypi` environment and restrict its deployment branches to `main` in repository settings, if supported. The workflow itself only runs the release gate on `refs/heads/main`. Review who can modify the default branch and its workflows before enabling automatic uploads.

## Publish an existing release

1. Open [Build and publish release candidate](https://github.com/MOULAYID/sqlcountercase/actions/workflows/release-candidate.yml).
2. Select **Run workflow**, choose `main`, and leave `publish_to_pypi` enabled. Disable that input for a verification-only run.
3. Check that the release, asset-verification and PyPI upload jobs pass. The workflow skips upload if PyPI already contains both matching distributions and refuses conflicting, incomplete or yanked versions.
4. Check the version and hashes on [PyPI](https://pypi.org/project/sqlcountercase/#history). Verify installation in a clean virtual environment with `python -m pip install --pre --index-url https://pypi.org/simple sqlcountercase==0.1.0rc3` (replace the version for future releases).

A version bump in `pyproject.toml` on `main` automatically triggers the release gate and trusted publishing for release candidates, provided the PyPI publisher is configured. The workflow does not overwrite PyPI releases or replace existing GitHub release assets. If an upload partially succeeds, stop and investigate rather than blindly retrying.

Reference: [PyPI trusted publishers](https://docs.pypi.org/trusted-publishers/adding-a-publisher/).
