"""
smoke_test.py — Legacy synthetic example retained for provenance.
Not the portable-pack acceptance check; it may request report images if executed.
Generates synthetic forecast data and runs all four tools in sequence.
"""

import sys
import os
import json
import tempfile
import numpy as np
import xarray as xr
import pandas as pd

SCRIPT_DIR = os.path.join(os.path.dirname(__file__), "scripts")
sys.path.insert(0, SCRIPT_DIR)

from detect_hazard_signals import detect
from query_disaster_history import query_history
from find_analog_events import find_analogs
from generate_hazard_report import generate


def make_synthetic_forecast(path=None):
    """Create a synthetic forecast NetCDF with injected anomaly signals."""
    path = path or os.path.join(tempfile.gettempdir(), "synthetic_hazard_forecast.nc")
    lats  = np.linspace(-30, 5, 20)
    lons  = np.linspace(-73, -34, 25)
    times = pd.date_range("2024-06-04", periods=60, freq="D")
    rng   = np.random.default_rng(42)

    prect = rng.uniform(2, 8, (60, 20, 25))
    tmax  = rng.uniform(298, 303, (60, 20, 25))
    u10m  = rng.uniform(-3, 3, (60, 20, 25))
    v10m  = rng.uniform(-3, 3, (60, 20, 25))

    # Inject Southeast flood signal (high precip, lat < -18)
    se_lat = (lats >= -25) & (lats < -18)
    se_lon = (lons >= -50) & (lons <= -40)
    li, lj = np.where(se_lat)[0], np.where(se_lon)[0]
    prect[:14][:, li[:, None], lj] = 20.0

    # Inject Northeast wildfire signal (high temp + low precip)
    ne_lat = (lats >= -15) & (lats <= 0)
    ne_lon = (lons >= -48) & (lons <= -34)
    li2, lj2 = np.where(ne_lat)[0], np.where(ne_lon)[0]
    tmax[:21][:, li2[:, None], lj2] = 307.0
    prect[:21][:, li2[:, None], lj2] = 0.5

    ds = xr.Dataset(
        {
            "PRECT":      (["time", "lat", "lon"], prect),
            "TREFHT_max": (["time", "lat", "lon"], tmax),
            "u10m":       (["time", "lat", "lon"], u10m),
            "v10m":       (["time", "lat", "lon"], v10m),
        },
        coords={"time": times, "lat": lats, "lon": lons},
    )
    ds.to_netcdf(path)
    print(f"[Prep] Synthetic forecast saved: {path}")
    return path


def main():
    print("=" * 60)
    print("S2S-HazardAgent Skill — End-to-End Smoke Test")
    print("=" * 60)

    forecast_path  = make_synthetic_forecast()
    forecast_start = "2024-06-04"

    # ── Tool 1: detect_hazard_signals ────────────────────────────────
    print("\n[Tool 1] detect_hazard_signals")
    has_signals, signals = detect(forecast_path, forecast_start)

    if not has_signals:
        print("  No signals detected. Stopping.")
        return

    print(f"  Detected {len(signals)} signal(s):")
    for s in signals:
        print(f"    [{s.risk_level}] {s.hazard} — {s.region} — week {s.peak_week}")

    # ── Tool 2: query_disaster_history ───────────────────────────────
    print("\n[Tool 2] query_disaster_history")
    history_results = []
    for sig in signals:
        custom_queries = []
        if sig.hazard == "wildfire":
            custom_queries = [
                "What was the worst wildfire season in Brazil in the last decade?",
                "How does wildfire frequency in the Cerrado compare to the Amazon?",
            ]
        elif sig.hazard == "flood":
            custom_queries = [
                "Were there compound flood and landslide events in Southeast Brazil after 2010?",
            ]

        result = query_history(
            region=sig.region,
            hazard_type=sig.hazard,
            forecast_start=forecast_start,
            db=None,
            queries=custom_queries,
        )
        result.pop("_events_raw", None)
        history_results.append({
            "region": sig.region,
            "hazard_type": sig.hazard,
            "data": result,
        })
        print(f"  Queried: {sig.hazard} / {sig.region} — "
              f"{len(custom_queries)} custom queries")

    # ── Tool 3: find_analog_events ───────────────────────────────────
    print("\n[Tool 3] find_analog_events")
    analog_results = []
    for sig in signals:
        result = find_analogs(
            region=sig.region,
            hazard_type=sig.hazard,
            anomaly_fingerprint=sig.anomaly_values,
            top_n=2,
            db=None,
        )
        analog_results.append({
            "region": sig.region,
            "hazard_type": sig.hazard,
            "data": result,
        })
        print(f"  Analog search: {sig.hazard} / {sig.region} — "
              f"{len(result.get('analogs', []))} analogs found "
              f"(placeholder={result.get('_placeholder', False)})")

    # ── Tool 4: generate_hazard_report ───────────────────────────────
    print("\n[Tool 4] generate_hazard_report")
    output_pdf = os.path.join(tempfile.gettempdir(), "synthetic_hazard_report_smoke_test.pdf")

    report_path, summary = generate(
        forecast_path=forecast_path,
        forecast_start=forecast_start,
        signals=[s.to_dict() for s in signals],
        history_results=history_results,
        analog_results=analog_results,
        output_path=output_pdf,
    )

    file_size = os.path.getsize(report_path)
    print(f"  Report: {report_path} ({file_size:,} bytes)")
    print(f"  Summary: {summary}")

    # ── Cleanup ──────────────────────────────────────────────────────
    os.remove(forecast_path)

    print("\n" + "=" * 60)
    print("SMOKE TEST PASSED")
    print("=" * 60)


if __name__ == "__main__":
    main()
