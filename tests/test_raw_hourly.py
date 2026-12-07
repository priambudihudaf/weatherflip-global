import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
import pyarrow.parquet as pq
from src.raw_hourly import records, persist, SCHEMA

class TestHourlyArchive(unittest.TestCase):
    def test_partition_upsert_nulls_and_idempotence(self):
        t = datetime(2026, 11, 30, 23, tzinfo=timezone.utc)
        u = t + timedelta(hours=1)
        v = u + timedelta(hours=1)
        city = dict(city_id="x", latitude="1.25", longitude="2.5")
        meta = dict(latitude=1.2, longitude=2.4, elevation=10)
        first = "2026-12-02T00:00:00+00:00"
        later = "2026-12-03T00:00:00+00:00"
        rows = {t:(20.12345, None, 80, 2), u:(21, 0, 70, 3)}
        with tempfile.TemporaryDirectory() as root:
            persist(root, records(city, rows, [t,u], meta, "ecmwf_ifs", first))
            nov = Path(root)/"2026"/"11.parquet"
            dec = Path(root)/"2026"/"12.parquet"
            before = nov.read_bytes()
            r = pq.read_table(nov).to_pylist()[0]
            self.assertEqual(r["temperature_2m"], 20.12345)
            self.assertIsNone(r["precipitation"])
            self.assertEqual(pq.read_schema(nov), SCHEMA)
            persist(root, records(city, rows, [t], meta, "ecmwf_ifs", later))
            self.assertEqual(nov.read_bytes(), before)
            rows[u] = (22, 1, 72, 3)
            rows[v] = (23, None, None, 4)
            persist(root, records(city, rows, [u,v], meta, "ecmwf_ifs", later))
            got = pq.read_table(dec).to_pylist()
            self.assertEqual(len(got), 2)
            self.assertEqual(got[0]["temperature_2m"], 22)
            self.assertEqual(got[0]["retrieved_at_utc"].isoformat(), later)
            self.assertEqual(nov.read_bytes(), before)

if __name__ == "__main__":
    unittest.main()
