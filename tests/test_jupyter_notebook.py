import json
import os
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
NOTEBOOK = ROOT / "examples/jupyter/sql_regression.ipynb"


def test_jupyter_notebook_runs_and_replays_its_export(tmp_path):
    nbformat = pytest.importorskip("nbformat")
    nbclient = pytest.importorskip("nbclient")
    pytest.importorskip("ipykernel")
    from ipykernel.kernelspec import get_kernel_dict
    from jupyter_client import KernelManager
    from jupyter_client.kernelspec import KernelSpecManager

    notebook = nbformat.read(NOTEBOOK, as_version=4)
    nbformat.validate(notebook)
    assert all(not cell.outputs and cell.execution_count is None
               for cell in notebook.cells if cell.cell_type == "code")
    kernel = tmp_path / "kernels" / "queryproof-test"
    kernel.mkdir(parents=True)
    (kernel / "kernel.json").write_text(json.dumps(get_kernel_dict()), encoding="utf-8")
    manager = KernelManager(
        kernel_name="queryproof-test",
        connection_file=str(tmp_path / "connection.json"),
        kernel_spec_manager=KernelSpecManager(
            kernel_dirs=[str(kernel.parent)], ensure_native_kernel=False
        ),
    )
    existing_paths = os.environ.get("PYTHONPATH", "").split(os.pathsep)
    client = nbclient.NotebookClient(
        notebook, km=manager, timeout=30, resources={"metadata": {"path": str(tmp_path)}},
    )
    executed = client.execute(cleanup_kc=True, env={
        **os.environ,
        "PYTHONPATH": os.pathsep.join([str(ROOT / "src"), *filter(None, existing_paths)]),
        "IPYTHONDIR": str(tmp_path / "ipython"),
        "JUPYTER_RUNTIME_DIR": str(tmp_path / "runtime"),
    })
    reports = [
        output.data["application/json"]
        for cell in executed.cells if cell.cell_type == "code"
        for output in cell.outputs if "data" in output and "application/json" in output.data
    ]
    assert [report["verdict"] for report in reports] == ["COUNTEREXAMPLE_FOUND", "CONFIRMED"]
    assert reports[0]["fixtures_checked"] == 2
    [artifact] = (tmp_path / "dist/notebook").glob("run-*/count-null.witness.json")
    assert json.loads(artifact.read_bytes()) == reports[0]["witness"]
