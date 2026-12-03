"""Canonical event catalog shared by pipeline, UI, and CLI."""

from __future__ import annotations

from typing import Dict, List, Optional


EVENT_NAME_ALIASES: Dict[str, List[str]] = {
    "Flood": ["Flood", "Floods"],
    "Tropical_cyclone": ["Tropical_cyclone"],
    "Wind_gust": ["Wind_gust", "Wind gust"],
    "Gale": ["Gale"],
    "Heat_wave": ["Heat_wave", "Heat wave"],
    "Wildfire": ["Wildfire", "WildFire", "wildfire"],
    "Blizzard_/_Winter_storm": ["Blizzard_/_Winter_storm"],
    "Derecho": ["Derecho"],
    "Extra-tropical_storm": ["Extra-tropical_storm"],
    "Hailstorms": ["Hailstorms"],
    "Lightning_/_Thunderstorms": ["Lightning_/_Thunderstorms"],
    "Sand_/_Dust_storm": ["Sand_/_Dust_storm"],
    "Storm_(General)": ["Storm_(General)"],
    "Tornado": ["Tornado"],
    "Cold_wave": ["Cold_wave"],
    "Severe_winter_conditions": ["Severe_winter_conditions"],
    "Extreme_precipitation": ["Extreme_precipitation"],
    "Earthquakes": ["Earthquakes"],
    "Volcanoes": ["Volcanoes"],
    "Tsunamis": ["Tsunamis"],
    "Landslide": ["Landslide", "Landslides"],
    "Subsidence": ["Subsidence"],
    "Sinkholes": ["Sinkholes"],
    "Storm_surge": ["Storm_surge"],
    "Seiches": ["Seiches"],
    "Drought": ["Drought"],
    "Other": ["Other"],
}

EVENT_OPTIONS: List[str] = [
    "Flood",
    "Tropical_cyclone",
    "Gale",
    "Heat_wave",
    "Wildfire",
    "Landslide",
    "Drought",
]

EVENT_ALIAS_TO_CANONICAL: Dict[str, str] = {
    alias: canonical
    for canonical, aliases in EVENT_NAME_ALIASES.items()
    for alias in aliases
}


def _normalize_event_lookup_key(value: str) -> str:
    return str(value).strip().replace(" ", "_").casefold()


EVENT_NORMALIZED_ALIAS_TO_CANONICAL: Dict[str, str] = {
    _normalize_event_lookup_key(alias): canonical
    for canonical, aliases in EVENT_NAME_ALIASES.items()
    for alias in aliases
}

EVENT_TO_DISASTER_SUBTYPE: Dict[str, str] = {
    "Blizzard_/_Winter_storm": "Blizzard / Winter storm",
    "Derecho": "Derecho",
    "Extra-tropical_storm": "Extra-tropical storm",
    "Hailstorms": "Hailstorms",
    "Lightning_/_Thunderstorms": "Lightning / Thunderstorms",
    "Sand_/_Dust_storm": "Sand / Dust storm",
    "Storm_(General)": "Storm (General)",
    # Wind_gust + Gale are unified downstream into the "Gale" hazard
    # (main type "Extreme Wind", subtype "Gale"). Both fetch tags map to subtype "Gale".
    "Wind_gust": "Gale",
    "Gale": "Gale",
    "Tornado": "Tornado",
    "Tropical_cyclone": "Tropical cyclone",
    "Cold_wave": "Cold wave",
    "Heat_wave": "Heat wave",
    "Severe_winter_conditions": "Severe winter conditions",
    "Extreme_precipitation": "Extreme precipitation",
    "Earthquakes": "Earthquakes",
    "Volcanoes": "Volcanoes",
    "Tsunamis": "Tsunamis",
    "Landslide": "Landslides",
    "Subsidence": "Subsidence",
    "Sinkholes": "Sinkholes",
    "Flood": "Floods",
    "Floods": "Floods",
    "Storm_surge": "Storm surge",
    "Seiches": "Seiches",
    "Drought": "Drought",
    "Wildfire": "Wildfire",
    "WildFire": "Wildfire",
    "Other": "Other",
}


