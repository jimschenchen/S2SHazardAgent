---
name: disaster-db-risk-assessment
description: "Forward-looking sub-seasonal (S2S) multi-hazard risk assessment. Use when the user wants to turn a physical-model forecast (NetCDF/GRIB, e.g. from the simulation-results store) into a hazard outlook: it detects anomalous flood / drought / wildfire / wind-storm signals by region, pulls REAL historical statistics and analog events from this project's disaster database (event_group + EM-DAT via Supabase), and assembles a PDF risk report. Scope is currently Brazil sub-regions (configurable in hazard_config.py)."
---

# Disaster DB — Risk Assessment (S2S multi-hazard)

This skill turns a forecast file into a forward-looking hazard outlook for Brazil,
grounded in this project's historical disaster database. Run the following stages in order:

```
detect_hazard_signals  →  query_disaster_history (×N)  →  find_analog_events (×N, optional)  →  generate_hazard_report [validate evidence → generate_report_visuals → render PDF]
```

When database configuration and access are available, tools 2 and 3 query the live
database read-only. Inspect their connection/source metadata: missing configuration
or `--no-db` yields marked placeholders, which are not observed history or evidence.

## Getting & reading the forecast file (base skill)

The forecast is a NetCDF/GRIB physical-model output. Two reusable layers handle
getting and reading it — this skill builds on them rather than re-implementing:

1. **Receive** a local forecast path from the case-stage admitted input package.
2. **Read / inspect** with **`disaster-db-forecast-reader`**
   (`read_forecast.py --path …`) before analysis.

```
admitted local_path → disaster-db-forecast-reader → detect_hazard_signals
```

This skill's `detect_hazard_signals` imports the same forecast I/O
(`forecast_io.load_forecast / compute_derived / weekly_means`) from that base
skill, so loading behavior is identical everywhere.

## Hazard Types & Variables

| Hazard     | Primary Variable          | Secondary Variable     | Trigger Direction      |
|------------|---------------------------|------------------------|------------------------|
| Flood      | PRECT (precipitation)     | —                      | Positive anomaly       |
| Drought    | PRECT (precipitation)     | —                      | Negative anomaly       |
| Wildfire   | TREFHT_max (max temp)     | PRECT (precipitation)  | High temp + low precip |
| Gale       | u10m + v10m (wind speed)  | —                      | Beaufort 7–9 (≥13.9 m/s) |
| Storm      | u10m + v10m (wind speed)  | —                      | Beaufort 10+ (≥24.5 m/s) |

`gale` and `storm` are independent hazards; together they form the **Extreme Wind**
category. Detection bands the forecast wind so a given wind triggers only one
(storm-force wins over gale-force).

## Region Coverage (Brazil sub-regions)

Defined as lat/lon boxes in `scripts/hazard_config.py` (`BRAZIL_REGIONS`):
Northeast, Southeast, Amazon, South, CenterWest. Add regions there and the
database queries follow automatically.

## Anomaly Detection Modes

- **Sigma mode** (climate normals provided): 1991–2020 baseline standardized
  anomalies. ±1.5σ → Medium, ±2.5σ → High.
- **Raw threshold mode** (no normals): fixed physical thresholds; reports label
  results "indicative only".

## Tool Inventory

| # | Tool                     | Script                                  | Purpose                                  |
|---|--------------------------|-----------------------------------------|------------------------------------------|
| 1 | `detect_hazard_signals`  | `scripts/detect_hazard_signals.py`      | Analyze forecast → detect anomalies      |
| 2 | `query_disaster_history` | `scripts/query_disaster_history.py`     | Real historical stats from the disaster DB |
| 3 | `find_analog_events`     | `scripts/find_analog_events.py`         | Most significant historical analogs       |
| 4 | `generate_hazard_report` | `scripts/generate_hazard_report.py`     | Assemble PDF report from all data         |

Support modules:
- `scripts/hazard_config.py` — thresholds, region boxes, susceptibility, labels
- `scripts/hazard_utils.py`  — forecast loading, derived vars, weekly aggregation, DB interface
- `scripts/hazard_db_supabase.py` — **live DB layer** (implements the DB interface over Supabase)

## Workflow

Invoke the installed skill scripts from the case run directory:

