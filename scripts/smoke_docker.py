"""Verify Docker comparison and witness replay with networking disabled."""

import argparse
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

SCHEMA = Path(__file__).resolve().parents[1] / "examples" / "count_null.schema.json"


def _check(command, args, expect_status, expect_verdict):
    result = subprocess.run([*command, *args], capture_output=True, text=True, timeout=60)
    if result.returncode != expect_status:
        raise RuntimeError(f"expected exit {expect_status}, got {result.returncode}\n"
                           f"{result.stdout}{result.stderr}")
    report = json.loads(result.stdout)
    if report["verdict"] != expect_verdict:
        raise RuntimeError(f"expected {expect_verdict}, got {report}")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", help="locally built QueryProof image tag")
    parser.add_argument("--platform", help="Docker target platform, such as linux/arm64")
    args = parser.parse_args()

    with tempfile.TemporaryDirectory(prefix="queryproof-docker-") as directory:
        path = Path(directory)
        path.chmod(0o755)
        shutil.copyfile(SCHEMA, path / "schema.json")
        command = [
            "docker", "run", "--rm", "--pull", "never", "--network", "none", "--read-only",
            "--mount", f"type=bind,source={path},target=/data,readonly",
        ]
        if args.platform:
            command.extend(("--platform", args.platform))
        command.append(args.image)
        report = _check(command, [
            "compare", "--schema", "/data/schema.json",
            "--left", "SELECT COUNT(*) FROM observations",
            "--right", "SELECT COUNT(value) FROM observations",
        ], 1, "COUNTEREXAMPLE_FOUND")
        (path / "witness.json").write_text(json.dumps(report["witness"]), encoding="utf-8")
        _check(command, ["replay", "/data/witness.json"], 0, "CONFIRMED")
        print("Docker comparison and replay passed.")


if __name__ == "__main__":
    main()
