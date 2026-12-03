"""Read-only raw SQL helpers for Disaster DB analysis tooling."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
import json
import os
import re
from typing import Any


DEFAULT_MAX_ROWS = 500
MAX_ALLOWED_ROWS = 5000
DEFAULT_STATEMENT_TIMEOUT_MS = 30_000


class ReadonlySqlError(ValueError):
    """Raised when a SQL statement is not allowed by the read-only guard."""


class ReadonlySqlConfigError(RuntimeError):
    """Raised when the read-only SQL connection is not configured."""


DANGEROUS_KEYWORDS = {
    "alter",
    "call",
    "cluster",
    "comment",
    "copy",
    "create",
    "delete",
    "do",
    "drop",
    "execute",
    "grant",
    "insert",
    "listen",
    "lock",
    "merge",
    "notify",
    "prepare",
    "reassign",
    "refresh",
    "reindex",
    "reset",
    "revoke",
    "set",
    "truncate",
    "update",
    "vacuum",
}


SCHEMA_SQL = """
select
  c.table_schema,
  c.table_name,
  case
    when t.table_type = 'BASE TABLE' then 'table'
    when t.table_type = 'VIEW' then 'view'
    else lower(t.table_type)
  end as relation_type,
  obj_description(format('%%I.%%I', c.table_schema, c.table_name)::regclass) as relation_comment,
  c.ordinal_position,
  c.column_name,
  c.data_type,
  c.udt_name,
  c.is_nullable,
  c.column_default,
  col_description(format('%%I.%%I', c.table_schema, c.table_name)::regclass, c.ordinal_position) as column_comment
from information_schema.columns c
join information_schema.tables t
  on t.table_schema = c.table_schema
 and t.table_name = c.table_name
where c.table_schema = 'public'
  and t.table_type in ('BASE TABLE', 'VIEW')
