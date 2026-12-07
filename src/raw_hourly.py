"""Persist API hourly values for accepted city-days, partitioned by UTC month."""
from collections import defaultdict
from pathlib import Path
import math
import pyarrow as pa
import pyarrow.parquet as pq

SCHEMA = pa.schema([
    ("timestamp_utc", pa.timestamp("ms", tz="UTC")),
    ("city_id", pa.string()),
    ("temperature_2m", pa.float64()),
    ("precipitation", pa.float64()),
    ("relative_humidity_2m", pa.float64()),
    ("wind_speed_10m", pa.float64()),
    ("source_model", pa.string()),
    ("requested_latitude", pa.float64()),
    ("requested_longitude", pa.float64()),
    ("returned_latitude", pa.float64()),
    ("returned_longitude", pa.float64()),
    ("returned_elevation_m", pa.float64()),
    ("retrieved_at_utc", pa.timestamp("ms", tz="UTC")),
], metadata={
    b"source": b"ECMWF IFS via Open-Meteo Historical Weather API",
    b"units": b"temperature_2m:C; precipitation:mm preceding hour; relative_humidity_2m:%; wind_speed_10m:m/s",
    b"license": b"CC BY 4.0; see repository DATA_LICENSE.md",
})

def finite(value):
    if value is None or value == "":
        return None
    x = float(value)
    return x if math.isfinite(x) else None

def records(city, rows, timestamps, meta, model, retrieved):
    """Copy unrounded API values, including null ancillary fields."""
    from datetime import datetime
    for t in sorted(set(timestamps)):
        values = rows[t]
        yield dict(
            timestamp_utc=t, city_id=city["city_id"],
            temperature_2m=finite(values[0]), precipitation=finite(values[1]),
            relative_humidity_2m=finite(values[2]), wind_speed_10m=finite(values[3]),
            source_model=model, requested_latitude=finite(city["latitude"]),
            requested_longitude=finite(city["longitude"]),
            returned_latitude=finite(meta.get("latitude")),
            returned_longitude=finite(meta.get("longitude")),
            returned_elevation_m=finite(meta.get("elevation")),
            retrieved_at_utc=datetime.fromisoformat(retrieved),
        )

def key(row):
    return (row["city_id"], row["timestamp_utc"], row["source_model"])

def persist(root, incoming):
    """Upsert touched months only. Never remove unrelated prior keys.
    Identical values retain their existing retrieval time to avoid binary churn.
    """
    buckets = defaultdict(list)
    for row in incoming:
        t = row["timestamp_utc"]
        buckets[(t.year, t.month)].append(row)
    for (year, month), updates in sorted(buckets.items()):
        path = Path(root) / str(year) / f"{month:02d}.parquet"
        path.parent.mkdir(parents=True, exist_ok=True)
        existing = pq.read_table(path, schema=SCHEMA).to_pylist() if path.exists() else []
        combined = {key(row): row for row in existing}
        changed = False
        for row in updates:
            k = key(row)
            previous = combined.get(k)
            if previous is not None and all(previous[name] == row[name]
                    for name in SCHEMA.names if name != "retrieved_at_utc"):
                continue
            combined[k] = row
            changed = True
        if not changed:
            continue
        values = sorted(combined.values(), key=lambda r: (r["city_id"], r["timestamp_utc"], r["source_model"]))
        table = pa.Table.from_pylist(values, schema=SCHEMA)
        tmp = path.with_suffix(".tmp")
        pq.write_table(table, tmp, compression="zstd", version="2.6")
        tmp.replace(path)
        print(f"Hourly archive: {path.name} {year}, {len(values)} rows, {path.stat().st_size} bytes", flush=True)
