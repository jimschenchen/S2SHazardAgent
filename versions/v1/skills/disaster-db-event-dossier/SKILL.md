---
name: disaster-db-event-dossier
description: Use this when the event group id is already known or when the user wants the raw event_group dossier from the current database, including summary, event_group_attribute rows, event_group_linkage rows, segments, and articles.
---

# Disaster DB Event Dossier

Use this after a group id is known. If the user says "event id" without further
qualification, treat it as `event_group.id` / `group_id`.

Run:

```bash
python .agents/skills/disaster-db-event-dossier/scripts/load_dossier.py --group-id <group-id>
```

Optional limits:

```bash
python .agents/skills/disaster-db-event-dossier/scripts/load_dossier.py \
  --group-id <group-id> \
  --segment-limit 10 \
  --article-limit 10
```

If the user does not know the group id yet, use `disaster-db-event-search` first.

Use this skill when the user explicitly asks for:

- event identifiers
- event_group_linkage rows
- event_group_attribute rows
- summary text
- supporting segments or source articles

Member `disaster_events.id` values are included only as P3 member evidence or
legacy diagnostics.

## Portable v001 runtime

Run commands from the case run directory after installing this pack under `.agents/`.
The sibling `.agents/runtime/src` supplies the required local `disaster_db` modules.
Use only sources admitted for the case stage; current database records are discovery
material until their original publication time and content have been checked.
Credentials stay in the execution environment. See the pack `PORTABILITY.md` for
external dependencies and offline limits.
