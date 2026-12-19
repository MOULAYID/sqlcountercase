"""Check isolated Python installations for known dependency advisories."""

import json
import os
import subprocess
import sys
import tempfile
import tomllib
import venv
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]


def _create_environment(directory):
    venv.create(directory, with_pip=True)
    return directory / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def _pip(python, *args, **kwargs):
    return subprocess.run([python, "-I", "-m", "pip", *args], check=True, **kwargs)


def _audit(python, inventory, project_name):
    _pip(python, "check")
    listed = _pip(python, "list", "--format=json", capture_output=True, encoding="utf-8")
    packages = json.loads(listed.stdout)
    pins = sorted(
        f"{package['name']}=={package['version']}" for package in packages
        if package["name"].lower() != project_name.lower()
    )
    inventory.write_text("\n".join(pins) + "\n", encoding="utf-8")
    print(f"\n{inventory.stem} dependencies:\n" + "\n".join(pins), flush=True)
    result = subprocess.run([
        sys.executable, "-I", "-m", "pip_audit", "--strict", "--disable-pip", "--no-deps",
        "--cache-dir", inventory.parent / "audit-cache",
        "--progress-spinner", "off", "--requirement", inventory,
    ])
    return result.returncode


def main():
    subprocess.run([sys.executable, "-I", "-m", "pip_audit", "--version"], check=True)
    metadata = tomllib.loads((PROJECT / "pyproject.toml").read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory(prefix="queryproof-dependencies-") as directory:
        work = Path(directory)
        development = _create_environment(work / "development")
        _pip(development, "install", "--upgrade", "pip", *metadata["build-system"]["requires"])
        _pip(development, "wheel", "--no-build-isolation", "--no-deps", "--wheel-dir", work, PROJECT)
        (wheel,) = work.glob("*.whl")
        _pip(development, "install", f"{wheel}[test]")

        # Keep these extras separate so build/test packages cannot change which
        # versions are selected for the published installation variants.
        environments = [("build-test", development)]
        for extra in ("", "postgres", "notebook"):
            name = extra or "runtime"
            python = _create_environment(work / name)
            _pip(python, "install", "--upgrade", "pip")
            _pip(python, "install", f"{wheel}[{extra}]" if extra else wheel)
            environments.append((name, python))

        results = [
            _audit(python, work / f"{name}.txt", metadata["project"]["name"])
            for name, python in environments
        ]
    return 1 if any(results) else 0


if __name__ == "__main__":
    raise SystemExit(main())
