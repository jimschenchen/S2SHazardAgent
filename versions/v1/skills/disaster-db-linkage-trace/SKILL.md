---
name: disaster-db-linkage-trace
description: Use this when the user wants to inspect external linkage evidence for a matched event group, especially event_group_linkage EM-DAT source_event_id mappings and the source-side EM-DAT rows behind those group-level linkages.
---

# Disaster DB Linkage Trace

Use this when the user asks questions like:

- "What external IDs are linked to this event?"
- "Show the EM-DAT record behind this event"
- "Trace the linkage for Hurricane Erin"

If the group id is known, run:

```bash
python .agents/skills/disaster-db-linkage-trace/scripts/trace_linkage.py --group-id <group-id>
```

If the group id is not known yet, first use `disaster-db-event-search`.

The helper will:

1. Load the group dossier
2. Return the raw `event_group_linkage` rows
3. Resolve any EM-DAT `source_event_id` values to EM-DAT rows

Do not guess external records that are not present in the database.
Do not use legacy `event_linkage` unless the user explicitly asks for event-level
legacy linkage diagnostics.

## Portable v001 runtime

Run commands from the case run directory after installing this pack under `.agents/`.
The sibling `.agents/runtime/src` supplies the required local `disaster_db` modules.
Use only sources admitted for the case stage; current database records are discovery
material until their original publication time and content have been checked.
Credentials stay in the execution environment. See the pack `PORTABILITY.md` for
external dependencies and offline limits.
