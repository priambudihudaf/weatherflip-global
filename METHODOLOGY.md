# Methodology v0.3 (partitioned history; flip definition unchanged)

## Source and sampling
Request explicit model `ecmwf_ifs` from Open-Meteo archive API, no fallback to best-match. Hourly 2 m temperature (°C), precipitation (mm in preceding hour), 2 m relative humidity (%), 10 m wind speed (m/s). Fixed approximate city-centre coordinates, land cell selection, provider default elevation correction. Store returned coordinates/elevation and retrieval timestamp in daily rows. Grid estimates are not station measurements. Model upgrades, interpolation and terrain may affect changes; do not infer long-term trends without checks. Source documentation describes IFS availability since 2017; actual availability is tested at ingestion.

The 10 groups in cities.csv are proposed sampling strata, not confirmed classes. Verify against Beck et al. 1991–2020 1-km raster (DOI 10.1038/s41597-023-02549-6); keep candidate group separate from verified class, revise allocation explicitly if needed.

## Flip definition
For h = 1, 2, 3 elapsed hours, delta = T(t) - T(t-h). UTC timestamps are used for differences; the event is assigned to the local calendar date of its END using the city's IANA time zone. Windows may cross midnight. DST days have 23/25 (or other timezone-transition-dependent) hourly endpoints. For half-hour-offset locations the samples fall at :30 local; no artificial interpolation. Need every endpoint and preceding three temperature samples in the expected UTC grid; days with incomplete temperature coverage are not published. No interpolation or zero filling. Earliest UTC endpoint wins ties. Warming is strictly positive, cooling strictly negative; absent direction has empty value, not zero. A zero-only day has no signed events and an empty absolute flip.

Context: precipitation summed over the h preceding-hour intervals ending at t; RH change in percentage points (end minus start); maximum wind at sampled endpoints inclusive. Missing context remains blank. These are associations, not causes. Normal diurnal changes are included; this is not yet an anomaly or extreme-event index.

## Permanent hourly archive
`data/raw_hourly/YYYY/MM.parquet` (UTC year/month, Zstandard compression). Store unrounded hourly values returned by the API for accepted city-days and the preceding three hours needed for the flip windows, without extra request padding. Fields: timestamp_utc (UTC), city_id, temperature_2m, precipitation, relative_humidity_2m, wind_speed_10m, source_model, requested/returned coordinates, returned elevation (m), retrieved_at_utc. Units match the source request. Missing ancillary values are null; incomplete temperature days are not accepted. These are API point estimates, not native GRIB files or observations.

Upsert by city_id, timestamp_utc, source_model. Only touched UTC months are rewritten. Unchanged values and metadata retain their prior retrieval timestamp; revised values replace the prior row with the new retrieval timestamp. This is a latest-value archive, not a complete vintage store. Overlapping context hours may be revised when adjoining days are refreshed; old daily summaries outside the refresh window may then differ from a recomputation. Git commits preserve published snapshots. Daily output definitions are unchanged. Existing summaries from before archive deployment may lack hourly coverage until re-fetched.

## Outputs
daily_weatherflip.csv: city ID, city, country, local date, proposed group, verified class, expected/valid endpoints, six signed extrema (degrees C), returned grid metadata, model, retrieved UTC.
daily_events.csv: city/date/window/direction, signed delta, UTC and local start/end, endpoint temperatures, precipitation, RH change, max wind. Nulls represent absent direction or unavailable context.
daily_leaderboard.csv: one largest absolute event per city-date-window, ranked across cities with available complete rows (ties use city ID). Includes coverage count. Local-date comparisons are not synchronous UTC comparisons.
All CSVs are upserted by stable keys, recent days may be revised, Git history preserves commits (not all upstream vintages). Generated report uses the latest available date and explicitly labels its city coverage, including partial coverage. All source values are estimates.

## Historical partitions and backfill
Canonical derived data use `data/history/YYYY/MM/` (local date month) with the same three CSV filenames and schemas. Root CSVs are views of the latest 31 local calendar dates; earlier root records are migrated into the canonical partitions on first run. Raw Parquet months use UTC, so month boundaries need not match. A local month is complete in the backfill tracker when all expected date-city pairs have accepted daily records; the tracker is not an independent raw-data validation. Target begins 2017-01-02 to exclude incomplete boundary day at source start; the daily updater handles the most recent three completed local dates. Missing days remain visible as gaps. Each backfill run attempts at most four months, prioritizing untouched months and then partial months. Each successful attempt is committed separately in CI; an API error stops the batch. Existing partial data are retained. No model substitution or interpolation is performed.

## Limitations
Hourly model output can smooth short events. The sampling catalogue and method are preliminary; no observation validation, rarity threshold or exhaustive novelty audit. A fixed point is not a city-wide average.
