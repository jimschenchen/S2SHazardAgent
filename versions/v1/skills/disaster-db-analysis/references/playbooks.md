# Disaster DB Analysis Playbooks

## Event Evidence Audit

Goal: determine whether a logical event group is well supported.

Queries:

- Load `v_event_group_current` for the `group_id`.
- Join `event_group_member -> disaster_events` only to inspect P3 member events.
- Join `v_event_group_segments_current -> news_segment -> raw_news`.
- Check segment dates, locations, source titles, and whether evidence points to one real event or several.

Answer with:

- group identity, with member event ids only as supporting evidence
- strongest supporting segments
- conflicting segments or date/location outliers
- missing summary, `event_group_linkage`, or `event_group_attribute` indicators

## Linkage Quality Check

Goal: assess whether external linkages match an internal event group.

Queries:

- Load `event_group_linkage` for the `group_id`.
- Join EM-DAT rows when `data_source = 'EM-DAT'`.
- Compare event dates, country/location text, disaster type/subtype, deaths/damage, and event name.

Answer with:

- exact linked `source_event_id` values
- match strengths and conflicts
- whether the linkage needs manual review

Use legacy `event_linkage` only if the user explicitly asks for event-level
legacy linkage diagnostics.

## Pipeline Health Investigation

Goal: identify where a month or date range is blocked.

Queries:

- Load `pipeline_run` rows for event/date range.
- Load `pipeline_run_shard` for failed or partial runs.
- Load `gpt_batch_job` for P2 waiting or hidden work.
- Check `raw_news.is_extracted = false` for remaining work.
- Compare legacy logs: `news_fetch_log`, `news_segment_log`, `cluster_log`, `merge_log`.

Answer with:

- current stage status
- failed shard or batch ids
- remaining units and likely next action

## Summary Vs Segment Consistency

Goal: verify whether `event_summary.summary` is supported by segments.

Queries:

- Load current group summary.
- Load top evidence segments and article titles.
- Compare dates, location, event type, casualty/damage claims, and named storm/event identifiers.

Answer with:

- claims supported by segment ids
- claims not found in sampled evidence
- whether more segment sampling is needed

## Cross-Month Disaster Coverage

Goal: understand coverage volume and event output over time.

Queries:

- Aggregate `raw_news` by `event` and month.
- Aggregate `news_segment` by `disaster_subtype` and `news_pub_date` month.
- Aggregate final disaster events through `v_event_group_current` by `event_type` and `start_time` month.
- For country-specific final event counts, join `event_group_attribute` and match
  country names inside `event_group_attribute.value::text`; do this before
  concluding zero results from EM-DAT or `news_segment.location` alone.
- Compare with `pipeline_run` statuses for each month.

Answer with:

- month-by-month counts
- pipeline gaps that explain missing event groups
- caveats about late article publication dates versus event dates
