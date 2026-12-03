"""Evidence gate for historical impact figures used by report KPIs.

LLM-extracted field names are not evidence of the measured subject.  Legacy
numbers are retained for review but cannot become human/currency headline KPIs.
This gate is deliberately conservative: automatic quote interpretation is not
treated as a human review.  Linked EM-DAT fields have an explicit schema; other
sources need reviewed subject/unit metadata and a traceable witness.
"""
from __future__ import annotations

from copy import deepcopy
import math
import re
from typing import Any


METRICS = {
    "total_deaths": ("humans", "people"),
    "total_affected": ("humans", "people"),
    "no_affected": ("humans", "people"),
    "no_injured": ("humans", "people"),
    "total_damage_000_usd": ("economic_loss", "thousand_usd"),
}
EVENT_FIELDS = {"deaths": "total_deaths", "total_affected": "total_affected", "economic_loss_usd": "total_damage_000_usd"}
SUMMARY_FIELDS = {"total_deaths": "total_deaths", "total_affected": "total_affected", "total_economic_loss_usd": "total_damage_000_usd"}


def same_metric(left, right):
    return left == right or {left, right} == {"total_affected", "no_affected"}


def exact_nonnegative_number(value: Any) -> float | None:
    """Only exact finite values; ranges and prose require explicit review."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, dict):
        if "value" in value:
            return exact_nonnegative_number(value["value"])
        return None
    if isinstance(value, str):
        value = value.strip()
        if not re.fullmatch(r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?", value):
            return None
        value = value.replace(",", "")
    try:
        number = float(value)
    except (ValueError, TypeError, OverflowError):
        return None
    return number if math.isfinite(number) and number >= 0 else None


def assess_impact(record: dict[str, Any]) -> dict[str, Any]:
    """Normalize one attribute without silently upgrading extraction to fact."""
    metric = record.get("attribute_name", "")
    detail = record.get("source_detail") or {}
    detail = detail if isinstance(detail, dict) else {}
    expected_subject, expected_unit = METRICS[metric]
    raw = record.get("value")
    value = exact_nonnegative_number(raw)
    subject = str(detail.get("subject") or (raw.get("subject") if isinstance(raw, dict) else "") or "unknown").lower()
    unit = str(record.get("unit") or detail.get("unit") or "unknown").lower()
    source_type = record.get("source_type") or "legacy"
    source_name = str(detail.get("data_source") or "").lower()
    source_field = detail.get("source_field")
    linked_emdat = (source_type == "external_linkage" and source_name in {"em-dat", "emdat"}
                    and bool(detail.get("source_event_id")) and source_field == metric)
    witnesses = detail.get("witness") or []
    witness_text = " ".join(str(w.get("quote", "")) for w in witnesses if isinstance(w, dict))
    # Nonhuman wording can exclude a number, but cannot promote other numbers
    # to human mortality. The raw witness remains available for manual review.
    subject_text = f"{detail.get('note', '')} {witness_text}"
    if expected_subject == "humans" and re.search(r"\b(animals?|wildlife|vertebrates?|livestock|cubs?|oncilla)\b", subject_text, re.I):
        subject = "animals"
    traceable = bool(detail.get("source_uri") or detail.get("source_url") or any(
        isinstance(w, dict) and w.get("quote") and (w.get("segment_id") is not None or w.get("url")) for w in witnesses
    ))
    review = str(detail.get("verification") or detail.get("verification_status") or "").lower()
    reviewed = review in {"verified", "human_verified", "reviewed"} and bool(detail.get("reviewed_by"))
    verification, reason = "pending_review", "Subject, unit and source require review."
    if value is None or (expected_unit == "people" and value != int(value)):
        verification, reason = "invalid_value", "An exact nonnegative value in the declared unit is required."
    elif subject in {"animal", "animals", "wildlife", "livestock", "nonhuman"}:
        verification, reason = "excluded_nonhuman", "This count describes nonhuman subjects."
    elif linked_emdat and unit == expected_unit:
        subject = expected_subject
        verification, reason = "supported", "Traceable EM-DAT field with explicit subject and unit schema."
    elif reviewed and traceable and subject == expected_subject and unit == expected_unit:
        verification, reason = "supported", "Reviewed subject and unit with traceable source evidence."
    elif unit not in {expected_unit, "unknown"}:
        verification, reason = "unit_mismatch", "The source unit does not match the report metric."
    return {
        "metric": metric, "raw_value": deepcopy(raw), "value": value,
        "subject": subject, "unit": unit, "source_type": source_type,
        "source_detail": deepcopy(detail), "verification": verification,
        "eligible_for_kpi": verification == "supported", "reason": reason,
    }


def impact_quality(evidence: list[dict[str, Any]]) -> dict[str, int]:
    return {
        "records": len(evidence),
        "eligible_records": sum(e.get("eligible_for_kpi") is True for e in evidence),
        "pending_records": sum(e.get("verification") == "pending_review" for e in evidence),
        "excluded_records": sum(not e.get("eligible_for_kpi") and e.get("verification") != "pending_review" for e in evidence),
    }


def sanitize_report_inputs(history_results, analog_results):
    """Gate cached JSON too. Returns copies plus quality metadata for the PDF.

    Reports generated before this gate have no per-field evidence and therefore
    cannot attest their impact totals. Event counts and scientific fields remain
    intact. Re-querying historical records upgrades these inputs when justified.
    """
    history, analogs = deepcopy(history_results), deepcopy(analog_results)
    all_evidence = []

    def clean(item, mapping, aggregate=False):
        contributor_counts = {}
        evidence = item.get("impact_evidence") or []
        evidence = [e for e in evidence if isinstance(e, dict)]
        # Never trust a caller-supplied eligible flag; reconstruct from provenance.
        verified = [assess_impact({"attribute_name": e["metric"], "value": e.get("raw_value", e.get("value")),
                                  "unit": e.get("unit"), "source_type": e.get("source_type"),
                                  "source_detail": e.get("source_detail")})
                    for e in evidence if e.get("metric") in METRICS]
        for field, metric in mapping.items():
            if item.get(field) is None:
                continue
            supporting = [e for e in verified if same_metric(e["metric"], metric) and e["eligible_for_kpi"]]
            # Aggregate provenance is generated by the DB adapter after grouping
            # unique event IDs. Recompute the value from those contributions.
            if aggregate:
                contributions = item.get("impact_contributions", {}).get(field, [])
                unique = {}
                for c in contributions:
                    ev = c.get("evidence") or {}
                    if not same_metric(ev.get("metric"), metric) or not c.get("event_id"):
                        continue
                    check = assess_impact({"attribute_name": ev["metric"], "value": ev.get("raw_value", ev.get("value")),
                                           "unit": ev.get("unit"), "source_type": ev.get("source_type"), "source_detail": ev.get("source_detail")})
                    if check["eligible_for_kpi"]:
                        unique[c["event_id"]] = max(unique.get(c["event_id"], 0), check["value"])
                value = sum(unique.values()) if unique else None
                contributor_counts[field] = len(unique)
            else:
                value = max((e["value"] for e in supporting), default=None)
            if value is None:
                pending = {"metric": metric, "raw_value": item[field], "value": None,
                           "subject": "unknown", "unit": "unknown", "source_type": "legacy",
                           "source_detail": {}, "verification": "pending_review", "eligible_for_kpi": False,
                           "reason": "Cached impact has no verifiable per-event provenance."}
                if not any(e["metric"] == metric for e in verified):
                    verified.append(pending)
            item[field] = value * 1000 if value is not None and metric == "total_damage_000_usd" else value
        item["impact_evidence"] = verified
        item["impact_quality"] = impact_quality(verified)
        all_evidence.extend(verified)
        if aggregate:
            for average, total in (("avg_deaths_per_event", "total_deaths"), ("avg_loss_per_event_usd", "total_economic_loss_usd")):
                count = contributor_counts.get(total, 0)
                item[average] = round(item[total] / count, 1) if count and item.get(total) is not None else None
        elif "severity" in item:
            deaths = item.get("deaths")
            item["severity"] = ("Unknown" if deaths is None else
                                "High" if deaths >= 100 else "Medium" if deaths >= 10 else "Low")
        for event in item.get("worst_distinct_disasters", []):
            clean(event, EVENT_FIELDS)

    for result in history or []:
        data = result.get("data") or {}
        clean(data.get("standard_queries", {}), SUMMARY_FIELDS, aggregate=True)
        for event in data.get("_events_raw", []):
            clean(event, EVENT_FIELDS)
    for result in analogs or []:
        for event in (result.get("data") or {}).get("analogs", []):
            clean(event, EVENT_FIELDS)
    return history, analogs, impact_quality(all_evidence)
