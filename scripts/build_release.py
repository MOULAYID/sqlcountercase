"""Build a timestamp-normalized source distribution and a wheel from it."""

import argparse
import gzip
import os
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path
from tempfile import TemporaryDirectory

PROJECT = Path(__file__).resolve().parents[1]


def normalize_sdist(source: Path, destination: Path, epoch: int) -> None:
    """Keep member paths and contents while standardizing archive metadata."""
    with (
        tarfile.open(source, "r:gz") as original,
        destination.open("xb") as output,
        gzip.GzipFile(filename="", mode="wb", fileobj=output, mtime=epoch) as compressed,
        tarfile.open(fileobj=compressed, mode="w", format=tarfile.PAX_FORMAT) as normalized,
    ):
        for member in sorted(original, key=lambda item: item.name):
            entry = tarfile.TarInfo(member.name)
            entry.mtime = epoch
            if member.isdir():
                entry.type = tarfile.DIRTYPE
                entry.mode = 0o755
                normalized.addfile(entry)
            elif member.isfile():
                entry.mode = 0o755 if member.mode & 0o111 else 0o644
                entry.size = member.size
                contents = original.extractfile(member)
                assert contents is not None
                with contents:
                    normalized.addfile(entry, contents)
            else:
                raise ValueError(f"unsupported source archive member: {member.name}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new directory for the release artifacts")
    args = parser.parse_args()
    value = os.environ.get("SOURCE_DATE_EPOCH", "")
    try:
        epoch = int(value)
    except ValueError:
        parser.error("set SOURCE_DATE_EPOCH to the release commit's Unix timestamp in seconds")
    if not 0 <= epoch < 2**32:
        parser.error("SOURCE_DATE_EPOCH is outside the gzip timestamp range")
    destination = args.output.resolve()
    if destination.exists():
        parser.error(f"output directory already exists: {destination}")

    with TemporaryDirectory(prefix="queryproof-release-") as directory:
        staging = Path(directory)
        raw = staging / "raw"
        subprocess.run(
            [sys.executable, "-m", "build", "--no-isolation", "--sdist", "--outdir", raw, PROJECT],
            check=True,
        )
        (source,) = raw.glob("*.tar.gz")
        artifacts = staging / "artifacts"
        artifacts.mkdir()
        sdist = artifacts / source.name
        normalize_sdist(source, sdist, epoch)
        subprocess.run(
            [sys.executable, "-m", "pip", "wheel", "--no-build-isolation", "--no-deps",
             "--no-cache-dir", "--wheel-dir", artifacts, sdist],
            check=True,
        )
        destination.mkdir(parents=True)
        for artifact in sorted(artifacts.iterdir()):
            shutil.copyfile(artifact, destination / artifact.name)


if __name__ == "__main__":
    main()
