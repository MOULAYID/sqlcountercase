from pathlib import Path

import duckdb
import pytest

from queryproof import (
    Column,
    DuckDBLimitExceeded,
    DuckDBLimits,
    Schema,
    Table,
    UnsupportedSelect,
    execute_duckdb,
)
from queryproof import duckdb_adapter


@pytest.fixture
def data():
    schema = Schema((Table("samples", (Column("value", True),)),))
    return schema, {"samples": [(9,), (None,)]}


@pytest.mark.parametrize(
    "sql", ["DELETE FROM samples", "SELECT value FROM samples; SELECT 1",
            "SELECT value FROM main.samples", "SELECT read_text('fixture.txt') FROM samples"],
)
def test_rejects_sql_before_creating_database(data, monkeypatch, sql):
    def unexpected_connection(*args, **kwargs):
        pytest.fail("invalid SQL opened a database")

    monkeypatch.setattr(duckdb, "connect", unexpected_connection)
    with pytest.raises(UnsupportedSelect):
        execute_duckdb(*data, sql)


def test_rejects_invalid_fixture_before_creating_database(data, monkeypatch):
    def unexpected_connection(*args, **kwargs):
        pytest.fail("invalid fixture opened a database")

    monkeypatch.setattr(duckdb, "connect", unexpected_connection)
    data[1]["samples"].append((True,))
    with pytest.raises(ValueError, match="signed 64-bit integer"):
        execute_duckdb(*data, "SELECT value FROM samples")


@pytest.mark.parametrize(
    ("limits", "expected"),
    [(DuckDBLimits(max_fixture_rows=1), "max_fixture_rows"),
     (DuckDBLimits(max_fixture_cells=1), "max_fixture_cells"),
     (DuckDBLimits(max_result_rows=1), "max_result_rows"),
     (DuckDBLimits(max_result_cells=3), "max_result_cells")],
)
def test_limits_reject_partial_observations(data, limits, expected):
    with pytest.raises(DuckDBLimitExceeded) as error:
        execute_duckdb(*data, "SELECT value, NULL FROM samples", limits=limits)
    assert error.value.limit == expected


@pytest.mark.parametrize("read_fails", [False, True])
def test_read_only_external_access_and_cleanup(data, tmp_path, monkeypatch, read_fails):
    marker = tmp_path / "synthetic.txt"
    marker.write_text("synthetic", encoding="utf-8")
    paths = []
    read_result = duckdb_adapter._read_result

    def observe(connection, *args):
        settings = connection.execute(
            "SELECT current_setting('access_mode'), current_setting('enable_external_access'), "
            "current_setting('lock_configuration')"
        ).fetchone()
        assert settings == ("read_only", False, True)
        path, = connection.execute(
            "SELECT path FROM duckdb_databases() WHERE path IS NOT NULL"
        ).fetchone()
        paths.append(Path(path))
        with pytest.raises(duckdb.Error, match="read-only"):
            connection.execute("INSERT INTO samples VALUES (99)")
        with pytest.raises(duckdb.PermissionException):
            connection.execute("SELECT content FROM read_text(?)", [str(marker)])
        if read_fails:
            raise RuntimeError("test query failure")
        return read_result(connection, *args)

    monkeypatch.setattr(duckdb_adapter, "_read_result", observe)
    if read_fails:
        with pytest.raises(RuntimeError, match="test query failure"):
            execute_duckdb(*data, "SELECT COUNT(*) FROM samples")
    else:
        result = execute_duckdb(*data, "SELECT COUNT(*) FROM samples")
        assert result.rows == ((2,),)
        assert result.engine_version == duckdb.__version__
    assert paths and all(not path.parent.exists() for path in paths)
