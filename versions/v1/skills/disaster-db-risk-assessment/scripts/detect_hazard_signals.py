"""Assess every requested region and hazard, including non-detections and gaps."""
from __future__ import annotations

import argparse
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(__file__))
from hazard_config import RAW_THRESHOLDS, ANOMALY_THRESHOLDS, BRAZIL_REGIONS, REGION_SUSCEPTIBILITY
from hazard_utils import load_forecast_set, compute_derived, weekly_means, sigma_to_risk, HazardSignal
from forecast_io import forecast_manifest, select_forecast_window

CATEGORIES = ("flood", "drought", "wildfire", "extreme_wind")
REQUIRED = {"flood": ("PRECT_mm_day",), "drought": ("PRECT_mm_day",),
            "wildfire": ("PRECT_mm_day", "TREFHT_max"), "extreme_wind": ("wind_speed",)}


def _common_valid(ds, required):
    valid = np.isfinite(ds[required[0]])
    for name in required[1:]:
        valid = valid & np.isfinite(ds[name])
    return ds.where(valid), valid


def _valid_days(valid):
    if "time" not in valid.dims:
        return 0
    spatial = [dim for dim in valid.dims if dim != "time"]
    daily = valid.any(dim=spatial) if spatial else valid
    return int(daily.sum())


def _normal_stats(norm, variable):
    if norm is None or variable not in norm:
        return None
    if variable == "TREFHT_max" and norm[variable].attrs.get("units") != "K":
        return None
    if not norm[variable].size:
        return None
    mean, std = float(norm[variable].mean()), float(norm[variable].std())
    return (mean, std) if np.isfinite(mean) and np.isfinite(std) and std > 0 else None


def _evaluate(hazard, values, normal):
    """Keep existing threshold definitions and explicit gale/storm bands."""
    mode = "sigma" if normal is not None else "raw_threshold"
    if hazard in ("flood", "drought"):
        value = values["PRECT_mm_day"]
        metric = "PRECT_mm_day_mean" if hazard == "drought" else "PRECT_mm_day"
        anomaly = {metric: round(value, 2)}
        if normal is not None:
            mean, std = normal["PRECT_mm_day"]
            sigma = (value - mean) / std
            anomaly["PRECT_sigma"] = round(sigma, 2)
            trigger = sigma >= ANOMALY_THRESHOLDS[hazard]["PRECT_sigma"] if hazard == "flood" else sigma <= ANOMALY_THRESHOLDS[hazard]["PRECT_sigma"]
            risk = sigma_to_risk(sigma, "positive" if hazard == "flood" else "negative")
        else:
            threshold = RAW_THRESHOLDS[hazard]["PRECT_mm_day"]
            trigger = value >= threshold if hazard == "flood" else value <= threshold
            risk = "High" if hazard == "flood" and value >= threshold * 2 else "Medium"
        return trigger, hazard, risk, anomaly, mode
    if hazard == "wildfire":
        temp, rain = values["TREFHT_max"], values["PRECT_mm_day"]
        anomaly = {"TREFHT_max_K": round(temp, 1), "PRECT_mm_day": round(rain, 2)}
        if normal is not None:
            t = (temp - normal["TREFHT_max"][0]) / normal["TREFHT_max"][1]
            p = (rain - normal["PRECT_mm_day"][0]) / normal["PRECT_mm_day"][1]
            anomaly.update(TREFHT_max_sigma=round(t, 2), PRECT_sigma=round(p, 2))
            trigger = t >= ANOMALY_THRESHOLDS[hazard]["TREFHT_max_sigma"] and p <= ANOMALY_THRESHOLDS[hazard]["PRECT_sigma"]
            risk = "High" if t >= 2.5 and p <= -1.5 else "Medium"
        else:
            trigger = temp >= RAW_THRESHOLDS[hazard]["TREFHT_max_K"] and rain <= RAW_THRESHOLDS[hazard]["PRECT_mm_day"]
            risk = "Medium"
        return trigger, hazard, risk, anomaly, mode
    wind = values["wind_speed"]
    subtype = "storm" if wind >= RAW_THRESHOLDS["storm"]["wind_speed_ms"] else "gale"
    trigger = wind >= RAW_THRESHOLDS[subtype]["wind_speed_ms"]
    anomaly = {"wind_speed_ms": round(wind, 2)}
    risk = "High" if subtype == "storm" else "Medium"
    if normal is not None:
        sigma = (wind - normal["wind_speed"][0]) / normal["wind_speed"][1]
        anomaly["wind_speed_sigma"] = round(sigma, 2)
        trigger = trigger and sigma >= ANOMALY_THRESHOLDS[subtype]["wind_speed_sigma"]
        risk = sigma_to_risk(sigma)
    return trigger, subtype, risk, anomaly, mode


