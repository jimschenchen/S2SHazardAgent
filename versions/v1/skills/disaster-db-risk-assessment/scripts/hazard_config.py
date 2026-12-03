"""
hazard_config.py — Shared constants for the disaster-db-risk-assessment skill.

Hazards: flood, drought, wildfire, and two independent extreme-wind hazards —
`gale` and `storm` (split by Beaufort band). "Extreme Wind" is the umbrella for
gale + storm; they are kept separate so each maps to its own historical source
(gale → Gale events, storm → Tropical_cyclone / Storm).
"""

# ── Raw thresholds (used when no climate normals available) ──────────────
RAW_THRESHOLDS = {
    "flood":      {"PRECT_mm_day": 15.0},
    "drought":    {"PRECT_mm_day": 1.0},
    "wildfire":   {"TREFHT_max_K": 305.0, "PRECT_mm_day": 2.0},
    # Extreme wind, banded: gale-force vs storm-force (mutually exclusive in
    # detection — storm-force wins).
    "gale":       {"wind_speed_ms": 13.9},  # Beaufort 7+ (near gale → severe gale)
    "storm":      {"wind_speed_ms": 24.5},  # Beaufort 10+ (storm / violent storm)
}

# ── Sigma thresholds (used when climate normals ARE available) ───────────
ANOMALY_THRESHOLDS = {
    "flood":      {"PRECT_sigma": +1.5},
    "drought":    {"PRECT_sigma": -1.5},
    "wildfire":   {"TREFHT_max_sigma": +1.5, "PRECT_sigma": -1.0},
    "gale":       {"wind_speed_sigma": +1.5},
    "storm":      {"wind_speed_sigma": +2.0},
}

# ── Brazil sub-regions (lat_slice, lon_slice) ────────────────────────────
BRAZIL_REGIONS = {
    "Northeast":  (slice(-18, 0),   slice(-48, -34)),
    "Southeast":  (slice(-25, -14), slice(-50, -40)),
    "Amazon":     (slice(-10, 5),   slice(-73, -50)),
    "South":      (slice(-34, -22), slice(-57, -48)),
    "CenterWest": (slice(-22, -8),  slice(-60, -46)),
}

# ── Region → susceptible hazard types ────────────────────────────────────
REGION_SUSCEPTIBILITY = {
    "Northeast":  ["drought", "wildfire"],
    "Southeast":  ["flood", "gale", "storm"],
    "Amazon":     ["flood", "wildfire"],
    "South":      ["flood", "gale", "storm"],
    "CenterWest": ["drought", "wildfire", "flood"],
}

# ── Per-hazard action recommendation templates ───────────────────────────
ACTION_RECOMMENDATIONS = {
    "flood": (
        "Activate flood early warning systems in low-lying areas; "
        "pre-position emergency response teams; monitor river gauge levels."
    ),
    "drought": (
        "Issue water scarcity advisories to agricultural and municipal sectors; "
        "activate drought contingency plans; monitor reservoir levels."
    ),
    "wildfire": (
        "Increase fire patrol frequency in high-risk areas; "
        "coordinate with fire brigades; issue public fire-ban advisories."
    ),
    "gale": (
        "Issue strong-wind advisories; secure loose structures, signage and "
        "scaffolding; warn of fallen-tree and power-line hazards."
    ),
    "storm": (
        "Activate severe-storm / cyclone response; monitor storm surge in coastal "
        "areas; pre-position emergency assets and prepare evacuations."
    ),
}

# ── Hazard display labels (gale + storm together = "Extreme Wind") ───────
HAZARD_LABELS = {
    "flood": "Flood",
    "drought": "Drought",
    "wildfire": "Wildfire",
    "gale": "Gale",
    "storm": "Storm",
}

# Umbrella grouping for reporting.
HAZARD_GROUPS = {
    "Extreme Wind": ["gale", "storm"],
}

# ── Risk level color mapping ─────────────────────────────────────────────
RISK_COLORS = {
    "Low":    "#f4d03f",
    "Medium": "#e67e22",
    "High":   "#c0392b",
}
