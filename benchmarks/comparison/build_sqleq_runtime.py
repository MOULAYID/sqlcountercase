"""Rebuild the pinned sqleq runtime twice in clean offline Linux containers."""

import argparse
import filecmp
import hashlib
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
BASE = "rust:1.94-bookworm@sha256:6ae102bdbf528294bc79ad6e1fae682f6f7c2a6e6621506ba959f9685b308a55"
SOURCE_SHA256 = "ac750a4c119c97ce2785b3b2e197999cd730fc436dfa5b3e0581795d497491c1"


def sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def require_digest(path: Path, expected: str) -> None:
    if sha256(path) != expected:
        raise ValueError(f"SHA-256 mismatch: {path}")


def stage_inputs(source: Path, context: Path) -> None:
    lock = HERE / "sqleq-runtime-inputs.sha256"
    for line in lock.read_text(encoding="utf-8").splitlines():
        expected, name = line.split("  ", 1)
        destination = context / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source / name, destination)
        require_digest(destination, expected)


def build(inputs: Path, output: Path) -> Path:
    output.mkdir()
    subprocess.run(
        ["docker", "run", "--rm", "--platform", "linux/amd64", "--network", "none",
         "--env", "CARGO_BUILD_JOBS",
         "--mount", f"type=bind,source={inputs},target=/inputs,readonly",
         "--mount", f"type=bind,source={HERE / 'build_sqleq_offline.sh'},target=/build.sh,readonly",
         "--mount", f"type=bind,source={output},target=/output",
         BASE, "sh", "/build.sh"],
        check=True,
    )
    return output / "sqleq-runtime.tar"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True, help="Pinned sqleq source ZIP")
    parser.add_argument("--inputs", type=Path, required=True, help="Directory holding the locked inputs")
    parser.add_argument("--output", type=Path, required=True, help="New directory for both runtime tars")
    args = parser.parse_args()
    output = args.output.resolve()
    try:
        output.mkdir(parents=True, exist_ok=False)
        with TemporaryDirectory(prefix="inputs-", dir=output) as temporary:
            root = Path(temporary)
            stage_inputs(args.inputs, root)
            shutil.copyfile(args.source, root / "sqleq.zip")
            require_digest(root / "sqleq.zip", SOURCE_SHA256)
            archives = []
            for repeat in (1, 2):
                artifact = build(root, output / f"build-{repeat}")
                archives.append(artifact)
                print(f"{sha256(artifact)}  {artifact}", flush=True)
        if not filecmp.cmp(*archives, shallow=False):
            parser.exit(1, "The sqleq runtime archives differ. Both outputs were retained.\n")
        print(f"Verified two byte-identical sqleq runtimes ({archives[0].stat().st_size} bytes)")
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
