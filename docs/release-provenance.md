# Release verification

Use the [GitHub release](https://github.com/MOULAYID/sqlcountercase/releases/tag/v0.1.0rc2)
or [PyPI release files](https://pypi.org/project/sqlcountercase/0.1.0rc2/#files)
to obtain the `0.1.0rc2` wheel. Both hosts list the same SHA-256 digest for
`sqlcountercase-0.1.0rc2-py3-none-any.whl`:

```text
6128f1c650c94879edafaba4d16e4b713247ca3d0e3cb7685d604864f11fb521
```

Before installing, compute the wheel's digest:

```sh
python -m pip hash sqlcountercase-0.1.0rc2-py3-none-any.whl
```

The value after `--hash=sha256:` must match exactly. If it does not match,
do not install that file. For another version, check the exact filename and
digest in that version's release metadata; do not reuse the value above.

A matching digest confirms the file matches the published bytes. It is not
a signature or proof of how or where the wheel was built. PyPI does not
list a provenance attestation for the `0.1.0rc2` wheel.

## Release candidate 3

The GitHub release workflow tests the candidate, builds a wheel and source distribution, runs a clean-wheel smoke test and publishes SHA-256 sums alongside the prerelease. Verify the candidate digest against that release's SHA256SUMS.txt; rc2 digests do not apply. This workflow does not publish to PyPI. A trusted or authorized publisher can subsequently publish the exact verified distribution files.

Published rc3 wheel SHA-256: `e1b859d6be7ace8a6053ec7880bb5e6ea3b39d2b9a8f644b50a7bf5b6efdd032`. [GitHub release assets](https://github.com/MOULAYID/sqlcountercase/releases/tag/v0.1.0rc3). Release workflow passed 630 tests, skipped 13, built both distributions and executed the clean-wheel smoke check. This describes the GitHub release build; no rc3 PyPI upload is asserted.
