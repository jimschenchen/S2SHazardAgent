from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def _bootstrap_repo() -> None:
    src_dir = Path(__file__).resolve().parents[3] / "runtime" / "src"
    if not (src_dir / "disaster_db").is_dir():
        raise RuntimeError("Missing packaged runtime/src/disaster_db; install skills and runtime together")
    if str(src_dir) not in sys.path:
        sys.path.insert(0, str(src_dir))


def main(argv: list[str] | None = None) -> int:
    _bootstrap_repo()
    from disaster_db.db.sql_query import describe_public_schema

    parser = argparse.ArgumentParser()
    parser.add_argument("--max-rows", type=int, default=5000)
    parser.add_argument("--statement-timeout-ms", type=int, default=30_000)
    args = parser.parse_args(argv)

    result = describe_public_schema(
        max_rows=args.max_rows,
        statement_timeout_ms=args.statement_timeout_ms,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
