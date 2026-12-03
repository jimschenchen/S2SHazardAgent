"""
forecast_io.py — Base layer for reading physical-model forecast outputs.

Canonical I/O for admitted local NetCDF/GRIB physical-model output. Other skills
build on this instead of re-implementing forecast reading — the
disaster-db-risk-assessment skill imports these functions directly.

Pure xarray/numpy; no network. Input acquisition and stage admission are separate
steps; this module receives a local path.
"""

from __future__ import annotations

from typing import Any, Optional
from pathlib import Path
import json
import re

import numpy as np
import xarray as xr


def load_forecast(path: str, engine: Optional[str] = None) -> xr.Dataset:
    """Open a forecast NetCDF/GRIB dataset (lazy)."""
    lower = str(path).lower()
    if engine is None and lower.endswith((".grib", ".grib2", ".grb", ".grb2")):
        engine = "cfgrib"
    return xr.open_dataset(path, engine=engine) if engine else xr.open_dataset(path)


def _to_daily(ds: xr.Dataset) -> xr.Dataset:
    """Resample to daily means and snap timestamps to the day boundary, so files
    saved at different cadences (6-hourly u10m vs daily PRECT) or different
    intra-day stamps line up on one axis. Works for both datetime64 and cftime
    calendars. Undecodable time axes are rejected before date-based assessment.

    Daily means smooth sub-daily peaks; the resulting wind metric is not gust speed.
    """
    if "time" not in ds.coords:
        return ds
    if not ds.indexes["time"].is_unique:
        raise ValueError("Duplicate valid-time coordinates cannot count as independent samples")
    # `time_bounds` (dims time×bnds) just clutters the merge; drop it.
    ds = ds.drop_vars(["time_bounds"], errors="ignore")
    try:
        result = ds.resample(time="1D").mean(keep_attrs=True)
        times = np.asarray(ds.time.values, dtype="datetime64[s]")
        differences = np.diff(times) / np.timedelta64(1, "s")
        positive = differences[differences > 0]
        interval = float(positive.min()) if positive.size else 86400.0
        expected = max(1, int(round(86400 / interval))) if interval <= 86400 else 1
        sampling = {"expected_samples_per_day": expected, "incomplete_days": {}, "static_missing_cells": {}}
        for name, variable in ds.data_vars.items():
            if "time" not in variable.dims:
                continue
            counts = variable.resample(time="1D").count()
            complete = counts >= expected
            result[name] = result[name].where(complete)
            spatial = [axis for axis in complete.dims if axis != "time"]
            active = variable.notnull().any(dim="time")
            temporal_gaps = (~complete) & active
            incomplete = temporal_gaps.any(dim=spatial) if spatial else temporal_gaps
            sampling["incomplete_days"][name] = int(incomplete.sum())
            sampling["static_missing_cells"][name] = int((~active).sum())
        result.attrs["daily_sampling_json"] = json.dumps(sampling)
        return result
    except (TypeError, ValueError) as exc:
        raise ValueError("Forecast requires a decoded, resampleable valid-time axis") from exc


def normalize_grid(ds: xr.Dataset) -> xr.Dataset:
    """Put the grid in a canonical orientation so lat/lon box selection works
    regardless of how the model stored it: longitudes in [-180, 180) and lat/lon
    sorted ascending. Real model output is often lat-descending and lon 0–360,
    which makes ascending region slices (e.g. lon -50..-40) select nothing."""
    if "lon" in ds.coords:
        lon = ds["lon"]
        try:
            if float(lon.max()) > 180:
                ds = ds.assign_coords(lon=(((lon + 180) % 360) - 180))
        except Exception:
            pass
    for axis in ("lat", "lon"):
        if axis in ds.coords:
            try:
                ds = ds.sortby(axis)
            except Exception:
                pass
    return ds


def _date_strings(values):
    return [str(value).split("T")[0].split(" ")[0] for value in values]


