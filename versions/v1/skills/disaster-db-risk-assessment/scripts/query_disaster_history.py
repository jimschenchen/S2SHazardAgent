"""
query_disaster_history.py — Tool 2
Execute standard statistical queries against the disaster database.

Usage:
  python query_disaster_history.py \
    --region Northeast \
    --hazard drought \
    --start 2024-06-04 \
    [--queries "How has drought frequency changed since 2000?" "Impact of 2012 drought?"]
"""

import sys
import os
import json
import argparse
from datetime import datetime

sys.path.insert(0, os.path.dirname(__file__))
from hazard_utils import DisasterDatabase, placeholder_stats
from hazard_db_supabase import make_db
from dedup import make_deduper


def query_history(region, hazard_type, forecast_start, db=None, queries=None, deduper=None):
    """
    Execute standard query pack + optional custom queries.

    Parameters
    ----------
    region        : str
    hazard_type   : str
    forecast_start: str — ISO date
    db            : DisasterDatabase instance (or None for placeholder)
    queries       : list[str] | None — additional natural language queries

    Returns
    -------
    dict with "standard_queries" and optionally "custom_query_results"
    """
    start_month = datetime.strptime(forecast_start, "%Y-%m-%d").month
    query_months = [(start_month + i - 1) % 12 + 1 for i in range(2)]

    result = {}

    # ── Standard query pack ──────────────────────────────────────────
    if db is not None:
        try:
            stats = db.get_region_statistics(region, hazard_type, deduper=deduper)
            events = db.query_historical_events(
                region, hazard_type,
                months=query_months,
                min_severity="Medium",
            )
            # Merge event-level data into stats if needed
            stats.setdefault("total_events", len(events))
            result["standard_queries"] = stats
            result["_events_raw"] = events  # available for report but not displayed
        except NotImplementedError:
            result["standard_queries"] = placeholder_stats()
    else:
        result["standard_queries"] = placeholder_stats()

    # ── Custom queries ───────────────────────────────────────────────
    if queries:
        custom_results = []
        for q in queries:
            if db is not None:
                try:
                    # Route to DB's natural language interface
                    # Implement as db.nl_query(q) in your backend
                    answer = getattr(db, "nl_query", lambda x: None)(q)
                    if answer is None:
                        answer = (
                            f"Free-text query not auto-answered here: '{q}'. "
                            f"The structured stats above (standard_queries) cover frequency, "
                            f"severity, deaths and losses; for anything else run the "
                            f"disaster-db-sql-core skill to query the DB directly."
                        )
                    custom_results.append({"query": q, "result": answer})
                except Exception as e:
                    custom_results.append({"query": q, "result": f"Error: {e}"})
            else:
                custom_results.append({
                    "query": q,
                    "result": (
                        f"[Placeholder] Database not connected. "
                        f"Query: '{q}'"
                    ),
                })
        result["custom_query_results"] = custom_results

    return result


def main():
    parser = argparse.ArgumentParser(
        description="Query disaster database for historical statistics."
    )
    parser.add_argument("--region",  required=True,
                        choices=["Northeast", "Southeast", "Amazon",
                                 "South", "CenterWest"])
    parser.add_argument("--hazard",  required=True,
                        choices=["flood", "drought", "wildfire", "gale", "storm"])
    parser.add_argument("--start",   required=True,
                        help="Forecast start date (ISO)")
    parser.add_argument("--queries", nargs="*", default=None,
                        help="Additional natural language queries")
    parser.add_argument("--no-db", action="store_true",
                        help="Force placeholder output (skip the live database).")
    parser.add_argument("--llm-dedup", action="store_true",
                        help="Unavailable in portable v001; explicit request exits with an error.")
    args = parser.parse_args()
    if args.llm_dedup:
        parser.error("--llm-dedup is unavailable in portable v001; optional provider integration is not bundled")

    # Connect to the live Supabase read model by default; fall back to
    # placeholder output if --no-db or the DB URL is not configured.
    db = None if args.no_db else make_db()
    deduper = make_deduper() if args.llm_dedup else None
    result = query_history(
        region=args.region,
        hazard_type=args.hazard,
        forecast_start=args.start,
        db=db,
        queries=args.queries,
        deduper=deduper,
    )
    result["_db_connected"] = db is not None
    result["_llm_dedup"] = deduper is not None

    # Remove raw events from JSON output (internal use only)
    result.pop("_events_raw", None)

    print(json.dumps(result, indent=2))
    return result


if __name__ == "__main__":
    main()
