---
name: disaster-db-analysis
description: Use this when the user asks for multi-step analysis over Disaster DB data, such as event evidence audits, linkage quality checks, pipeline health investigation, summary-vs-segment consistency, or cross-month disaster coverage analysis.
---

# Disaster DB Analysis

Use this top layer for analysis, not for simple row lookup.

Default object model:

- Treat user-facing disaster events as `event_group` rows.
- Use `v_event_group_current` for event lists, counts, trend analysis, and
  candidate selection.
- Use `event_group_linkage` and `event_group_attribute` for P6/P7 facts.
- Use `disaster_events` only through `event_group_member` for member evidence or
  legacy diagnostics.

Workflow:

1. Restate the analysis question as measurable checks.
2. Inspect schema with `disaster-db-sql-core` if needed.
3. Pull evidence with read-only SQL through `disaster-db-common-queries` or custom SQL.
4. Preserve ids in notes and answers: `group_id`, `event_id`, `segment_id`, `news_id`, `source_event_id`, `pipeline_run.id`, `batch_id`.
5. Separate facts from interpretation. Mention missing rows or uncertainty instead of filling gaps.

Use `references/playbooks.md` for standard analysis patterns.

Do not run pipelines, mutate data, or use external websites from this skill unless the user explicitly changes scope.

## Portable v001 runtime

Run commands from the case run directory after installing this pack under `.agents/`.
The sibling `.agents/runtime/src` supplies the required local `disaster_db` modules.
Use only sources admitted for the case stage; current database records are discovery
material until their original publication time and content have been checked.
Credentials stay in the execution environment. See the pack `PORTABILITY.md` for
external dependencies and offline limits.
