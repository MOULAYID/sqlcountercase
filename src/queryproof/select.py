"""Admission and name binding for QueryProof's SQLite SELECT fragment."""

import re
from dataclasses import dataclass

from ._values import is_int64
from .schema import Column, Schema, Table

# Reserve SQLite's documented keywords, including permissive identifier
# fallbacks, and the context-sensitive boolean literal spellings.
_RESERVED = frozenset("""
    ABORT ACTION ADD AFTER ALL ALTER ALWAYS ANALYZE AND AS ASC ATTACH AUTOINCREMENT
    BEFORE BEGIN BETWEEN BY CASCADE CASE CAST CHECK COLLATE COLUMN COMMIT CONFLICT
    CONSTRAINT CREATE CROSS CURRENT CURRENT_DATE CURRENT_TIME CURRENT_TIMESTAMP
    DATABASE DEFAULT DEFERRABLE DEFERRED DELETE DESC DETACH DISTINCT DO DROP EACH
    ELSE END ESCAPE EXCEPT EXCLUDE EXCLUSIVE EXISTS EXPLAIN FAIL FALSE FILTER FIRST
    FOLLOWING FOR FOREIGN FROM FULL GENERATED GLOB GROUP GROUPS HAVING IF IGNORE
    IMMEDIATE IN INDEX INDEXED INITIALLY INNER INSERT INSTEAD INTERSECT INTO IS
    ISNULL JOIN KEY LAST LEFT LIKE LIMIT MATCH MATERIALIZED NATURAL NO NOT NOTHING
    NOTNULL NULL NULLS OF OFFSET ON OR ORDER OTHERS OUTER OVER PARTITION PLAN PRAGMA
    PRECEDING PRIMARY QUERY RAISE RANGE RECURSIVE REFERENCES REGEXP REINDEX RELEASE
    RENAME REPLACE RESTRICT RETURNING RIGHT ROLLBACK ROW ROWS SAVEPOINT SELECT SET
    TABLE TEMP TEMPORARY THEN TIES TO TRANSACTION TRIGGER TRUE UNBOUNDED UNION UNIQUE
    UPDATE USING VACUUM VALUES VIEW VIRTUAL WHEN WHERE WINDOW WITH WITHOUT
""".split())
_TOKEN = re.compile(
    r"(?P<space>[ \t\r\n\f]+)|[A-Za-z_][A-Za-z_0-9]*|[0-9]+|<>|<=|>="
    r"|(?P<invalid>--)|[(),.;*+=<>-]|(?P<other>(?s:.))"
)
_PRECEDENCE = {"OR": 1, "AND": 2, "=": 4, "<>": 4, "IS": 4, "<": 5, "<=": 5, ">": 5, ">=": 5}
_MAX_SQL_LENGTH = 65_536
_MAX_EXPRESSION_DEPTH = 64


class UnsupportedSelect(ValueError):
    """A query could not be admitted or bound to the declared schema."""


@dataclass(frozen=True, slots=True)
class BoundSource:
    """One visible table occurrence, including its alias if specified."""

    name: str
    table: Table


@dataclass(frozen=True, slots=True)
class BoundColumn:
    """An occurrence resolved to a visible source and its declared column."""

    source: BoundSource
    column: Column


@dataclass(frozen=True, slots=True)
class BoundSelect:
    """Admission result with the original SQL and bindings in query order."""

    sql: str
    arity: int
    sources: tuple[BoundSource, ...]
    columns: tuple[BoundColumn, ...]


@dataclass(frozen=True, slots=True)
class _Reference:
    name: str
    qualifier: str | None


@dataclass(frozen=True, slots=True)
class _Expression:
    predicate: bool = False
    column: bool = False
    column_equality: bool = False


def admit_select(sql: str, schema: Schema) -> BoundSelect:
    """Recognize and bind one SELECT without opening a database."""
    if not isinstance(schema, Schema):
        raise ValueError("SELECT admission requires a Schema declaration")
    if type(sql) is not str or len(sql) > _MAX_SQL_LENGTH:
        raise UnsupportedSelect(f"expected SQL text of at most {_MAX_SQL_LENGTH} characters")
    tokens = []
    for match in _TOKEN.finditer(sql):
        if match.lastgroup in {"invalid", "other"}:
            raise UnsupportedSelect(f"unsupported SQL token at character {match.start() + 1}")
        if match.lastgroup != "space":
            tokens.append(match[0])
    return _Parser(tokens, schema).parse(sql)