### Step 1 — Detect signals
`--forecast` accepts **multiple single-variable files** (u10m / v10m / PRECT /
TREFHT_max each in its own file) — they are merged, harmonized to a daily axis,
and the grid is normalized (lat ascending, lon −180..180) automatically.
```bash
python .agents/skills/disaster-db-risk-assessment/scripts/detect_hazard_signals.py \
  --forecast u10m.nc v10m.nc PRECT.nc TREFHT_max.nc \
  --start 2026-06-01 \
  [--normals climate_normals.nc] \
  [--regions Northeast Southeast]
```
Output: JSON with `has_signals`, `signals`, `assessment_results` and `input_manifest`.
Save the **entire object** to signals.json; do not discard the non-triggered assessments.
Each region has flood / drought / wildfire / extreme_wind status: `detected`,
`below_threshold`, `insufficient_data`, or `excluded_by_scope`. The detector uses
56 days from `--start`, with date-anchored weeks requiring 7 common valid days.
Missing days/variables or unsupported units do not establish a negative result.
For compound fire-weather tests, temperature and precipitation must overlap in
valid cells and dates. Mixed initialization dates appear in the input manifest.
Units come from metadata, never a magnitude heuristic. Incompatible grids require
explicit regridding. Drought uses the full-window precipitation mean; its reference week is the driest
week, while other hazard weeks identify threshold detection. Wind retains daily-mean components → speed → weekly mean →
regional maximum; it does not measure gusts or wind extremes.

 If `has_signals` is false, explain in English that no threshold-exceeding signals were detected. This does
not establish that disaster risk is absent. Historical lookups are unnecessary
in this case. If the user explicitly requested a report, continue to step 4 with
empty signals and history so they receive a documented empty-signal report;
otherwise return the signal result. With detected signals, continue to steps 2-4.

### Step 2 — Query disaster history (live DB)
For each (region, hazard) in the signals:
```bash
python .agents/skills/disaster-db-risk-assessment/scripts/query_disaster_history.py \
  --region Northeast --hazard drought --start 2026-06-01
```
Output: JSON `standard_queries` (real stats: total_events, annual_frequency,
seasonal_distribution, severity_breakdown, total_deaths, economic loss, trend,
most_affected_states) + `_db_connected: true`. Add `--no-db` to force placeholders.

Optional provider-backed `--llm-dedup` is unavailable in portable v001 and exits
with a clear error. Default structured queries retain their original behavior;
record counts are not automatically independently deduplicated disasters.

### Step 3 — Find analog events (optional, live DB)
```bash
python .agents/skills/disaster-db-risk-assessment/scripts/find_analog_events.py \
  --region Northeast --hazard wildfire \
  --anomaly '{"TREFHT_max_K": 307.5, "PRECT_mm_day": 0.4}' [--top_n 2]
```
Output: JSON `analogs` ranked by recorded impact (deaths → affected → loss →
area_burned → magnitude). Note: no per-event climate fingerprints are stored, so
`similarity_score` is an **impact-based proxy**, not a climate-similarity match.

The optional LLM second pass is not packaged. Historical records are ranked by
recorded impact; they are not meteorological similarity matches.

### Step 4 — Generate the four-hazard illustrated report

The original user request to read physical-model output and produce a risk report
is sufficient. Use the default `--layout brief`; do not require an additional
request for image generation. Even with no detected signals, generate all four
hazard pages with the complete assessment statuses. `--layout detailed` remains
an accepted compatibility alias for the illustrated report.

```bash
python .agents/skills/disaster-db-risk-assessment/scripts/generate_hazard_report.py \
  --forecast u10m.nc v10m.nc PRECT.nc TREFHT_max.nc --start 2026-06-01 \
  --signals signals.json --history history.json --analogs analogs.json \
  --lang en --output output/hazard_report_202606_en.pdf
```

The generator always runs evidence validation and `generate_report_visuals`
before PDF export. The nominal six-page body contains a compact scientific
brief, flood/drought/wildfire/extreme-wind profiles and a synthesis page. The
appendix retains full assessment reasons, input metadata, historical case text,
pending impact evidence and illustration provenance. Content may flow to more
pages when long/custom inputs require it; nothing is clipped to enforce a count.

Images API landscapes are conceptual. Text, quantities, process labels and
geography are deterministic. Forecast maps use actual supplied variables with
units and bundled Brazil boundaries. A region-centre marker is not a measured
hazard footprint. No soil saturation, observed wildfire, inundation, gust speed
or forecast loss may be asserted from PRECT/TREFHT_max/u10m/v10m alone.

Runtime config: `REPORT_IMAGE_API_KEY` or `OPENAI_API_KEY`, configurable
`REPORT_IMAGE_MODEL` (default `gpt-image-2.5-flare`), `REPORT_IMAGE_QUALITY` and
`REPORT_IMAGE_CACHE_DIR`. Four independent requests on a cold cache, at most two
concurrent requests, at most three attempts for transient errors only. Cache
keys include sanitized context, model, quality and style version; asset hashes
are verified before reuse. JSON progress is emitted on stderr. A missing key,
quota/auth error or image failure leaves the scientific report available with
`visual_status=partial`; disclose this status instead of claiming all images
were generated. `--no-images` is an explicit diagnostic option, not the default.