def _file_manifest(path, ds):
    times = ds.time.values if "time" in ds.coords else []
    dates = _date_strings(times)
    init = next((str(ds.attrs[k]) for k in ("forecast_reference_time", "initialization_time", "forecast_start", "start_date") if k in ds.attrs), None)
    origin = "metadata" if init else None
    if init is None:
        match = re.search(r"(?<![0-9])(20[0-9]{6})(?![0-9])", Path(path).name)
        if match:
            raw = match.group(1)
            init, origin = f"{raw[:4]}-{raw[4:6]}-{raw[6:]}", "filename"
    try:
        cadence = float(np.median(np.diff(np.asarray(times, dtype="datetime64[s]"))) / np.timedelta64(1, "h")) if len(times) > 1 else None
    except (TypeError, ValueError):
        cadence = None
    return {"file": Path(path).name, "initialization": init, "initialization_source": origin,
            "median_cadence_hours": cadence,
            "valid_start": min(dates) if dates else None, "valid_end": max(dates) if dates else None,
            "time_steps": len(times), "calendar": str(ds.time.encoding.get("calendar", "standard")) if "time" in ds else None,
            "variables": {name: {"units": str(var.attrs.get("units", "")), "dimensions": list(var.dims)}
                          for name, var in ds.data_vars.items() if "time" in var.dims},
            "grid": {axis: int(ds.sizes.get(axis, 0)) for axis in ("lat", "lon")}}


def load_forecast_set(paths, engine: Optional[str] = None,
                      harmonize_daily: bool = True) -> xr.Dataset:
    """Align normalized grids and valid dates; retain provenance for every input.

    Missing dates remain NaN. Composite criteria must use their common valid
    cells/days. Daily means are used consistently for single and multiple files.
    Incompatible grids are rejected instead of creating a sparse union grid.
    """
    if isinstance(paths, (str, bytes, Path)):
        paths = [paths]
    if not paths:
        raise ValueError("At least one forecast file is required")
    datasets, manifest = [], []
    for path in paths:
        ds = normalize_grid(load_forecast(path, engine))
        manifest.append(_file_manifest(path, ds))
        if datasets:
            for previous in datasets:
                for variable in set(ds.data_vars) & set(previous.data_vars):
                    if _unit(ds[variable].attrs.get("units", "")) != _unit(previous[variable].attrs.get("units", "")):
                        raise ValueError(f"Inconsistent units across files for {variable}; normalize each source before merging")
            for axis in ("lat", "lon"):
                if axis in datasets[0].coords and axis in ds.coords:
                    reference = datasets[0][axis]
                    if reference.shape != ds[axis].shape or not np.allclose(reference, ds[axis], rtol=0, atol=1e-6):
                        raise ValueError(f"Incompatible {axis} grids: regridding is required before assessment")
                    ds = ds.assign_coords({axis: reference})
        daily = _to_daily(ds) if harmonize_daily else ds
        if "daily_sampling_json" in daily.attrs:
            manifest[-1]["daily_sampling"] = json.loads(daily.attrs["daily_sampling_json"])
        datasets.append(daily)
    merged = xr.merge(datasets, compat="no_conflicts", join="outer", combine_attrs="override")
    merged.attrs["input_files_json"] = json.dumps(manifest)
    return merged


def _unit(value):
    return str(value).lower().strip().replace(" ", "").replace("**", "^").replace("−", "-").replace("²", "2")


