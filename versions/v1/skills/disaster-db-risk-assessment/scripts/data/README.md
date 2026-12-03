# Bundled report geography

`brazil_geography.json` is a small, offline GeoJSON reference asset used by
`report_maps.py`. It contains Brazil's national polygon (including the islands
represented at the source scale), all 26 states and the Federal District, and
22 intersecting river / lake-centreline features. The river features represent
18 distinct source names; they are cartographic reference lines, not discharge,
flood extent, catchment boundaries, or measured hydrological conditions.

## Source and licence

The source is **Natural Earth**, a primary publisher of public-domain geographic
data. All three datasets use longitude/latitude in WGS84 (EPSG:4326), at
**1:50 million** source scale. Retrieved 2026-10-27 from Natural Earth's AWS
download host. The [official cultural catalogue](https://www.naturalearthdata.com/downloads/50m-cultural-vectors/)
and [physical catalogue](https://www.naturalearthdata.com/downloads/50m-physical-vectors/)
identify dataset versions. Their [terms of use](https://www.naturalearthdata.com/about/terms-of-use/)
place the vector data in the public domain and permit modification and
redistribution. Attribution is retained in the figure and asset metadata.

| Dataset | Version | Download | Source ZIP SHA-256 |
| --- | --- | --- | --- |
| Admin 0 countries | 5.1.1 | [ZIP](https://naturalearth.s3.amazonaws.com/50m_cultural/ne_50m_admin_0_countries.zip) | `5fed433373581fa648920435f937d95f2d3c0200e067409c6478dcdf1b853139` |
| Admin 1 states/provinces | 5.1.1 | [ZIP](https://naturalearth.s3.amazonaws.com/50m_cultural/ne_50m_admin_1_states_provinces.zip) | `61f79e6705e62a55d6bcf698394295a589af5e24a4b2684c6519dd35c1300bf6` |
| Rivers/lake centrelines | 5.0.0 | [ZIP](https://naturalearth.s3.amazonaws.com/50m_physical/ne_50m_rivers_lake_centerlines.zip) | `c607d9d7e7702827a7996fff6dc17b87a338c5ed3b52d12c402e0c9669cc7b56` |

Natural Earth is a generalized world basemap, not an official cadastral boundary
dataset. No report should interpret these lines as precise legal boundaries.
The existing `south_america_outline.json` is a legacy asset; the new Brazil maps
do not use it.

## Reproduction and rendering contract

To rebuild the asset, download and verify the above archives, extract their
shapefiles, and read them with PyShp. Filter countries by `ADM0_A3 == "BRA"` and
states by `adm0_a3 == "BRA"`. Skip null shapes. Select river features with
`scalerank <= 5` intersecting the original Brazil polygon and intersect their
geometry with that polygon. Using Shapely, simplify every retained geometry
with a 0.015-degree tolerance and `preserve_topology=True`; orient polygon
exteriors counterclockwise and holes clockwise. Round coordinates to five
decimal places. Retain source names, ISO state codes, river scale ranks, and
the source metadata present in the asset. No geometry is invented or traced
from the visual references. Preprocessing dependencies are **not** needed at
report runtime.

The report renderer uses only the existing Matplotlib / NumPy / xarray stack.
It reads the bundled data without network access. Fields are rasterized at
240 dpi within an SVG; country/state/river paths and text stay vector. A real
country-polygon clip applies to the raster and geographic overlays, rather
than drawing a decorative outline over a rectangular field.

Maps display absolute forecast-period means of `PRECT_mm_day` (mm/day),
`TREFHT_max` (degrees Celsius after Kelvin conversion when applicable), and
`wind_speed` (m/s). Missing temperature units follow the existing forecast
reader's Kelvin contract; explicit Celsius is preserved, unsupported units
produce a missing-field panel. They are never presented as climatological
anomalies. Colour limits use finite forecast values within Brazil; all panels
share the geographic extent. No smoothing adds artificial spatial detail.

Circle markers locate the centres of the skill's configured analysis regions;
they do not delineate observed disaster footprints. Labels and markers appear
only on the precipitation panel to preserve readability of the other fields.
Marker outlines use the highest reported risk level for that region. Multiple
hazards in one region share one location marker; the report's signal table
retains the individual hazards and levels. Unknown regions are not guessed.
