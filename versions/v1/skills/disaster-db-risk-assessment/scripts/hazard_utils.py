"""
hazard_utils.py — Shared utilities for the disaster-db-risk-assessment skill.

Forecast I/O (load_forecast / compute_derived / weekly_means) is NOT defined here:
it lives in the base skill `disaster-db-forecast-reader` (scripts/forecast_io.py)
and is imported below, so both skills share one implementation. This module keeps
the hazard-specific bits: the signal dataclass, anomaly→risk helpers, and the
disaster-database interface.
"""

import os
import sys
from typing import Optional
from dataclasses import dataclass


# ── Forecast I/O comes from the base forecast-reader skill ───────────────
def _forecast_reader_scripts() -> str:
    # .../skills/disaster-db-risk-assessment/scripts/this  →  skills/
    skills_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return os.path.join(skills_dir, "disaster-db-forecast-reader", "scripts")


sys.path.insert(0, _forecast_reader_scripts())
from forecast_io import (  # noqa: E402  (re-exported for backward-compatible imports)
    compute_derived,
    load_forecast,
    load_forecast_set,
    subset_region,
    weekly_means,
)


# ── Data classes ─────────────────────────────────────────────────────────

@dataclass
class HazardSignal:
    hazard: str            # "flood" | "drought" | "wildfire" | "gale" | "storm"
    region: str
    risk_level: str        # "Low" | "Medium" | "High"
    anomaly_values: dict
    peak_week: int
    detection_mode: str    # "sigma" | "raw_threshold"

    def to_dict(self) -> dict:
        return {
            "hazard": self.hazard,
            "region": self.region,
            "risk_level": self.risk_level,
            "peak_week": self.peak_week,
            "anomaly_values": self.anomaly_values,
            "detection_mode": self.detection_mode,
        }


# ── Anomaly → risk helpers ───────────────────────────────────────────────

def anomaly_sigma(val: float, mean: float, std: float) -> float:
    """Compute standardized anomaly."""
    if std == 0:
        return 0.0
    return (val - mean) / std


def sigma_to_risk(sigma: float, direction: str = "positive") -> str:
    """Convert sigma value to risk level string."""
    s = abs(sigma)
    if direction == "positive":
        if s >= 2.5:
            return "High"
        if s >= 1.5:
            return "Medium"
        return "Low"
    else:
        if sigma <= -2.5:
            return "High"
        if sigma <= -1.5:
            return "Medium"
        return "Low"


# ── Disaster database interface ──────────────────────────────────────────

class DisasterDatabase:
    """
    Minimal interface expected by the skill. The live implementation is
    hazard_db_supabase.SupabaseDisasterDatabase; this base raises so callers can
    fall back to placeholder output when no backend is connected.
    """

    def query_historical_events(
        self,
        region: str,
        hazard_type: str,
        months: Optional[list[int]] = None,
        min_severity: Optional[str] = None,
    ) -> list[dict]:
        """
        Returns list of event dicts:
          {"year", "month", "severity", "deaths",
           "economic_loss_usd", "description"}
        """
        raise NotImplementedError

    def get_region_statistics(
        self,
        region: str,
        hazard_type: str,
    ) -> dict:
        """
        Returns aggregate stats:
          {"total_events", "annual_frequency", "seasonal_distribution",
           "severity_breakdown", "total_deaths", "avg_deaths_per_event",
           "total_economic_loss_usd", "avg_loss_per_event_usd",
           "trend", "most_affected_states"}
        """
        raise NotImplementedError

    def find_analog_events(
        self,
        region: str,
        hazard_type: str,
        anomaly_fingerprint: dict,
        top_n: int = 2,
    ) -> list[dict]:
        """
        Returns top_n historical events ranked by recorded impact.
        Same schema as query_historical_events, plus "similarity_score".
        """
        raise NotImplementedError


def placeholder_stats() -> dict:
    """Return placeholder structure when DB is not connected."""
    return {
        "total_events": "N/A",
        "annual_frequency": "N/A",
        "seasonal_distribution": {},
        "severity_breakdown": {},
        "total_deaths": "N/A",
        "avg_deaths_per_event": "N/A",
        "total_economic_loss_usd": "N/A",
        "avg_loss_per_event_usd": "N/A",
        "trend": "N/A",
        "most_affected_states": [],
        "_placeholder": True,
    }


__all__ = [
    "HazardSignal",
    "DisasterDatabase",
    "anomaly_sigma",
    "sigma_to_risk",
    "placeholder_stats",
    "load_forecast",
    "load_forecast_set",
    "compute_derived",
    "weekly_means",
    "subset_region",
]
