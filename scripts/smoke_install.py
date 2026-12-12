"""Verify an installed QueryProof wheel outside the source checkout."""

import argparse
import json
import os
import shutil
import subprocess
import tempfile
import venv
from pathlib import Path

SCHEMA = Path(__file__).resolve().parents[1] / "examples" / "count_null.schema.json"


def _run_cli(command, *, cwd, env, status, verdict):
    result = subprocess.run(command, cwd=cwd, env=env, capture_output=True, text=True, timeout=30)
    if result.returncode != status:
        raise RuntimeError(f"expected exit {status}, got {result.returncode}\n{result.stdout}{result.stderr}")
    report = json.loads(result.stdout)
    if report["verdict"] != verdict:
        raise RuntimeError(f"expected {verdict}, got {report}")
    return report


def smoke_install(wheel: Path) -> None:
    wheel = wheel.resolve(strict=True)
    env = {key: value for key, value in os.environ.items() if key not in {"PYTHONPATH", "PYTHONHOME"}}
    with tempfile.TemporaryDirectory(prefix="queryproof-wheel-") as directory:
        root = Path(directory)
        environment = root / "venv"
        venv.create(environment, with_pip=True)
        scripts = environment / ("Scripts" if os.name == "nt" else "bin")
        python = scripts / ("python.exe" if os.name == "nt" else "python")
        cli = scripts / ("sqlcountercase.exe" if os.name == "nt" else "sqlcountercase")
        subprocess.run(
            [python, "-m", "pip", "--isolated", "install", "--no-index", "--no-deps", wheel],
            cwd=root, env=env, check=True, timeout=60,
        )
        subprocess.run([python, "-m", "pip", "check"], cwd=root, env=env, check=True, timeout=30)

        schema = root / SCHEMA.name
        shutil.copyfile(SCHEMA, schema)
        witness = root / "count-null.witness.json"
        report = _run_cli(
            [cli, "compare", "--schema", schema, "--left", "SELECT COUNT(*) FROM observations",
             "--right", "SELECT COUNT(value) FROM observations", "--witness-out", witness],
            cwd=root, env=env, status=1, verdict="COUNTEREXAMPLE_FOUND",
        )
        if json.loads(witness.read_text(encoding="utf-8")) != report["witness"]:
            raise RuntimeError("saved witness differs from the comparison JSON")
        _run_cli([cli, "replay", witness], cwd=root, env=env, status=0, verdict="CONFIRMED")
        print("Installed CLI found a counterexample and confirmed its saved witness.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wheel_dir", type=Path, help="directory containing a single QueryProof wheel")
    args = parser.parse_args()
    wheels = sorted(args.wheel_dir.glob("sqlcountercase-*.whl"))
    if len(wheels) != 1:
        parser.error(f"expected one QueryProof wheel in {args.wheel_dir}, found {len(wheels)}")
    smoke_install(wheels[0])


if __name__ == "__main__":
    main()
