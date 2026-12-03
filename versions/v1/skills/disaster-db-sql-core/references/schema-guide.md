# Disaster DB Schema Guide

This guide covers the public relations most useful for read-only SQL analysis.

## Event Read Model

- `v_event_group_current`: one row per current logical event group. Use this first for user-facing disaster event lists, counts, trends, and event search. Key columns: `group_id`, `event_type`, `name`, `start_time`, `end_time`, `centroid_lat`, `centroid_lon`, `member_count`, `is_merged`, `segment_count`, `event_ids`.
- `v_event_group_segments_current`: maps current `group_id` to all active `segment_id` values. Join to `news_segment` for evidence text.
- `event_group`: logical group identity and audit metadata.
- `event_group_member`: current and historical membership between groups and `disaster_events`; current rows have `valid_to is null`.
- `disaster_events`: P3 clustered member event rows. Use this only for group members, P3 evidence, or legacy diagnostics; do not use it as the default user-facing event object. Key columns: `id`, `event_type`, `name`, `start_time`, `end_time`, `centroid_lat`, `centroid_lon`, `properties`.
- `event_articles`: maps `disaster_events.id` to `news_segment.id`.

## Evidence And Source Data

- `news_segment`: P2 structured disaster mentions extracted from articles. Key columns: `id`, `news_id`, `name`, `location`, `latitude`, `longitude`, `disaster_main_type`, `disaster_subtype`, `news_segment`, `date_start`, `date_end`, `news_pub_date`, `is_integrity`.
- `raw_news`: P1 source articles keyed by `uri`. Key columns: `uri`, `title`, `body`, `url`, `source`, `date`, `dateTimePub`, `event`, `is_extracted`.
- `event_summary`: P5 summaries. Prefer `event_group_id`; `event_id` is retained for legacy compatibility.
- `event_group_linkage`: P6 group-level external links. This is the primary linkage table after P4. Key columns: `id`, `event_group_id`, `data_source`, `source_event_id`, `created_at`.
- `event_group_attribute`: P7 group-level attributes. This is the primary attribute table after P4. Key columns: `id`, `event_group_id`, `event_group_linkage_id`, `attribute_name`, `value`, `unit`, `source_type`.
- `event_linkage`: legacy links from internal `disaster_events.id` to external ids. Use only when the user explicitly asks for legacy event-level linkage.
- `emdat`: imported EM-DAT records keyed by `source_event_id`; join from `event_group_linkage` where `data_source = 'EM-DAT'`.

## Pipeline And Logs

- `pipeline_run`: execution ledger for P1/P2/P3 style range jobs. Key columns: `stage`, `event_type`, `date_start`, `date_end`, `status`, `total_units`, `completed_units`, `failed_units`, `last_error`, `started_at`, `finished_at`.
- `pipeline_run_shard`: daily shards for resumable runs, linked by `pipeline_run_id`.
- `gpt_batch_job`: OpenAI Batch tracking for P2. Key columns: `batch_id`, `job_type`, `event`, `date_start`, `date_end`, `pipeline_run_id`, `hidden_at`, `request_count`, `is_complete`.
- `news_fetch_log`: P1 coverage log.
- `news_segment_log`: P2 coverage log.
- `cluster_log`: P3 clustering coverage and metrics.
- `merge_log`: P4 merge coverage and candidate pair output.

## Join Patterns

Event group to member events:

```sql
select g.group_id, m.event_id, e.name, e.event_type
from v_event_group_current g
join event_group_member m on m.group_id = g.group_id and m.valid_to is null
join disaster_events e on e.id = m.event_id
where g.group_id = %(group_id)s;
```

Event group to evidence segments and articles:

```sql
select s.id as segment_id, s.name, s.location, s.news_pub_date, s.news_segment,
       r.uri, r.title, r.url
from v_event_group_segments_current gs
join news_segment s on s.id = gs.segment_id
left join raw_news r on r.uri = s.news_id
where gs.group_id = %(group_id)s
order by s.news_pub_date desc nulls last
limit 50;
```

Event group to current group-level EM-DAT records:

```sql
select l.id as event_group_linkage_id, l.event_group_id, l.data_source, l.source_event_id,
       e.event_name, e.country, e.start_date, e.end_date, e.total_deaths, e.total_damage_000_usd
from event_group_linkage l
left join emdat e on e.source_event_id = l.source_event_id and l.data_source = 'EM-DAT'
where l.event_group_id = %(group_id)s
order by l.data_source, l.source_event_id;
```

Event group to group attributes:

```sql
select id, event_group_id, event_group_linkage_id, attribute_name, value, unit, source_type, created_at
from event_group_attribute
where event_group_id = %(group_id)s
order by attribute_name, source_type, created_at desc;
```
