"""Deterministic, bilingual flood-process plate with input-backed context.

The landscape is conceptual artwork. Process text describes general hydrology;
the current forecast and supplied historical record are separate evidence cards.
No event-specific attribution, basin geometry or unprovided metric is inferred.
"""
from __future__ import annotations

import base64
from html import escape
import math
from pathlib import Path

_ASSET = Path(__file__).parent / "data/report-assets/flood-watershed.png"
_SOURCE_URL = "https://www.usgs.gov/water-science-school/science/infiltration-and-water-cycle"
_RUNOFF_URL = "https://www.usgs.gov/water-science-school/science/runoff-surface-and-overland-water-runoff"


def _esc(value):
    return escape(str(value), quote=True)


def _number(value):
    """Only real supplied numeric measurements may become metric callouts."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return f"{value:,.2f}".rstrip("0").rstrip(".") if value % 1 else f"{value:,.0f}"


def _provenance(value):
    value = str(value or "").strip()
    if value.lower() in {"own", "event_group", "event_group (own)"}:
        return "Disaster DB event records"
    if value.lower() in {"emdat", "em-dat"} or value.lower().startswith(("emdat (", "emdat fallback (")):
        return "EM-DAT historical records"
    return "Supplied historical record"


def _process_icon(index):
    # Editable native SVG diagrams: rain, soil storage, stream routing, exposure.
    shapes = [
        '<path d="M22 39C8 37 9 19 23 19C28 4 49 5 54 21C71 18 78 38 62 41H23" fill="#DCECF1"/><path d="M25 49l-5 10m22-10-5 10m22-10-5 10"/>',
        '<path d="M8 34H72V65H8Z" fill="#B5CAB8" stroke="none"/><path d="M8 34Q18 27 28 34T48 34T72 34M8 47H72M8 59H72"/><path d="M20 10v14m20-14v14m20-14v14"/><path d="m15 19 5 5 5-5m10 0 5 5 5-5m10 0 5 5 5-5"/>',
        '<path d="M12 13Q20 27 31 30M67 16Q58 28 44 33M24 67Q57 52 40 38Q31 29 39 9"/><path d="M33 61 24 67l11 1"/><path d="M12 54 22 49m40-8-8-6" stroke="#80B6BD"/>',
        '<path d="M11 35 28 20 45 35M17 32V52H39V32M47 26 60 14 73 26M52 25V46H68V25"/><path d="M8 54Q16 48 24 54T40 54T56 54T72 54M8 65Q16 59 24 65T40 65T56 65T72 65" stroke="#309BB1"/>',
    ][index]
    return '<svg viewBox="0 0 80 80" width="70" height="70" aria-hidden="true"><g fill="none" stroke="#13647D" stroke-width="3" stroke-linecap="round" stroke-linejoin="round">' + shapes + '</g></svg>'


def _landscape():
    uri = "data:image/png;base64," + base64.b64encode(_ASSET.read_bytes()).decode("ascii")
    labels = ["RAINFALL", "SOIL", "RIVER NETWORK", "FLOODPLAIN"]
    callouts = []
    for i, (x, y, label) in enumerate(zip([130, 340, 570, 770], [105, 225, 182, 248], labels), 1):
        # White callouts and fine leaders remain vector shapes in the PDF.
        callouts.append(f'<path d="M{x} 54V{y-12}" stroke="white" stroke-width="1.8"/><circle cx="{x}" cy="{y}" r="12" fill="#07384C" stroke="white" stroke-width="2"/><text x="{x}" y="{y+4}" text-anchor="middle" font-size="12" font-weight="bold" fill="white">{i}</text><rect x="{x-70}" y="24" width="140" height="30" rx="15" fill="white" fill-opacity=".93"/><text x="{x}" y="44" text-anchor="middle" font-size="15" font-weight="bold" fill="#103B4C">{label}</text>')
    return '<svg class="mechanism-landscape" viewBox="0 0 900 300" xmlns="http://www.w3.org/2000/svg"><image href="' + uri + '" width="900" height="300"/>' + ''.join(callouts) + '</svg>'


def _metrics(items):
    return '<div class="mechanism-metrics">' + ''.join(f'<div><b>{_esc(v)}</b><span>{_esc(k)}</span></div>' for k, v in items) + '</div>'


def render_flood_mechanism(signals, history_stats, analogs, lang="en"):
    """Return one conceptual flood page only when a flood signal is present."""
    flood = [s for s in signals if s.get("hazard") == "flood"]
    if not flood:
        return ""
    lead = max(flood, key=lambda s: {"High": 3, "Medium": 2, "Low": 1}.get(s.get("risk_level"), 0))
    region = lead.get("region", "")
    region_name = region
    risk = lead.get("risk_level", "")
    risk_label = risk
    titles = ["Heavy or repeated rain", "Infiltration & storage", "Runoff convergence", "River flooding"]
    texts = (["Rainfall adds water to the catchment.", "Saturated soils have less capacity to absorb additional water.", "Surface flow drains into tributaries and larger rivers.", "Water can inundate low ground when channel capacity is exceeded."])
    steps = ''.join(f'<div class="mechanism-step"><div class="mechanism-round">{_process_icon(i)}</div><span class="mechanism-step-no">0{i+1}</span><h3>{titles[i]}</h3><p>{texts[i]}</p></div>' for i in range(4))

    values = lead.get("anomaly_values") or {}
    rain = _number(values.get("PRECT_mm_day"))
    current_metrics = [("Signal level", risk_label), ("Detection week", "W" + str(lead.get("peak_week", "?")))]
    if rain is not None:
        current_metrics.append(("Signal precipitation · mm/day", rain))

    record = None
    for item in analogs:
        if item.get("hazard_type") == "flood" and item.get("region") == region:
            record = next((v for v in item.get("data", {}).get("analogs", []) if isinstance(v, dict) and not v.get("_placeholder")), None)
            if record:
                break
    historical_metrics = []
    if record:
        for key, label in [("deaths", "Recorded deaths"), ("economic_loss_usd", "Economic loss · USD")]:
            number = _number(record.get(key))
            if number is not None:
                historical_metrics.append((label, number))
    if record and historical_metrics:
        year = str(record.get("year") or ("Year unspecified"))
        historical_title = ("Historical impact record · ") + year
        historical_detail = _provenance(record.get("source"))
        historical_note = "A supplied flood impact record provides historical context; scope and full details follow in the case table."
    else:
        stats = next((e.get("data", {}).get("standard_queries", {}) for e in history_stats if e.get("region") == region and e.get("hazard_type") == "flood" and not e.get("data", {}).get("standard_queries", {}).get("_placeholder")), {})
        count = _number(stats.get("total_events"))
        historical_title = "Regional historical context"
        historical_detail = _provenance(stats.get("_source")) if count is not None else ("Observation priorities")
        historical_metrics = [("Historical events", count)] if count is not None else []
        historical_note = ("History provides exposure and impact context. The reference period and full records follow.") if count is not None else ("Review antecedent rainfall, soil moisture, river levels and lowland exposure to assess how flood conditions develop.")

    title = "From rainfall to river flooding"
    subtitle = "CATCHMENT PROCESSES / CONCEPTUAL EXPLAINER"
    caption = "Conceptual landscape and hydrologic processes; positions do not depict a mapped basin."
    takeaway = "Rainfall is a trigger. Antecedent wetness, flow routing and lowland exposure shape flood impacts."
    boundary = "The mechanism provides an interpretation framework. Forecast signals and historical impacts do not establish a hydrologic simulation or causal attribution for this outlook."
    return f'''<style>{_CSS}</style><section class="flood-mechanism">
      <div class="mechanism-heading"><span>{subtitle}</span><h2>{title}</h2></div>
      <figure class="mechanism-scene">{_landscape()}<figcaption>{caption}</figcaption></figure>
      <div class="mechanism-process">{steps}</div>
      <div class="mechanism-context">
        <div class="mechanism-evidence"><div class="mechanism-kicker">CURRENT FORECAST SIGNAL</div><h3>{_esc(region_name)} · Flood</h3>{_metrics(current_metrics)}<p>Precipitation and week index are retained from the signal input.</p></div>
        <div class="mechanism-evidence"><div class="mechanism-kicker">HISTORY & OBSERVATION CONTEXT</div><h3>{_esc(historical_title)}</h3>{_metrics(historical_metrics)}<p>{_esc(historical_detail)}<br>{historical_note}</p></div>
      </div>
      <div class="mechanism-takeaway">{takeaway}</div>
      <p class="mechanism-boundary">{boundary}</p>
      <p class="mechanism-source">Process references: USGS Water Science School · <a href="{_SOURCE_URL}">Infiltration</a> / <a href="{_RUNOFF_URL}">Surface runoff</a><br>Landscape: AI-generated conceptual artwork. Labels and process diagrams: vector graphics.</p>
    </section>'''


_CSS = """
.flood-mechanism { break-before: page; break-after: page; color: #173E4D; }
.mechanism-heading { border-top: 3px solid #115D75; padding-top: 12px; margin-bottom: 16px; }
.mechanism-heading > span { font-size: 8pt; letter-spacing: 1px; color: #397A88; }
.mechanism-heading h2 { font-size: 25pt; line-height: 1.2; margin: 8px 0 0; }
.mechanism-scene { margin: 0; }
.mechanism-landscape { width: 100%; height: auto; display: block; border-radius: 7px; }
.mechanism-scene figcaption { border: 0; font-size: 8pt; line-height: 1.4; padding-top: 0; margin-top: 6px; }
.mechanism-process { display: table; width: 100%; table-layout: fixed; margin: 15px 0 17px; border-bottom: 1px solid #D5E4E8; padding-bottom: 16px; }
.mechanism-step { display: table-cell; width: 25%; text-align: center; padding: 0 8px; position: relative; vertical-align: top; }
.mechanism-step + .mechanism-step::before { content: '→'; position: absolute; left: -9px; top: 28px; color: #216D82; font-size: 19pt; }
.mechanism-round { width: 82px; height: 82px; border: 1px solid #B6D6DD; border-radius: 50%; background: #F0F7F7; margin: 0 auto 6px; padding: 5px; }
.mechanism-step-no { font-size: 7.5pt; color: #54909C; }
.mechanism-step h3 { font-size: 10pt; line-height: 1.3; margin: 3px 0 6px; }
.mechanism-step p { font-size: 8.5pt; line-height: 1.45; margin: 0; color: #516E78; }
.mechanism-context { display: table; width: 100%; table-layout: fixed; border-collapse: separate; border-spacing: 8px 0; margin: 0 -8px 16px; }
.mechanism-evidence { display: table-cell; width: 50%; background: #F0F6F7; border: 1px solid #D5E4E8; padding: 13px; vertical-align: top; overflow-wrap: anywhere; }
.mechanism-kicker { font-size: 7pt; letter-spacing: .7px; color: #52828E; }
.mechanism-evidence h3 { font-size: 12pt; line-height: 1.35; margin: 7px 0 9px; }
.mechanism-evidence p { font-size: 8pt; line-height: 1.5; margin: 9px 0 0; color: #54717B; }
.mechanism-metrics { display: table; width: 100%; table-layout: fixed; }
.mechanism-metrics > div { display: table-cell; padding: 1px 8px 1px 0; vertical-align: top; }
.mechanism-metrics b { display: block; font-size: 15pt; line-height: 1.3; font-weight: 600; color: #145C73; overflow-wrap: anywhere; }
.mechanism-metrics span { display: block; font-size: 7.5pt; line-height: 1.4; margin-top: 4px; }
.mechanism-takeaway { background: #074561; color: white; font-weight: 600; font-size: 12pt; line-height: 1.5; padding: 14px 18px; border-radius: 6px; }
.mechanism-boundary { font-size: 8pt; line-height: 1.45; color: #536F7B; margin: 10px 0 8px; }
.mechanism-source { font-size: 7.5pt; line-height: 1.45; color: #5A7884; margin: 0; }
"""
