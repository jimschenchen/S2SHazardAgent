"""Offline, print-sized Brazil maps for the hazard report.

Fields are absolute forecast-period means, never anomalies. The bundled Natural
Earth geometry clips both raster fields and vector overlays to Brazil. See
``data/README.md`` for source versions, licensing and transformation details.
"""
from __future__ import annotations

import base64
from functools import lru_cache
from io import BytesIO
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
from matplotlib import font_manager, pyplot as plt
from matplotlib.collections import LineCollection
from matplotlib.colors import LinearSegmentedColormap
from matplotlib.patches import PathPatch
from matplotlib.path import Path as MplPath
from matplotlib.ticker import MaxNLocator
import numpy as np

from hazard_config import BRAZIL_REGIONS, RISK_COLORS


GEOGRAPHY_PATH = Path(__file__).parent / "data" / "brazil_geography.json"
MAP_EXTENT = (-75.0, -33.0, -35.0, 7.0)
FIELD_SPECS = (
    ("PRECT_mm_day", "Mean precipitation", "mm/day", ("#f5faf3", "#b4dfcd", "#3d9db1", "#164c80")),
    ("TREFHT_max", "Mean daily maximum", "°C", ("#fff8db", "#ffd270", "#f18143", "#b42e32")),
    ("wind_speed", "Mean wind speed", "m/s", ("#f3f2fa", "#bcb7db", "#6a77b5", "#284a77")),
)
REGION_LABELS = {
    "Amazon": ("Amazon", (-4, 1.8)),
    "Northeast": ("Northeast", (-4, 1.8)),
    "CenterWest": ("Central-West", (-5.5, 1.8)),
    "Southeast": ("Southeast", (2.5, -3.5)),
    "South": ("South", (-5, -3)),
}


@lru_cache(maxsize=1)
def _geography():
    return json.loads(GEOGRAPHY_PATH.read_text(encoding="utf-8"))


def _polygons(geometry):
    if geometry["type"] == "Polygon":
        return [geometry["coordinates"]]
    if geometry["type"] == "MultiPolygon":
        return geometry["coordinates"]
    return []


def _country_geometry():
    return next(f["geometry"] for f in _geography()["features"] if f["properties"]["layer"] == "country")


def _polygon_path(geometry):
    # The asset stores CCW exterior rings and CW holes for SVG's nonzero fill.
    vertices, codes = [], []
    for polygon in _polygons(geometry):
        for ring in polygon:
            points = list(ring)
            if points[0] != points[-1]:
                points.append(points[0])
            vertices.extend(points)
            codes.extend([MplPath.MOVETO] + [MplPath.LINETO] * (len(points) - 2) + [MplPath.CLOSEPOLY])
    return MplPath(np.asarray(vertices, dtype=float), np.asarray(codes, dtype=np.uint8))


def _inside_country(lons, lats):
    """Point mask for limits/data availability; drawing uses exact polygon clips."""
    x, y = np.broadcast_arrays(lons, lats)
    points = np.column_stack((x.ravel(), y.ravel()))
    inside = np.zeros(len(points), dtype=bool)
    for polygon in _polygons(_country_geometry()):
        part = MplPath(polygon[0]).contains_points(points)
        for hole in polygon[1:]:
            part &= ~MplPath(hole).contains_points(points)
        inside |= part
    return inside.reshape(x.shape)


def _line_segments(geometry):
    if geometry["type"] == "LineString":
        return [geometry["coordinates"]]
    if geometry["type"] == "MultiLineString":
        return geometry["coordinates"]
    return [ring for polygon in _polygons(geometry) for ring in polygon]


