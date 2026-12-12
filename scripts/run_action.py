"""Install and invoke the QueryProof CLI for the composite action."""

import json
import os
import subprocess
import tempfile
import venv
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]


def _arguments(settings):
    operation = settings["QUERYPROOF_OPERATION"]
    options = {
        "compare": ("schema", "left", "right", "max-fixtures", "max-rows-per-table",
                    "integer-domain", "timeout-seconds", "witness-out"),
        "replay": ("timeout-seconds",),
    }
    if operation not in options:
        raise ValueError("operation must be compare or replay")
    required = ("schema", "left", "right") if operation == "compare" else ("witness",)
    if any(not settings.get(f"QUERYPROOF_{key.upper()}") for key in required):
        raise ValueError(f"{operation} requires {', '.join(required)}")
    flags = []
    for option in options[operation]:
        value = settings.get(f"QUERYPROOF_{option.upper().replace('-', '_')}")
        if value:
            flags.append(f"--{option}={value}")
    if operation == "replay":
        flags.extend(("--", settings["QUERYPROOF_WITNESS"]))
    return [operation, *flags]


def _run(python, arguments, output_path, fail_on_counterexample):
    result = subprocess.run(
        [python, "-I", "-m", "queryproof", *arguments],
        capture_output=True, encoding="utf-8",
    )
    report = json.loads(result.stdout) if result.stdout else {
        "verdict": "INVALID_INPUT", "message": result.stderr,
    }
    print(json.dumps(report))
    with output_path.open("a", encoding="utf-8") as output:
        output.write(f"verdict={report['verdict']}\nexit-code={result.returncode}\n")
    if (
        arguments[0] == "compare"
        and report["verdict"] == "COUNTEREXAMPLE_FOUND"
        and result.returncode == 1
        and not fail_on_counterexample
    ):
        return 0
    return result.returncode


def main():
    settings = os.environ
    try:
        arguments = _arguments(settings)
        policy = settings["QUERYPROOF_FAIL_ON_COUNTEREXAMPLE"]
        if policy not in {"true", "false"}:
            raise ValueError("fail-on-counterexample must be true or false")
    except ValueError as error:
        print(json.dumps({"verdict": "INVALID_INPUT", "message": str(error)}))
        return 2
    with tempfile.TemporaryDirectory(prefix="queryproof-action-") as directory:
        environment = Path(directory) / "env"
        venv.create(environment, with_pip=True)
        python = environment / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        subprocess.run(
            [python, "-I", "-m", "pip", "--isolated", "install", "--no-deps", PROJECT],
            check=True,
        )
        return _run(python, arguments, Path(settings["GITHUB_OUTPUT"]), policy == "true")


if __name__ == "__main__":
    raise SystemExit(main())
