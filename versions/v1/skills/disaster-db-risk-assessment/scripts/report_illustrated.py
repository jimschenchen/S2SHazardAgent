"""Four-hazard editorial report. Images illustrate; tables retain the evidence.

Rendering is deterministic and has no network access. Quantitative fields and
geography are always drawn from structured inputs, never from generated images.
"""
from __future__ import annotations

import base64
import html
import json
from pathlib import Path

from hazard_config import BRAZIL_REGIONS

HAZARDS = ("flood", "drought", "wildfire", "extreme_wind")
LABELS = {"flood": "Flood", "drought": "Drought",
          "wildfire": "Wildfire", "extreme_wind": "Extreme wind"}
COLORS = {"flood": "#087C9A", "drought": "#AD7930", "wildfire": "#BB553C", "extreme_wind": "#635D9D"}
STATUS = {"detected": "Signal detected", "below_threshold": "Below threshold",
          "insufficient_data": "Insufficient data", "excluded_by_scope": "Outside scope"}
PROCESSES = {
    "flood": ("Rainfall", "Catchment response", "River rise", "Flood exposure"),
    "drought": ("Rainfall deficit", "Water balance", "Drying landscape", "Water stress"),
    "wildfire": ("Heat & low rainfall", "Fuel drying", "Ignition potential", "Fire spread"),
    "extreme_wind": ("Atmospheric flow", "Surface winds", "Local exposure", "Structural stress"),
}
BOUNDARIES = {
    "flood": "PRECT screens rainfall conditions. Runoff, soil saturation, river levels and inundation require hydrological observations or models.",
    "drought": "The threshold uses 56-day mean rainfall; the reference week is the driest. Soil moisture, reservoir storage and agricultural losses are not inferred from PRECT alone.",
    "wildfire": "Heat and low rainfall indicate fire-weather potential. Fuel moisture, ignition, burned area and fire occurrence are not measured by these inputs.",
    "extreme_wind": "Wind is the speed of daily-mean u/v components, aggregated weekly. It is not gust speed, a wind extreme, or a cyclone forecast.",
}
MONITOR = {
    "flood": "Review rainfall updates, gauges and catchment response.",
    "drought": "Review rainfall persistence, soil moisture and water storage.",
    "wildfire": "Review humidity, fuel conditions and verified fire observations.",
    "extreme_wind": "Review higher-frequency winds, gust observations and local exposure.",
}


def esc(value):
    return html.escape(str(value if value is not None else ""), quote=True)


def category(hazard):
    return "extreme_wind" if hazard in {"gale", "storm"} else hazard


def complete_assessments(signals, supplied=None):
    """Legacy signal-only inputs cannot establish a negative assessment."""
    indexed = {(a["region"], category(a["hazard"])): a for a in supplied or []}
    regions = list(dict.fromkeys([*BRAZIL_REGIONS, *(s["region"] for s in signals), *(a["region"] for a in supplied or [])]))
    result = []
    for region in regions:
        for hazard in HAZARDS:
            matched = [s for s in signals if s["region"] == region and category(s["hazard"]) == hazard]
            item = dict(indexed.get((region, hazard), {}))
            item.update(region=region, hazard=hazard)
            if matched:
                item.update(status="detected", signals=matched)
            if item.get("status") not in STATUS:
                item.update(status="insufficient_data", reason="Complete detector assessment was not supplied.")
            result.append(item)
    return result


def category_status(rows):
    states = {r["status"] for r in rows}
    for state in ("detected", "insufficient_data", "below_threshold", "excluded_by_scope"):
        if state in states:
            return state
    return "insufficient_data"


def status_strip(assessments, lang):
    out = ['<div class="assessment-strip">']
    for hazard in HAZARDS:
        rows = [a for a in assessments if a["hazard"] == hazard]
        status = category_status(rows)
        count = sum(a["status"] == "detected" for a in rows)
        out.append(f'<div style="border-top-color:{COLORS[hazard]}"><b>{LABELS[hazard]}</b><strong>{STATUS[status]}</strong><span>{count} ' + (("region detected" if count == 1 else "regions detected")) + '</span></div>')
    return "".join(out) + '</div>'


