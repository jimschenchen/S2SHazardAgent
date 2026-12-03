"""
read_forecast.py — inspect a physical-model forecast file.

Open a local NetCDF/GRIB forecast and print a JSON structural summary (dimensions,
variables, coordinates, time range, and which downstream-relevant variables —
PRECT_mm_day, wind_speed, TREFHT_max — are available).

Receive the local file path from the admitted case-stage input package.

Usage:
  python .agents/skills/disaster-db-forecast-reader/scripts/read_forecast.py \
    --path /path/to/forecast.nc
"""

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
from forecast_io import describe_forecast, load_forecast_set


def main(argv=None):
    parser = argparse.ArgumentParser(description="Inspect a forecast NetCDF/GRIB file.")
    parser.add_argument("--path", required=True, nargs="+",
                        help="Local path(s) to the forecast file(s). Pass several "
                             "single-variable files to inspect them merged.")
    parser.add_argument("--no-derived", action="store_true",
                        help="Skip computing derived variables (PRECT_mm_day, wind_speed).")
    args = parser.parse_args(argv)

    missing = [p for p in args.path if not os.path.exists(p)]
    if missing:
        print(json.dumps({"status": "error", "error": f"file(s) not found: {missing}"}))
        return 1

    try:
        ds = load_forecast_set(args.path)
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({"status": "error", "error": f"{type(exc).__name__}: {exc}"}))
        return 1

    try:
        summary = describe_forecast(ds, with_derived=not args.no_derived)
    finally:
        ds.close()

    print(json.dumps({"status": "ok", "paths": args.path, **summary}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
