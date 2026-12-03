"""
generate_hazard_report.py — Tool 4
Assemble a text + figure PDF report from signals, history, and analog data, via
an HTML+CSS template rendered with WeasyPrint (four illustrated hazard profiles,
scientific maps, explicit coverage and verified historical-impact evidence).

Reports are written in English and cover four categories: flood, drought,
wildfire and extreme wind (gale and storm).

Fonts: the CSS font stack prefers a system CJK font (PingFang on macOS) and falls
back to "Noto Sans CJK SC" — install `fonts-noto-cjk` in the Linux/Docker image so
original-language source excerpts render there. WeasyPrint also needs Pango/Cairo system libraries
(Dockerfile: libpango-1.0-0 libpangocairo-1.0-0 libcairo2 libgdk-pixbuf-2.0-0;
macOS: `brew install pango`).

Usage:
  python generate_hazard_report.py \
    --forecast f1.nc [f2.nc ...] --start 2026-06-01 \
    --signals signals.json --history history.json \
    [--analogs analogs.json] [--lang en] [--output report.pdf]
"""

import sys
import os
import io
import base64
import json
import argparse
import tempfile
from pathlib import Path
from datetime import datetime, timedelta, timezone

import numpy as np

sys.path.insert(0, os.path.dirname(__file__))
from hazard_config import BRAZIL_REGIONS, RISK_COLORS, ACTION_RECOMMENDATIONS
from hazard_utils import load_forecast_set, compute_derived
from report_maps import make_spatial_fig
from report_mechanism import render_flood_mechanism
from report_visuals import generate_report_visuals
from report_illustrated import render_illustrated_report, complete_assessments
from report_impacts import sanitize_report_inputs
from forecast_io import select_forecast_window, forecast_manifest

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.patches import FancyBboxPatch


# ── Design system (palette + matplotlib style) ──────────────────────────
BRAND = "#123946"
ACCENT = "#197B83"
INK = "#1F2A37"
MUTED = "#6B7280"
LINE = "#D9E1E8"
TH_BG = "#1F4E79"
FONT_STACK = ('-apple-system, BlinkMacSystemFont, "PingFang SC", "Noto Sans CJK SC", '
              '"Noto Sans SC", "Source Han Sans SC", "Hiragino Sans GB", "Microsoft YaHei", '
              '"Helvetica Neue", Arial, sans-serif')


def _apply_mpl_style():
    # Keep source excerpts legible in SVG and PDF output.
    available = {font.name for font in font_manager.fontManager.ttflist}
    cjk = next((name for name in ("Noto Sans CJK SC", "Noto Sans SC", "PingFang SC", "Heiti TC", "Arial Unicode MS") if name in available), None)
    plt.rcParams.update({
        "font.family": ([cjk] if cjk else []) + ["DejaVu Sans", "sans-serif"],
        "axes.unicode_minus": False,
        "figure.facecolor": "white", "axes.facecolor": "white", "savefig.facecolor": "white",
        "font.size": 10, "axes.titlesize": 11, "axes.titleweight": "bold", "axes.titlecolor": BRAND,
        "axes.labelcolor": INK, "axes.labelsize": 9, "axes.edgecolor": LINE, "axes.linewidth": 0.8,
        "axes.spines.top": False, "axes.spines.right": False, "axes.axisbelow": True,
        "grid.color": LINE, "grid.linewidth": 0.6, "grid.alpha": 0.8,
        "xtick.color": MUTED, "ytick.color": MUTED, "xtick.labelsize": 8, "ytick.labelsize": 8,
        "text.color": INK, "figure.dpi": 150,
    })


_apply_mpl_style()


# ── Four-category model (gale + storm → Extreme Wind) ────────────────────
CAT_OF = {"flood": "flood", "drought": "drought", "wildfire": "wildfire",
          "gale": "extreme_wind", "storm": "extreme_wind"}
CAT_LABEL = {
    "flood": "Flood", "drought": "Drought",
    "wildfire": "Wildfire", "extreme_wind": "Extreme Wind",
}
SUBTYPE_LABEL = {"gale": "Gale", "storm": "Storm"}


def cat_key(hazard):
    return CAT_OF.get(hazard, hazard)


def cat_label(hazard, lang):
    ck = cat_key(hazard)
    base = CAT_LABEL.get(ck, hazard)
    sub = SUBTYPE_LABEL.get(hazard)
    if sub:
        base = f"{base} · {sub}"
    return base


