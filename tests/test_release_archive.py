import gzip
import io
import tarfile

from scripts.build_release import normalize_sdist


def test_sdist_normalization_ignores_build_timestamps_and_header_order(tmp_path):
    payloads = {"project/README.md": b"release description\n", "project/run": b"example\n"}
    root = "project"
    epoch = 1_796_993_062
    results = []
    for index, paths in enumerate((tuple(payloads), tuple(reversed(payloads)))):
        source = tmp_path / f"raw-{index}.tar.gz"
        destination = tmp_path / f"normalized-{index}.tar.gz"
        timestamp = epoch + 10 + index
        with (
            gzip.GzipFile(source, "wb", mtime=timestamp) as compressed,
            tarfile.open(fileobj=compressed, mode="w") as archive,
        ):
            directory = tarfile.TarInfo(root)
            directory.type = tarfile.DIRTYPE
            directory.mtime = timestamp
            archive.addfile(directory)
            for path in paths:
                info = tarfile.TarInfo(path)
                info.mtime = timestamp
                info.uid = index + 100
                info.pax_headers = {"atime": str(timestamp)}
                info.mode = 0o700 if path.endswith("/run") else 0o600
                info.size = len(payloads[path])
                archive.addfile(info, io.BytesIO(payloads[path]))
        normalize_sdist(source, destination, epoch)
        results.append(destination.read_bytes())

    assert results[0] == results[1]
    assert int.from_bytes(results[0][4:8], "little") == epoch
    with tarfile.open(fileobj=io.BytesIO(results[0]), mode="r:gz") as archive:
        members = archive.getmembers()
        assert [member.name for member in members] == [root, *sorted(payloads)]
        assert [member.mtime for member in members] == [epoch] * 3
        assert [member.mode for member in members] == [0o755, 0o644, 0o755]
        assert all(member.uid == 0 and not member.pax_headers for member in members)
        assert {name: archive.extractfile(name).read() for name in payloads} == payloads
