# Common Disaster DB SQL Templates

Run templates through:

```bash
python .agents/skills/disaster-db-sql-core/scripts/query_sql.py --sql "<sql>" --params '{...}'
```

## Find Event Groups

Use this for user-facing disaster event searches. The returned `group_id` is the
primary event id unless the user explicitly asks for member `disaster_events.id`.

```sql
select group_id, event_type, name, start_time, end_time, member_count, segment_count
from v_event_group_current
where (%(event_type)s is null or event_type = %(event_type)s)
  and (%(name)s is null or name ilike '%' || %(name)s || '%')
  and (%(start_date)s is null or start_time::date >= %(start_date)s::date)
  and (%(end_date)s is null or end_time::date <= %(end_date)s::date)
order by start_time desc nulls last, segment_count desc
limit 50;
```

## Group Dossier

The join to `disaster_events` below is member-event evidence, not the primary
event object.

```sql
select g.group_id, g.event_type, g.name as group_name, g.start_time, g.end_time,
       g.member_count, g.segment_count,
       m.event_id, e.name as event_name, e.properties
from v_event_group_current g
left join event_group_member m on m.group_id = g.group_id and m.valid_to is null
left join disaster_events e on e.id = m.event_id
where g.group_id = %(group_id)s
order by e.created_at desc nulls last;
```

```sql
select id, event_id, event_group_id, summary, model, reasoning_effort, total_tokens, segment_count, created_at
from event_summary
where event_group_id = %(group_id)s
order by created_at desc
limit 5;
```

## Group Evidence Segments And Articles

```sql
select s.id as segment_id, s.news_id, s.name, s.location, s.latitude, s.longitude,
       s.date_start, s.date_end, s.news_pub_date, s.news_segment,
       r.title, r.url, r.source
from v_event_group_segments_current gs
join news_segment s on s.id = gs.segment_id
left join raw_news r on r.uri = s.news_id
where gs.group_id = %(group_id)s
order by s.news_pub_date desc nulls last, s.id desc
limit 100;
```

## Event Linkage And EM-DAT

```sql
select l.id as event_group_linkage_id,
       l.event_group_id as group_id,
       l.data_source,
       l.source_event_id,
       l.created_at,
       e.event_name as emdat_event_name, e.country, e.location,
       e.start_date, e.end_date, e.disaster_type, e.disaster_subtype,
       e.total_deaths, e.total_damage_000_usd
from event_group_linkage l
left join emdat e on e.source_event_id = l.source_event_id and l.data_source = 'EM-DAT'
where l.event_group_id = %(group_id)s
order by l.data_source, l.source_event_id;
```

## Group Attributes

```sql
select id, event_group_id as group_id, event_group_linkage_id,
       attribute_name, value, unit, source_type, source_detail, created_at, updated_at
from event_group_attribute
where event_group_id = %(group_id)s
order by attribute_name, source_type, created_at desc;
```

## Pipeline Month Status

```sql
select stage, event_type, date_start, date_end, status,
       total_units, completed_units, failed_units,
       last_error, started_at, finished_at, last_heartbeat_at
from pipeline_run
where event_type = %(event_type)s
  and date_start >= %(start_date)s::date
  and date_end <= %(end_date)s::date
order by date_start desc, stage;
```

## GPT Batch Work Items

```sql
select id, batch_id, job_type, event, date_start, date_end, pipeline_run_id,
       hidden_at, request_count, input_tokens, output_tokens, total_tokens,
       is_complete, created_at
from gpt_batch_job
where job_type = 'segmentation'
  and (%(event_type)s is null or event = %(event_type)s)
  and (%(include_hidden)s::boolean or hidden_at is null)
order by created_at desc
limit 50;
```

## Remaining Raw News For P2

```sql
select uri, event, date, title, url, is_extracted, created_at
from raw_news
where event = %(event_type)s
  and date::date between %(start_date)s::date and %(end_date)s::date
  and is_extracted = false
order by date desc, created_at desc
limit 100;
```

## Event Counts By Type And Month

```sql
select event_type,
       date_trunc('month', start_time)::date as month,
       count(*) as group_count,
       sum(segment_count) as segment_count
from v_event_group_current
where start_time::date between %(start_date)s::date and %(end_date)s::date
group by event_type, date_trunc('month', start_time)::date
order by month desc, event_type;
```

## Event Counts By Country Attribute And Month

Use this for country-specific event concentration questions when the country is
stored in extracted group attributes rather than EM-DAT linkage. Pass lowercase
country spellings without `%` wildcards, for example `brazil` and `brasil`.

```sql
select to_char(date_trunc('month', g.start_time), 'YYYY-MM') as month,
       count(distinct g.group_id) as group_count
from v_event_group_current g
join event_group_attribute a on a.event_group_id = g.group_id
where g.event_type = %(event_type)s
  and extract(year from g.start_time) = %(year)s::int
  and (
    strpos(lower(a.value::text), lower(%(country_en)s)) > 0
    or strpos(lower(a.value::text), lower(%(country_local)s)) > 0
  )
group by 1
order by 1;
```
