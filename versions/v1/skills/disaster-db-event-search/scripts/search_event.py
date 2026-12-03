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
    from disaster_db.event.query_service import search_event_candidates

    parser = argparse.ArgumentParser()
    parser.add_argument("--query", required=True)
    parser.add_argument("--event-type")
    parser.add_argument("--limit", type=int, default=5)
    args = parser.parse_args(argv)

    result = {
        "query": args.query,
        "event_type": args.event_type,
        "candidates": search_event_candidates(
            args.query,
            limit=args.limit,
            event_type=args.event_type,
        ),
    }
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
