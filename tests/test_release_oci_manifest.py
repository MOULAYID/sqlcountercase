import hashlib
import io
import json
import tarfile

import pytest

from scripts.release_oci_manifest import IMAGE_MANIFEST, manifest_bytes


def _descriptor(data):
    return {"size": len(data), "digest": "sha256:" + hashlib.sha256(data).hexdigest()}


def _archive(path, corrupt_manifest=False):
    config = b'{"os":"linux","architecture":"arm64"}'
    config_descriptor = _descriptor(config)
    manifest = json.dumps({"config": config_descriptor, "layers": []}).encode()
    manifest_descriptor = {**_descriptor(manifest), "mediaType": IMAGE_MANIFEST}
    members = {
        "index.json": json.dumps({"manifests": [manifest_descriptor]}).encode(),
        "blobs/" + config_descriptor["digest"].replace(":", "/"): config,
        "blobs/" + manifest_descriptor["digest"].replace(":", "/"):
            manifest + b"\n" if corrupt_manifest else manifest,
    }
    with tarfile.open(path, "w") as archive:
        for name, data in members.items():
            member = tarfile.TarInfo(name)
            member.size = len(data)
            archive.addfile(member, io.BytesIO(data))
    return manifest


def test_extracts_exact_manifest_bytes(tmp_path):
    archive = tmp_path / "image.tar"
    expected = _archive(archive)
    assert manifest_bytes(archive, "arm64") == expected


def test_rejects_wrong_architecture(tmp_path):
    archive = tmp_path / "image.tar"
    _archive(archive)
    with pytest.raises(ValueError, match="not linux/amd64"):
        manifest_bytes(archive, "amd64")


def test_rejects_modified_manifest(tmp_path):
    archive = tmp_path / "image.tar"
    _archive(archive, corrupt_manifest=True)
    with pytest.raises(ValueError, match="does not match its descriptor"):
        manifest_bytes(archive, "arm64")