class _Parser:
    def __init__(self, tokens: list[str], schema: Schema) -> None:
        self.tokens = tokens
        self.index = 0
        self.tables = {table.name.lower(): table for table in schema.tables}
        self.sources: dict[str, BoundSource] = {}
        self.column_maps: dict[str, dict[str, Column]] = {}
        self.references: list[_Reference] = []

    def parse(self, sql: str) -> BoundSelect:
        self._expect("SELECT")
        distinct = self._take("DISTINCT")
        aggregate = self._projection_item()
        arity = 1
        while self._take(","):
            if self._projection_item() != aggregate:
                raise UnsupportedSelect("aggregate and scalar projections cannot be mixed")
            arity += 1
        if distinct and aggregate:
            raise UnsupportedSelect("DISTINCT is supported only on scalar projections")

        projection = self.references
        self.references = []
        self._expect("FROM")
        first_source = self._source()
        joins: list[tuple[BoundSource, list[_Reference]]] = []
        while self._join_prefix():
            added = self._source()
            self._expect("ON")
            if not self._expression().column_equality:
                raise UnsupportedSelect("JOIN ON requires an equality between two columns")
            joins.append((added, self.references))
            self.references = []

        if self._take("WHERE") and not self._expression().predicate:
            raise UnsupportedSelect("WHERE requires a predicate")
        self._take(";")
        if self.index != len(self.tokens):
            raise UnsupportedSelect("unexpected tokens after SELECT")

        columns = list(self._bind(projection))
        earlier = {first_source.name.lower()}
        for added, references in joins:
            # SQLite checks unqualified names for ambiguity across the full
            # FROM clause, even though admissible joins cannot look ahead.
            left, right = self._bind(references)
            if left.source is added:
                previous = right.source
            elif right.source is added:
                previous = left.source
            else:
                raise UnsupportedSelect("JOIN ON must reference the new source")
            if previous.name.lower() not in earlier:
                raise UnsupportedSelect("JOIN ON must connect the new source to a preceding source")
            earlier.add(added.name.lower())
            columns.extend((left, right))
        columns.extend(self._bind(self.references))
        return BoundSelect(sql, arity, tuple(self.sources.values()), tuple(columns))

    def _peek(self) -> str:
        return self.tokens[self.index].upper() if self.index < len(self.tokens) else ""

    def _take(self, token: str) -> bool:
        if self._peek() != token:
            return False
        self.index += 1
        return True

    def _expect(self, token: str) -> None:
        if not self._take(token):
            raise UnsupportedSelect(f"expected {token}")

    def _name(self) -> str:
        token = self._peek()
        if not token or not (token[0].isalpha() or token[0] == "_") or token in _RESERVED:
            raise UnsupportedSelect("expected an unquoted, non-keyword identifier")
        name = self.tokens[self.index]
        self.index += 1
        return name

    def _column(self) -> None:
        name = self._name()
        if self._take("."):
            reference = _Reference(self._name(), name)
        else:
            reference = _Reference(name, None)
        self.references.append(reference)

    def _source(self) -> BoundSource:
        name = self._name()
        if self._peek() == ".":
            raise UnsupportedSelect("schema-qualified table names are outside the SELECT fragment")
        table = self.tables.get(name.lower())
        if table is None:
            raise UnsupportedSelect(f"unknown table {name!r}")
        visible = self._name() if self._take("AS") else table.name
        key = visible.lower()
        if key in self.sources:
            raise UnsupportedSelect(f"duplicate source name {visible!r}")
        source = BoundSource(visible, table)
        self.sources[key] = source
        self.column_maps[key] = {column.name.lower(): column for column in table.columns}
        return source

    def _bind(self, references: list[_Reference]) -> tuple[BoundColumn, ...]:
        bindings = []
        for reference in references:
            key = reference.name.lower()
            if reference.qualifier is not None:
                qualifier = reference.qualifier.lower()
                if qualifier not in self.sources:
                    raise UnsupportedSelect(f"unknown source {reference.qualifier!r}")
                column = self.column_maps[qualifier].get(key)
                if column is None:
                    raise UnsupportedSelect(f"unknown column {reference.qualifier}.{reference.name}")
                bindings.append(BoundColumn(self.sources[qualifier], column))
            else:
                sources = [name for name, columns in self.column_maps.items() if key in columns]
                if not sources:
                    raise UnsupportedSelect(f"unknown column {reference.name!r}")
                if len(sources) > 1:
                    raise UnsupportedSelect(f"ambiguous column {reference.name!r}")
                source = sources[0]
                bindings.append(BoundColumn(self.sources[source], self.column_maps[source][key]))
        return tuple(bindings)

    def _join_prefix(self) -> bool:
        if self._take("LEFT"):
            self._take("OUTER")
        elif not self._take("INNER"):
            return self._take("JOIN")
        self._expect("JOIN")
        return True

    def _projection_item(self) -> bool:
        if self._peek() == "COUNT" and self.tokens[self.index + 1:self.index + 2] == ["("]:
            self.index += 2
            if not self._take("*"):
                self._column()
            self._expect(")")
            return True
        if self._expression().predicate:
            raise UnsupportedSelect("scalar projection cannot contain a predicate")
        return False

    def _expression(self, minimum: int = 0, depth: int = 0) -> _Expression:
        if depth >= _MAX_EXPRESSION_DEPTH:
            raise UnsupportedSelect("expression nesting limit exceeded")
        if self._take("NOT"):
            if not self._expression(3, depth + 1).predicate:
                raise UnsupportedSelect("NOT requires a predicate")
            left = _Expression(predicate=True)
        elif self._take("("):
            left = self._expression(depth=depth + 1)
            self._expect(")")
        elif self._take("NULL"):
            left = _Expression()
        elif self._peek().isdigit() or self._peek() in {"+", "-"}:
            self._integer()
            left = _Expression()
        else:
            self._column()
            left = _Expression(column=True)

        while (precedence := _PRECEDENCE.get(operator := self._peek(), -1)) >= minimum:
            self.index += 1
            if operator == "IS":
                self._take("NOT")
                self._expect("NULL")
                right = _Expression()
            else:
                right = self._expression(precedence + 1, depth + 1)
            predicate_operator = operator in {"AND", "OR"}
            if left.predicate != predicate_operator or right.predicate != predicate_operator:
                raise UnsupportedSelect(f"invalid operands for {operator}")
            left = _Expression(
                predicate=True,
                column_equality=operator == "=" and left.column and right.column,
            )
        return left

    def _integer(self) -> None:
        negative = self._take("-")
        if not negative:
            self._take("+")
        token = self._peek()
        if not token.isdigit():
            raise UnsupportedSelect("expected a base-10 integer after the sign")
        self.index += 1
        digits = token.lstrip("0") or "0"
        if len(digits) > 19 or not is_int64(int(("-" if negative else "") + digits)):
            raise UnsupportedSelect("integer literal is outside the signed 64-bit range")
