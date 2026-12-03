"""
hazard_db_supabase.py — Concrete DisasterDatabase backed by the project's Supabase.

PRIMARY source is OUR OWN read model — `v_event_group_current` (precise, news-derived
`event_type`) joined with `event_group_attribute` (impacts our LLM pipeline extracted:
total_deaths, total_affected, total_damage_000_usd, magnitude, and hazard-specific
ones like area_burned_ha). Impact KPIs require traceable subject and unit evidence.
EM-DAT is a whole-cohort FALLBACK when we have no own events of that type.

Using our own `event_type` also fixes a conflation bug: EM-DAT's `disaster_type ilike
'%fire%'` mixes "Fire (Miscellaneous)" / "Fire (Industrial)" (building fires) into
wildfire. Our `event_type='Wildfire'` is exact; the EM-DAT fallback pattern is now
`%wildfire%` (real wildfires only).

All reads go through disaster_db.db.sql_query.execute_readonly_sql (read-only,
single-statement guard); needs SUPABASE_READONLY_DATABASE_URL. make_db() returns None
when it's unset so callers fall back to placeholder output.
"""

from __future__ import annotations

import os
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Optional

sys.path.insert(0, os.path.dirname(__file__))
from hazard_config import BRAZIL_REGIONS  # noqa: E402
from hazard_utils import DisasterDatabase  # noqa: E402
from report_impacts import METRICS, assess_impact, impact_quality, same_metric  # noqa: E402


def _bootstrap_repo() -> None:
    src_dir = Path(__file__).resolve().parents[3] / "runtime" / "src"
    if not (src_dir / "disaster_db").is_dir():
        raise RuntimeError("Missing packaged runtime/src/disaster_db; install skills and runtime together")
    if str(src_dir) not in sys.path:
        sys.path.insert(0, str(src_dir))


# ── Hazard ↔ vocabulary ──────────────────────────────────────────────────
# OUR event_type values (v_event_group_current) — the primary, precise source.
HAZARD_TO_EVENT_TYPES: dict[str, list[str]] = {
    "flood": ["Flood"],
    "drought": ["Drought"],
    "wildfire": ["Wildfire"],
    "gale": ["Gale"],
    "storm": ["Tropical_cyclone"],
}

# EM-DAT disaster_type ilike patterns — FALLBACK only. `%wildfire%` matches the real
# Wildfire type (Forest fire / Land fire / Wildfire General), NOT "Fire
# (Miscellaneous)" or "Fire (Industrial)".
HAZARD_TO_EMDAT_PATTERNS: dict[str, list[str]] = {
    "flood": ["%flood%"],
    "drought": ["%drought%"],
    "wildfire": ["%wildfire%"],
    "gale": ["%gale%"],
    "storm": ["%storm%"],
}

# event_group_attribute names we read for impacts/severity.
_NUMERIC_ATTRS = {
    "total_deaths", "total_affected", "no_affected", "total_damage_000_usd",
    "magnitude", "area_burned_ha", "no_injured", "structures_destroyed",
    "peak_water_level_m",
}
_TEXT_ATTRS = {"location", "country", "fire_cause", "flood_type", "vegetation_type"}
_IMPACT_ATTRS = sorted(_NUMERIC_ATTRS | _TEXT_ATTRS)

BRAZIL_COUNTRY_PATTERN = "%brazil%"
MIN_GEO_ROWS = 5
GROUPS_LIMIT = 5000
# Cap fed to the (bounded) LLM de-duplicator — enough to cover the impactful tail.
DEDUP_CANDIDATE_LIMIT = 40


def region_bbox(region: str) -> tuple[float, float, float, float]:
    if region not in BRAZIL_REGIONS:
        raise ValueError(f"Unknown region '{region}'. Known: {sorted(BRAZIL_REGIONS)}")
    lat_slice, lon_slice = BRAZIL_REGIONS[region]
    return (float(lat_slice.start), float(lat_slice.stop),
            float(lon_slice.start), float(lon_slice.stop))