def table(headers, rows, cls=""):
    def body(items, group=""):
        return f'<tbody class="{group}">' + ''.join('<tr>' + ''.join(f'<td>{esc(v)}</td>' for v in row) + '</tr>' for row in items) + '</tbody>'
    rows = list(rows)
    result = f'<table class="{cls}"><thead><tr>' + ''.join(f'<th>{esc(v)}</th>' for v in headers) + '</tr></thead>' + body(rows[:3], "opening-rows") + body(rows[3:]) + '</table>'
    return '<div class="short-table">' + result + '</div>' if len(rows) <= 5 else result


def detection_values(signal, lang):
    labels = {"PRECT_mm_day_mean": ("56-day mean rain", "mm/day"), "PRECT_mm_day": ("Rain", "mm/day"), "TREFHT_max_K": ("Tmax", "K"),
              "wind_speed_ms": ("Mean wind", "m/s"), "threshold_mm_day": ("Threshold", "mm/day"),
              "signal_value": ("Signal", ""), "threshold_value": ("Threshold", "")}
    values = []
    for key,value in signal.get("anomaly_values",{}).items():
        label = labels.get(key, (key, ""))
        values.append(f'{label[0]} {value} {label[1]}'.strip())
    return '; '.join(values)


def assessment_reason(row, lang):
    reason = row.get("reason") or "—"
    if row.get("valid_days") is not None:
        reason += (" Valid days: ") + str(row["valid_days"])
    return reason


def _locator(regions, color):
    """Bundled geographic boundaries, with region-box centres as locators."""
    geo = json.loads((Path(__file__).parent / "data/brazil_geography.json").read_text())
    def xy(point):
        return (float(point[0]) + 75) * 4.4 + 10, (7 - float(point[1])) * 4.4 + 6
    paths = []
    for feature in geo["features"]:
        if feature["properties"]["layer"] != "country":
            continue
        geom = feature["geometry"]
        polygons = [geom["coordinates"]] if geom["type"] == "Polygon" else geom["coordinates"]
        for polygon in polygons:
            d = ' '.join(('M' if i == 0 else 'L') + f'{xy(p)[0]:.1f},{xy(p)[1]:.1f}' for i, p in enumerate(polygon[0])) + ' Z'
            paths.append(f'<path d="{d}" fill="#E4EEF0" stroke="#789CA8" stroke-width=".6"/>')
    for region in regions:
        bounds = BRAZIL_REGIONS.get(region)
        if bounds:
            x, y = xy(((bounds[1].start + bounds[1].stop) / 2, (bounds[0].start + bounds[0].stop) / 2))
            paths.append(f'<circle cx="{x}" cy="{y}" r="5" fill="{color}" stroke="white" stroke-width="1.5"/>')
    return '<svg width="190" height="192" viewBox="0 0 205 195" xmlns="http://www.w3.org/2000/svg">' + ''.join(paths) + '</svg>'


def _visual(asset, hazard, lang):
    path = Path(asset["path"]) if asset.get("path") else None
    if path and path.is_file() and asset.get("status") in {"generated", "cached", "reference_preview"}:
        data = path.read_bytes()
        import hashlib
        if hashlib.sha256(data).hexdigest() == asset.get("sha256"):
            mime = "image/jpeg" if data.startswith(b"\xff\xd8") else "image/png"
            return f'<img class="landscape" src="data:{mime};base64,{base64.b64encode(data).decode()}" alt="{LABELS[hazard]} conceptual landscape">'
    # A labelled fallback is intentionally visible; it never impersonates an API success.
    return '<div class="visual-unavailable"><b>' + ("Process schematic") + '</b><p>' + ("Landscape illustration unavailable; assessment results remain available.") + '</p></div>'