def compute_derived(ds: xr.Dataset) -> xr.Dataset:
    """Convert only documented units. Unsupported/missing units stay unavailable.

    Wind retains the existing magnitude-of-daily-mean-components definition;
    it is neither daily mean speed nor a gust maximum.
    """
    ds = ds.copy()
    issues = []
    if "PRECT" in ds:
        prect = ds["PRECT"]
        unit = _unit(prect.attrs.get("units", ""))
        factors = {"m/s": 86400000, "ms-1": 86400000, "ms^-1": 86400000,
                   "kgm-2s-1": 86400, "kgm^-2s^-1": 86400, "kg/m2/s": 86400,
                   "mm/s": 86400, "mms-1": 86400, "mms^-1": 86400,
                   "mm/day": 1, "mmd-1": 1, "mmday-1": 1, "mmday^-1": 1,
                   "mmd^-1": 1, "mm/d": 1, "mm": None}
        factor = factors.get(unit)
        if factor is not None:
            ds["PRECT_mm_day"] = prect * factor
            ds["PRECT_mm_day"].attrs = {"units": "mm/day", "source_units": str(prect.attrs.get("units"))}
        else:
            ds = ds.drop_vars("PRECT_mm_day", errors="ignore")
            issues.append(f"PRECT units {prect.attrs.get('units', '<missing>')!r} cannot be converted to a precipitation rate")
    elif "PRECT_mm_day" in ds:
        if _unit(ds["PRECT_mm_day"].attrs.get("units", "")) not in {"mm/day", "mmd-1", "mmday-1", "mmday^-1", "mmd^-1", "mm/d"}:
            ds = ds.drop_vars("PRECT_mm_day")
            issues.append("Precomputed PRECT_mm_day requires documented mm/day units")
    if "TREFHT_max" in ds:
        original = ds["TREFHT_max"]
        unit = _unit(original.attrs.get("units", ""))
        if unit in ("k", "kelvin", "degk", "degree_kelvin", "degrees_kelvin"):
            ds["TREFHT_max"].attrs["units"] = "K"
        elif unit in ("c", "degc", "°c", "celsius", "degree_celsius", "degrees_celsius"):
            ds["TREFHT_max"] = original + 273.15
            ds["TREFHT_max"].attrs = {"units": "K", "source_units": str(original.attrs.get("units"))}
        else:
            # Keep raw data for inspection; detector requires canonical K.
            issues.append(f"TREFHT_max units {original.attrs.get('units', '<missing>')!r} are unsupported")
    if "u10m" in ds and "v10m" in ds:
        units = [_unit(ds[name].attrs.get("units", "")) for name in ("u10m", "v10m")]
        supported = {"m/s", "m/sec", "ms-1", "ms^-1", "m.s-1"}
        if all(unit in supported for unit in units):
            ds["wind_speed"] = np.sqrt(ds["u10m"] ** 2 + ds["v10m"] ** 2)
            ds["wind_speed"].attrs = {"units": "m/s", "long_name": "Magnitude of daily-mean 10 m wind components; not gust speed"}
        else:
            ds = ds.drop_vars("wind_speed", errors="ignore")
            issues.append("u10m and v10m require documented m/s units")
    elif "wind_speed" in ds:
        ds = ds.drop_vars("wind_speed")
        issues.append("Precomputed wind_speed cannot establish the required daily-component wind metric without u10m and v10m")
    ds.attrs["validation_warnings_json"] = json.dumps(issues)
    return ds


def select_forecast_window(ds, forecast_start, n_weeks=8):
    """Select actual valid dates in the requested 56-day assessment window."""
    if "time" not in ds.coords:
        return ds
    start = np.datetime64(forecast_start, "D")
    try:
        dates = np.asarray(_date_strings(ds.time.values), dtype="datetime64[D]")
    except ValueError as exc:
        raise ValueError("This forecast calendar cannot be aligned to Gregorian assessment dates") from exc
    mask = (dates >= start) & (dates < start + np.timedelta64(n_weeks * 7, "D"))
    return ds.isel(time=np.flatnonzero(mask))


def weekly_means(ds: xr.Dataset, n_weeks: int = 8, forecast_start=None) -> list[xr.Dataset]:
    """Date-anchored weekly means, preserving empty weeks and missing days."""
    if "time" not in ds or ds.time.size == 0:
        return []
    dates = np.asarray(_date_strings(ds.time.values), dtype="datetime64[D]")
    start = np.datetime64(forecast_start, "D") if forecast_start else dates.min()
    weeks = []
    for week in range(n_weeks):
        left = start + np.timedelta64(week * 7, "D")
        right = left + np.timedelta64(7, "D")
        # Preserve all requested weeks, including gaps and an incomplete tail.
        subset = ds.isel(time=np.flatnonzero((dates >= left) & (dates < right)))
        averaged = subset.mean(dim="time", keep_attrs=True)
        averaged.attrs.update(week=week + 1, valid_start=str(left), valid_end=str(right - np.timedelta64(1, "D")), observed_days=int(len(set(dates[(dates >= left) & (dates < right)]))))
        weeks.append(averaged)
    return weeks


