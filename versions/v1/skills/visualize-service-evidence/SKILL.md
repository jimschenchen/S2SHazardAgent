---
name: visualize-service-evidence
description: Choose and produce evidence-linked maps, timelines, process diagrams and action tables for an industry service report; reuse bundled hazard-report plotting modules when their input schema fits.
---

# Visualize service evidence

Start from a reader question and the actual available data. A figure should explain a location, temporal change, mechanism, constraint or decision. Use a table or a short explanation when data do not support a plot.

| Need | Suitable representation | Inputs that must exist |
| --- | --- | --- |
| Forecast and source timing | Timeline or time series | initialization, availability, valid times, units and timezone |
| Hazard–receptor connection | Map with typed footprints, or process diagram | source geometry/crosswalk; otherwise clearly label an unverified link |
| River warnings | Station-specific series and threshold table | station datum, local threshold, dated readings |
| Power continuity | Energy/power balance and conditional action table | approved parameters, units, load and capacity constraints |
| Coffee exposure and update | Region/stage table, comparable survey trajectory | crop, date, denominator and region correspondence |

For quantitative figures, save the code and input table under `analysis/` and the output under `reports/figures/`. Label source IDs, units, time, observed/forecast/scenario meaning and missingness. Use accessible labels at the final display size; inspect exported figures for clipped text, incorrect geography and contradictions with the report. Do not draw a precise site boundary from a regional centroid.

For small process or dependency diagrams, use Mermaid with observed, modelled and hypothesized links clearly distinguished. These diagrams explain reasoning; they do not establish that a physical process occurred.

## Existing reusable implementation

The sibling `disaster-db-risk-assessment/scripts/` contains `report_maps.py`, `report_illustrated.py`, `report_visuals.py`, `report_impacts.py` and bundled Brazil geometry. Its supported command entry is `generate_hazard_report.py`; read that skill for arguments and required signal/history/forecast inputs. Keep this implementation in one location instead of duplicating it here. `report_mechanism.py` is a legacy helper, not the current illustrated export entry.

Its maps and rendering require their documented Python/system dependencies. Conceptual landscape images require an image API or valid cache, and carry separate visual provenance. Record generated/partial/missing status accurately; a conceptual image is not observed hazard evidence. Run configuration must explicitly record image/extra-model options and costs before comparison. A new domain plot uses task-specific code only when actual input supports it; v001 does not include dedicated plot generators for all four services.
