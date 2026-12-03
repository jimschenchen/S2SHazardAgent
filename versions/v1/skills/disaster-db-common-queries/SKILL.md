---
name: disaster-db-common-queries
description: Use this for common Disaster DB read-only query tasks such as finding event groups, loading group dossiers with SQL, tracing EM-DAT linkages, checking pipeline status, or inspecting GPT batch jobs. It builds on disaster-db-sql-core templates.
---

# Disaster DB Common Queries

Use this middle layer for common database questions. Prefer existing deterministic skills for simple natural-language event lookup:

- `disaster-db-event-search` for event-name search.
- `disaster-db-event-dossier` when `group_id` is known.
- `disaster-db-linkage-trace` for simple EM-DAT linkage trace.

Use SQL templates when the user needs joins, aggregation, date filters, counts, audits, or a custom combination of tables.
For user-facing disaster events, start from `v_event_group_current` and return
`group_id`. Only join `disaster_events` when member-event evidence is needed.

Workflow:

1. If table names are uncertain, run `disaster-db-sql-core/scripts/describe_schema.py`.
2. Pick a template from `references/sql-templates.md`.
3. Execute through `disaster-db-sql-core/scripts/query_sql.py`.
4. Include key ids in the answer: `group_id` first, then member `event_id`,
   `segment_id`, `news_id`, `source_event_id`, and run ids when present.

Do not write database rows from this skill.

## Portable v001 runtime

Run commands from the case run directory after installing this pack under `.agents/`.
The sibling `.agents/runtime/src` supplies the required local `disaster_db` modules.
Use only sources admitted for the case stage; current database records are discovery
material until their original publication time and content have been checked.
Credentials stay in the execution environment. See the pack `PORTABILITY.md` for
external dependencies and offline limits.