def assess(forecast_path, forecast_start, normals_path=None, regions=None):
    """Return signals plus complete region × category status and input provenance.

    A weekly criterion requires seven valid days. Composite criteria share a
    cell/day mask. A full-window non-detection requires all 56 days; partial
    non-detections remain insufficient_data, while any supported trigger is
    retained. Drought's whole-window mean also requires complete coverage.
    """
    ds = compute_derived(load_forecast_set(forecast_path))
    manifest = forecast_manifest(ds, forecast_start)
    ds = select_forecast_window(ds, forecast_start)
    normals = compute_derived(load_forecast_set(normals_path)) if normals_path else None
    region_names = regions or list(BRAZIL_REGIONS)
    invalid = set(region_names) - set(BRAZIL_REGIONS)
    if invalid:
        raise ValueError(f"Unknown assessment regions: {', '.join(sorted(invalid))}")
    results, signals = [], []
    for region in region_names:
        lat, lon = BRAZIL_REGIONS[region]
        susceptible = REGION_SUSCEPTIBILITY.get(region, [])
        for hazard in CATEGORIES:
            required = REQUIRED[hazard]
            row = {"region": region, "hazard": hazard, "status": "insufficient_data",
                   "required_variables": list(required), "valid_days": 0,
                   "expected_days": 56, "assessed_weeks": [], "complete_cells_by_week": {}, "signals": [], "reason": ""}
            results.append(row)
            allowed = any(value in susceptible for value in ("gale", "storm")) if hazard == "extreme_wind" else hazard in susceptible
            if not allowed:
                row.update(status="excluded_by_scope", reason="Excluded by the configured regional susceptibility scope; no conclusion about absence of hazard")
                continue
            missing = [name for name in required if name not in ds]
            if missing:
                row["reason"] = "Missing variables or unsupported units: " + ", ".join(missing)
                continue
            if "TREFHT_max" in required and ds["TREFHT_max"].attrs.get("units") != "K":
                row["reason"] = "TREFHT_max requires documented Kelvin or Celsius units"
                continue
            if not all(axis in ds.coords for axis in ("lat", "lon", "time")):
                row["reason"] = "Required latitude, longitude or valid-time coordinates are missing"
                continue
            reg = ds.sel(lat=lat, lon=lon)
            if not reg.sizes.get("lat") or not reg.sizes.get("lon") or not reg.sizes.get("time"):
                row["reason"] = "No forecast cells or dates within this region and assessment window"
                continue
            common, valid = _common_valid(reg, required)
            row["valid_days"] = _valid_days(valid)
            if not row["valid_days"]:
                row["reason"] = "No common finite cell/day observations for required variables"
                continue
            normal = None
            if normals is not None:
                if not all(axis in normals.coords for axis in ("lat", "lon")):
                    row["reason"] = "Climate reference coordinates are missing"
                    continue
                norm = normals.sel(lat=lat, lon=lon)
                normal = {name: _normal_stats(norm, name) for name in required}
                if any(value is None for value in normal.values()):
                    row["reason"] = "Climate reference is missing, constant or invalid; sigma criterion cannot be assessed"
                    continue
            weeks = weekly_means(common, forecast_start=forecast_start)
            candidate_values = []
            # Complete-day count is calculated on the common support, not on the
            # union time coordinate, which contains padded missing dates.
            dates = np.asarray([str(value).split("T")[0].split(" ")[0] for value in common.time.values], dtype="datetime64[D]")
            start = np.datetime64(forecast_start, "D")
            for index, week in enumerate(weeks):
                left = start + np.timedelta64(index * 7, "D")
                mask = (dates >= left) & (dates < left + np.timedelta64(7, "D"))
                if _valid_days(valid.isel(time=np.flatnonzero(mask))) != 7:
                    continue
                complete_cells = valid.isel(time=np.flatnonzero(mask)).sum(dim="time") >= 7
                cell_count = int(complete_cells.sum())
                row["complete_cells_by_week"][str(index + 1)] = cell_count
                if not cell_count:
                    continue
                week = week.where(complete_cells)
                row["assessed_weeks"].append(index + 1)
                values = {}
                for name in required:
                    data = week[name]
                    values[name] = float(data.quantile(0.75)) if hazard == "flood" else float(data.max()) if hazard == "extreme_wind" else float(data.mean())
                if all(np.isfinite(value) for value in values.values()):
                    candidate_values.append((index + 1, values))
            if hazard == "drought":
                if len(candidate_values) == 8:
                    mean = float(np.mean([value["PRECT_mm_day"] for _, value in candidate_values]))
                    driest = min(candidate_values, key=lambda item: item[1]["PRECT_mm_day"])[0]
                    candidate_values = [(driest, {"PRECT_mm_day": mean})]
                else:
                    candidate_values = []
            candidates = []
            for week, values in candidate_values:
                trigger, subtype, risk, anomaly, mode = _evaluate(hazard, values, normal)
                if trigger and (hazard != "extreme_wind" or subtype in susceptible):
                    candidates.append(HazardSignal(subtype, region, risk, anomaly, week, mode))
            if candidates:
                # Wind's storm band takes precedence over an earlier gale week.
                lead = max(candidates, key=lambda signal: (signal.hazard == "storm", signal.risk_level == "High", -signal.peak_week))
                signals.append(lead.to_dict())
                row.update(status="detected", signals=[lead.to_dict()], reason="Threshold met on grid cells with complete weekly support; this is a meteorological signal, not a realized impact forecast")
            elif row["valid_days"] == 56 and len(row["assessed_weeks"]) == 8 and bool(valid.all()):
                row.update(status="below_threshold", reason="No configured threshold exceedance on the complete assessment window; this does not imply no hazard")
            else:
                row["reason"] = "Incomplete common valid-day coverage; unobserved or partial weeks cannot establish a full-window non-detection"
    result = {"has_signals": bool(signals), "signals": signals,
              "assessment_results": results, "input_manifest": manifest}
    if not signals:
        result["assessment_message"] = "No threshold exceedance was detected in adequately covered, in-scope data. Review missing-data and scope statuses."
    return result


def detect(forecast_path, forecast_start, normals_path=None, regions=None):
    """Backward-compatible tuple API; use assess() for non-trigger statuses."""
    result = assess(forecast_path, forecast_start, normals_path, regions)
    return result["has_signals"], [HazardSignal(**signal) for signal in result["signals"]]


def main():
    parser = argparse.ArgumentParser(description="Assess four hazard categories from forecast data")
    parser.add_argument("--forecast", required=True, nargs="+")
    parser.add_argument("--start", required=True)
    parser.add_argument("--normals")
    parser.add_argument("--regions", nargs="*")
    args = parser.parse_args()
    result = assess(args.forecast, args.start, args.normals, args.regions)
    print(json.dumps(result, indent=2, allow_nan=False))
    return result


if __name__ == "__main__":
    main()
