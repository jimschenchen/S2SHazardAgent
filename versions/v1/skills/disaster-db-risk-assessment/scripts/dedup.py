"""
dedup.py — LLM second-pass de-duplication of historical disaster events.

The event_group merge in the DB is a heuristic first pass; residual cross-group
duplicates remain (the same real-world disaster reported as several groups, or
cumulative updates summed across time). On a BOUNDED candidate set (tens of
events) an LLM is a good entity-resolver for those residuals.

Design rule: the LLM only decides the CLUSTERING (which event indices are the
same disaster). The impact NUMBERS are computed from our own data (max within a
cluster) by the caller — the model never invents figures. Output is validated;
on any failure the caller keeps the un-deduped set.

Pure clustering helpers are retained. The provider factory is explicitly disabled
in portable v001; no chat-model configuration or provider credentials are bundled.
"""

from __future__ import annotations

import json
import re
import sys
from functools import partial
from pathlib import Path
from typing import Any, Callable, Optional

MAX_TOKENS = 1500

_SYSTEM = (
    "You de-duplicate historical disaster records. You are given a numbered list of "
    "events that are all the SAME hazard type in the SAME region. Group the indices "
    "that refer to the SAME real-world disaster — i.e. one event reported multiple "
    "times, or cumulative/updated figures of one ongoing event. Two genuinely "
    "separate disasters (different dates far apart, or clearly different locations) "
    "go in SEPARATE groups. Rules: every index appears in exactly ONE group; use the "
    "exact integer indices given; do not invent indices. Respond with ONLY a JSON "
    'object: {"clusters": [[0,3], [1], [2,4,5], ...]} and nothing else.'
)


def _compact(events: list[dict[str, Any]]) -> str:
    lines = []
    for i, e in enumerate(events):
        when = f"{e.get('year') or '?'}-{e.get('month') or '?'}"
        loc = str(e.get("location") or "")[:70]
        desc = str(e.get("description") or "")[:90]
        deaths = e.get("deaths")
        lines.append(f"{i} | {when} | deaths={deaths} | {loc} | {desc}")
    return "\n".join(lines)


def _parse_clusters(text: str, n: int) -> list[list[int]]:
    """Parse + validate the model's clusters into a partition of range(n)."""
    data = None
    try:
        data = json.loads(text)
    except Exception:
        m = re.search(r"\{.*\}", text, re.DOTALL)
        if m:
            try:
                data = json.loads(m.group(0))
            except Exception:
                data = None
    raw = (data or {}).get("clusters") if isinstance(data, dict) else None
    if not isinstance(raw, list):
        raise ValueError("no clusters in model output")

    seen: set[int] = set()
    valid: list[list[int]] = []
    for grp in raw:
        if not isinstance(grp, list):
            continue
        members = []
        for idx in grp:
            try:
                k = int(idx)
            except (TypeError, ValueError):
                continue
            if 0 <= k < n and k not in seen:
                seen.add(k)
                members.append(k)
        if members:
            valid.append(members)
    # Anything the model dropped becomes its own (distinct) cluster — never lose events.
    for i in range(n):
        if i not in seen:
            valid.append([i])
    return valid


def _llm_cluster(
    events: list[dict[str, Any]], *, model: Any, hazard: str = "", region: str = ""
) -> list[list[int]]:
    n = len(events)
    if n < 2:
        return [[i] for i in range(n)]
    resp = model.invoke([
        {"role": "system", "content": _SYSTEM},
        {
            "role": "user",
            "content": (
                f"Hazard: {hazard}; Region: {region}\n"
                f"Events ({n}):\n{_compact(events)}\n\n"
                "Return the clusters JSON."
            ),
        },
    ])
    content = resp.content
    text = content if isinstance(content, str) else "".join(
        str(block.get("text", "")) for block in content
        if isinstance(block, dict) and block.get("type") == "text"
    )
    return _parse_clusters(text, n)


def make_deduper() -> Optional[Callable[..., list[list[int]]]]:
    """Provider-backed dedup is not bundled in portable v001."""
    raise RuntimeError("Optional LLM dedup is unavailable in portable v001; provider integration was not packaged")


__all__ = ["make_deduper"]
