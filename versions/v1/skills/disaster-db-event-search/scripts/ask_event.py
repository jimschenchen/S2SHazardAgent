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


def _estimate_confidence(candidates: list[dict[str, Any]]) -> float:
    if not candidates:
        return 0.0
    top_score = int(candidates[0].get("score") or 0)
    second_score = int(candidates[1].get("score") or 0) if len(candidates) > 1 else 0
    if top_score >= 120 and top_score - second_score >= 30:
        return 0.95
    if top_score >= 95 and top_score - second_score >= 20:
        return 0.88
    if top_score >= 80:
        return 0.76
    if top_score >= 60:
        return 0.62
    return 0.45


def main(argv: list[str] | None = None) -> int:
    _bootstrap_repo()
    from disaster_db.event.query_service import (
        load_event_group_dossier,
        search_event_candidates,
    )

    parser = argparse.ArgumentParser()
    parser.add_argument("--query", required=True)
    parser.add_argument("--event-type")
    args = parser.parse_args(argv)

    candidates = search_event_candidates(args.query, limit=5, event_type=args.event_type)
    if not candidates:
        result = {
            "query": args.query,
            "chosen_group_id": None,
            "chosen_candidate": None,
            "confidence": 0.0,
            "runner_up_candidates": [],
            "event": None,
            "group_attributes": [],
            "legacy_p7_members": [],
            "linkages": [],
            "summary": None,
            "segments": [],
            "articles": [],
            "answer_backend": "evidence-payload",
        }
        print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
        return 0

    chosen_candidate = dict(candidates[0])
    dossier = load_event_group_dossier(chosen_candidate["group_id"])
    result = {
        "query": args.query,
        "chosen_group_id": chosen_candidate["group_id"],
        "chosen_candidate": chosen_candidate,
        "confidence": _estimate_confidence(candidates),
        "runner_up_candidates": [dict(item) for item in candidates[1:4]],
        "event": dossier.get("event"),
        "group_attributes": dossier.get("group_attributes") or [],
        "legacy_p7_members": dossier.get("legacy_p7_members") or [],
        "linkages": dossier.get("linkages") or [],
        "summary": dossier.get("summary"),
        "segments": dossier.get("segments") or [],
        "articles": dossier.get("articles") or [],
        "truncated": dossier.get("truncated") or {},
        "answer_backend": "evidence-payload",
    }
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
