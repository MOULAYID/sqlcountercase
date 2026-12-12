"""Strict version 1 witness encoding and decoding."""

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, replace
from types import MappingProxyType

from ._values import Row, is_int64
from .fixtures import validate_fixture
from .results import same_bag
from .runner import ComparisonEvidence
from .schema import Column, ForeignKey, Schema, Table
from .sqlite_adapter import SQLiteResult

_FORMAT = "queryproof.witness"
_VERSION = "1"
_DEFAULT_MAX_BYTES = 8 * 1024 * 1024
_MAX_ARITY = 2**53 - 1
_ENGINE_VERSION = re.compile(r"[0-9]+(?:[.][0-9]+){2,3}")
_CELL = re.compile(r"0|-?[1-9][0-9]{0,18}")
_OUT_OF_RANGE_NUMBER = object()


class WitnessError(ValueError):
    """Malformed or invalid witness data."""


class UnsupportedWitnessVersion(WitnessError):
    """A witness uses a version this SDK does not read."""


class WitnessSizeExceeded(WitnessError):
    """The witness exceeds the configured byte limit."""


@dataclass(frozen=True, slots=True)
class Witness:
    """Validated recorded inputs and observations awaiting replay."""

    expected: ComparisonEvidence

    def __post_init__(self) -> None:
        evidence = self.expected
        if type(evidence) is not ComparisonEvidence:
            raise WitnessError("expected comparison evidence")
        if any(type(sql) is not str or not sql for sql in (evidence.left_sql, evidence.right_sql)):
            raise WitnessError("witness SQL must be nonempty text")
        if any(
            type(result) is not SQLiteResult
            or type(result.engine_version) is not str
            or _ENGINE_VERSION.fullmatch(result.engine_version) is None
            or type(result.arity) is not int
            or not 1 <= result.arity <= _MAX_ARITY
            or type(result.rows) is not tuple
            for result in (evidence.left, evidence.right)
        ):
            raise WitnessError("invalid recorded SQLite observation")
        if evidence.left.engine_version != evidence.right.engine_version:
            raise WitnessError("recorded observations must share one SQLite version")
        if not isinstance(evidence.fixture, Mapping):
            raise WitnessError("fixture must be a mapping")
        fixture = {}
        for name, rows in evidence.fixture.items():
            if type(rows) not in (tuple, list):
                raise WitnessError("fixture tables must contain row sequences")
            fixture[name] = tuple(rows)
        try:
            validate_fixture(evidence.schema, fixture)
            matches = same_bag(
                evidence.left.rows, evidence.right.rows,
                left_arity=evidence.left.arity, right_arity=evidence.right.arity,
            )
        except ValueError as error:
            raise WitnessError(str(error)) from error
        if matches:
            raise WitnessError("recorded observations must differ")
        ordered = {table.name: fixture[table.name] for table in evidence.schema.tables}
        object.__setattr__(self, "expected", replace(evidence, fixture=MappingProxyType(ordered)))


def dumps_witness(
    witness: Witness | ComparisonEvidence, *, max_bytes: int = _DEFAULT_MAX_BYTES
) -> str:
    """Serialize a witness as compact version 1 JSON."""
    _validate_max_bytes(max_bytes)
    evidence = (witness if type(witness) is Witness else Witness(witness)).expected
    document = {
        "format": _FORMAT,
        "version": _VERSION,
        "engine": {"name": "sqlite", "version": evidence.left.engine_version},
        "schema": {"tables": [
            {
                "name": table.name,
                "columns": [
                    {"name": column.name, "type": column.type.value, "nullable": column.nullable}
                    for column in table.columns
                ],
                "primary_key": table.primary_key,
                "foreign_keys": [
                    {"column": key.column, "references_table": key.references_table}
                    for key in table.foreign_keys
                ],
            }
            for table in evidence.schema.tables
        ]},
        "fixture": {name: _encode_rows(rows) for name, rows in evidence.fixture.items()},
        "queries": {
            "left": _encode_query(evidence.left_sql, evidence.left),
            "right": _encode_query(evidence.right_sql, evidence.right),
        },
    }
    text = json.dumps(document, ensure_ascii=True, separators=(",", ":"))
    _check_size(len(text), max_bytes)
    return text


