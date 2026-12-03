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
    from disaster_db.event.query_service import load_event_group_dossier

    parser = argparse.ArgumentParser()
    parser.add_argument("--group-id", required=True)
    parser.add_argument("--segment-limit", type=int, default=20)
    parser.add_argument("--article-limit", type=int, default=20)
    args = parser.parse_args(argv)

    result = load_event_group_dossier(
        args.group_id,
        segment_limit=args.segment_limit,
        article_limit=args.article_limit,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
