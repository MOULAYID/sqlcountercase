# Contributing

Read [project state](PROJECT_STATE.md) and the [formal contract](FORMAL_SPECIFICATION.md).
Create a focused branch, install the development dependencies and run the suite.

```sh
python -m pip install -e ".[test]"
python -m pytest -q
python examples/count_null.py
```

## CI and clean-install checks

The [CI workflow](.github/workflows/ci.yml) runs on pushes and pull
requests. It tests Python 3.11 through 3.14 on Linux, Windows, and macOS.
Each matrix job runs the test suite, builds a wheel, and verifies its
installed CLI in a fresh virtual environment. A separate integration job
checks Docker and the reusable action.

Run the same build and smoke checks locally from the repository root.
Use a fresh output directory for each wheel build.

```sh
python -m pip install ".[test]"
python -m pytest -q
python -m pip wheel --no-deps --wheel-dir dist/ci .
python scripts/smoke_install.py dist/ci
```

The smoke check installs the wheel without a package index, runs
`pip check`, and invokes the installed command from a temporary
directory outside the source tree. It expects `compare` to exit 1
with a counterexample and `replay` to exit 0 with a confirmed witness.

For SQL fixes, include a synthetic schema, exact query pair, engine version
and expected output or status. Cite the applicable semantics when expanding
support. Update the changelog and limitations as needed. Use a focused
Conventional Commit subject. Disclose material AI assistance and describe
your verification in the review. Follow the [code of conduct](CODE_OF_CONDUCT.md)
and [security reporting procedure](SECURITY.md).

## Dependency checks

The CI dependency job builds SQLCountercase in a fresh environment with the
declared build requirements, installs the wheel in a separate runtime
environment, and installs the test extra in the build environment.
It runs `pip check` and audits the exact resolved package versions in
both environments using the PyPI advisory service. Findings and scan
failures fail the job. The locally built SQLCountercase package is omitted
from the advisory lookup. [pip-audit documentation](https://github.com/pypa/pip-audit/tree/v2.10.1)

To run the checks locally in PowerShell:

```powershell
python -m venv .venv/dependency-audit
& .venv/dependency-audit/Scripts/python.exe -m pip install pip-audit==2.10.1
& .venv/dependency-audit/Scripts/python.exe scripts/check_dependencies.py
```

On Linux or macOS, use `.venv/dependency-audit/bin/python` for the
last two commands. The check requires access to the package index and
advisory service. It covers the Python environments resolved on that
platform. The release plan covers image and native dependency review.
[Signed build provenance plan](docs/release-provenance.md)
