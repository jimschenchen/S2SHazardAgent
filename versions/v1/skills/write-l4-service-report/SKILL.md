---
name: write-l4-service-report
description: Write an initial or updated L4 industry service report from traceable domain analysis, with decisions, action conditions, resource constraints and explicit evidence gaps; optionally attach an existing regional hazard report.
---

# Write an L4 service report

Read the selected service entry, current phase task and admitted evidence. Use the requested language; preserve place names, institution names and units. Compose a complete report for the named role, using [report sections](references/report-sections.md) as a flexible structure.

- Open with a short handover brief that can be understood on its own: current decision, scope and validity, first action or inquiry, its deadline or trigger, and the conditions that could change it. Keep detailed locations, measurements and calculations in the following analysis or action list; retain a specific object or value in the brief when it is necessary to choose the first step. Link consequential judgments to evidence IDs and calculations. A polished document is not evidence of factual correctness.
- Make the handover easy to scan: put the current decision, first step, next decision time and decisive conditions on separate short lines when a paragraph becomes crowded. Move inventories of places, audit qualifications and secondary branches to the body with a clear pointer. Preserve any condition that changes the immediate action. Read the opening once as the duty user and check whether the next step can be identified without unpacking nested qualifications.
- Separate observation, forecast, calculation and hypothesis in the relevant sentences. Explain uncertainty where it changes the decision. Distinguish source coverage from absence of hazards.
- Give conditional actions or decision-changing inquiries with object, responsible role, deadline or trigger, resources and supporting evidence. Missing site facts require an inquiry, a conditional branch or a symbolic boundary. Do not fill resource quantities, authority, field answers or contact outcomes from imagination.
- For a decision-changing inquiry still unanswered at review, carry forward its unknown state with a proposed follow-up role, escalation condition and route, and an explicit next check time tied to the service window or next scheduled handover. New urgent information may trigger an earlier review. Include what can proceed while resources or authority remain unconfirmed; label proposed arrangements as awaiting local confirmation.
- Explain necessary abbreviations and quantitative reference terms at first use in language useful to the reader's role. Verify their meaning from admitted sources and keep the original term available for checking. When a definition is unavailable, identify that gap and explain only the use supported by the source.
- Save the initial report at `reports/initial.md`. Create `reports/update.md` only when actually executing a task with admitted update inputs. Preserve the initial version. State changed, retained and unresolved judgments, their evidence and the resulting action changes.
- Save calculations under `analysis/`, evidence under `evidence/` and figures under `reports/figures/`. Make local links portable within the run. Review the final report for contradictions between prose, tables, figures and source records.

## Reuse of the regional hazard report

`disaster-db-risk-assessment` is a composite service for a Brazil regional multihazard outlook. Its existing `scripts/generate_hazard_report.py` preserves evidence validation, illustrated HTML/PDF, maps, visual provenance and retry snapshots. Use that service when its forecast window, geography and schema fit the task. It can supply a supporting appendix to an L4 report.

Its fixed regional hazard pages do not encode coffee batches, station-specific duty or battery operations. Write those parts with the applicable service entry. Do not insert invented signals to force a sector report through the regional renderer. Markdown is the required L4 output in v001; a generic L4 PDF renderer is not included. Use `visualize-service-evidence` for supported plots or report figures.

This skill organizes a report; evaluation requirements and scores remain in the separate expert evaluation process. Do not copy reference answers or scoring materials into report inputs.