REPORT_TEXT = {
    "title": "Sub-Seasonal Disaster Risk Assessment",
    "subtitle": "Forecast-driven multi-hazard outlook (Brazil)",
    "meta": "<b>Forecast start:</b> {start} &nbsp;&nbsp; <b>Window:</b> +{days} days &nbsp;&nbsp; <b>Generated:</b> {now}",
    "mode": "Anomaly detection: <b>{mode}</b>",
    "mode_sigma": "climatology-based (1991–2020 normals)",
    "mode_raw": "raw threshold mode (no normals — indicative only)",
    "sec_summary": "1. Executive Summary",
    "no_risk": "No threshold-exceeding hazard signals were detected in the supplied analysis. This does not establish the absence of disaster risk.",
    "summary": "The forecast identifies <b>{n} hazard signal(s)</b>: {high} High-risk, {med} Medium-risk. Categories: <b>{cats}</b>. Regions: {regions}.",
    "sec_forecast": "2. Forecast Signal Overview",
    "fig1": "Figure 1. Spatial mean of forecast variables. Markers locate regions with detected signals.",
    "fig2": "Figure 2. Risk level by hazard and region.",
    "sec_per": "3. Hazard-by-Hazard Analysis",
    "var": "Variable", "value": "Value", "peak_week": "Detection window", "risk_level": "Risk Level", "week": "Week",
    "hist": "<b>Historical record (same region — own data first, EM-DAT fallback):</b>",
    "k_events": "Recorded events", "k_deaths": "Total deaths", "k_affected": "Total affected",
    "k_loss": "Total economic loss", "k_avgd": "Avg deaths/event", "k_trend": "Trend", "k_scope": "Impact scope",
    "most": "Most affected", "news": "News-reported activity",
    "compare": "<b>Severity vs history:</b> current forecast risk is <b>{risk}</b>. Historically, {cat} in {region} recorded <b>{events}</b> events — {deaths} deaths, {affected} affected, {loss} in losses.",
    "wd_title": "<b>Worst distinct disasters (de-duplicated, {count}):</b>",
    "wd_note": "Overlapping reports of one disaster collapsed into distinct events — more reliable than the raw cumulative totals above.",
    "wd_affected": "Affected", "wd_reports": "Reports",
    "analog": "<b>Typical similar historical events (ranked by impact):</b>",
    "a_year": "Year", "a_month": "Mon", "a_sev": "Severity", "a_deaths": "Deaths", "a_loss": "Loss (USD)", "a_notes": "Location / notes",
    "sec_freq": "4. Historical Frequency Overview",
    "fig3": "Figure 3. Recorded events per hazard and region.",
    "sec_act": "Action Recommendations", "act_no": "Continue routine monitoring and review new observations and forecasts.",
    "footer": "Generated automatically by the disaster-db-risk-assessment skill. Interpret alongside expert meteorological judgment; forecast uncertainty grows beyond Week 3.",
    "na": "N/A", "risk_High": "High", "risk_Medium": "Medium", "risk_Low": "Low",
}


# ── Figures → inline base64 PNG data URIs ────────────────────────────────
def _png_uri(fig):
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=160, bbox_inches="tight")
    plt.close(fig)
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


HAZARD_COLORS = {"flood": "#147D9B", "drought": "#A66B24", "wildfire": "#B75237", "extreme_wind": "#7763A6"}


def region_label(region, lang):
    return region


def make_risk_bar(signals, lang="en"):
    """Compatibility name: render an ordinal risk matrix, retaining each subtype.

    Gale and storm remain separate rows so no signal/detection window is hidden by
    grouping into the shared Extreme Wind report category.
    """
    if not signals:
        return None
    regions = list(dict.fromkeys(s["region"] for s in signals))
    hazards = list(dict.fromkeys(s["hazard"] for s in signals))
    fig, ax = plt.subplots(figsize=(9.8, 1.2 + len(hazards) * .8))
    ax.set_xlim(0, max(3, len(regions)))
    ax.set_ylim(0, len(hazards))
    levels = {"Low": 1, "Medium": 2, "High": 3}
    for row, hazard in enumerate(hazards):
        for col, region in enumerate(regions):
            matches = [s for s in signals if s["hazard"] == hazard and s["region"] == region]
            sig = max(matches, key=lambda x: levels.get(x["risk_level"], 0)) if matches else None
            y = len(hazards) - row - 1
            color = RISK_COLORS.get(sig["risk_level"], "#E9EFF1") if sig else "#F2F5F6"
            ax.add_patch(FancyBboxPatch((col + .04, y + .06), .92, .88,
                         boxstyle="round,pad=0,rounding_size=.07", facecolor=color, edgecolor="white", linewidth=1))
            label = REPORT_TEXT.get("risk_" + sig["risk_level"], sig["risk_level"]) if sig else ("No signal")
            if sig:
                label += ((f" · W{sig['peak_week']}"))
            ax.text(col + .5, y + .5, label, ha="center", va="center", fontsize=12,
                    color="#162F38" if not sig or sig["risk_level"] != "High" else "white", fontweight="bold" if sig else "normal")
    ax.set_xticks(np.arange(len(regions)) + .5, [region_label(r, lang) for r in regions])
    ax.xaxis.tick_top()
    ax.set_yticks(np.arange(len(hazards)) + .5, [cat_label(h, lang) for h in hazards[::-1]])
    ax.tick_params(length=0, pad=10, labelsize=12)
    for spine in ax.spines.values():
        spine.set_visible(False)
    fig.tight_layout()
    return _png_uri(fig)