def _prepare_field(ds, name):
    """Return sorted lon/lat/data without mutating the supplied Dataset.

    PRECT_mm_day and wind_speed follow the forecast-reader's mm/day and m/s
    contract. TREFHT_max without units follows its legacy Kelvin contract;
    explicit Celsius is retained, and unsupported temperature units are omitted.
    Extra non-singleton dimensions are not silently averaged.
    """
    if ds is None or name not in ds or "lat" not in ds.coords or "lon" not in ds.coords:
        return None
    field = ds[name]
    units = str(field.attrs.get("units", "")).strip().lower().replace(" ", "_")
    if "time" in field.dims:
        field = field.mean(dim="time", skipna=True, keep_attrs=True)
    field = field.squeeze(drop=True)
    if set(field.dims) != {"lat", "lon"} or field.lat.ndim != 1 or field.lon.ndim != 1:
        return None
    lon = ((np.asarray(field.lon.values, dtype=float) + 180) % 360) - 180
    lat = np.asarray(field.lat.values, dtype=float)
    if len(lon) < 2 or len(lat) < 2 or not np.isfinite(lon).all() or not np.isfinite(lat).all():
        return None
    lon_order, lat_order = np.argsort(lon), np.argsort(lat)
    lon, lat = lon[lon_order], lat[lat_order]
    if np.any(np.diff(lon) <= 0) or np.any(np.diff(lat) <= 0):
        return None
    values = np.asarray(field.transpose("lat", "lon").values, dtype=float)[np.ix_(lat_order, lon_order)]
    if name == "TREFHT_max":
        if units in {"", "k", "kelvin", "degk", "degree_kelvin", "degrees_kelvin"}:
            values = values - 273.15
        elif units not in {"c", "°c", "degc", "celsius", "degree_celsius", "degrees_celsius", "degrees_c", "degree_c"}:
            return None
    inside = _inside_country(lon[None, :], lat[:, None])
    if not np.any(inside & np.isfinite(values)):
        return None
    return lon, lat, values, inside


def _field_limits(values, inside, name):
    valid = values[inside & np.isfinite(values)]
    low, high = float(valid.min()), float(valid.max())
    if name != "TREFHT_max":
        low = min(0.0, low)
    if np.isclose(low, high):
        high = low + max(1.0, abs(low) * 0.05)
    return low, high


def _draw_geography(ax, country_path):
    clip = PathPatch(country_path, transform=ax.transData, facecolor="#f1f5f7", edgecolor="none", zorder=1)
    clip.set_gid("brazil-country-clip")
    ax.add_patch(clip)
    for layer, color, width, alpha in [("state", "#3e5964", 0.34, 0.62), ("river", "#307fa4", 0.48, 0.8)]:
        segments = [line for f in _geography()["features"] if f["properties"]["layer"] == layer for line in _line_segments(f["geometry"])]
        lines = LineCollection(segments, colors=color, linewidths=width, alpha=alpha, zorder=3)
        lines.set_clip_path(clip)
        lines.set_gid(f"brazil-{layer}-lines")
        ax.add_collection(lines)
    border = PathPatch(country_path, transform=ax.transData, facecolor="none", edgecolor="#254b5a", linewidth=0.65, zorder=4)
    border.set_gid("brazil-country-border")
    ax.add_patch(border)
    return clip


def _draw_signals(ax, signals, lang):
    by_region = {}
    severity = {"Low": 1, "Medium": 2, "High": 3}
    for signal in signals or []:
        region = signal.get("region")
        if region not in BRAZIL_REGIONS:
            continue
        current = by_region.get(region)
        if current is None or severity.get(signal.get("risk_level"), 0) > severity.get(current.get("risk_level"), 0):
            by_region[region] = signal
    for region, signal in by_region.items():
        lat_slice, lon_slice = BRAZIL_REGIONS[region]
        x, y = (lon_slice.start + lon_slice.stop) / 2, (lat_slice.start + lat_slice.stop) / 2
        if not bool(_inside_country(x, y)):
            continue
        label, offset = REGION_LABELS[region]
        color = RISK_COLORS.get(signal.get("risk_level"), "#254b5a")
        ax.plot(x, y, marker="o", markersize=4.2, markerfacecolor="white", markeredgecolor=color, markeredgewidth=1.25, linestyle="none", zorder=6)
        ax.annotate(label, (x, y), xytext=(x + offset[0], y + offset[1]),
                    fontsize=8.2, color="#163846", ha="center", va="center", zorder=7,
                    bbox={"boxstyle": "round,pad=0.12", "fc": "white", "ec": "none", "alpha": .88},
                    arrowprops={"arrowstyle": "-", "color": color, "lw": .6, "shrinkA": 1, "shrinkB": 3})


