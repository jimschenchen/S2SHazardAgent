"""Stable read-model helpers for event search and dossier loading."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from disaster_db.db.retry import execute_with_retry
from disaster_db.db.supabase_client import get_supabase
from disaster_db.event.catalog import canonicalize_event_name, candidate_event_names


JsonDict = dict[str, Any]

GROUP_SELECT_COLUMNS = (
    "group_id,event_type,name,start_time,end_time,centroid_lat,centroid_lon,"
    "member_count,is_merged,segment_count,event_ids,created_at,updated_at"
)
SUMMARY_SELECT_COLUMNS = (
    "event_id,summary,model,reasoning_effort,total_tokens,segment_count,created_at"
)
P7_SELECT_COLUMNS = "id,name,event_type,properties"
GROUP_LINKAGE_SELECT_COLUMNS = (
    "id,event_group_id,data_source,source_event_id,created_at"
)
GROUP_ATTRIBUTE_SELECT_COLUMNS = (
    "id,event_group_id,event_group_linkage_id,attribute_name,value,unit,"
    "source_type,input_signature,source_detail,created_at,updated_at"
)
SEGMENT_SELECT_COLUMNS = (
    "id,news_id,name,location,latitude,longitude,disaster_main_type,"
    "disaster_subtype,news_segment,date_start,date_end,news_pub_date,created_at"
)
ARTICLE_SELECT_COLUMNS = (
    "id,uri,lang,date,time,dateTime,dateTimePub,dataType,url,title,body,source,"
    "authors,concepts,categories,location,event,is_extracted,extracted_token,created_at"
)
EMDAT_SELECT_COLUMNS = (
    "source_event_id,event_name,country,location,start_date,end_date,disaster_type,"
    "disaster_subtype,region,subregion,magnitude,magnitude_scale,total_deaths,"
    "total_damage_000_usd,raw_payload,created_at,updated_at"
)

SEARCH_LIMIT_MULTIPLIER = 6
CHUNK_SIZE = 200
GENERIC_DISASTER_WORDS = {
    "disaster",
    "event",
    "hurricane",
    "typhoon",
    "cyclone",
    "tropical",
    "storm",
    "flood",
    "floods",
    "heat",
    "wave",
    "wildfire",
    "wildfires",
    "fire",
}


def _to_record(value: Any) -> JsonDict:
    if value and isinstance(value, dict):
        return dict(value)
    return {}


def _normalize_text(value: Any) -> str:
    text = str(value or "").strip().replace("_", " ")
    if not text:
        return ""
    normalized_chars: list[str] = []
    previous_was_space = False
    for char in text.casefold():
        if char.isalnum():
            normalized_chars.append(char)
            previous_was_space = False
            continue
        if not previous_was_space:
            normalized_chars.append(" ")
            previous_was_space = True
    return " ".join("".join(normalized_chars).split())


def _ordered_unique(values: list[str]) -> list[str]:
    output: list[str] = []
    seen: set[str] = set()
    for value in values:
        raw = str(value or "").strip()
        if not raw:
            continue
        key = raw.casefold()
        if key in seen:
            continue
        seen.add(key)
        output.append(raw)
    return output


def _build_search_terms(query: str) -> list[str]:
    raw = str(query or "").strip()
    if not raw:
        return []
    tokens = [token for token in _normalize_text(raw).split() if token]
    filtered_tokens = [token for token in tokens if token not in GENERIC_DISASTER_WORDS]
    terms = [raw]
    if filtered_tokens:
        filtered = " ".join(filtered_tokens)
        if filtered.casefold() != raw.casefold():
            terms.append(filtered)
        if len(filtered_tokens) > 1:
            terms.append(filtered_tokens[-1])
    elif len(tokens) > 1:
        terms.append(tokens[-1])
    return _ordered_unique(terms)


def _score_text_match(query_terms: list[str], value: Any) -> tuple[int, str | None, str | None]:
    normalized_value = _normalize_text(value)
    if not normalized_value:
        return 0, None, None
    best: tuple[int, str | None, str | None] = (0, None, None)
    for query in query_terms:
        normalized_query = _normalize_text(query)
        if not normalized_query:
            continue
        if normalized_value == normalized_query:
            candidate = (120, query, "exact")
        elif normalized_value.startswith(normalized_query):
            candidate = (90, query, "prefix")
        elif normalized_query in normalized_value:
            candidate = (70, query, "substring")
        else:
            continue
        if candidate[0] > best[0]:
            best = candidate
    return best


def _coerce_group_row(row: JsonDict) -> JsonDict:
    event_ids = row.get("event_ids")
    return {
        "group_id": str(row.get("group_id") or ""),
        "event_type": row.get("event_type"),
        "name": row.get("name"),
        "start_time": row.get("start_time"),
        "end_time": row.get("end_time"),
        "centroid_lat": row.get("centroid_lat"),
        "centroid_lon": row.get("centroid_lon"),
        "member_count": int(row.get("member_count") or 0),
        "is_merged": bool(row.get("is_merged")),
        "segment_count": int(row.get("segment_count") or 0),
        "event_ids": [
            str(value)
            for value in (event_ids or [])
            if str(value or "").strip()
        ]
        if isinstance(event_ids, list)
        else [],
        "created_at": row.get("created_at"),
        "updated_at": row.get("updated_at"),
    }


def _fetch_rows(
    table_name: str,
    *,
    select: str,
    configure: Any | None = None,
    operation: str,
) -> list[JsonDict]:
    query = get_supabase().table(table_name).select(select)
    if configure is not None:
        query = configure(query)
    result = execute_with_retry(query, operation=operation)
    return list(getattr(result, "data", None) or [])


def _fetch_group_rows_by_ids(group_ids: list[str]) -> dict[str, JsonDict]:
    if not group_ids:
        return {}
    rows: list[JsonDict] = []
    for start in range(0, len(group_ids), CHUNK_SIZE):
        chunk = group_ids[start : start + CHUNK_SIZE]
        rows.extend(
            _fetch_rows(
                "v_event_group_current",
                select=GROUP_SELECT_COLUMNS,
                configure=lambda query, chunk=chunk: query.in_("group_id", chunk),
                operation="event search fetch group rows by ids",
            )
        )
    return {
        str(row.get("group_id")): _coerce_group_row(row)
        for row in rows
        if row.get("group_id")
    }


def _fetch_active_group_map_for_event_ids(event_ids: list[str]) -> dict[str, list[str]]:
    if not event_ids:
        return {}
    rows: list[JsonDict] = []
    for start in range(0, len(event_ids), CHUNK_SIZE):
        chunk = event_ids[start : start + CHUNK_SIZE]
        rows.extend(
            _fetch_rows(
                "event_group_member",
                select="event_id,group_id",
                configure=lambda query, chunk=chunk: query.in_("event_id", chunk).is_("valid_to", "null"),
                operation="event search fetch active event_group_member rows",
            )
        )
    mapping: dict[str, list[str]] = defaultdict(list)
    for row in rows:
        event_id = str(row.get("event_id") or "").strip()
        group_id = str(row.get("group_id") or "").strip()
        if not event_id or not group_id:
            continue
        mapping[event_id].append(group_id)
    return {event_id: _ordered_unique(group_ids) for event_id, group_ids in mapping.items()}


def _fetch_group_name_rows(
    *,
    search_terms: list[str],
    event_type_names: list[str] | None,
    fetch_limit: int,
) -> list[JsonDict]:
    rows: list[JsonDict] = []
    for term in search_terms:
        rows.extend(
            _fetch_rows(
                "v_event_group_current",
                select=GROUP_SELECT_COLUMNS,
                configure=lambda query, term=term: (
                    query.in_("event_type", event_type_names).ilike("name", f"%{term}%").limit(fetch_limit)
                    if event_type_names
                    else query.ilike("name", f"%{term}%").limit(fetch_limit)
                ),
                operation=f"event search group names for {term}",
            )
        )
    return rows


def _fetch_member_name_rows(
    *,
    search_terms: list[str],
    event_type_names: list[str] | None,
    fetch_limit: int,
) -> list[JsonDict]:
    rows: list[JsonDict] = []
    for term in search_terms:
        rows.extend(
            _fetch_rows(
                "disaster_events",
                select="id,name,event_type",
                configure=lambda query, term=term: (
                    query.in_("event_type", event_type_names).ilike("name", f"%{term}%").limit(fetch_limit)
                    if event_type_names
                    else query.ilike("name", f"%{term}%").limit(fetch_limit)
                ),
                operation=f"event search member names for {term}",
            )
        )
    return rows


def _fetch_linkage_rows_for_source_event_id(source_event_id: str) -> list[JsonDict]:
    normalized = str(source_event_id or "").strip()
    if not normalized:
        return []
    return _fetch_rows(
        "event_group_linkage",
        select="event_group_id,data_source,source_event_id",
        configure=lambda query: query.eq("source_event_id", normalized).limit(25),
        operation=f"event search group source_event_id exact match for {normalized}",
    )


def _fetch_emdat_rows(
    *,
    search_terms: list[str],
    fetch_limit: int,
) -> list[JsonDict]:
    rows: list[JsonDict] = []
    for term in search_terms:
        rows.extend(
            _fetch_rows(
                "emdat",
                select="source_event_id,event_name",
                configure=lambda query, term=term: query.ilike("event_name", f"%{term}%").limit(fetch_limit),
                operation=f"event search emdat event_name for {term}",
            )
        )
    return rows


def _fetch_linkage_rows_for_source_event_ids(source_event_ids: list[str]) -> list[JsonDict]:
    if not source_event_ids:
        return []
    rows: list[JsonDict] = []
    for start in range(0, len(source_event_ids), CHUNK_SIZE):
        chunk = source_event_ids[start : start + CHUNK_SIZE]
        rows.extend(
            _fetch_rows(
                "event_group_linkage",
                select="event_group_id,data_source,source_event_id",
                configure=lambda query, chunk=chunk: query.eq("data_source", "EM-DAT").in_("source_event_id", chunk),
                operation="event search fetch event_group_linkage rows for emdat source ids",
            )
        )
    return rows


def _build_candidate_payload(group_row: JsonDict) -> JsonDict:
    return {
        "group_id": group_row["group_id"],
        "event_type": canonicalize_event_name(group_row.get("event_type") or ""),
        "name": group_row.get("name"),
        "start_time": group_row.get("start_time"),
        "end_time": group_row.get("end_time"),
        "member_count": group_row.get("member_count") or 0,
        "segment_count": group_row.get("segment_count") or 0,
        "matched_on": [],
        "match_reasons": [],
        "score": 0,
    }


def _merge_candidate_reason(
    candidates: dict[str, JsonDict],
    *,
    group_row: JsonDict,
    source: str,
    value: str,
    match_type: str,
    score: int,
) -> None:
    group_id = str(group_row.get("group_id") or "").strip()
    if not group_id:
        return
    entry = candidates.setdefault(group_id, _build_candidate_payload(group_row))
    reasons = entry["match_reasons"]
    signature = (source, str(value).strip(), match_type)
    if any(
        (reason.get("source"), reason.get("value"), reason.get("match_type")) == signature
        for reason in reasons
    ):
        return
    reasons.append(
        {
            "source": source,
            "value": str(value).strip(),
            "match_type": match_type,
            "score": score,
        }
    )


def search_event_candidates(
    query: str,
    *,
    limit: int = 5,
    event_type: str | None = None,
) -> list[JsonDict]:
    """Search the current event-group model using deterministic DB-backed matching."""

    raw_query = str(query or "").strip()
    if not raw_query:
        raise ValueError("query must be non-empty")

    search_terms = _build_search_terms(raw_query)
    event_type_names = candidate_event_names(event_type) if event_type else None
    fetch_limit = max(limit * SEARCH_LIMIT_MULTIPLIER, 20)
    candidates: dict[str, JsonDict] = {}

    for row in _fetch_group_name_rows(
        search_terms=search_terms,
        event_type_names=event_type_names,
        fetch_limit=fetch_limit,
    ):
        group_row = _coerce_group_row(row)
        score, matched_value, match_type = _score_text_match(search_terms, group_row.get("name"))
        if score <= 0 or not matched_value or not match_type:
            continue
        _merge_candidate_reason(
            candidates,
            group_row=group_row,
            source="group_name",
            value=matched_value,
            match_type=match_type,
            score=score,
        )

    member_rows = _fetch_member_name_rows(
        search_terms=search_terms,
        event_type_names=event_type_names,
        fetch_limit=fetch_limit,
    )
    if member_rows:
        event_to_groups = _fetch_active_group_map_for_event_ids(
            [str(row.get("id") or "") for row in member_rows if row.get("id")]
        )
        group_rows = _fetch_group_rows_by_ids(
            _ordered_unique(
                [
                    group_id
                    for event_id, group_ids in event_to_groups.items()
                    if event_id
                    for group_id in group_ids
                ]
            )
        )
        for row in member_rows:
            event_id = str(row.get("id") or "").strip()
            score, matched_value, match_type = _score_text_match(search_terms, row.get("name"))
            if score <= 0 or not matched_value or not match_type:
                continue
            for group_id in event_to_groups.get(event_id, []):
                group_row = group_rows.get(group_id)
                if not group_row:
                    continue
                _merge_candidate_reason(
                    candidates,
                    group_row=group_row,
                    source="member_event_name",
                    value=matched_value,
                    match_type=match_type,
                    score=score,
                )

    linkage_rows = _fetch_linkage_rows_for_source_event_id(raw_query)
    if linkage_rows:
        group_rows = _fetch_group_rows_by_ids(
            _ordered_unique(
                [
                    str(row.get("event_group_id") or "").strip()
                    for row in linkage_rows
                    if row.get("event_group_id")
                ]
            )
        )
        for row in linkage_rows:
            group_id = str(row.get("event_group_id") or "").strip()
            source_event_id = str(row.get("source_event_id") or "").strip()
            if not group_id or not source_event_id:
                continue
            group_row = group_rows.get(group_id)
            if not group_row:
                continue
            _merge_candidate_reason(
                candidates,
                group_row=group_row,
                source="source_event_id",
                value=source_event_id,
                match_type="exact",
                score=85,
            )

    emdat_rows = _fetch_emdat_rows(search_terms=search_terms, fetch_limit=fetch_limit)
    if emdat_rows:
        linkage_rows = _fetch_linkage_rows_for_source_event_ids(
            _ordered_unique(
                [str(row.get("source_event_id") or "") for row in emdat_rows if row.get("source_event_id")]
            )
        )
        group_rows = _fetch_group_rows_by_ids(
            _ordered_unique(
                [
                    str(row.get("event_group_id") or "").strip()
                    for row in linkage_rows
                    if row.get("event_group_id")
                ]
            )
        )
        emdat_by_source_id = {
            str(row.get("source_event_id") or ""): row
            for row in emdat_rows
            if row.get("source_event_id")
        }
        for linkage in linkage_rows:
            group_id = str(linkage.get("event_group_id") or "").strip()
            source_event_id = str(linkage.get("source_event_id") or "").strip()
            emdat_row = emdat_by_source_id.get(source_event_id)
            if not group_id or not emdat_row:
                continue
            score, matched_value, match_type = _score_text_match(search_terms, emdat_row.get("event_name"))
            if score <= 0 or not matched_value or not match_type:
                continue
            adjusted_score = 65 if match_type == "substring" else 75 if match_type == "prefix" else 95
            group_row = group_rows.get(group_id)
            if not group_row:
                continue
            _merge_candidate_reason(
                candidates,
                group_row=group_row,
                source="emdat_event_name",
                value=matched_value,
                match_type=match_type,
                score=adjusted_score,
            )

    finalized: list[JsonDict] = []
    for candidate in candidates.values():
        reasons = sorted(
            candidate.get("match_reasons") or [],
            key=lambda item: (-int(item.get("score") or 0), str(item.get("source") or "")),
        )
        unique_sources = _ordered_unique([str(reason.get("source") or "") for reason in reasons])
        max_score = max((int(reason.get("score") or 0) for reason in reasons), default=0)
        candidate["matched_on"] = unique_sources
        candidate["match_reasons"] = reasons
        candidate["score"] = max_score + max(0, len(unique_sources) - 1) * 5
        finalized.append(candidate)

    finalized.sort(
        key=lambda item: (
            -int(item.get("score") or 0),
            -int(item.get("segment_count") or 0),
            str(item.get("start_time") or ""),
            str(item.get("group_id") or ""),
        )
    )
    return finalized[:limit]


def _load_group_row(group_id: str) -> JsonDict:
    rows = _fetch_rows(
        "v_event_group_current",
        select=GROUP_SELECT_COLUMNS,
        configure=lambda query: query.eq("group_id", group_id).limit(1),
        operation=f"event dossier load group {group_id}",
    )
    if not rows:
        raise ValueError(f"No event group found with id={group_id}")
    return _coerce_group_row(rows[0])


def get_emdat_row_by_source_event_id(source_event_id: str) -> JsonDict | None:
    rows = _fetch_rows(
        "emdat",
        select=EMDAT_SELECT_COLUMNS,
        configure=lambda query: query.eq("source_event_id", source_event_id).limit(1),
        operation=f"event dossier load emdat {source_event_id}",
    )
    return rows[0] if rows else None


def load_event_group_dossier(
    group_id: str,
    *,
    segment_limit: int = 20,
    article_limit: int = 20,
) -> JsonDict:
    """Load one group dossier aligned with the web event-detail payload."""

    group = _load_group_row(group_id)
    event_ids = group.get("event_ids") or []

    summary_rows = _fetch_rows(
        "event_summary",
        select=SUMMARY_SELECT_COLUMNS,
        configure=lambda query: query.eq("event_group_id", group_id).limit(1),
        operation=f"event dossier load summary by group {group_id}",
    )
    summary: JsonDict | None = summary_rows[0] if summary_rows else None
    if summary is None and event_ids:
        legacy_rows = _fetch_rows(
            "event_summary",
            select=SUMMARY_SELECT_COLUMNS,
            configure=lambda query: query.eq("event_id", event_ids[0]).limit(1),
            operation=f"event dossier load legacy summary for {event_ids[0]}",
        )
        summary = legacy_rows[0] if legacy_rows else None

    p7_rows = (
        _fetch_rows(
            "disaster_events",
            select=P7_SELECT_COLUMNS,
            configure=lambda query: query.in_("id", event_ids),
            operation=f"event dossier load p7 rows for {group_id}",
        )
        if event_ids
        else []
    )
    p7_by_event_id = {
        str(row.get("id")): row
        for row in p7_rows
        if row.get("id")
    }
    legacy_p7_members = []
    for event_id in event_ids:
        row = p7_by_event_id.get(event_id) or {}
        properties = _to_record(row.get("properties"))
        identifiers = _to_record(properties.get("identifiers"))
        identifier_evidence = _to_record(properties.get("identifier_evidence"))
        legacy_p7_members.append(
            {
                "event_id": event_id,
                "event_name": row.get("name"),
                "event_type": row.get("event_type"),
                "identifier_enriched": bool(properties.get("identifier_enriched")),
                "identifiers": identifiers,
                "identifier_evidence": identifier_evidence,
                "identifier_count": len(identifiers),
            }
        )

    linkages = (
        _fetch_rows(
            "event_group_linkage",
            select=GROUP_LINKAGE_SELECT_COLUMNS,
            configure=lambda query: query.eq("event_group_id", group_id),
            operation=f"event dossier load group linkages for {group_id}",
        )
    )
    linkages.sort(
        key=lambda item: (
            str(item.get("data_source") or ""),
            str(item.get("source_event_id") or ""),
            str(item.get("created_at") or ""),
        )
    )

    group_attributes = _fetch_rows(
        "event_group_attribute",
        select=GROUP_ATTRIBUTE_SELECT_COLUMNS,
        configure=lambda query: query.eq("event_group_id", group_id),
        operation=f"event dossier load group attributes for {group_id}",
    )
    group_attributes.sort(
        key=lambda item: (
            str(item.get("attribute_name") or ""),
            str(item.get("source_type") or ""),
            str(item.get("created_at") or ""),
        )
    )

    group_segment_rows = _fetch_rows(
        "v_event_group_segments_current",
        select="segment_id",
        configure=lambda query: query.eq("group_id", group_id).limit(5000),
        operation=f"event dossier load group segments for {group_id}",
    )
    segment_ids = [
        int(row["segment_id"])
        for row in group_segment_rows
        if row.get("segment_id") is not None
    ]
    segments_truncated = len(segment_ids) > segment_limit
    segment_ids_for_query = segment_ids[:segment_limit]

    segments = (
        _fetch_rows(
            "news_segment",
            select=SEGMENT_SELECT_COLUMNS,
            configure=lambda query: query.in_("id", segment_ids_for_query),
            operation=f"event dossier load segment rows for {group_id}",
        )
        if segment_ids_for_query
        else []
    )
    segments.sort(key=lambda item: str(item.get("news_pub_date") or ""), reverse=True)

    article_ids = _ordered_unique(
        [str(row.get("news_id") or "") for row in segments if row.get("news_id")]
    )
    articles_truncated = len(article_ids) > article_limit
    article_ids_for_query = article_ids[:article_limit]
    articles = (
        _fetch_rows(
            "raw_news",
            select=ARTICLE_SELECT_COLUMNS,
            configure=lambda query: query.in_("uri", article_ids_for_query),
            operation=f"event dossier load raw_news rows for {group_id}",
        )
        if article_ids_for_query
        else []
    )

    return {
        "event": {
            "id": group["group_id"],
            "event_type": group.get("event_type"),
            "name": group.get("name"),
            "start_time": group.get("start_time"),
            "end_time": group.get("end_time"),
            "centroid_lat": group.get("centroid_lat"),
            "centroid_lon": group.get("centroid_lon"),
            "member_count": group.get("member_count"),
            "is_merged": group.get("is_merged"),
            "segment_count": group.get("segment_count"),
            "event_ids": event_ids,
            "created_at": group.get("created_at"),
            "updated_at": group.get("updated_at"),
        },
        "summary": summary,
        "linkages": linkages,
        "group_attributes": group_attributes,
        "legacy_p7_members": legacy_p7_members,
        "segments": segments,
        "articles": articles,
        "truncated": {
            "segments": segments_truncated,
            "articles": articles_truncated,
        },
    }


__all__ = [
    "get_emdat_row_by_source_event_id",
    "load_event_group_dossier",
    "search_event_candidates",
]