def make_history_bar(history_results, lang="en"):
    entries = []
    for entry in history_results:
        stats = entry.get("data", {}).get("standard_queries", {})
        n = stats.get("total_events")
        if not stats.get("_placeholder") and isinstance(n, int) and not isinstance(n, bool) and n > 0:
            entries.append((entry, n))
    if not entries:
        return None
    entries.sort(key=lambda pair: pair[1], reverse=True)
    labels = [f"{cat_label(e['hazard_type'], lang)} / {region_label(e['region'], lang)}" for e, _ in entries]
    counts = [n for _, n in entries]
    fig, ax = plt.subplots(figsize=(10, max(1.5, len(entries) * .43 + .8)))
    bars = ax.barh(labels, counts, color=[HAZARD_COLORS.get(cat_key(e['hazard_type']), ACCENT) for e, _ in entries], height=.3 if len(entries) == 1 else .52)
    ax.invert_yaxis()
    if len(entries) == 1:
        ax.set_ylim(.7, -.7)
    ax.set_xlim(0, max(counts) * 1.2)
    ax.set_xlabel("Recorded historical events", fontsize=12.5)
    ax.grid(axis="x")
    ax.grid(axis="y", visible=False)
    ax.tick_params(length=0, labelsize=12.5)
    for bar, count in zip(bars, counts):
        ax.text(count + max(counts) * .02, bar.get_y() + bar.get_height() / 2,
                f"{count:,}", va="center", fontsize=12.5, color=BRAND, fontweight="bold")
    fig.tight_layout()
    return _png_uri(fig)


# ── Formatting + HTML helpers ────────────────────────────────────────────
def _money(v, na):
    if v is None or v == "N/A" or (isinstance(v, float) and not np.isfinite(v)):
        return na
    try:
        return f"${float(v):,.0f}"
    except Exception:
        return na


def _num(v, na):
    if v is None or v == "N/A":
        return na
    try:
        return f"{int(v):,}"
    except Exception:
        try:
            return f"{float(v):,.1f}"
        except Exception:
            return str(v)


