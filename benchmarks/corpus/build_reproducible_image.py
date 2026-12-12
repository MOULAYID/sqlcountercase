"""Export and compare two clean, digest-pinned benchmark OCI builds."""

import argparse
import filecmp
import hashlib
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

HERE = Path(__file__).resolve().parent
BUILDKIT = "moby/buildkit:v0.25.1@sha256:dccc69dd895968c4f21aa9e43e715f25f0cedfce4b17f1014c88c307928e22fc"
SOURCE_DATE_EPOCH = "1796950034"  # D20 benchmark revision timestamp.
IMAGE = "queryproof-corpus-measurement:d41"


def build(context: Path, output: Path) -> None:
    builder = f"queryproof-measurement-{uuid4().hex[:12]}"
    subprocess.run(
        ["docker", "buildx", "create", "--name", builder, "--driver",
         "docker-container", "--driver-opt", f"image={BUILDKIT}"],
        check=True,
    )
    try:
        subprocess.run(
            ["docker", "buildx", "build", "--builder", builder, "--no-cache",
             "--platform", "linux/amd64", "--network", "none", "--progress", "plain",
             "--provenance=false", "--sbom=false",
             "--build-arg", f"SOURCE_DATE_EPOCH={SOURCE_DATE_EPOCH}",
             "--file", str(HERE / "measurement-reproducible.Dockerfile"),
             "--output", f"type=oci,name={IMAGE},rewrite-timestamp=true,"
                         f"compression=gzip,compression-level=6,dest={output}",
             str(context)],
            check=True,
        )
    finally:
        subprocess.run(["docker", "buildx", "rm", builder], check=True)


def sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--parseval", type=Path, required=True)
    parser.add_argument("--sqleq-runtime", type=Path, required=True)
    parser.add_argument("--wheels", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True, help="New directory for both OCI tars")
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    archives = [output / f"build-{run}.oci.tar" for run in (1, 2)]
    for archive in archives:
        with TemporaryDirectory(prefix="inputs-", dir=output) as temporary:
            context = Path(temporary)
            shutil.copyfile(args.parseval, context / "parseval.zip")
            shutil.copyfile(args.sqleq_runtime, context / "sqleq-runtime.tar")
            for name in ("reproducible-runtime.lock", "reproducible-backend.lock"):
                shutil.copyfile(HERE / name, context / name)
            wheels = context / "wheels"
            wheels.mkdir()
            for wheel in sorted(args.wheels.glob("*.whl")):
                shutil.copyfile(wheel, wheels / wheel.name)
            build(context, archive)
        print(f"{sha256(archive)}  {archive}", flush=True)
    if not filecmp.cmp(*archives, shallow=False):
        parser.exit(1, "The OCI archives differ. Both outputs were retained.\n")
    print(f"Verified two byte-identical OCI archives ({archives[0].stat().st_size} bytes)")


if __name__ == "__main__":
    main()
