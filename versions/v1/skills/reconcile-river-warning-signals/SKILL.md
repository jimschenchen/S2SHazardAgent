---
name: reconcile-river-warning-signals
description: Prepare a complete L4 report for river flood duty staff. Bring together rainfall, river stage, station thresholds, upstream and downstream monitoring and enquiries, reviews, and updates. Use this skill for decisions by reach.
---

# C2 River Flood Watch Service

Service entry point. Within this task's evidence, authority, and resource limits, produce domain analysis, a conditional basis for action, a traceable report, and updates triggered by new evidence.

## Invocation and delivery

1. Read the task card and the list of inputs allowed for this stage. Use [replay-warning-at-issue](../replay-warning-at-issue/SKILL.md) to align the duty role, pending decisions, evidence cutoff, issue time, valid window, delivery language, and update stage.
2. Read the supplied material as needed. If a database query is necessary and authorized, use [disaster-db-event-search](../disaster-db-event-search/SKILL.md) to find candidates, [disaster-db-event-dossier](../disaster-db-event-dossier/SKILL.md) to locate excerpts and originals, and [disaster-db-analysis](../disaster-db-analysis/SKILL.md) to check conflicts and coverage. Use [disaster-db-sql-core](../disaster-db-sql-core/SKILL.md) for custom read-only queries. When NetCDF or GRIB forecasts are supplied, use [disaster-db-forecast-reader](../disaster-db-forecast-reader/SKILL.md) as needed. Follow the task's evidence scope and time-admission rules for every call.
3. Use [align-multisource-evidence](../align-multisource-evidence/SKILL.md) to align places, receptors, dates and times, units, statistical coverage, and sources. Use [trace-rain-to-flood-crest](../trace-rain-to-flood-crest/SKILL.md) for physical mechanisms or historical relationships, then develop the operational judgement below. Discovery modules work with relevant, admitted evidence.
4. Give [write-l4-service-report](../write-l4-service-report/SKILL.md) the judgements, applicable calculations, action or enquiry tables, resource conditions, and information gaps for the full initial report or update. Use [visualize-service-evidence](../visualize-service-evidence/SKILL.md) when a figure or table would help. Use the same evidence and calculations in the visuals and report.

Keep `reports/initial.md`, `evidence/sources.csv`, and applicable `analysis/` files in the run directory. Create `reports/update.md` only when new material actually arrives and is admitted to that stage. Retain the original and explain what changed, what held, and what remains unknown. Derive the duty role, timing, resources, and language from the task and the evidence. Turn unknown conditions into enquiries that could change the decision.

## Domain requirements

Name the gauge, river and reach served. Classify each reading by instantaneous versus daily mean, station datum, observation time, publication time and evidence producer. Recover that station's threshold from a dated source. Compute a margin only within the same station and datum. Record repeated press articles as observations from the underlying measurement family.

Align observed rainfall, forecast accumulations and river readings on one timeline. Identify point or regional maximum versus basin mean, accumulation window and forecast horizon. Keep later precipitation analysis, atmospheric-river catalogues and later crests outside active inputs; use them only for a separately authorized retrospective verification. A detected moisture transport feature is a candidate explanation; establish time, space and rainfall linkage before using it as a flood trigger.

Explain the process supported by that timeline. Connect the available rainfall, tributary or upstream changes, local channel response and downstream questions, labeling each link as reported observation, conditional mechanism or missing evidence. Where sources describe different trends in different places, explain how they may coexist before treating them as a contradiction. Distinguish local drainage relief from continued river influence when the sources support that distinction. Missing basin grids or a routing model limits causal attribution and travel-time prediction; it does not require omitting source-supported qualitative process analysis. Compare plausible alternatives and state which new observation would distinguish them.

When an observed threshold crossing is established, give a corresponding local action and a separate downstream duty (request reading, threshold, access status) when no downstream crossing is established. Never transfer upstream stage thresholds or infer travel time from incomparable values. State how often duty staff review, what overrides scheduled review and what local evidence allows stand-down. If no valid gauge match is available, produce a monitoring brief with the missing inputs named.

Explain the proposed review cadence using observation age, known changes, source update frequency and confirmed staff/communications capability. Separate measurement acquisition from summary handover: asking for more frequent readings cannot create an unavailable gauge feed. If local capability is unknown, give a provisional cadence for confirmation, a fallback when readings cannot be obtained, and event triggers for earlier review. Keep these choices distinct from a scientifically estimated flood travel time.
