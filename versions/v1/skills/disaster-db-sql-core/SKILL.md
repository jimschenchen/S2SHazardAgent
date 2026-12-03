---
name: disaster-db-sql-core
description: Use this when a Disaster DB question requires flexible read-only raw SQL across Supabase/Postgres tables or views, including joins, aggregation, CTEs, or schema inspection. This skill executes only SELECT/WITH/EXPLAIN through SUPABASE_READONLY_DATABASE_URL.
---

# Disaster DB SQL Core

Use this as the bottom layer for flexible database queries when the fixed event-search skills are too narrow.

Default event object:

- User-facing "disaster event" / "event" means `event_group`, normally queried
  through `v_event_group_current`.
- Return `group_id` as the primary id by default.
- Join `event_group_member -> disaster_events` only for P3 member evidence or
  legacy diagnostics.

Requirements:

- `SUPABASE_READONLY_DATABASE_URL` must point to a read-only Postgres role.
- SQL must be one statement and must start with `SELECT`, `WITH`, or `EXPLAIN`.
- Do not use this skill for insert, update, delete, DDL, migrations, RPC calls, or pipeline execution.

Inspect schema first when table/column names are uncertain:

```bash
python .agents/skills/disaster-db-sql-core/scripts/describe_schema.py
```

Run a query:

```bash
python .agents/skills/disaster-db-sql-core/scripts/query_sql.py \
  --sql "select group_id, event_type, name, start_time, segment_count from v_event_group_current order by start_time desc limit 20"
```

Use params for user-supplied values:

```bash
python .agents/skills/disaster-db-sql-core/scripts/query_sql.py \
  --sql "select * from v_event_group_current where event_type = %(event_type)s limit 20" \
  --params '{"event_type":"Tropical_cyclone"}'
```

Read `references/schema-guide.md` for the core relation map before writing multi-table SQL.

Output is JSON with `columns`, `rows`, `row_count`, `truncated`, `sql`, and `params`.

## Portable v001 runtime

Run commands from the case run directory after installing this pack under `.agents/`.
The sibling `.agents/runtime/src` supplies the required local `disaster_db` modules.
Use only sources admitted for the case stage; current database records are discovery
material until their original publication time and content have been checked.
Credentials stay in the execution environment. See the pack `PORTABILITY.md` for
external dependencies and offline limits.