def esc(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;"))


def _section(title):
    return f'<h2 class="sec">{title}</h2><div class="rule"></div>'


def _badge(level, t):
    return (f'<span class="badge" style="background:{RISK_COLORS.get(level, "#999")};color:{"white" if level == "High" else "#15303A"}">'
            f'{esc(t.get("risk_" + level, level))}</span>')


def _cards(pairs):
    cells = "".join(
        f'<div class="card"><div class="cnum">{esc(v)}</div><div class="clab">{esc(l)}</div></div>'
        for v, l in pairs)
    return f'<div class="cards">{cells}</div>'


def _table(headers, rows, num_cols=()):
    th = "".join(f"<th>{esc(h)}</th>" for h in headers)
    body = []
    for r in rows:
        tds = "".join((f'<td class="n">{esc(c)}</td>' if i in num_cols else f"<td>{esc(c)}</td>")
                      for i, c in enumerate(r))
        body.append(f"<tr>{tds}</tr>")
    return f'<table><thead><tr>{th}</tr></thead><tbody>{"".join(body)}</tbody></table>'


# The print design is kept beside the generator so it ships with the skill.
_CSS = Path(__file__).with_name("report.css").read_text(encoding="utf-8")


def _ensure_weasyprint():
    # macOS: WeasyPrint's Pango/Cairo live under Homebrew, not the default dyld path.
    if sys.platform == "darwin":
        for p in ("/opt/homebrew/lib", "/usr/local/lib"):
            if os.path.isdir(p):
                cur = os.environ.get("DYLD_FALLBACK_LIBRARY_PATH", "")
                if p not in cur.split(":"):
                    os.environ["DYLD_FALLBACK_LIBRARY_PATH"] = (cur + ":" + p).strip(":")
    from weasyprint import HTML  # noqa: import lazily, after env fix
    return HTML


# ── Report assembly ─────────────────────────────────────────────────────
def _data_sources(forecast_path, forecast_loaded, signals, history_results, analog_results, lang):
    """Describe inputs actually used; optional UI selections are never consulted."""
    sources = []
    if forecast_loaded:
        paths = forecast_path if isinstance(forecast_path, (list, tuple)) else [forecast_path]
        sources.extend(("Forecast file: ") + Path(p).name for p in paths)
    if signals:
        sources.append("Hazard signal analysis")
    def add_source(value, default):
        value = str(value or "").strip().lower()
        if value in {"own", "event_group (own)", "event_group"}:
            sources.append("Disaster DB event records")
        elif value in {"emdat", "em-dat"} or value.startswith(("emdat fallback (", "emdat (")):
            sources.append("EM-DAT historical records")
        else:
            sources.append(default)
    matched = {(s["region"], s["hazard"]) for s in signals}
    for entry in history_results:
        stats = entry.get("data", {}).get("standard_queries", {})
        # Historical frequency includes supplied positive counts; details include
        # records matching a signal. Ignore placeholders and unused empty records.
        count = stats.get("total_events")
        used = (entry.get("region"), entry.get("hazard_type")) in matched or (isinstance(count, int) and count > 0)
        if stats and not stats.get("_placeholder") and used:
            add_source(stats.get("_source"), "Supplied historical statistics")
            if (entry.get("region"), entry.get("hazard_type")) in matched:
                for source in stats.get("_impact_source", {}).values():
                    add_source(source, "Supplied historical impact statistics")
    for entry in analog_results:
        if (entry.get("region"), entry.get("hazard_type")) not in matched:
            continue
        for event in entry.get("data", {}).get("analogs", []):
            add_source(event.get("source"), "Supplied historical analog events")
    return list(dict.fromkeys(sources))


def build_report_summary(forecast_start, window_days, signals, sources, lang="en"):
    """Stable, data-derived preview contract; no new model call or data retrieval."""
    lang = "en"
    regions = list(dict.fromkeys(s["region"] for s in signals))
    region = ("Brazil") + (" / " + ", ".join(region_label(r, lang) for r in regions) if regions else "")
    try:
        end = (datetime.strptime(forecast_start, "%Y-%m-%d") + timedelta(days=window_days - 1)).date().isoformat()
        period = f"{forecast_start} - {end}"
    except (TypeError, ValueError):
        period = f"{forecast_start} / {window_days} " + ("days")
    if signals:
        high = sum(s["risk_level"] == "High" for s in signals)
        medium = sum(s["risk_level"] == "Medium" for s in signals)
        findings = [(f"{len(signals)} hazard {'signal' if len(signals) == 1 else 'signals'} detected: {high} high-risk and {medium} medium-risk.")]
        categories = list(dict.fromkeys(cat_key(s["hazard"]) for s in signals))
        findings.append((", ".join(CAT_LABEL.get(c, c) for c in categories) + f" across {len(regions)} {'region' if len(regions) == 1 else 'regions'}."))
        lead = max(signals, key=lambda s: {"Low": 1, "Medium": 2, "High": 3}.get(s["risk_level"], 0))
        findings.append((f"Priority signal: {cat_label(lead['hazard'], lang)} in {region_label(lead['region'], lang)}, detected in Week {lead['peak_week']}."))
        if lead["hazard"] == "drought":
            findings[-1] = ((f"Priority signal: Drought in {region_label(lead['region'], lang)}; threshold uses full-window mean rainfall, with Week {lead['peak_week']} the driest reference week."))
    else:
        findings = [REPORT_TEXT["no_risk"]]
    def bounded(value, limit):
        value = str(value).strip()
        return value if len(value) <= limit else value[:limit - 1].rstrip() + "…"
    return {"version": 1, "title": bounded(REPORT_TEXT["title"], 320), "language": lang,
            "region": bounded(region, 160), "period": bounded(period, 240),
            "findings": [bounded(item, 600) for item in findings[:3]],
            "sources": [bounded(item, 240) for item in sources[:12] if str(item).strip()]}


def _section_header(number, title, lead=""):
    return f'<div class="section-heading"><div class="eyebrow">{number:02d} / DISASTER INTELLIGENCE</div><h2>{esc(title)}</h2>{f"<p class=lead>{esc(lead)}</p>" if lead else ""}</div>'


def _figure(uri, title, caption, css=""):
    return f'<figure class="figure {css}"><img src="{uri}" alt="{esc(title)}"><figcaption><strong>{esc(title)}</strong> {esc(caption)}</figcaption></figure>' if uri else ""


def _cover_art():
    return '<svg class="cover-art" width="260" height="260" viewBox="0 0 260 260"><g fill="none" stroke="#71D6D2" stroke-width=".65" opacity=".5"><circle cx="130" cy="130" r="98"/><circle cx="130" cy="130" r="76"/><circle cx="130" cy="130" r="49"/><ellipse cx="130" cy="130" rx="98" ry="34" transform="rotate(-35 130 130)"/><ellipse cx="130" cy="130" rx="39" ry="98" transform="rotate(-35 130 130)"/><path d="M18 130H242M130 18V242"/></g><circle cx="200" cy="62" r="5" fill="#B4FFF1"/><circle cx="64" cy="162" r="3" fill="#EEC48A"/><path d="M64 162Q110 70 200 62" fill="none" stroke="#B4FFF1" stroke-width="1.8"/></svg>'


def _detection_mode_text(signals, lang):
    modes = {s.get("detection_mode", "raw_threshold") for s in signals}
    t = REPORT_TEXT
    return (t["mode_sigma"] if modes == {"sigma"} else t["mode_raw"] if modes == {"raw_threshold"}
            else ("Mixed modes; refer to each signal input")
            if modes else ("Detection method not supplied"))


def render_brief_front(forecast_start, signals, summary, figures, lang="en"):
    """A compact front page; source values remain in full detail later on."""
    t = REPORT_TEXT
    regions = list(dict.fromkeys(s["region"] for s in signals))
    generated = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    modes = {sig.get("detection_mode", "raw_threshold") for sig in signals}
    method_label = ("Climatology-based") if modes == {"sigma"} else ("Threshold-based") if modes == {"raw_threshold"} else ("Mixed methods") if modes else ("Not supplied")
    metadata = [("FORECAST START",forecast_start),
                ("FORECAST PERIOD",summary["period"]),
                ("GENERATED",generated),
                ("METHOD",method_label)]
    intro = " ".join(summary["findings"])
    out = [f'<section class="brief-front"><header class="brief-banner"><div class="brief-brand">DISASTER DB <span>RESEARCH BRIEF / BRAZIL</span></div><h1>{esc(t["title"])}</h1><p>{esc(t["subtitle"])}</p></header>',
           '<div class="brief-metadata">' + ''.join(f'<div><span>{esc(label)}</span><b>{esc(value)}</b></div>' for label,value in metadata) + '</div>',
           '<div class="brief-summary"><h2>' + ("Executive summary") + '</h2><p>' + esc(intro) + '</p></div>',
           '<div class="brief-kpis">' + ''.join(f'<div><b>{number}</b><span>{esc(label)}</span></div>' for number,label in [
               (len(signals),"Detected signals"),
               (sum(s["risk_level"] == "High" for s in signals),"High risk"),
               (sum(s["risk_level"] == "Medium" for s in signals),"Medium risk")]) + '</div>',
           '<h2 class="brief-section-title">' + ("Forecast fields & geographic context") + '</h2>']
    if figures.get("spatial"):
        out.append('<figure class="brief-maps"><img src="' + figures["spatial"] + '" alt="' + ("Forecast precipitation, maximum temperature and wind maps") + '"><figcaption>' + ("Mean forecast fields. Region-centre markers locate signals and do not represent measured hazard footprints.") + '</figcaption></figure>')
    else:
        out.append('<div class="brief-no-map">' + ("No plottable forecast spatial fields were supplied.") + '</div>')
    out.append('<h2 class="brief-section-title">' + ("Regional risk signals") + '</h2><div class="brief-regional-grid">')
    if regions:
        def brief_hazard(hazard):
            return ({"gale": "Gale", "storm": "Storm"}.get(hazard, cat_label(hazard,lang)))
        headers = ["Region", "Hazard & signal level", "Detection window"]
        rows = []
        for region in regions:
            selected = [s for s in signals if s["region"] == region]
            hazards = " / ".join(f"{brief_hazard(s['hazard'])} · {t.get('risk_'+s['risk_level'],s['risk_level'])}" for s in selected)
            weeks = " / ".join(f"W{s['peak_week']}" for s in selected)
            rows.append((region_label(region,lang),hazards,weeks))
        out.append('<div class="brief-risk-table">' + _table(headers,rows) + '</div>')
    else:
        out.append('<div class="brief-no-signals">' + esc(t["no_risk"]) + '</div>')
    out.append('<div class="brief-interpretation"><b>' + ("Interpretation") + '</b><p>' + esc(("Method: ") + _detection_mode_text(signals,lang)) + '</p><p>' + ("Levels are threshold-detection outputs, not probabilities. Detection windows retain the input week index and do not identify maximum intensity or impact. Historical evidence and full cases follow.") + '</p></div></div></section>')
    return "".join(out).replace('class="brief-front"', 'class="brief-front brief-dense"') if len(signals) > 8 else "".join(out)


def render_report_html(forecast_start, signals, history_results, analog_results, summary, figures, lang="en", layout="brief", mechanism_html=""):
    """Render already-computed data. This function performs no I/O or inference."""
    t = REPORT_TEXT
    na = t["na"]
    stats = [(str(len(signals)), "HAZARD SIGNALS"),
             (str(len({s["region"] for s in signals})), "REGIONS"),
             (str(sum(s["risk_level"] == "High" for s in signals)), "HIGH-RISK SIGNALS")]
    findings = ''.join(f'<li><span>{i:02d}</span><p>{esc(text)}</p></li>' for i, text in enumerate(summary['findings'], 1))
    title = t["title"]
    cover_title = "Sub-seasonal<br>disaster risk<br>assessment"
    if layout not in {"brief", "detailed"}:
        raise ValueError("layout must be brief or detailed")
    if layout == "brief":
        body = ['<div class="running-brand">DISASTER DB <span>/ INTELLIGENCE REPORT</span></div>',
                render_brief_front(forecast_start,signals,summary,figures,lang)]
        if mechanism_html:
            body.append(mechanism_html)
    else:
        body = [f'<div class="running-brand">DISASTER DB <span>/ INTELLIGENCE REPORT</span></div>',
                f'<section class="cover"><div class="cover-topline">DISASTER DB<span>FORECAST / EVIDENCE / ACTION</span></div>',
                f'<div class="hero">{_cover_art()}<div class="eyebrow">BRAZIL / MULTI-HAZARD OUTLOOK</div><h1>{cover_title}</h1><p>{esc(t["subtitle"])}</p><div class="hero-period">{esc(summary["period"])}</div></div>',
                '<div class="cover-stats">' + ''.join(f'<div><b>{n}</b><span>{esc(label)}</span></div>' for n, label in stats) + '</div>',
                f'<h2 class="cover-findings">{"At a glance"}</h2><ol class="findings">{findings}</ol>',
                f'<div class="cover-bottom"><div><span>{"SCOPE"}</span><p>{esc(summary["region"])}</p></div><div><span>{"GENERATED"}</span><p>{datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")}</p></div></div>',
                f'<p class="cover-note">{"Inputs, method and limitations are documented at the end of this report."}</p></section>']
        if mechanism_html:
            body.append(mechanism_html)
        body.append('<section class="chapter">' + _section_header(1, "Forecast & risk overview",
                    "Locate signals by region and compare their ordinal risk levels."))
        modes = {s.get("detection_mode", "raw_threshold") for s in signals}
        mode_text = (t["mode_sigma"] if modes == {"sigma"} else t["mode_raw"] if modes == {"raw_threshold"} else ("Mixed modes; refer to each signal input") if modes else ("Detection method not supplied"))
        body.append('<div class="method-strip">' + t["mode"].format(mode=esc(mode_text)) + '</div>')
        if figures.get("spatial"):
            body.append(_figure(figures["spatial"], "Figure 1 / Forecast spatial fields",
                      "Markers locate centres of regions with detected signals, not measured hazard footprints."))
        else:
            body.append('<div class="empty-note">' + ("No plottable forecast spatial field is available for this report.") + '</div>')
        if figures.get("risk"):
            body.append(_figure(figures["risk"], "Figure 2 / Hazard-region risk matrix",
                       "Levels and detection windows come from input signals. No signal does not establish no risk."))
        else:
            body.append('<div class="finding-callout">' + esc(t["no_risk"]) + '</div>')
        body.append('</section>')
    hist_idx = {(h["region"], h["hazard_type"]): h.get("data", {}) for h in history_results}
    analog_idx = {(a["region"], a["hazard_type"]): a.get("data", {}) for a in analog_results}
    for index, sig in enumerate(signals, 1):
        hazard_title = f"{cat_label(sig['hazard'], lang)} / {region_label(sig['region'], lang)}"
        accent = HAZARD_COLORS.get(cat_key(sig['hazard']), ACCENT)
        body.append(f'<section class="hazard-chapter" style="--hazard-color:{accent}">')
        body.append('<div class="section-heading"><div class="eyebrow">02 / ' + ("HAZARD PROFILES") + '</div></div>')
        body.append(f'<div class="hazard-title" style="border-color:{accent}"><span class="hazard-index">{index:02d}</span><h3>{esc(hazard_title)}</h3>{_badge(sig["risk_level"],t)}</div>')
        body.append('<div class="finding-callout">' + esc((f"{hazard_title}: {t.get('risk_'+sig['risk_level'],sig['risk_level'])} risk signal, detected in Week {sig['peak_week']}.")) + '</div>')
        body.append('<h4>' + ("Forecast signal") + '</h4>')
        arows = [(k, str(v)) for k, v in sig.get("anomaly_values", {}).items()]
        arows.append(("Detection method",t["mode_sigma"] if sig.get("detection_mode") == "sigma" else t["mode_raw"]))
        body.append(_table([t["var"], t["value"]], arows, num_cols=(1,)))
        body.append('<div class="action-box"><h4>' + ("Action focus") + '</h4><p>' + esc((ACTION_RECOMMENDATIONS).get(sig["hazard"],"")) + '</p></div>')
        hs = hist_idx.get((sig["region"], sig["hazard"]), {}).get("standard_queries", {})
        if hs and not hs.get("_placeholder"):
            history_meta = []
            if hs.get("year_range"):
                history_meta.append(("Record period: ") + " - ".join(str(v) for v in hs["year_range"]))
            if hs.get("emdat_scope"):
                history_meta.append(("Historical impact scope: ") + str(hs["emdat_scope"]))
            meta = '<span class="history-meta">' + esc(" · ".join(history_meta)) + '</span>' if history_meta else ""
            body.append('<h4>' + ("Historical context") + meta + '</h4>')
            body.append(_cards([(_num(hs.get("total_events"),na),t["k_events"]),(_num(hs.get("total_deaths"),na),t["k_deaths"]),(_num(hs.get("total_affected"),na),t["k_affected"])]))
            body.append(_table(["Metric", "Recorded value"],[(t["k_loss"],_money(hs.get("total_economic_loss_usd"),na)),(t["k_avgd"],str(hs.get("avg_deaths_per_event")) if hs.get("avg_deaths_per_event") is not None else na),(t["k_trend"],(hs.get("trend")) or na)],num_cols=(1,)))
            body.append('<p class="subtle">' + ("Historical impacts are accumulated database records and may include overlapping reports; they are not expected losses from this forecast.") + '</p>')
            wd = hs.get("worst_distinct_disasters") or []
            if wd:
                body.append('<div class="case-block' + (' standalone' if len(wd) > 8 else '') + '">')
                if len(wd) > 8:
                    body.append('<div class="eyebrow">' + esc(hazard_title) + '</div>')
                distinct_count = hs.get("distinct_disaster_count",len(wd))
                body.append('<h4>' + ((f"Distinct disaster cases ({esc(distinct_count)})")) + '</h4>')
                rows=[(e.get("year") or na,t.get("risk_"+str(e.get("severity")),e.get("severity") or na),_num(e.get("deaths"),na),_num(e.get("total_affected"),na),_money(e.get("economic_loss_usd"),na),str(e.get("_cluster_size") or 1)) for e in wd]
                body.append(_table([t["a_year"],t["a_sev"],t["a_deaths"],t["wd_affected"],t["a_loss"],t["wd_reports"]],rows,num_cols=(0,2,3,4,5)))
                body.append('<p class="subtle">' + esc(t["wd_note"]) + '</p></div>')
        else:
            body.append('<div class="empty-note">' + ("No usable historical statistics were supplied for this region and hazard.") + '</div>')
        analogs = analog_idx.get((sig["region"],sig["hazard"]),{}).get("analogs",[])
        if analogs:
            body.append('<div class="case-block' + (' standalone' if len(analogs) > 5 else '') + '">')
            if len(analogs) > 5:
                body.append('<div class="eyebrow">' + esc(hazard_title) + '</div>')
            body.append('<h4>' + ("Historical analog cases") + '</h4>')
            rows=[(e.get("year") or na,e.get("month") or na,t.get("risk_"+str(e.get("severity")),e.get("severity") or na),_num(e.get("deaths"),na),_money(e.get("economic_loss_usd"),na),str(e.get("description") or na)) for e in analogs]
            body.append(_table([t["a_year"],t["a_month"],t["a_sev"],t["a_deaths"],t["a_loss"],t["a_notes"]],rows,num_cols=(0,1,3,4)))
            body.append('</div>')
        body.append('</section>')
    if figures.get("history"):
        body.append('<section class="chapter">' + _section_header(3 if signals else 2,"Historical event distribution",
                    "Frequencies describe recorded activity in the supplied historical samples."))
        body.append(_figure(figures["history"],"Figure 3 / Historical frequency by hazard and region", "Time coverage and sources can differ across samples; compare with source notes in view."))
        body.append('</section>')
    body.append('<section class="evidence-chapter' + (' continuation' if figures.get("history") or not signals else ' chapter') + '">' + _section_header(2 + int(bool(signals)) + int(bool(figures.get("history"))),"Inputs & method"))
    body.append('<h4>' + ("Inputs used in this report") + '</h4>')
    if summary["sources"]:
        body.append('<ol class="source-list">' + ''.join(f'<li>{esc(x)}</li>' for x in summary["sources"]) + '</ol>')
    else:
        body.append('<p>' + ("The inputs did not identify usable source material.") + '</p>')
    body.append('<h4>' + ("Interpretation") + '</h4>')
    notes = (["Risk levels are supplied by the existing signal detector. Matrix cells show ordinal levels and detection windows, not event probabilities.", "Gale and storm share the Extreme Wind report category; the matrix retains each subtype. Historical analogs are ranked by recorded impact, not climate similarity.", "Climatology-standardized and fixed-threshold results require their respective interpretation. Record counts do not measure hazard intensity.", "Forecast uncertainty grows with lead time. Use current observations and expert meteorological judgment alongside this report."])
    body.append('<ul class="method-notes">' + ''.join(f'<li>{esc(x)}</li>' for x in notes) + '</ul>')
    if not signals:
        body.append('<div class="action-box"><h4>' + ("Next steps") + '</h4><p>' + esc(t["act_no"]) + '</p></div>')
    body.append('<div class="endmark">DISASTER DB <span>/ END OF REPORT</span></div></section>')
    css = _CSS.replace("__FONT__", FONT_STACK)
    return f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{esc(title)}</title><style>{css}</style></head><body class="layout-{layout}">{"".join(body)}</body></html>'


def export_report_bundle(bundle, output_path, *, generate_images=True, visual_manifest=None):
    """Retryable presentation stage. No forecast downloads, inference or DB calls."""
    lang = bundle["lang"]
    if lang != "en":
        raise ValueError("The report snapshot must be in English")
    import uuid
    import hashlib
    from copy import deepcopy
    output = Path(output_path).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    assets_dir = output.parent / (output.name + ".assets") / uuid.uuid4().hex
    context = {"forecast_start": bundle["forecast_start"], "assessments": bundle["assessment_results"]}
    def progress(event):
        print(json.dumps(event, ensure_ascii=False), file=sys.stderr, flush=True)
    visuals = visual_manifest or generate_report_visuals(
        context, assets_dir, enabled=generate_images, progress=progress,
        cache_dir=os.environ.get("REPORT_IMAGE_CACHE_DIR") or output.parent / ".report-image-cache")
    visuals = deepcopy(visuals)
    for hazard,asset in visuals.get("assets",{}).items():
        asset["planned_page"] = asset.get("page")
        asset["page"] = None
        if asset.get("status") in {"generated","cached","reference_preview"}:
            try:
                image_bytes = Path(asset["path"]).read_bytes()
                if hashlib.sha256(image_bytes).hexdigest() != asset.get("sha256"):
                    raise ValueError("checksum mismatch")
                from PIL import Image
                with Image.open(io.BytesIO(image_bytes)) as decoded:
                    decoded.verify()
            except (OSError,KeyError,TypeError,ValueError):
                asset.update(status="failed",path=None,error_code="asset_missing_or_mismatch")
    ready = sum(a.get("status") in {"generated","cached","reference_preview"} for a in visuals.get("assets",{}).values())
    visuals["status"] = "complete" if ready == 4 else "partial"
    visuals["ready_count"] = ready
    summary = dict(bundle["summary"])
    summary["visual_status"] = visuals.get("status", "partial")
    summary["visual_counts"] = {"available": sum(a.get("status") in {"generated", "cached", "reference_preview"}
                                                   for a in visuals.get("assets", {}).values()), "total": 4}
    front = render_brief_front(bundle["forecast_start"],bundle["signals"],summary,bundle["figures"],lang)
    html = render_illustrated_report(bundle["forecast_start"],bundle["signals"],bundle["history"],bundle["analogs"],summary,bundle["figures"],
             complete_assessments(bundle["signals"],bundle["assessment_results"]),bundle["input_manifest"],visuals,front,_CSS.replace("__FONT__",FONT_STACK),lang)
    renderer = _ensure_weasyprint()(string=html,base_url=str(output.parent))
    document = renderer.render() if hasattr(renderer,"render") else None
    if document is not None:
        for number,page in enumerate(document.pages,1):
            for hazard,asset in visuals.get("assets",{}).items():
                if "hazard-" + hazard in page.anchors:
                    asset["page"] = number
    publication = dict(bundle, summary=summary, visuals=visuals)
    staged = []
    try:
        for suffix, content in ((".summary.json",summary),(".report.json",publication),(".visuals.json",visuals)):
            with tempfile.NamedTemporaryFile(dir=output.parent,prefix=".hazard-report-",suffix=".json",mode="w",encoding="utf-8",delete=False) as stream:
                json.dump(content,stream,ensure_ascii=False,indent=2,default=str,allow_nan=False)
                staged.append((Path(stream.name),Path(str(output)+suffix)))
        with tempfile.NamedTemporaryFile(dir=output.parent,prefix=".hazard-report-",suffix=".pdf",delete=False) as stream:
            temp_pdf = Path(stream.name)
            staged.append((temp_pdf,output))
        (document or renderer).write_pdf(str(temp_pdf))
        # Only publish after every stage succeeds. Old PDF/summary survive a renderer failure.
        for temporary,destination in reversed(staged):
            os.replace(temporary,destination)
        output.with_name(output.name + ".html").write_text(html,encoding="utf-8")
        return str(output_path), " ".join(summary["findings"])
    finally:
        for temporary,_ in staged:
            temporary.unlink(missing_ok=True)


def generate(forecast_path, forecast_start, signals, history_results,
             analog_results=None, output_path=None, lang="en", window_days=56, layout="brief",
             assessment_results=None, input_manifest=None, generate_images=True):
    if layout not in {"brief", "detailed"}:
        raise ValueError("layout must be brief or detailed")
    if window_days != 56:
        raise ValueError("Assessment and report window must both be 56 days")
    if lang != "en":
        raise ValueError("HazardAgent reports are written in English")
    history_results, analog_results, quality = sanitize_report_inputs(history_results, analog_results or [])
    output_path = str(output_path or os.path.join(tempfile.gettempdir(),f"hazard_report_{forecast_start}_{lang}.pdf"))
    ds, load_error = None, None
    try:
        ds = select_forecast_window(compute_derived(load_forecast_set(forecast_path)),forecast_start)
    except Exception as exc:
        load_error = type(exc).__name__
    try:
        sources = _data_sources(forecast_path, ds is not None, signals, history_results, analog_results, lang)
        summary = build_report_summary(forecast_start,window_days,signals,sources,lang)
        manifest = input_manifest or (forecast_manifest(ds,forecast_start) if ds is not None else {"warnings":["Forecast fields unavailable: " + str(load_error)]})
        bundle = {"version":1,"forecast_start":forecast_start,"signals":signals,"history":history_results,"analogs":analog_results,
                  "lang":lang,"layout":layout,"summary":summary,"assessment_results":complete_assessments(signals,assessment_results),
                  "input_manifest":manifest,"impact_quality":quality,
                  "figures":{"spatial":make_spatial_fig(ds,signals,lang) if ds is not None else None,
                             "risk":make_risk_bar(signals,lang),"history":make_history_bar(history_results,lang)}}
        return export_report_bundle(bundle,output_path,generate_images=generate_images)
    finally:
        if ds is not None and hasattr(ds,"close"):
            ds.close()


# ── CLI ──────────────────────────────────────────────────────────────────
def main():
    parser = argparse.ArgumentParser(description="Generate hazard assessment PDF report (WeasyPrint).")
    parser.add_argument("--forecast", nargs="+", help="Forecast NetCDF path(s)")
    parser.add_argument("--start", help="Forecast start date (ISO)")
    parser.add_argument("--signals", help="Path to signals JSON")
    parser.add_argument("--history", help="Path to history results JSON")
    parser.add_argument("--analogs", default=None, help="Path to analog results JSON")
    parser.add_argument("--lang", default="en", choices=["en"], help="Report language")
    parser.add_argument("--output", default=None, help="Output PDF path")
    parser.add_argument("--layout", default="brief", choices=["brief", "detailed"], help="Compact brief or detailed cover layout")
    parser.add_argument("--retry-report", help="Saved .report.json: retry visuals and PDF without scientific recomputation")
    parser.add_argument("--no-images", action="store_true", help="Skip API calls; report records partial visual completion")
    args = parser.parse_args()
    if args.retry_report:
        bundle = json.loads(Path(args.retry_report).read_text())
        if bundle.get("version") != 1:
            parser.error("unsupported report snapshot version")
        path = args.output or str(args.retry_report).removesuffix(".report.json")
        report_path, summary = export_report_bundle(bundle,path,generate_images=not args.no_images)
        print(json.dumps({"report_path":report_path,"report_summary":summary,"report_visuals_path":report_path+".visuals.json"},ensure_ascii=False))
        return
    if not all((args.forecast,args.start,args.signals,args.history)):
        parser.error("--forecast, --start, --signals and --history are required unless --retry-report is supplied")

    with open(args.signals) as f:
        signals = json.load(f)
    with open(args.history) as f:
        history = json.load(f)
    analogs = []
    if args.analogs:
        with open(args.analogs) as f:
            analogs = json.load(f)

    report_path, summary = generate(
        forecast_path=args.forecast, forecast_start=args.start,
        signals=signals if isinstance(signals, list) else signals.get("signals", []),
        history_results=history if isinstance(history, list) else [history],
        analog_results=analogs if isinstance(analogs, list) else [analogs],
        output_path=args.output, lang=args.lang, layout=args.layout,
        assessment_results=signals.get("assessment_results") if isinstance(signals,dict) else None,
        input_manifest=signals.get("input_manifest") if isinstance(signals,dict) else None,
        generate_images=not args.no_images,
    )
    print(json.dumps({"report_path": report_path, "report_summary": summary, "report_summary_path": report_path + ".summary.json", "report_visuals_path": report_path + ".visuals.json", "report_snapshot_path": report_path + ".report.json"}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
