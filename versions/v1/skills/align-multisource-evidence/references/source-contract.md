# Source record contract

One row per distinguishable source/version. CSV fields:

`source_id, source_type, title, publisher, url_or_original_path, local_path, sha256, published_at, available_at, retrieved_at, observed_or_valid_from, observed_or_valid_to, forecast_init, timezone, geography, object_or_population, variable, unit, denominator, phase, admission_status, locator, supports_claim_ids, limitations`

Use ISO 8601 with UTC offset when the date/time and source timezone are supported. Empty fields mean unknown or not applicable as explained in `limitations`, never zero. `source_type` may be database, forecast, observation, remote_sensing, sector_record, field_information or reference. `admission_status` is admitted, unresolved or excluded; an analyst cannot silently promote unresolved input to admitted.

Preserve the source's time precision. A business timezone does not establish the timezone of an unzoned source timestamp. Keep a date-only value date-only; preserve a reported clock value without inventing an offset, and mark its timezone unknown in the record. Convert only a supported source zone. If alternative interpretations matter, state the evidenced assumptions and their consequences; do not serialize one branch as an observed timestamp. A proposed conservative review time is a service choice, not a verified official expiry. Check that prose, action tables and machine-readable fields retain the same uncertainty.

For an observation that informs a current decision, calculate its age relative to issue and review when supported. If measurement time is an interval, give an age interval with the interval convention stated. If the zone or time bounds cannot be supported, retain an unresolved age and name the required confirmation instead of assigning a precise age. Publication time is not a substitute for measurement time.

`available_at` is the earliest supported availability time, not automatically `retrieved_at` or the observation date. Record publisher metadata vs archived-byte evidence in limitations. A later source can be admitted for a later update while excluded from the initial report.

Claims cite source IDs plus locators. Derived results cite source IDs and their calculation path. A database aggregate inherits the eligible source set and query, not merely the current query timestamp. Current DB history tools do not implement a complete historical as-of filter; use organizer-approved snapshots for historical initial reports.

For observations and forecasts, retain the actual valid period and data coverage. An eight-week detector cannot establish a complete assessment of a one-day service window from one day of data. For physical process claims, name the measured/modelled variables and which intermediate links remain unobserved.

Locate each adopted forecast accumulation window relative to the service issue time. If the window starts before issue, identify that pre-issue overlap and the remaining interval. A whole-window total cannot be relabeled as rain remaining after issue, and duration ratios alone do not recover the future subtotal without the underlying time sequence.
