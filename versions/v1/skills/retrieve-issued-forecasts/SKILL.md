---
name: retrieve-issued-forecasts
description: Locate and assess existing GFS, AIFS, CFSv2, SEPRESS, and HazardDB physical-model forecast products during historical evidence discovery.
---

# Retrieve issued forecasts

1. Identify the relevant region, decision window, needed variable, and historical cutoff from the task. Use the `forecast` MCP server's `list_products` to locate already generated products. Supply an exact ISO 8601 initialization for GFS, AIFS, and CFSv2. For SEPRESS and HazardDB, use the appropriate configured product catalog. Narrow by product, lead, and ensemble member when needed.
2. Use `describe_product` with the returned product ID and its original selectors to confirm the exact edition. Keep initialization, issue, proven availability, retrieval, and validity separate. A valid period after the cutoff is normal. Initialization time or a later archive copy by itself does not establish historical availability. `unverified` remains a lead unless independent evidence proves the same edition was available by the cutoff. Exclude retrospective simulations, reforecasts, hindcasts, and reanalyses from as-issued forecast evidence.
3. Match product coverage and scale to the decision. GFS and AIFS can provide medium-range context. Use CFSv2 at the time resolution of the selected series or mean. Use public web sources for issued bulletins or outlooks that explain forecast values, provenance, and spatial or temporal limits. Record their exact editions separately.
4. Commit usable text, product metadata, and availability evidence under the existing Evidence contract. A catalog record establishes only the fields it documents. Use a published summary for numerical claims only where it actually reports the quantity, region, units, and window. Record a gap when only grid metadata is available and the needed forecast values are absent from the published material.

Forecast catalog operations are read-only. Raw NetCDF and GRIB files are not passed into the five-stage workflow. Model execution is disabled in experiments. If a catalog is unconfigured or unreachable, continue with the available authorized published sources and describe the missing input.