def _to_svg_uri(fig):
    output = BytesIO()
    fig.savefig(output, format="svg", dpi=240, facecolor="white", metadata={"Date": None})
    return "data:image/svg+xml;base64," + base64.b64encode(output.getvalue()).decode("ascii")


def make_spatial_fig(ds, signals, lang="en"):
    """Return a three-panel absolute-field SVG data URI, or None if none exist.

    Designed at 175 mm wide; map text stays approximately 8 pt in the A4 brief.
    Missing fields remain visibly empty rather than being synthesized. Region
    centre markers appear only on the first panel to leave two fields unobscured.
    """
    prepared = {name: _prepare_field(ds, name) for name, *_ in FIELD_SPECS}
    if not any(value is not None for value in prepared.values()):
        return None
    available_fonts = {font.name for font in font_manager.fontManager.ttflist}
    cjk = next((name for name in ("Noto Sans CJK SC", "Noto Sans SC", "PingFang SC", "Arial Unicode MS") if name in available_fonts), None)
    style = {"font.family": ([cjk] if cjk else []) + ["DejaVu Sans", "sans-serif"], "font.size": 8.2,
             "svg.fonttype": "none", "axes.unicode_minus": False, "axes.linewidth": .4,
             "xtick.color": "#637782", "ytick.color": "#637782"}
    with plt.rc_context(style):
        fig = plt.figure(figsize=(175 / 25.4, 82 / 25.4))
        try:
            country_path = _polygon_path(_country_geometry())
            for index, (name, title, unit, colors) in enumerate(FIELD_SPECS):
                left = .047 + index * .322
                ax = fig.add_axes([left, .26, .294, .64])
                ax.set_facecolor("#f6fafc")
                clip = _draw_geography(ax, country_path)
                field = prepared[name]
                if field is not None:
                    lon, lat, values, inside = field
                    vmin, vmax = _field_limits(values, inside, name)
                    mesh = ax.pcolormesh(lon, lat, np.ma.masked_invalid(values), shading="auto", cmap=LinearSegmentedColormap.from_list(name, colors),
                                         vmin=vmin, vmax=vmax, rasterized=True, zorder=2)
                    mesh.set_clip_path(clip)
                    mesh.set_gid(f"forecast-{name}")
                    cax = fig.add_axes([left + .018, .155, .26, .025])
                    bar = fig.colorbar(mesh, cax=cax, orientation="horizontal")
                    bar.locator = MaxNLocator(nbins=3, min_n_ticks=3)
                    bar.update_ticks()
                    bar.ax.tick_params(labelsize=8.2, length=2, pad=1.5)
                    bar.outline.set_edgecolor("#b7c9d0")
                    bar.outline.set_linewidth(.4)
                    bar.set_label(unit, fontsize=8.3, labelpad=2, color="#284d5b")
                else:
                    ax.text(.5, .5, "No valid field", ha="center", va="center", transform=ax.transAxes, fontsize=9,
                            bbox={"facecolor": "white", "edgecolor": "none", "pad": 4}, color="#617783", zorder=5)
                ax.set_xlim(MAP_EXTENT[:2])
                ax.set_ylim(MAP_EXTENT[2:])
                ax.set_aspect(1 / np.cos(np.deg2rad(-14)))
                ax.set_xticks([-70, -50, -35], ["70°W", "50°W", "35°W"])
                ax.set_yticks([-30, -15, 0], ["30°S", "15°S", "0°"] if index == 0 else [])
                ax.tick_params(axis="both", labelsize=8.2, length=2, pad=2)
                ax.grid(color="#ccdce4", linewidth=.35, alpha=.65, linestyle=":", zorder=0)
                for spine in ax.spines.values():
                    spine.set_edgecolor("#d4e0e6")
                if name == "TREFHT_max":
                    title += "\ntemperature"
                ax.set_title(title, fontsize=9, fontweight="bold", color="#123946", pad=7, y=1.0)
                if index == 0:
                    _draw_signals(ax, signals, lang)
            fig.text(.047, .025, "Brazil · Natural Earth 1:50m · Dots locate signal-region centres", fontsize=8.1, color="#637782")
            return _to_svg_uri(fig)
        finally:
            plt.close(fig)
