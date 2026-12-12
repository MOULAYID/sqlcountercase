# Bounded SQL regression checks in Jupyter

Install the optional notebook environment and open the
[SQL regression notebook](../examples/jupyter/sql_regression.ipynb)
from the repository root:

```powershell
python -m pip install ".[notebook]"
jupyter lab examples/jupyter/sql_regression.ipynb
```

Select the Python kernel from the installation environment and run all
cells. The example compares `COUNT(*)` with `COUNT(value)` and finds a
counterexample after two fixture comparisons. On the fixture containing
one NULL row, the baseline returns 1 and the candidate returns 0.
The notebook saves the witness and replays it from disk, reporting
`CONFIRMED`.

## Adapt the notebook

Edit the typed schema and the two SELECTs. The
[MVP SELECT rules](../FORMAL_SPECIFICATION.md) apply. Set
`SearchBudget(max_fixtures=..., timeout_seconds=...)` to control the
number of fixtures and the cooperative search timeout. Use
`max_rows_per_table` and `integer_domain` to shape fixture generation.
Pass `SQLiteLimits` to apply custom per-fixture execution budgets.
[SQLite execution limits](sqlite-execution.md)

The `queryproof.jupyter` module provides `compare_sql()` and `replay()`.
Both return a report with `.verdict` and `.data` for Python code and
a structured JSON display for Jupyter. A comparison that finds
a counterexample also provides `.witness`. Call
`comparison.save_witness(Path("review.witness.json"))` to create
a standalone version 1 witness. The destination must be a new file.
The example creates a fresh run directory under `dist/notebook`
relative to the kernel's working directory.

`replay(Path("review.witness.json"))` reads a saved witness.
`replay()` also accepts JSON text or UTF-8 bytes. The exact SQLite
version in the witness must match the notebook kernel's runtime.
The operations run in the current Python kernel using the disposable
SQLite adapter. Use a trusted local kernel and synthetic fixtures.

`NO_COUNTEREXAMPLE_FOUND` means the finite fixture stream was exhausted.
`INCONCLUSIVE` means a budget stopped the search. Try setting the
notebook's fixture budget to one to see the latter verdict.

## Run the notebook test

```powershell
python -m pip install ".[test]"
python -m pytest -q tests/test_jupyter.py tests/test_jupyter_notebook.py
```

The notebook test starts a fresh kernel and checks the comparison,
exported artifact, and replay output. It writes any generated files to
a temporary directory. [NBClient execution guide](https://nbclient.readthedocs.io/en/latest/client.html)

D33 passed all 623 tests, including the fresh-kernel notebook and live
PostgreSQL parity. A separate run from the installed wheel found the
witness after two fixture comparisons and confirmed it from disk.
The source distribution includes the runnable notebook.
