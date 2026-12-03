from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any


def _bootstrap_repo() -> None:
    src_dir = Path(__file__).resolve().parents[3] / "runtime" / "src"
    if not (src_dir / "disaster_db").is_dir():
        raise RuntimeError("Missing packaged runtime/src/disaster_db; install skills and runtime together")
    if str(src_dir) not in sys.path:
        sys.path.insert(0, str(src_dir))


def _load_params(raw: str | None) -> dict[str, Any] | list[Any] | None:
    if not raw:
        return None
    value = json.loads(raw)
    if not isinstance(value, (dict, list)):
        raise ValueError("--params must decode to a JSON object or array")
    return value


def main(argv: list[str] | None = None) -> int:
    _bootstrap_repo()
    from disaster_db.db.sql_query import execute_readonly_sql

    parser = argparse.ArgumentParser()
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--sql", help="Read-only SQL statement to execute.")
    source.add_argument("--file", help="Path to a .sql file containing one read-only statement.")
    parser.add_argument("--params", help="JSON object or array passed to psycopg as query params.")
    parser.add_argument("--max-rows", type=int, default=500)
    parser.add_argument("--statement-timeout-ms", type=int, default=30_000)
    args = parser.parse_args(argv)

    sql = args.sql
    if args.file:
        sql = Path(args.file).read_text(encoding="utf-8")

    result = execute_readonly_sql(
        str(sql or ""),
        _load_params(args.params),
        max_rows=args.max_rows,
        statement_timeout_ms=args.statement_timeout_ms,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
