---
name: disaster-db-event-search
description: Use this when the user asks to find a disaster event in the current database from a natural-language query such as an event name, storm name, source_event_id, or EM-DAT style label. User-facing disaster events default to event_group / v_event_group_current; it searches group candidates first and can then produce a full answer with group attributes and group linkages.
---

# Disaster DB Event Search

Use this skill first for requests like:

- "Find Hurricane Erin"
- "Search my disaster database for Typhoon Doksuri"
- "Which event matches 2025-0001-USA?"

In this repository, a user-facing disaster event means the P4 final object:
`event_group` / `v_event_group_current`. Return `group_id` as the primary id.
Only mention member `event_id` values as supporting context or legacy diagnostics.

Workflow:

1. Run the search helper:

```bash
python .agents/skills/disaster-db-event-search/scripts/search_event.py --query "Hurricane Erin"
```

2. If the user wants the full answer, or if the top candidate is clear, run:

```bash
python .agents/skills/disaster-db-event-search/scripts/ask_event.py --query "Hurricane Erin"
```

3. If the user already knows the disaster type, add `--event-type Flood|Tropical_cyclone|Gale|Heat_wave|Wildfire|Landslide|Drought`. (`Gale` = strong/extreme wind, Beaufort 7–10; the legacy `Wind_gust` type is retired — only old rows still carry it.)

4. If no candidate is found, try one retry with a narrower wording or event type. Do not fall back to external sites in this skill.

The helper output already contains:

- `chosen_group_id`
- `confidence`
- `runner_up_candidates`
- `event`
- `group_attributes`
- `linkages`
- `legacy_p7_members`

## Portable v001 runtime

Run commands from the case run directory after installing this pack under `.agents/`.
The sibling `.agents/runtime/src` supplies the required local `disaster_db` modules.
Use only sources admitted for the case stage; current database records are discovery
material until their original publication time and content have been checked.
Credentials stay in the execution environment. See the pack `PORTABILITY.md` for
external dependencies and offline limits.
