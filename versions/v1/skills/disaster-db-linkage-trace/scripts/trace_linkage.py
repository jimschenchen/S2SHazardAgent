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
    from disaster_db.event.query_service import (
        get_emdat_row_by_source_event_id,
        load_event_group_dossier,
    )

    parser = argparse.ArgumentParser()
    parser.add_argument("--group-id", required=True)
    args = parser.parse_args(argv)

    dossier = load_event_group_dossier(args.group_id, segment_limit=10, article_limit=10)
    emdat_rows = []
    for linkage in dossier.get("linkages") or []:
        if str(linkage.get("data_source") or "") != "EM-DAT":
            continue
        source_event_id = str(linkage.get("source_event_id") or "").strip()
        if not source_event_id:
            continue
        emdat_row = get_emdat_row_by_source_event_id(source_event_id)
        if emdat_row is not None:
            emdat_rows.append(emdat_row)

    payload = {
        "group_id": args.group_id,
        "linkages": dossier.get("linkages") or [],
        "emdat_rows": emdat_rows,
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