order by c.table_name, c.ordinal_position
"""


@dataclass(frozen=True)
class SqlValidation:
    sql: str
    sanitized_sql: str
    leading_keyword: str


def _get_database_url() -> str:
    value = str(os.getenv("SUPABASE_READONLY_DATABASE_URL") or "").strip()
    if not value:
        raise ReadonlySqlConfigError(
            "Missing SUPABASE_READONLY_DATABASE_URL. Configure a read-only Postgres "
            "connection string before using raw SQL skills."
        )
    return value


def _mask_sql_literals_and_comments(sql: str) -> str:
    output: list[str] = []
    index = 0
    length = len(sql)

    while index < length:
        char = sql[index]
        next_char = sql[index + 1] if index + 1 < length else ""

        if char == "-" and next_char == "-":
            output.extend("  ")
            index += 2
            while index < length and sql[index] not in "\r\n":
                output.append(" ")
                index += 1
            continue

        if char == "/" and next_char == "*":
            output.extend("  ")
            index += 2
            while index < length:
                if sql[index] == "*" and index + 1 < length and sql[index + 1] == "/":
                    output.extend("  ")
                    index += 2
                    break
                output.append("\n" if sql[index] in "\r\n" else " ")
                index += 1
            continue

        if char in {"'", '"'}:
            quote = char
            output.append(" ")
            index += 1
            while index < length:
                current = sql[index]
                if current in "\r\n":
                    output.append("\n")
                else:
                    output.append(" ")
                if current == quote:
                    if index + 1 < length and sql[index + 1] == quote:
                        output.append(" ")
                        index += 2
                        continue
                    index += 1
                    break
                index += 1
            continue

        if char == "$":
            tag_match = re.match(r"\$[A-Za-z_][A-Za-z0-9_]*\$|\$\$", sql[index:])
            if tag_match:
                tag = tag_match.group(0)
                output.extend(" " * len(tag))
                index += len(tag)
                end_index = sql.find(tag, index)
                if end_index == -1:
                    output.extend("\n" if item in "\r\n" else " " for item in sql[index:])
                    break
                body = sql[index:end_index]
                output.extend("\n" if item in "\r\n" else " " for item in body)
                output.extend(" " * len(tag))
                index = end_index + len(tag)
                continue

        output.append(char)
        index += 1

    return "".join(output)


def _has_multiple_statements(sanitized_sql: str) -> bool:
    stripped = sanitized_sql.strip()
    if not stripped:
        return False
    semicolon_positions = [match.start() for match in re.finditer(";", sanitized_sql)]
    if not semicolon_positions:
        return False
    return any(position < len(sanitized_sql.rstrip()) - 1 for position in semicolon_positions)


def validate_readonly_sql(sql: str) -> SqlValidation:
    normalized = str(sql or "").strip()
    if not normalized:
        raise ReadonlySqlError("SQL must be non-empty.")
    if "\x00" in normalized:
        raise ReadonlySqlError("SQL must not contain NUL bytes.")

    sanitized = _mask_sql_literals_and_comments(normalized)
    if _has_multiple_statements(sanitized):
        raise ReadonlySqlError("Only one SQL statement is allowed.")

    keyword_match = re.search(r"\b([A-Za-z_][A-Za-z0-9_]*)\b", sanitized)
    if not keyword_match:
        raise ReadonlySqlError("SQL must start with SELECT, WITH, or EXPLAIN.")
    leading_keyword = keyword_match.group(1).casefold()
    if leading_keyword not in {"select", "with", "explain"}:
        raise ReadonlySqlError("Only SELECT, WITH, and EXPLAIN statements are allowed.")

    keyword_pattern = r"\b(" + "|".join(sorted(DANGEROUS_KEYWORDS)) + r")\b"
    dangerous_match = re.search(keyword_pattern, sanitized, flags=re.IGNORECASE)
    if dangerous_match:
        raise ReadonlySqlError(
            f"Disallowed SQL keyword: {dangerous_match.group(1).upper()}."
        )
    if re.search(r"\bfor\s+(no\s+key\s+)?update\b", sanitized, flags=re.IGNORECASE):
        raise ReadonlySqlError("SELECT FOR UPDATE is not allowed.")
    if re.search(r"\bfor\s+share\b", sanitized, flags=re.IGNORECASE):
        raise ReadonlySqlError("SELECT FOR SHARE is not allowed.")

    return SqlValidation(
        sql=normalized.rstrip(";").strip(),
        sanitized_sql=sanitized,
        leading_keyword=leading_keyword,
    )


def _json_default(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def _json_safe(value: Any) -> Any:
    return json.loads(json.dumps(value, ensure_ascii=False, default=_json_default))


def _coerce_max_rows(max_rows: int) -> int:
    try:
        value = int(max_rows)
    except (TypeError, ValueError) as exc:
        raise ValueError("max_rows must be an integer.") from exc
    if value <= 0:
        raise ValueError("max_rows must be positive.")
    return min(value, MAX_ALLOWED_ROWS)


def _coerce_statement_timeout_ms(statement_timeout_ms: int) -> int:
    try:
        value = int(statement_timeout_ms)
    except (TypeError, ValueError) as exc:
        raise ValueError("statement_timeout_ms must be an integer.") from exc
    if value <= 0:
        raise ValueError("statement_timeout_ms must be positive.")
    return value


def _connect(*, row_factory: Any | None = None) -> Any:
    try:
        import psycopg
    except ImportError as exc:  # pragma: no cover - dependency gate
        raise RuntimeError(
            "psycopg is required for raw SQL skills. Run `uv sync` after updating dependencies."
        ) from exc

    kwargs = {"connect_timeout": 10}
    if row_factory is not None:
        kwargs["row_factory"] = row_factory
    return psycopg.connect(_get_database_url(), **kwargs)


def execute_readonly_sql(
    sql: str,
    params: dict[str, Any] | list[Any] | tuple[Any, ...] | None = None,
    *,
    max_rows: int = DEFAULT_MAX_ROWS,
    statement_timeout_ms: int = DEFAULT_STATEMENT_TIMEOUT_MS,
) -> dict[str, Any]:
    """Execute one read-only SQL statement against the configured database."""

    validation = validate_readonly_sql(sql)
    row_limit = _coerce_max_rows(max_rows)
    timeout_ms = _coerce_statement_timeout_ms(statement_timeout_ms)
    # Only bind params when some are supplied. Passing an empty mapping still
    # makes psycopg parse the SQL for placeholders, so a literal `%` (e.g. in
    # `ILIKE '%Brazil%'`) raises "only '%s','%b','%t' are allowed as
    # placeholders". With no params, execute(sql) leaves `%` literal.
    query_params = params or None
    _get_database_url()

    try:
        from psycopg.rows import dict_row
    except ImportError as exc:  # pragma: no cover - dependency gate
        raise RuntimeError(
            "psycopg is required for raw SQL skills. Run `uv sync` after updating dependencies."
        ) from exc

    with _connect(row_factory=dict_row) as conn:
        with conn.transaction():
            conn.execute("set transaction read only")
            conn.execute(f"set local statement_timeout = {timeout_ms}")
            with conn.cursor() as cursor:
                if query_params is None:
                    cursor.execute(validation.sql)
                else:
                    cursor.execute(validation.sql, query_params)
                columns = [column.name for column in (cursor.description or [])]
                fetched = cursor.fetchmany(row_limit + 1) if columns else []

    rows = list(fetched[:row_limit])
    return {
        "columns": columns,
        "rows": _json_safe(rows),
        "row_count": len(rows),
        "truncated": len(fetched) > row_limit,
        "sql": validation.sql,
        "params": _json_safe(query_params or {}),
    }


def describe_public_schema(
    *,
    max_rows: int = MAX_ALLOWED_ROWS,
    statement_timeout_ms: int = DEFAULT_STATEMENT_TIMEOUT_MS,
) -> dict[str, Any]:
    """Return public table/view columns and comments for SQL-writing agents."""

    result = execute_readonly_sql(
        SCHEMA_SQL,
        max_rows=max_rows,
        statement_timeout_ms=statement_timeout_ms,
    )
    relations: dict[str, dict[str, Any]] = {}
    for row in result["rows"]:
        relation_name = str(row["table_name"])
        relation = relations.setdefault(
            relation_name,
            {
                "schema": row["table_schema"],
                "name": relation_name,
                "type": row["relation_type"],
                "comment": row["relation_comment"],
                "columns": [],
            },
        )
        relation["columns"].append(
            {
                "name": row["column_name"],
                "data_type": row["data_type"],
                "udt_name": row["udt_name"],
                "nullable": row["is_nullable"] == "YES",
                "default": row["column_default"],
                "comment": row["column_comment"],
            }
        )
    return {
        "relations": list(relations.values()),
        "relation_count": len(relations),
        "truncated": result["truncated"],
    }


__all__ = [
    "DEFAULT_MAX_ROWS",
    "ReadonlySqlConfigError",
    "ReadonlySqlError",
    "SqlValidation",
    "describe_public_schema",
    "execute_readonly_sql",
    "validate_readonly_sql",
]