def forecast_manifest(ds, forecast_start=None):
    """JSON-safe provenance, coverage and limitations for the report appendix."""
    files = json.loads(ds.attrs.get("input_files_json", "[]"))
    warnings = json.loads(ds.attrs.get("validation_warnings_json", "[]"))
    for item in files:
        incomplete = item.get("daily_sampling", {}).get("incomplete_days", {})
        if any(count for count in incomplete.values()):
            warnings.append(f"{item['file']}: incomplete daily sample coverage was masked before averaging")
    initializations = {item["initialization"] for item in files if item.get("initialization")}
    if len(initializations) > 1:
        warnings.append("Input files have different initialization dates; composite tests use common valid cells and days")
    windowed = select_forecast_window(ds, forecast_start) if forecast_start else ds
    variables = {}
    for name in ("PRECT_mm_day", "TREFHT_max", "u10m", "v10m", "wind_speed"):
        if name not in windowed:
            continue
        var = windowed[name]
        valid = np.isfinite(var)
        spatial = [dim for dim in valid.dims if dim != "time"]
        daily = valid.any(dim=spatial) if spatial else valid
        dates = _date_strings(windowed.time.values[daily.values]) if "time" in daily.dims else []
        variables[name] = {"units": str(var.attrs.get("units", "")), "valid_days": len(dates),
                           "valid_start": min(dates) if dates else None, "valid_end": max(dates) if dates else None,
                           "finite_fraction": round(float(valid.mean()), 4) if valid.size else 0.0}
    composite = {}
    for name, fields in {"wildfire": ("PRECT_mm_day", "TREFHT_max"), "extreme_wind": ("u10m", "v10m")}.items():
        if not all(field in windowed for field in fields) or "time" not in windowed.coords:
            continue
        valid = np.isfinite(windowed[fields[0]]) & np.isfinite(windowed[fields[1]])
        spatial = [dim for dim in valid.dims if dim != "time"]
        daily = valid.any(dim=spatial) if spatial else valid
        dates = _date_strings(windowed.time.values[daily.values])
        composite[name] = {"valid_days": len(dates), "valid_start": min(dates) if dates else None, "valid_end": max(dates) if dates else None}
    return {"files": files, "variables": variables, "common_valid_intervals": composite, "forecast_start": forecast_start,
            "window": {"start": forecast_start, "end": str(np.datetime64(forecast_start, "D") + np.timedelta64(55, "D"))} if forecast_start else None,
            "warnings": warnings, "wind_metric": "Weekly mean of magnitudes of daily-mean 10 m wind components, then regional maximum; not gust speed"}


def subset_region(ds: xr.Dataset, lat_slice: slice, lon_slice: slice) -> xr.Dataset:
    """Select a lat/lon box. Slices follow the dataset's coordinate order."""
    return ds.sel(lat=lat_slice, lon=lon_slice)


DERIVABLE = ("PRECT_mm_day", "wind_speed", "TREFHT_max")


def describe_forecast(ds: xr.Dataset, with_derived: bool = True) -> dict[str, Any]:
    """A JSON-safe structural summary: dims, variables, coords, time range, and
    which downstream-relevant variables are available."""
    described = compute_derived(ds) if with_derived else ds

    time_range = None
    if "time" in described and described["time"].size:
        try:
            time_range = [
                str(np.asarray(described["time"].values).min()),
                str(np.asarray(described["time"].values).max()),
            ]
        except Exception:
            time_range = None

    attrs = {str(k): str(v) for k, v in list(described.attrs.items())[:40]}
    available = [v for v in DERIVABLE if v in described]

    return {
        "dimensions": {str(k): int(v) for k, v in described.sizes.items()},
        "data_variables": [str(v) for v in described.data_vars],
        "coordinates": [str(c) for c in described.coords],
        "time_steps": int(described["time"].size) if "time" in described else None,
        "time_range": time_range,
        "derived_available": available,
        "global_attributes": attrs,
    }


__all__ = [
    "load_forecast",
    "load_forecast_set",
    "normalize_grid",
    "compute_derived",
    "weekly_means",
    "subset_region",
    "describe_forecast",
    "forecast_manifest",
    "select_forecast_window",
]
