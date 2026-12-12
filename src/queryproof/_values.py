"""Value domain shared by fixtures and result observations."""

from typing import TypeGuard

Row = tuple[int | None, ...]
Fixture = dict[str, tuple[Row, ...]]


def is_int64(value: object) -> TypeGuard[int]:
    return type(value) is int and -(2**63) <= value < 2**63
