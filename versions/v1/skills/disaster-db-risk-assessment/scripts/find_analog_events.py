"""
find_analog_events.py — Tool 3
Retrieve historical events ranked by recorded impact.

Usage:
  python find_analog_events.py \
    --region Northeast \
    --hazard wildfire \
    --anomaly '{"TREFHT_max_K": 307.5, "PRECT_mm_day": 0.4}' \
    [--top_n 2]
"""

import sys
import os
import json
import argparse

sys.path.insert(0, os.path.dirname(__file__))
from hazard_utils import DisasterDatabase
from hazard_db_supabase import make_db
from dedup import make_deduper


def find_analogs(region, hazard_type, anomaly_fingerprint, top_n=2, db=None, deduper=None):
    """
    Retrieve historical events ranked by recorded impact.

    Parameters
    ----------
    region              : str
    hazard_type         : str
    anomaly_fingerprint : dict — from detect_hazard_signals output
    top_n               : int — number of analogs to return (1-5)
    db                  : DisasterDatabase instance (or None)
    deduper             : optional LLM clustering callable (dedup.make_deduper)

    Returns
    -------
    dict with "analogs" list
    """
    if db is not None:
        try:
            analogs = db.find_analog_events(
                region=region,
                hazard_type=hazard_type,
                anomaly_fingerprint=anomaly_fingerprint,
                top_n=top_n,
                deduper=deduper,
            )
            return {"analogs": analogs}
        except NotImplementedError:
            pass

    # Placeholder when DB is not connected
    return {
        "analogs": [],
        "_placeholder": True,
        "_message": (
            f"Database not connected. Would search for top {top_n} "
            f"analog events matching {hazard_type} in {region} "
            f"with fingerprint {anomaly_fingerprint}."
        ),
    }


def main():
    parser = argparse.ArgumentParser(
        description="Find impact-ranked historical disaster records."
    )
    parser.add_argument("--region",  required=True,
                        choices=["Northeast", "Southeast", "Amazon",
                                 "South", "CenterWest"])
    parser.add_argument("--hazard",  required=True,
                        choices=["flood", "drought", "wildfire", "gale", "storm"])
    parser.add_argument("--anomaly", required=True,
                        help="JSON string of anomaly fingerprint")
    parser.add_argument("--top_n",   type=int, default=2,
                        help="Number of analog events to return (1-5)")
    parser.add_argument("--no-db", action="store_true",
                        help="Force placeholder output (skip the live database).")
    parser.add_argument("--llm-dedup", action="store_true",
                        help="Unavailable in portable v001; explicit request exits with an error.")
    args = parser.parse_args()
    if args.llm_dedup:
        parser.error("--llm-dedup is unavailable in portable v001; optional provider integration is not bundled")

    anomaly = json.loads(args.anomaly)

    db = None if args.no_db else make_db()
    deduper = make_deduper() if args.llm_dedup else None
    result = find_analogs(
        region=args.region,
        hazard_type=args.hazard,
        anomaly_fingerprint=anomaly,
        top_n=args.top_n,
        db=db,
        deduper=deduper,
    )
    result["_db_connected"] = db is not None
    result["_llm_dedup"] = deduper is not None

    print(json.dumps(result, indent=2))
    return result


if __name__ == "__main__":
    main()