def loads_witness(document: str | bytes, *, max_bytes: int = _DEFAULT_MAX_BYTES) -> Witness:
    """Decode and validate version 1 data without executing either query."""
    _validate_max_bytes(max_bytes)
    if type(document) not in (str, bytes):
        raise WitnessError("witness must be JSON text or UTF-8 bytes")
    _check_size(len(document), max_bytes)
    try:
        if type(document) is bytes:
            text = document.decode("utf-8")
        else:
            _check_size(len(document.encode("utf-8")), max_bytes)
            text = document
        value = json.loads(
            text, object_pairs_hook=_unique_members, parse_constant=_reject_constant,
            parse_int=_parse_integer, parse_float=lambda _: _OUT_OF_RANGE_NUMBER,
        )
    except (UnicodeError, json.JSONDecodeError, RecursionError) as error:
        raise WitnessError("malformed UTF-8 witness JSON") from error

    if type(value) is not dict or value.get("format") != _FORMAT or type(value.get("version")) is not str:
        raise WitnessError("invalid witness envelope")
    if value["version"] != _VERSION:
        raise UnsupportedWitnessVersion("unsupported witness version")
    _object(value, "witness", "format", "version", "engine", "schema", "fixture", "queries")
    engine = _object(value["engine"], "engine", "name", "version")
    if engine["name"] != "sqlite":
        raise WitnessError("version 1 witnesses require SQLite")
    queries = _object(value["queries"], "queries", "left", "right")
    left_sql, left = _decode_query(queries["left"], engine["version"])
    right_sql, right = _decode_query(queries["right"], engine["version"])
    if type(value["fixture"]) is not dict:
        raise WitnessError("fixture must be an object")
    return Witness(ComparisonEvidence(
        _decode_schema(value["schema"]),
        {name: _decode_rows(rows) for name, rows in value["fixture"].items()},
        left_sql, right_sql, left, right,
    ))


def _validate_max_bytes(max_bytes: int) -> None:
    if type(max_bytes) is not int or max_bytes < 1:
        raise ValueError("max_bytes must be a positive integer")


def _check_size(size: int, maximum: int) -> None:
    if size > maximum:
        raise WitnessSizeExceeded("witness exceeds max_bytes")


def _unique_members(pairs: list[tuple[str, object]]) -> dict[str, object]:
    members = {}
    for key, value in pairs:
        if key in members:
            raise WitnessError("duplicate JSON object member")
        members[key] = value
    return members


def _reject_constant(_: str) -> None:
    raise WitnessError("nonstandard JSON numeric constant")


def _parse_integer(token: str) -> object:
    return int(token) if len(token) <= 17 else _OUT_OF_RANGE_NUMBER


def _object(value: object, label: str, *fields: str) -> dict:
    if type(value) is not dict or value.keys() != set(fields):
        raise WitnessError(f"invalid {label} object members")
    return value


def _array(value: object, label: str) -> list:
    if type(value) is not list:
        raise WitnessError(f"{label} must be an array")
    return value


def _decode_schema(value: object) -> Schema:
    schema = _object(value, "schema", "tables")
    tables = []
    try:
        for raw in _array(schema["tables"], "tables"):
            table = _object(raw, "table", "name", "columns", "primary_key", "foreign_keys")
            columns = []
            for item in _array(table["columns"], "columns"):
                column = _object(item, "column", "name", "type", "nullable")
                if column["type"] != "INTEGER":
                    raise WitnessError("version 1 columns must have type INTEGER")
                columns.append(Column(column["name"], column["nullable"]))
            foreign_keys = tuple(
                ForeignKey(**_object(item, "foreign key", "column", "references_table"))
                for item in _array(table["foreign_keys"], "foreign_keys")
            )
            tables.append(Table(table["name"], tuple(columns), table["primary_key"], foreign_keys))
        return Schema(tuple(tables))
    except ValueError as error:
        raise WitnessError(str(error)) from error


def _decode_query(value: object, engine_version: str) -> tuple[str, SQLiteResult]:
    query = _object(value, "query", "sql", "expected")
    expected = _object(query["expected"], "observation", "arity", "rows")
    return query["sql"], SQLiteResult(engine_version, expected["arity"], _decode_rows(expected["rows"]))


def _decode_rows(value: object) -> tuple[Row, ...]:
    rows = []
    for raw in _array(value, "rows"):
        row = []
        for cell in _array(raw, "row"):
            if cell is None:
                row.append(None)
                continue
            if type(cell) is not str or _CELL.fullmatch(cell) is None:
                raise WitnessError("witness cells must be NULL or canonical decimal strings")
            integer = int(cell)
            if not is_int64(integer):
                raise WitnessError("witness cell is outside the signed 64-bit range")
            row.append(integer)
        rows.append(tuple(row))
    return tuple(rows)


def _encode_query(sql: str, observation: SQLiteResult) -> dict:
    return {"sql": sql, "expected": {"arity": observation.arity, "rows": _encode_rows(observation.rows)}}


def _encode_rows(rows: tuple[Row, ...]) -> list[list[str | None]]:
    return [[None if cell is None else str(cell) for cell in row] for row in rows]