def _history_cases(history, analogs, hazard):
    result, seen = [], set()
    for item in analogs:
        if category(item.get("hazard_type")) == hazard:
            for event in item.get("data", {}).get("analogs", []):
                identity = event.get("event_group_id") or event.get("id") or (item.get("region"), event.get("year"), event.get("description"))
                if str(identity) not in seen:
                    seen.add(str(identity))
                    result.append((item.get("region", ""), event))
    for item in history:
        if category(item.get("hazard_type")) == hazard:
            for event in item.get("data", {}).get("standard_queries", {}).get("worst_distinct_disasters", []):
                identity = event.get("event_group_id") or event.get("id") or (item.get("region"), event.get("year"), event.get("description"))
                if str(identity) not in seen:
                    seen.add(str(identity))
                    result.append((item.get("region", ""), event))
    return result


def render_illustrated_report(forecast_start, signals, history, analogs, summary, figures,
                              assessments, input_manifest, visuals, front_html, css, lang="en"):
    rows = complete_assessments(signals, assessments)
    front_html = front_html.replace("Detection window", "Reference week")
    front_html = front_html.replace("Detection windows retain the input week index and do not identify maximum intensity or impact.", "Drought uses the full-window mean; its reference week is the driest. Other weeks identify threshold detection, not maximum impact.")
    front_html = front_html.replace('<div class="brief-kpis">', status_strip(rows, lang) + '<div class="brief-kpis">', 1)
    out = ['<div class="running-brand">DISASTER DB / CLIMATE INTELLIGENCE</div>', front_html]
    assets = visuals.get("assets", {})
    for index, hazard in enumerate(HAZARDS, 1):
        selected = [s for s in signals if category(s["hazard"]) == hazard]
        evaluated = [a for a in rows if a["hazard"] == hazard]
        color = COLORS[hazard]
        out.append(f'<section class="illustrated-page" id="hazard-{hazard}" style="--accent:{color}"><div class="profile-kicker">0{index} / ' + ("HAZARD BRIEF") + '</div>')
        out.append(f'<div class="profile-heading"><h2>{LABELS[hazard]}</h2><span>{STATUS[category_status(evaluated)]}</span></div>')
        out.append('<figure class="concept-scene">' + _visual(assets.get(hazard, {}), hazard, lang))
        out.append('<figcaption>' + ("Conceptual mechanism; the scene is not an observation, hazard footprint or loss prediction.") + '</figcaption></figure>')
        out.append('<div class="process-chain">' + ''.join(f'<div><i>{i:02d}</i><b>{esc(step)}</b></div>' for i, step in enumerate(PROCESSES[hazard], 1)) + '</div>')
        out.append('<h3>' + ("Forecast evidence") + '</h3>')
        evidence = []
        for row in evaluated:
            matches = [s for s in selected if s["region"] == row["region"]]
            windows = ', '.join(sorted({f'W{s["peak_week"]}' for s in matches})) or "—"
            values = '; '.join(detection_values(s,lang) for s in matches)
            evidence.append((row["region"], STATUS[row["status"]], windows, values or ("See assessment appendix")))
        out.append(table((["Region", "Assessment", "Reference", "Detection values"]), evidence, "profile-evidence"))
        out.append('<div class="profile-bottom"><div class="region-panel">' + _locator([s["region"] for s in selected], color) + '<b>' + ("Detected region locators") + '</b><p>' + ("Dots mark region centres, not hazard boundaries.") + '</p></div><div class="reading-panel">')
        out.append('<h3>' + ("How to read this signal") + '</h3><p>' + BOUNDARIES[hazard] + '</p>')
        out.append('<h3>' + ("Historical context") + '</h3>')
        cases = _history_cases(history, analogs, hazard)
        if cases:
            region, case = cases[0]
            description = str(case.get("description") or case.get("location") or ("Full record in the appendix."))
            excerpt = description[:200].rstrip() + ("…" if len(description) > 200 else "")
            out.append(f'<p><b>{esc(case.get("year") or "—")} / {esc(region)}</b><br>{esc(excerpt)}</p>')
            out.append('<p class="fineprint">' + ("Ranked by recorded impact, not climate similarity or predicted loss.") + '</p>')
        else:
            out.append('<p>' + ("No usable historical case for this hazard was supplied.") + '</p>')
        out.append('</div></div><div class="monitor-strip"><b>' + ("MONITORING FOCUS") + '</b> ' + MONITOR[hazard] + '</div></section>')
    out.append('<section class="synthesis-page"><div class="profile-kicker">05 / SYNTHESIS</div><h2>' + ("Synthesis & monitoring") + '</h2><p class="synthesis-lead">' + esc(' '.join(summary["findings"])) + '</p>')
    out.append(status_strip(rows, lang))
    out.append('<h3>' + ("Verification priorities") + '</h3>')
    for hazard in HAZARDS:
        out.append(f'<div class="priority-row"><b style="color:{COLORS[hazard]}">{LABELS[hazard]}</b><p>{MONITOR[hazard]}</p></div>')
    out.append('<h3>' + ("Inputs &amp; method") + '</h3><p>' + ("Levels are regional threshold-screening outputs, not event probabilities. Below-threshold, insufficient-data and outside-scope assessments remain distinct; uncertainty varies with lead time.") + '</p>')
    out.append('<p>' + BOUNDARIES["extreme_wind"] + '</p>')
    warnings = input_manifest.get("warnings", [])
    out.append('<div class="quality-panel"><b>' + ("Input & evidence quality") + '</b><p>' + ("Temporal coverage, units, missing inputs and historical impact verification are documented in the appendix.") + '</p>')
    if warnings:
        out.append('<p>' + esc('; '.join(str(w) for w in warnings)[:650]) + '</p>')
    if visuals.get("status") != "complete":
        out.append('<p>' + ("Illustration stage is incomplete; illustrations can be retried while retaining the scientific results.") + '</p>')
    out.append('</div></section>')
    out.append('<section class="evidence-appendix"><div class="profile-kicker">APPENDIX / EVIDENCE REGISTER</div><h2>' + ("Assessment & source register") + '</h2>')
    out.append('<h3>' + ("Regional assessment coverage") + '</h3>')
    out.append(table((["Region / hazard", "Status", "Reason & coverage"]), [
        (a["region"] + " / " + LABELS[a["hazard"]], STATUS[a["status"]], assessment_reason(a,lang)) for a in rows], "coverage-table"))
    out.append('<div class="input-source-list"><h3>' + ("Input provenance") + '</h3><ul>' + ''.join(f'<li>{esc(v)}</li>' for v in summary["sources"]) + '</ul></div>')
    files = input_manifest.get("files", [])
    if files:
        out.append(table((["File", "Initialization / valid time", "Variables / units"]), [
            (f.get("filename") or f.get("file", "—"), str(f.get("initialization") or "—") + " / " + str(f.get("valid_start") or f.get("time_start") or "—") + " – " + str(f.get("valid_end") or f.get("time_end") or "—"), "; ".join(name + " [" + str(info.get("units") or "unknown") + "]" for name,info in f.get("variables", {}).items())) for f in files]))
    variables = input_manifest.get("variables", {})
    if variables:
        out.append(table((["Variable", "Units", "Valid days / interval"]), [
            (name, values.get("units"), str(values.get("valid_days", "—")) + " / " + str(values.get("valid_start", "—")) + " – " + str(values.get("valid_end", "—"))) for name, values in variables.items()]))
    if input_manifest.get("warnings"):
        out.append('<ul>' + ''.join(f'<li>{esc(w)}</li>' for w in input_manifest["warnings"]) + '</ul>')
    out.append('<p class="fineprint">' + ("The report snapshot retains the full input manifest, grids and calendars.") + '</p>')
    out.append('<div class="illustration-provenance"><h3>' + ("Illustration provenance") + '</h3>')
    out.append(table((["Hazard", "Status / model", "Asset checksum"]), [(LABELS[h], str(assets.get(h,{}).get("status", "unavailable")) + " / " + str(assets.get(h,{}).get("model", visuals.get("model", "—"))), assets.get(h,{}).get("sha256", "—")) for h in HAZARDS]))
    out.append('<p class="fineprint">' + ("The visual manifest records full prompts, models, cache use and failures. Quantitative graphics and geographic boundaries are rendered programmatically.") + '</p></div>')
    cohort_rows = []
    for item in history:
        stats = item.get("data", {}).get("standard_queries", {})
        if stats and not stats.get("_placeholder"):
            cohort_rows.append((str(item.get("region", "")) + " / " + str(item.get("hazard_type", "")), stats.get("total_events", "—"), stats.get("total_deaths") if stats.get("total_deaths") is not None else "—", stats.get("total_affected") if stats.get("total_affected") is not None else "—", str(stats.get("_source") or "—")))
    if cohort_rows:
        out.append('<h3>' + ("Historical cohorts & verified impacts") + '</h3>' + table((["Region / hazard", "Events", "Human deaths", "People affected", "Source"]),cohort_rows))
        out.append('<p class="fineprint">' + ("A dash means unavailable, not zero. Verified coverage may differ between impact metrics.") + '</p>')
    for hazard in HAZARDS:
        cases = _history_cases(history, analogs, hazard)
        if cases:
            out.append('<h3>' + LABELS[hazard] + ' / ' + ("Complete historical cases") + '</h3>')
            for region, event in cases:
                content_length = len(str(event.get("description") or event.get("location") or "")) + sum(len(str(w.get("quote", ""))) for e in event.get("impact_evidence", []) for w in e.get("source_detail", {}).get("witness", []) if isinstance(w,dict))
                record_class = "evidence-record long-record" if content_length > 1800 else "evidence-record"
                out.append('<article class="' + record_class + '"><h4>' + esc(str(event.get("year") or "—") + " / " + region) + '</h4><p>' + esc(event.get("description") or event.get("location") or "—") + '</p>')
                out.append('<p class="fineprint">' + esc(" · ".join(f'{k}: {event[k]}' for k in ("event_group_id", "source", "source_url", "deaths", "total_affected", "economic_loss_usd") if event.get(k) is not None)) + '</p>')
                for evidence in event.get("impact_evidence", []):
                    out.append('<p class="fineprint">' + esc(" | ".join(str(evidence.get(k) or "—") for k in ("metric", "raw_value", "subject", "unit", "verification")) + " | " + "; ".join(str(w.get("segment_id", "")) + ": " + str(w.get("quote", "")) for w in evidence.get("source_detail", {}).get("witness", []) if isinstance(w, dict))) + '</p>')
                out.append('</article>')
    for result in history:
        stats = result.get("data", {}).get("standard_queries", {})
        pending = stats.get("pending_impact_records", [])
        if pending:
            out.append('<section class="pending-impact-section"><h3>' + ("Pending or excluded historical impacts") + ' / ' + esc(result.get("region")) + '</h3>')
            out.append(table((["Metric / raw value", "Subject / status", "Witness segments"]), [
                (str(e.get("metric", "")) + " / " + str(e.get("raw_value", "—")), str(e.get("subject", "unknown")) + " / " + str(e.get("verification", "pending_review")), ", ".join(str(w.get("segment_id", "—")) for w in e.get("source_detail", {}).get("witness", []) if isinstance(w,dict))) for e in pending]))
            out.append('<p class="fineprint">' + ("These raw values are excluded from verified metrics. Full witness text, units and review reasons remain in the report snapshot pending_impact_records.") + '</p></section>')
    out.append('</section>')
    extra_css = (Path(__file__).with_name("report_illustrated.css")).read_text()
    return f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{esc(summary["title"])}</title><style>{css}\n{extra_css}</style></head><body class="layout-illustrated">{"".join(out)}</body></html>'
