---
name: check-compound-exposure
description: Provide complete L4 decision support for post-fire or successive hazards. Assess spatial connectivity, rainfall and river conditions, watch and patrol arrangements, resource constraints, and updates. Use this skill to decide whether multiple hazards affect the same receptor.
---

# C1 Post-fire Flooding and Compound Exposure Service

Service entry point. Within this task's evidence, authority, and resource limits, produce domain analysis, a conditional basis for action, a traceable report, and updates triggered by new evidence.

## Invocation and delivery

1. Read the task card and the list of inputs allowed for this stage. Use [replay-warning-at-issue](../replay-warning-at-issue/SKILL.md) to align the duty role, pending decisions, evidence cutoff, issue time, valid window, delivery language, and update stage.
2. Read the supplied material as needed. If a database query is necessary and authorized, use [disaster-db-event-search](../disaster-db-event-search/SKILL.md) to find candidates, [disaster-db-event-dossier](../disaster-db-event-dossier/SKILL.md) to locate excerpts and originals, and [disaster-db-analysis](../disaster-db-analysis/SKILL.md) to check conflicts and coverage. Use [disaster-db-sql-core](../disaster-db-sql-core/SKILL.md) for custom read-only queries. When NetCDF or GRIB forecasts are supplied, use [disaster-db-forecast-reader](../disaster-db-forecast-reader/SKILL.md) as needed. Follow the task's evidence scope and time-admission rules for every call.
3. Use [align-multisource-evidence](../align-multisource-evidence/SKILL.md) to align places, receptors, dates and times, units, statistical coverage, and sources. For rainfall magnitude and concentration, same-station stage references, physical mechanisms, or historical relationships, use [check-postfire-flooding](../check-postfire-flooding/SKILL.md). Perform calculations supported by the source and check the direction of the classification against the original legend before developing the duty officer's judgement. Discovery modules work with relevant, admitted evidence.
4. Give [write-l4-service-report](../write-l4-service-report/SKILL.md) the judgements, applicable calculations and reference-line checks, action or enquiry tables, resource conditions, and information gaps for the full initial report or update. Use [visualize-service-evidence](../visualize-service-evidence/SKILL.md) when a figure or table would help. Use the same evidence and calculations in the visuals and report.

Keep `reports/initial.md`, `evidence/sources.csv`, and applicable `analysis/` files in the run directory. Create `reports/update.md` only when new material actually arrives and is admitted to that stage. Retain the original and explain what changed, what held, and what remains unknown. Derive the duty role, timing, resources, and language from the task and the evidence. Turn unknown conditions into enquiries that could change the decision.

## Domain requirements

Identify the first hazard footprint, the later trigger, an explicit connection and the receptor that could be affected. Identify which spatial support each source resolves. For a burned slope, that connection may be a downslope drainage path to a crossing; for farm impacts it may require a plot intersecting the inundation extent.

Make a short evidence table with observed links, plausible links and an observable check that would change the recommendation. Match local dates and windows. Do not use a municipal name, regional aggregate or main-stem gauge as proof of a site-level link. Record location-homonym and duplicate-coverage exclusions in the news ledger.

Remove the initiating hazard from the evidence and ask whether the proposed action changes. If a generic weather watch still stands, keep it; reserve the pathway-specific action for connected receptors and list what local check would unlock it. Seek a plausible counterexample (e.g. low main-stem stage during urban ponding). Express separate conclusions for local and larger-scale outcomes. Stop when connectivity is unsupported; the deliverable then includes the monitoring decision and the unresolved link.