def canonicalize_event_name(event: str) -> str:
    """Return the canonical event label used across UI, CLI, and logs."""

    raw = str(event)
    if raw in EVENT_ALIAS_TO_CANONICAL:
        return EVENT_ALIAS_TO_CANONICAL[raw]
    return EVENT_NORMALIZED_ALIAS_TO_CANONICAL.get(_normalize_event_lookup_key(raw), raw)


def candidate_event_names(event: str) -> List[str]:
    """Return canonical + alias variants for lookup against legacy rows."""

    canonical = canonicalize_event_name(event)
    aliases = EVENT_NAME_ALIASES.get(canonical, [canonical])
    names: List[str] = []
    for value in [canonical, *aliases, str(event)]:
        if value and value not in names:
            names.append(value)
    return names


def get_disaster_subtype_for_event(event: str) -> Optional[str]:
    value = EVENT_TO_DISASTER_SUBTYPE.get(canonicalize_event_name(event))
    if not value:
        return None
    return value


# Composite downstream hazards whose P1 *fetch* + P2 *segmentation* fan out across
# several atomic concepts, while P3/P4 run once under the canonical label.
#
# Currently empty: ``Wind_gust`` is aborted (see ABORTED_EVENT_TYPES), so ``Gale`` is a
# standalone keyword-fetched hazard (see EVENT_FETCH_SPEC) with no upstream fan-out.
EVENT_UPSTREAM_FETCH_MEMBERS: Dict[str, List[str]] = {}


# Retired / aborted event types: kept as recognized aliases so legacy rows still
# resolve, but they are NOT selectable/active and must never be fetched or re-run.
#
# "Wind_gust": the narrow ``wiki/Wind_gust`` concept (256 articles all-time, and its
# downstream was the generic "Storm (General)" catch-all) was superseded by the
# keyword-fetched "Gale" hazard (Extreme Wind.Gale). Existing Wind_gust events are
# left in place, untouched, and flagged aborted here.
ABORTED_EVENT_TYPES = frozenset({"Wind_gust"})


def is_aborted_event_type(event: str) -> bool:
    """True if an event type has been retired/aborted (legacy data only)."""

    return canonicalize_event_name(event) in ABORTED_EVENT_TYPES


def fetch_members_for_event(event: str) -> List[str]:
    """Return the P1/P2 fetch member events for an event.

    Composite hazards (e.g. ``"Gale"``) fan out to several atomic fetch concepts;
    every other event returns just itself (canonicalized). Order preserved, deduped.
    """

    canonical = canonicalize_event_name(event)
    members = EVENT_UPSTREAM_FETCH_MEMBERS.get(canonical)
    if not members:
        return [canonical]
    resolved: List[str] = []
    for member in members:
        canonical_member = canonicalize_event_name(member)
        if canonical_member not in resolved:
            resolved.append(canonical_member)
    return resolved


# P1 fetch specification per event. Unlisted events default to an EventRegistry
# *concept* query on ``https://en.wikipedia.org/wiki/<canonical>``. Listed events
# override this — e.g. a *keyword* query, used when the wiki concept is noisy.
#
# "Gale": the ``wiki/Gale`` concept is dominated by "Vila Galé" (a Portuguese hotel
# chain) in por sources (~40% hotel, ~2% wind), so fetch wind events by Portuguese
# title keywords instead. (~85% precision, ~1.8k/yr in 2025 vs ~0 for the concept.)
EVENT_FETCH_SPEC: Dict[str, Dict[str, object]] = {
    "Gale": {
        "mode": "keyword",
        "keywords": [
            "vendaval",
            "ventania",
            "rajada de vento",
            "vento forte",
            "temporal de vento",
            "vento extremo",
            "ventos extremos",
        ],
        "keyword_loc": "title",
    },
}


def fetch_spec_for_event(event: str) -> Dict[str, object]:
    """Return the P1 fetch spec for an event.

    Default: ``{"mode": "concept", "concept_uri": wiki/<canonical>}``. Events in
    ``EVENT_FETCH_SPEC`` override it (e.g. ``{"mode": "keyword", "keywords": [...],
    "keyword_loc": "title"}``). The keyword sets are language-specific (currently
    Portuguese); concept queries are language-agnostic.
    """

    canonical = canonicalize_event_name(event)
    spec = EVENT_FETCH_SPEC.get(canonical)
    if spec:
        return dict(spec)
    return {
        "mode": "concept",
        "concept_uri": f"https://en.wikipedia.org/wiki/{canonical}",
    }