def _severity_from_deaths(deaths: Optional[float]) -> str:
    if deaths is None:
        return "Unknown"
    d = float(deaths)
    if d >= 100:
        return "High"
    if d >= 10:
        return "Medium"
    return "Low"


_SEVERITY_RANK = {"Low": 1, "Medium": 2, "High": 3}


def _parse_num(value: Any) -> Optional[float]:
    """event_group_attribute.value is jsonb: number | "16" | {"min":16,"max":18}."""
    if value is None:
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, dict):
        for k in ("max", "value", "mean", "total", "min"):
            if k in value:
                return _parse_num(value[k])
        return None
    if isinstance(value, str):
        m = re.search(r"-?\d[\d,]*\.?\d*", value)
        if m:
            try:
                return float(m.group(0).replace(",", ""))
            except ValueError:
                return None
    return None


def _parse_text(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, str):
        return value.strip() or None
    return str(value)


def _chunks(seq, n):
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


class SupabaseDisasterDatabase(DisasterDatabase):
    """Own-data-first DisasterDatabase over the live Supabase read model."""

    def __init__(self) -> None:
        _bootstrap_repo()
        from disaster_db.db.sql_query import execute_readonly_sql

        self._execute = execute_readonly_sql

    # ── PRIMARY: our event groups + attributes ───────────────────────────
    def _fetch_own(self, region: str, hazard_type: str) -> list[dict[str, Any]]:
        types = HAZARD_TO_EVENT_TYPES.get(hazard_type)
        if not types:
            raise ValueError(f"Unknown hazard '{hazard_type}'.")
        lat_min, lat_max, lon_min, lon_max = region_bbox(region)

        groups = self._execute(
            """
            select group_id, name, start_time,
                   extract(year  from start_time)::int as yr,
                   extract(month from start_time)::int as mo
            from v_event_group_current
            where event_type = any(%(t)s) and member_count > 0 and start_time is not null
              and centroid_lat between %(a)s and %(b)s
              and centroid_lon between %(c)s and %(d)s
            order by start_time desc
            """,
            {"t": types, "a": lat_min, "b": lat_max, "c": lon_min, "d": lon_max},
            max_rows=GROUPS_LIMIT,
        ).get("rows", [])

        ids = [r["group_id"] for r in groups]
        attrs_by_group: dict[str, dict[str, Any]] = defaultdict(dict)
        for chunk in _chunks(ids, 800):
            rows = self._execute(
                """
                select event_group_id, attribute_name, value, unit, source_type, source_detail
                from event_group_attribute
                where event_group_id = any(%(ids)s) and attribute_name = any(%(attrs)s)
                """,
                {"ids": chunk, "attrs": _IMPACT_ATTRS},
                max_rows=GROUPS_LIMIT,
            ).get("rows", [])
            for a in rows:
                self._accumulate(attrs_by_group[a["event_group_id"]], a["attribute_name"], a["value"], a)

        unique_groups = {r["group_id"]: r for r in groups}
        return [self._own_event(r, attrs_by_group.get(r["group_id"], {})) for r in unique_groups.values()]

    @staticmethod
    def _accumulate(dest: dict[str, Any], name: str, value: Any, record=None) -> None:
        if name in METRICS:
            evidence = assess_impact(record or {"attribute_name": name, "value": value})
            dest.setdefault("impact_evidence", []).append(evidence)
            if evidence["eligible_for_kpi"]:
                n = evidence["value"]
                dest[name] = max(dest[name], n) if name in dest else n
        elif name in _NUMERIC_ATTRS:
            n = _parse_num(value)
            if n is not None:
                dest[name] = max(dest[name], n) if name in dest else n  # best (max) estimate
        elif name in _TEXT_ATTRS and name not in dest:
            t = _parse_text(value)
            if t:
                dest[name] = t

    @staticmethod
    def _own_event(row: dict[str, Any], attrs: dict[str, Any]) -> dict[str, Any]:
        deaths = attrs.get("total_deaths")
        affected = attrs.get("total_affected")
        if affected is None:
            affected = attrs.get("no_affected")
        damage_k = attrs.get("total_damage_000_usd")
        return {
            "year": row.get("yr"),
            "month": row.get("mo"),
            "severity": _severity_from_deaths(deaths),
            "deaths": int(deaths) if deaths is not None else None,
            "total_affected": int(affected) if affected is not None else None,
            "economic_loss_usd": float(damage_k) * 1000 if damage_k is not None else None,
            "magnitude": attrs.get("magnitude"),
            "area_burned_ha": attrs.get("area_burned_ha"),
            "description": row.get("name"),
            "location": attrs.get("location") or attrs.get("country"),
            "group_id": row.get("group_id"),
            "source": "own",
            "impact_evidence": attrs.get("impact_evidence", []),
            "impact_quality": impact_quality(attrs.get("impact_evidence", [])),
        }

    # ── FALLBACK: EM-DAT ─────────────────────────────────────────────────
    _EMDAT_COLS = (
        "source_event_id, start_year as year, start_month as month, total_deaths as deaths, "
        "total_affected as affected, total_damage_000_usd as damage_k, "
        "magnitude, event_name, location, country"
    )

    def _fetch_emdat(self, region: str, hazard_type: str) -> tuple[list[dict[str, Any]], str]:
        patterns = HAZARD_TO_EMDAT_PATTERNS.get(hazard_type)
        if not patterns:
            raise ValueError(f"Unknown hazard '{hazard_type}'.")
        type_clause = " or ".join(f"disaster_type ilike %(t{i})s" for i in range(len(patterns)))
        tp = {f"t{i}": p for i, p in enumerate(patterns)}
        lat_min, lat_max, lon_min, lon_max = region_bbox(region)

        box = self._execute(
            f"""select {self._EMDAT_COLS} from emdat
                where ({type_clause})
                  and latitude is not null and longitude is not null
                  and latitude between %(a)s and %(b)s and longitude between %(c)s and %(d)s
                order by total_deaths desc nulls last""",
            {**tp, "a": lat_min, "b": lat_max, "c": lon_min, "d": lon_max}, max_rows=GROUPS_LIMIT,
        )
        if box.get("row_count", 0) >= MIN_GEO_ROWS:
            return [self._emdat_event(r) for r in box["rows"]], "emdat:sub-region"

        country = self._execute(
            f"""select {self._EMDAT_COLS} from emdat
                where ({type_clause}) and country ilike %(country)s
                order by total_deaths desc nulls last""",
            {**tp, "country": BRAZIL_COUNTRY_PATTERN}, max_rows=GROUPS_LIMIT,
        )
        return [self._emdat_event(r) for r in country.get("rows", [])], "emdat:country"

    @staticmethod
    def _emdat_event(row: dict[str, Any]) -> dict[str, Any]:
        evidence = [assess_impact({
            "attribute_name": metric, "value": row.get(field), "unit": unit,
            "source_type": "external_linkage", "source_detail": {
                "data_source": "EM-DAT", "source_event_id": row.get("source_event_id"),
                "source_field": metric, "subject": subject,
            },
        }) for field, metric, subject, unit in (
            ("deaths", "total_deaths", "humans", "people"),
            ("affected", "total_affected", "humans", "people"),
            ("damage_k", "total_damage_000_usd", "economic_loss", "thousand_usd"),
        ) if row.get(field) is not None]
        eligible = {e["metric"]: e["value"] for e in evidence if e["eligible_for_kpi"]}
        deaths = eligible.get("total_deaths")
        damage_k = eligible.get("total_damage_000_usd")
        affected = eligible.get("total_affected")
        return {
            "year": row.get("year"), "month": row.get("month"),
            "severity": _severity_from_deaths(deaths),
            "deaths": int(deaths) if deaths is not None else None,
            "total_affected": int(affected) if affected is not None else None,
            "economic_loss_usd": float(damage_k) * 1000 if damage_k is not None else None,
            "magnitude": row.get("magnitude"), "area_burned_ha": None,
            "description": row.get("event_name") or row.get("location"),
            "location": row.get("location") or row.get("country"),
            "source": "emdat", "source_event_id": row.get("source_event_id"),
            "impact_evidence": evidence, "impact_quality": impact_quality(evidence),
        }

    # ── Event set: own first, EM-DAT only when we have no own events ──────
    def _event_set(self, region: str, hazard_type: str) -> tuple[list[dict[str, Any]], str]:
        own = self._fetch_own(region, hazard_type)
        if own:
            return own, "event_group (own)"
        emdat, scope = self._fetch_emdat(region, hazard_type)
        return emdat, f"emdat fallback ({scope})"

    @staticmethod
    def _rank_key(e: dict[str, Any]) -> tuple:
        return (
            e["deaths"] if e["deaths"] is not None else -1,
            e["total_affected"] if e["total_affected"] is not None else -1,
            e["economic_loss_usd"] if e["economic_loss_usd"] is not None else -1,
            float(e["area_burned_ha"]) if e.get("area_burned_ha") is not None else -1,
            float(e["magnitude"]) if e.get("magnitude") is not None else -1,
        )

    # ── Public API ───────────────────────────────────────────────────────
    def query_historical_events(self, region, hazard_type, months=None, min_severity=None):
        events, _src = self._event_set(region, hazard_type)
        if months:
            wanted = {int(m) for m in months}
            events = [e for e in events if e["month"] is None or e["month"] in wanted]
        if min_severity:
            floor = _SEVERITY_RANK.get(min_severity, 0)
            events = [e for e in events
                      if e["severity"] == "Unknown" or _SEVERITY_RANK.get(e["severity"], 0) >= floor]
        events.sort(key=self._rank_key, reverse=True)
        return events

    def find_analog_events(self, region, hazard_type, anomaly_fingerprint, top_n=2, deduper=None):
        # "Analog" = most significant historical events of the same hazard/region,
        # ranked by recorded impact (deaths → affected → loss → area_burned →
        # magnitude). similarity_score is an impact proxy, not a climate match.
        #
        # `deduper` (optional): an LLM clustering callable (see dedup.make_deduper).
        # We feed it the top candidates, it returns clusters of indices for events
        # that are the same real-world disaster, and we collapse each cluster to one
        # representative (impacts merged by MAX — the model never supplies numbers).
        events, src = self._event_set(region, hazard_type)
        if not events:
            return []
        candidates = sorted(events, key=self._rank_key, reverse=True)[:DEDUP_CANDIDATE_LIMIT]
        candidates, dedup_note = self._dedup_candidates(candidates, hazard_type, region, deduper)
        if dedup_note:
            src += " + llm-dedup"

        peak = max((self._primary_metric(e) for e in candidates), default=0) or 1
        out = []
        for e in candidates[: max(1, min(int(top_n), 5))]:
            out.append({
                **e,
                "similarity_score": round(self._primary_metric(e) / peak, 3),
                "_match_basis": f"impact_proxy from {src} (no stored climate fingerprint)",
                "_query_fingerprint": anomaly_fingerprint,
            })
        if dedup_note and out:
            out[0]["_dedup"] = dedup_note
        return out

    def _collapse(self, events, clusters):
        """Collapse index-clusters into one representative each: base = the most
        impactful member; impact fields merged by max across members (so cumulative
        re-reports of one disaster don't sum)."""
        reps = []
        for grp in clusters:
            members = [events[i] for i in grp if 0 <= i < len(events)]
            if not members:
                continue
            rep = dict(max(members, key=self._rank_key))
            for key in ("deaths", "total_affected", "economic_loss_usd", "area_burned_ha", "magnitude"):
                vals = [m.get(key) for m in members if m.get(key) is not None]
                if vals:
                    rep[key] = max(vals)
            rep["impact_evidence"] = [ev for member in members for ev in member.get("impact_evidence", [])]
            rep["severity"] = _severity_from_deaths(rep.get("deaths"))
            if len(members) > 1:
                rep["_cluster_size"] = len(members)
            reps.append(rep)
        return reps

    def _dedup_candidates(self, candidates, hazard_type, region, deduper):
        """LLM-cluster `candidates` and collapse duplicates into distinct disasters.
        Returns (events, note); on no deduper / failure returns the input unchanged
        and note=None. Shared by find_analog_events and get_region_statistics."""
        if deduper is None or len(candidates) <= 1:
            return candidates, None
        try:
            clusters = deduper(candidates, hazard=hazard_type, region=region)
            collapsed = self._collapse(candidates, clusters)
            collapsed.sort(key=self._rank_key, reverse=True)
            note = {
                "method": "llm",
                "raw_candidates": len(candidates),
                "distinct_disasters": len(collapsed),
                "clusters_merged": sum(1 for g in clusters if len(g) > 1),
            }
            return collapsed, note
        except Exception:  # noqa: BLE001 — never let dedup break the result
            return candidates, None

    @staticmethod
    def _slim(e):
        """Compact view of an event for the worst-distinct list in stats."""
        return {
            "year": e.get("year"), "month": e.get("month"), "severity": e.get("severity"),
            "deaths": e.get("deaths"), "total_affected": e.get("total_affected"),
            "economic_loss_usd": e.get("economic_loss_usd"), "area_burned_ha": e.get("area_burned_ha"),
            "description": e.get("description"), "location": e.get("location"),
            "group_id": e.get("group_id"), "source_event_id": e.get("source_event_id"),
            "impact_evidence": e.get("impact_evidence", []),
            **({"_cluster_size": e["_cluster_size"]} if e.get("_cluster_size") else {}),
        }

    @staticmethod
    def _primary_metric(e: dict[str, Any]) -> float:
        for key in ("deaths", "total_affected", "area_burned_ha", "economic_loss_usd"):
            v = e.get(key)
            if v is not None:
                return float(v)
        return 0.0

    def get_region_statistics(self, region, hazard_type, deduper=None):
        events = self._fetch_own(region, hazard_type)  # counts/season/trend ALWAYS from own
        total = len(events)
        if total == 0:
            # No own events of this type/region → whole-stats EM-DAT fallback.
            return self._emdat_statistics(region, hazard_type)

        years = [e["year"] for e in events if e["year"] is not None]
        min_y, max_y = (min(years), max(years)) if years else (None, None)
        span = (max_y - min_y + 1) if (min_y and max_y) else 1
        seasonal = Counter(e["month"] for e in events if e["month"] is not None)
        severity = Counter(e["severity"] for e in events)
        per_year: dict[int, int] = defaultdict(int)
        for e in events:
            if e["year"] is not None:
                per_year[e["year"]] += 1
        affected_places = Counter(e["location"] for e in events
                                  if e["location"] and str(e["location"]).strip())

        # Impact totals: evidence-supported attributes from the same event set.
        metadata = self._impact_metadata(events)
        contributions = metadata["impact_contributions"]
        own_deaths = [c["evidence"]["value"] for c in contributions["total_deaths"]]
        own_loss = [c["evidence"]["value"] * 1000 for c in contributions["total_economic_loss_usd"]]
        own_aff = [c["evidence"]["value"] for c in contributions["total_affected"]]
        own_burn = [e["area_burned_ha"] for e in events if e.get("area_burned_ha") is not None]

        # Totals use the same event cohort as the denominator. Never fill an own
        # cohort's unknown impacts with unrelated country-wide EM-DAT totals.
        impact_src = {}
        for source_key, field in (("deaths", "total_deaths"), ("economic_loss", "total_economic_loss_usd"), ("affected", "total_affected")):
            entries = contributions[field]
            if entries:
                has_emdat = any(str(c["evidence"].get("source_detail", {}).get("data_source", "")).lower() in {"em-dat", "emdat"} for c in entries)
                impact_src[source_key] = "emdat (linked event_group cohort)" if has_emdat else "own"
        deaths_total, deaths_n = (sum(own_deaths) if own_deaths else None), len(own_deaths)
        loss_total, loss_n = (sum(own_loss) if own_loss else None), len(own_loss)
        aff_total = sum(own_aff) if own_aff else None

        stats = {
            "total_events": total,
            "annual_frequency": round(total / span, 2),
            "seasonal_distribution": {str(m): c for m, c in sorted(seasonal.items())},
            "severity_breakdown": dict(severity),
            "total_deaths": int(deaths_total) if deaths_total is not None else None,
            "avg_deaths_per_event": round(deaths_total / deaths_n, 1) if deaths_n else None,
            "total_economic_loss_usd": float(loss_total) if loss_total is not None else None,
            "avg_loss_per_event_usd": round(loss_total / loss_n, 0) if loss_n else None,
            "total_affected": int(aff_total) if aff_total is not None else None,
            "total_area_burned_ha": int(sum(own_burn)) if own_burn else None,
            "trend": self._trend(per_year, min_y, max_y),
            "most_affected_states": [{"name": n, "events": c} for n, c in affected_places.most_common(5)],
            "year_range": [min_y, max_y] if min_y else None,
            "events_with_impact_data": sum(any(e.get(k) is not None for k in ("deaths", "total_affected", "economic_loss_usd")) for e in events),
            "_source": "event_group (own)",
            "_impact_source": impact_src,
        }

        stats.update(metadata)

        # Optional LLM second pass: collapse the impactful tail into DISTINCT
        # disasters (de-duped), giving a "worst N distinct events" headline that
        # the raw totals — which can double-count overlapping reports — can't.
        if deduper is not None:
            cand = sorted(events, key=self._rank_key, reverse=True)[:DEDUP_CANDIDATE_LIMIT]
            distinct, note = self._dedup_candidates(cand, hazard_type, region, deduper)
            if note:
                stats["worst_distinct_disasters"] = [self._slim(e) for e in distinct[:5]]
                stats["distinct_disaster_count"] = note["distinct_disasters"]
                stats["_dedup"] = note
        return stats

    # ── EM-DAT aggregate helpers (fallback) ──────────────────────────────
    def _emdat_totals(self, region: str, hazard_type: str) -> dict[str, Any]:
        events, scope = self._fetch_emdat(region, hazard_type)
        deaths = [e["deaths"] for e in events if e["deaths"] is not None]
        loss = [e["economic_loss_usd"] for e in events if e["economic_loss_usd"] is not None]
        aff = [e["total_affected"] for e in events if e["total_affected"] is not None]
        return {
            "scope": scope,
            "deaths": sum(deaths) if deaths else None, "deaths_n": len(deaths),
            "economic_loss": sum(loss) if loss else None, "economic_loss_n": len(loss),
            "affected": sum(aff) if aff else None, "affected_n": len(aff),
        }

    def _emdat_statistics(self, region: str, hazard_type: str) -> dict[str, Any]:
        events, scope = self._fetch_emdat(region, hazard_type)
        total = len(events)
        if total == 0:
            return {"total_events": 0, "annual_frequency": 0.0, "seasonal_distribution": {},
                    "severity_breakdown": {}, "total_deaths": None, "avg_deaths_per_event": None,
                    "total_economic_loss_usd": None, "avg_loss_per_event_usd": None, "total_affected": None,
                    "trend": "no recorded events", "most_affected_states": [], "year_range": None,
                    "events_with_impact_data": 0, "_source": f"emdat fallback ({scope})"}
        years = [e["year"] for e in events if e["year"] is not None]
        min_y, max_y = (min(years), max(years)) if years else (None, None)
        span = (max_y - min_y + 1) if (min_y and max_y) else 1
        seasonal = Counter(e["month"] for e in events if e["month"] is not None)
        severity = Counter(e["severity"] for e in events)
        per_year: dict[int, int] = defaultdict(int)
        for e in events:
            if e["year"] is not None:
                per_year[e["year"]] += 1
        deaths = [e["deaths"] for e in events if e["deaths"] is not None]
        loss = [e["economic_loss_usd"] for e in events if e["economic_loss_usd"] is not None]
        aff = [e["total_affected"] for e in events if e["total_affected"] is not None]
        places = Counter(e["location"] for e in events if e["location"])
        return {
            "total_events": total, "annual_frequency": round(total / span, 2),
            "seasonal_distribution": {str(m): c for m, c in sorted(seasonal.items())},
            "severity_breakdown": dict(severity),
            "total_deaths": int(sum(deaths)) if deaths else None,
            "avg_deaths_per_event": round(sum(deaths) / len(deaths), 1) if deaths else None,
            "total_economic_loss_usd": float(sum(loss)) if loss else None,
            "avg_loss_per_event_usd": round(sum(loss) / len(loss), 0) if loss else None,
            "total_affected": int(sum(aff)) if aff else None,
            "trend": self._trend(per_year, min_y, max_y),
            "most_affected_states": [{"name": n, "events": c} for n, c in places.most_common(5)],
            "year_range": [min_y, max_y] if min_y else None,
            "events_with_impact_data": len(deaths),
            "_source": f"emdat fallback ({scope})",
            **self._impact_metadata(events),
        }

    @staticmethod
    def _impact_metadata(events):
        evidence = [ev for e in events for ev in e.get("impact_evidence", [])]
        contributions = {}
        for field, metric in (("total_deaths", "total_deaths"), ("total_affected", "total_affected"),
                              ("total_economic_loss_usd", "total_damage_000_usd")):
            unique = {}
            for e in events:
                eligible = [ev for ev in e.get("impact_evidence", []) if same_metric(ev.get("metric"), metric) and ev.get("eligible_for_kpi")]
                if eligible:
                    evidence_item = max(eligible, key=lambda ev: ev["value"])
                    detail = evidence_item.get("source_detail") or {}
                    source_id = detail.get("source_event_id")
                    identity = (f"emdat:{source_id}" if source_id and str(detail.get("data_source", "")).lower() in {"em-dat", "emdat"}
                                else e.get("group_id") or e.get("source_event_id"))
                    contribution = {"event_id": identity, "group_id": e.get("group_id"), "evidence": evidence_item}
                    if identity not in unique or evidence_item["value"] > unique[identity]["evidence"]["value"]:
                        unique[identity] = contribution
            contributions[field] = list(unique.values())
        return {"impact_evidence": evidence, "impact_quality": impact_quality(evidence),
                "impact_contributions": contributions,
                "pending_impact_records": [ev for ev in evidence if not ev.get("eligible_for_kpi")]}

    @staticmethod
    def _trend(per_year, min_y, max_y):
        if not min_y or not max_y or (max_y - min_y) < 3:
            return "insufficient record length"
        mid = (min_y + max_y) / 2
        first = sum(c for y, c in per_year.items() if y <= mid)
        second = sum(c for y, c in per_year.items() if y > mid)
        if first == 0:
            return "increasing" if second > 0 else "stable"
        ratio = second / first
        return "increasing" if ratio >= 1.25 else "decreasing" if ratio <= 0.8 else "stable"


def make_db() -> Optional[SupabaseDisasterDatabase]:
    if not str(os.getenv("SUPABASE_READONLY_DATABASE_URL") or "").strip():
        return None
    try:
        return SupabaseDisasterDatabase()
    except Exception:  # noqa: BLE001
        return None


__all__ = [
    "SupabaseDisasterDatabase",
    "make_db",
    "region_bbox",
    "HAZARD_TO_EVENT_TYPES",
    "HAZARD_TO_EMDAT_PATTERNS",
]