Historical impact fields must pass the subject/unit/source gate. Animal deaths
are not human fatalities. Unverified numeric values stay in the evidence
register and are excluded from headline totals; unknown is never zero. Cached
legacy history and analog JSON are validated too. Event-group and external
source identifiers govern deduplication.

Export sidecars:
- `.summary.json`: bounded chat card metadata, including `visual_status`.
- `.report.json`: scientific/render snapshot for retry without rereading inputs.
- `.visuals.json`: prompts, model, status, cache key, SHA-256 and asset provenance.
- `.html`: inspectable source of the PDF.

Retry only illustrations and export with the saved snapshot:

```bash
python .agents/skills/disaster-db-risk-assessment/scripts/generate_hazard_report.py \
  --retry-report output/hazard_report_202606_en.pdf.report.json
```

Keep snapshots/assets under runtime output, not source control. API secrets must
never enter prompts, sidecars or chat. Model access and quota are deployment
prerequisites; the local pack does not provision either service.

### Local presentation verification

Run report, forecast and impact unit tests with optional agent dependencies,
then render every page of the English PDF with Poppler. Check four
hazard pages, long notes, no-trigger/missing-data cases, incomplete image stages,
labels, page breaks and asset hashes. Synthetic acceptance files must be labelled.
On macOS, Pango may need `DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib`.

### Step 5 — Deliver the local report bundle

Write the PDF and its sidecars inside the current run's `reports/` directory.
Return local file links and retain the assets directory and report snapshot for
reproducibility. Portable v001 does not upload a report or depend on a chat frontend.

## Database Integration (live) — OWN data first, EM-DAT fallback

Tools 2 and 3 query the project's read model read-only via
`hazard_db_supabase.SupabaseDisasterDatabase` (`execute_readonly_sql`, needs
`SUPABASE_READONLY_DATABASE_URL`). **Our own data is primary; EM-DAT is only a fallback.**

- **Primary (ours):** `v_event_group_current` (precise news `event_type`) joined with
  `event_group_attribute` — impacts our LLM pipeline extracted: `total_deaths`,
  `total_affected`, `total_damage_000_usd`, `magnitude`, and hazard-specific ones like
  `area_burned_ha` (wildfire). Event set, counts, seasonality and trend always come
  from here.
- **Fallback (EM-DAT):** used for the whole event set when no own events of that
  type are available. Within our own cohort, impact fields retain their linked
  evidence source; unknown impacts are not filled from an unrelated cohort. The
  stats retain `_source` and per-field `_impact_source` metadata.

Hazard → `event_type` (ours): flood→Flood, drought→Drought, wildfire→Wildfire,
gale→Gale, storm→Tropical_cyclone.
Hazard → EM-DAT `disaster_type` ilike (fallback): flood→`%flood%`, drought→`%drought%`,
**wildfire→`%wildfire%`** (real wildfires only — NOT "Fire (Miscellaneous)"/"Fire
(Industrial)" building fires), gale→`%gale%`, storm→`%storm%`.

Caveat: our totals are SUMS over news-extracted attributes across all matching event
groups, so they can over-count overlapping reports (vs EM-DAT's curated per-disaster
figures). They reflect our database's recorded values, not de-duplicated ground truth.

If `SUPABASE_READONLY_DATABASE_URL` is unset, the scripts fall back to placeholder
output (and set `_db_connected: false`).

## Dependencies

`xarray`, `numpy`, `netCDF4` must be installed in the selected environment. Tools 1 & 4 also need `matplotlib`;
PDF export uses `weasyprint` plus system Pango/Cairo and a CJK font. Tools 2 & 3 (the DB layer) need `psycopg` and the bundled runtime; live calls require network access and
`SUPABASE_READONLY_DATABASE_URL`. Images require the OpenAI SDK and Pillow when used.

## Tool Schema

See `tools_schema.json` and `TOOLS.md` for full parameter docs.

## Portable v001 runtime

Run commands from the case run directory after installing this pack under `.agents/`.
The sibling `.agents/runtime/src` supplies the required local `disaster_db` modules.
Use only sources admitted for the case stage; current database records are discovery
material until their original publication time and content have been checked.
Credentials stay in the execution environment. See the pack `PORTABILITY.md` for
external dependencies and offline limits.
