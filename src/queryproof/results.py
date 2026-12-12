"""Comparison over positional, nullable SQL integer rows."""

from collections import Counter
from collections.abc import Iterable

from ._values import Row as Row
from ._values import is_int64


def same_bag(
    left: Iterable[Row],
    right: Iterable[Row],
    *,
    left_arity: int,
    right_arity: int,
) -> bool:
    """Compare bounded row streams, including their declared arities.

    Raise ValueError for unsupported cells, invalid arities or malformed rows.
    """
    left_counts = _row_counts(left, left_arity)
    right_counts = _row_counts(right, right_arity)
    return left_arity == right_arity and left_counts == right_counts


def _row_counts(rows: Iterable[Row], arity: int) -> Counter[Row]:
    if type(arity) is not int or arity < 1:
        raise ValueError("result arity must be a positive integer")
    counts: Counter[Row] = Counter()
    for row in rows:
        if type(row) is not tuple or len(row) != arity:
            raise ValueError("each row must be a tuple matching result arity")
        for cell in row:
            if cell is not None and not is_int64(cell):
                raise ValueError("only NULL and signed 64-bit integers are supported")
        counts[row] += 1
    return counts
