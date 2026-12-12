"""Export the verified image manifest bytes from a single-platform OCI archive."""

import argparse
import hashlib
import json
import re
import tarfile
from pathlib import Path

IMAGE_MANIFEST = "application/vnd.oci.image.manifest.v1+json"


def _read_member(archive, name):
    member = archive.getmember(name)
    if not member.isfile():
        raise ValueError(f"{name} must be a regular archive member")
    with archive.extractfile(member) as stream:
        return stream.read()


def _read_blob(archive, descriptor):
    digest = descriptor["digest"]
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
        raise ValueError("OCI descriptor must use a SHA-256 digest")
    data = _read_member(archive, f"blobs/{digest.replace(':', '/')}")
    if len(data) != descriptor["size"] or f"sha256:{hashlib.sha256(data).hexdigest()}" != digest:
        raise ValueError(f"OCI blob does not match its descriptor: {digest}")
    return data


def manifest_bytes(path, architecture):
    with tarfile.open(path, "r:") as archive:
        index = json.loads(_read_member(archive, "index.json"))
        manifests = index["manifests"]
        if len(manifests) != 1 or manifests[0]["mediaType"] != IMAGE_MANIFEST:
            raise ValueError("expected one OCI image manifest")
        manifest = _read_blob(archive, manifests[0])
        config = json.loads(_read_blob(archive, json.loads(manifest)["config"]))
        if (config["os"], config["architecture"]) != ("linux", architecture):
            raise ValueError(f"OCI image is not linux/{architecture}")
        return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("architecture", choices=("amd64", "arm64"))
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.write_bytes(manifest_bytes(args.archive, args.architecture))


if __name__ == "__main__":
    main()
