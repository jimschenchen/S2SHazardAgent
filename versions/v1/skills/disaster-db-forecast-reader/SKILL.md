---
name: disaster-db-forecast-reader
description: "Base skill for reading physical-model forecast outputs (NetCDF/GRIB) — e.g. files fetched from the simulation-results store. Opens a forecast, computes derived variables (precip in mm/day, 10m wind speed), summarizes structure (dims, variables, time range), and provides region/time slicing. Other skills build on this: the disaster-db-risk-assessment skill imports its I/O. Use when you need to open or inspect a model forecast file, or as the first step before hazard analysis."
---

# Disaster DB — Forecast Reader (base layer)

The foundational layer for working with physical-model forecast outputs. It does
**reading and shaping** of NetCDF/GRIB files; it is not an analysis skill on its
own — other skills (e.g. `disaster-db-risk-assessment`) call into it.

## Where forecast files come from

Use local NetCDF/GRIB files already admitted into the case-stage input package.
Record their source, forecast initialization, valid times, publication availability
and file identity. This portable skill receives a file path; it does not require
the original Agent storage tools or download from a private bucket.

```
admitted local forecast file → read_forecast.py --path local_path
```

## Inspect a forecast

```bash
python .agents/skills/disaster-db-forecast-reader/scripts/read_forecast.py \
  --path /path/to/forecast.nc
```

Output (JSON): `dimensions`, `data_variables`, `coordinates`, `time_steps`,
`time_range`, `derived_available` (which of `PRECT_mm_day`, `wind_speed`,
`TREFHT_max` are present), `global_attributes`.

## Reusable I/O (`scripts/forecast_io.py`)

Other skills import these directly:

| Function | Purpose |
|----------|---------|
| `load_forecast(path, engine=None)` | open NetCDF/GRIB (auto-picks cfgrib for GRIB) |
| `compute_derived(ds)` | add `PRECT_mm_day` (unit-aware) and `wind_speed` = √(u10m²+v10m²) |
| `weekly_means(ds, n_weeks=8, forecast_start=None)` | date-anchored weekly means, preserving missing weeks |
| `subset_region(ds, lat_slice, lon_slice)` | select a lat/lon box |
| `describe_forecast(ds)` | JSON-safe structural summary |

Expected variable names: `PRECT` (precip), `u10m`/`v10m` (10m wind), `TREFHT_max`
(daily max temp). If a model uses different names, map them before analysis.

## Dependencies

`xarray`, `numpy`, `netCDF4` (installed). GRIB additionally needs `cfgrib` + eccodes.


## Valid-time and unit contract

`load_forecast_set` records a per-file manifest and aligns compatible normalized
grids on valid dates. Mixed initialization dates are retained explicitly; unequal
grids, conflicting units on duplicate variables and duplicate times fail instead
of silently overriding input. Daily averages require the expected number of
subdaily samples. Incomplete cells remain missing.

`compute_derived` converts declared precipitation, temperature and wind units;
missing/unsupported units leave the corresponding assessment unavailable.
Precomputed precipitation/wind fields cannot bypass this validation. Derived wind
is speed from daily-mean components, not a gust or native-time maximum.

`select_forecast_window(ds, start)` selects 56 actual calendar days.
`forecast_manifest(ds, start)` exposes units, cadence, initialization, variable
coverage, common valid intervals and warnings. The risk detector further requires
7 common valid days per grid cell per evaluated week. Preserve these diagnostics
when passing data to a report.

## Portable v001 runtime

Run commands from the case run directory after installing this pack under `.agents/`.
The sibling `.agents/runtime/src` supplies the required local `disaster_db` modules.
Use only sources admitted for the case stage; current database records are discovery
material until their original publication time and content have been checked.
Credentials stay in the execution environment. See the pack `PORTABILITY.md` for
external dependencies and offline limits.
