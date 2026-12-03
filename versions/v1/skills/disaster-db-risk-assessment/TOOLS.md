# Portable risk-assessment tool reference

These are local Python scripts, not registered Codex tools. Commands below assume
the pack is installed in the case run directory under `.agents/`. This service
retains the original regional 56-day/four-hazard report, including its illustrated
rendering pipeline. Industry L4 report structure is provided by the service layer.

| Stage | Script | Required CLI flags | Optional flags |
| --- | --- | --- | --- |
| Forecast signals | `scripts/detect_hazard_signals.py` | `--forecast FILE [FILE ...] --start YYYY-MM-DD` | `--normals FILE --regions NAME [NAME ...]` |
| Historical records | `scripts/query_disaster_history.py` | `--region NAME --hazard TYPE --start YYYY-MM-DD` | `--queries TEXT [TEXT ...] --no-db` |
| Impact-ranked references | `scripts/find_analog_events.py` | `--region NAME --hazard TYPE --anomaly JSON` | `--top_n N --no-db` |
| Illustrated PDF | `scripts/generate_hazard_report.py` | `--forecast FILE [FILE ...] --start YYYY-MM-DD --signals JSON_FILE --history JSON_FILE` | `--analogs JSON_FILE --lang en --output PDF --layout brief/detailed --no-images` |
| Export retry | `scripts/generate_hazard_report.py` | `--retry-report SNAPSHOT` | `--output PDF --no-images` |

## Inputs and status semantics

Receive admitted local forecast files; inspect them with `disaster-db-forecast-reader`.
The detector uses 56 calendar days, compatible normalized grids and validated units.
Preserve the entire JSON object: `has_signals`, `signals`, `assessment_results`,
`input_manifest`. Each region/category has `detected`, `below_threshold`,
`insufficient_data` or `excluded_by_scope`; no detection does not establish no risk.
If a report was requested, render the complete statuses even with empty signals.

Historical queries use the current read model through the packaged SQL runtime.
`SUPABASE_READONLY_DATABASE_URL` and network access are required. The `--start`
argument selects the start month and following month for event context, not a
historical publication cutoff. Cohort statistics can span the database coverage.
For historical services, admit and freeze appropriate source material separately.
`--no-db` produces explicitly marked placeholder/N/A output, not observed statistics.
Free-text `--queries` are not automatically answered by this backend; use the
read-only SQL skill for additional analysis.

`find_analog_events` ranks recorded impacts. Its `similarity_score` is an impact
proxy, not a meteorological resemblance measurement. Missing impacts remain unknown.
Provider-backed `--llm-dedup` is deliberately unavailable in this portable version;
requesting it exits with a clear error. The original deterministic backend remains.

## Report JSON envelopes

Pass the full detector output as the `--signals` file. For history and analog files,
retain the matching region and hazard around each query result:

```json
[{"region": "Northeast", "hazard_type": "drought", "data": {}}]
```

The empty `data` above illustrates structure only: replace it with the actual
query result, retaining missingness, provenance and placeholder status. Use `[]`
when no historical results are available. Never fill it with example metrics.

## Example command shape

```bash
python .agents/skills/disaster-db-risk-assessment/scripts/generate_hazard_report.py \
  --forecast inputs/forecast.nc --start YYYY-MM-DD \
  --signals analysis/signals.json --history analysis/history.json \
  --lang en --output reports/regional-hazard.pdf
```

Use actual admitted files and dates. `--layout brief` is the default illustrated
report. `detailed` is a compatibility alias. Reports are written in English.
The nominal six-page body can flow to more pages. Preserve the PDF, `.html`,
`.summary.json`, `.report.json`, `.visuals.json` and associated assets together.
The saved snapshot can retry visuals/export without rereading scientific inputs.

Image generation remains a real dependency: OpenAI SDK, Pillow and
`REPORT_IMAGE_API_KEY` or `OPENAI_API_KEY`. `--no-images` makes no new image calls
and may reuse valid cache entries. Image failure or missing assets leaves an honest
`visual_status=partial`; the scientific report is retained. Forecast maps use the
actual supplied fields and bundled offline reference geography; conceptual artwork
is labeled separately. PDF rendering requires WeasyPrint, Pango/Cairo and fonts.

Deliver local files from the run directory. No storage upload or frontend download
tool is required. The retained `smoke_test.py` is a legacy synthetic example, not
an acceptance result or a four-case L4 report generation command.
