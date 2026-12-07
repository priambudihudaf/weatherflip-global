import tempfile
import unittest
from datetime import date
from pathlib import Path
from src.history import publish, month_path
from src.backfill import intervals, coverage
from src.update import read_csv,write_csv,merge,leaderboard

class TestHistory(unittest.TestCase):
    def test_partition_migration_recent_and_resume(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            def daily(day):
                return dict(date=day,city_id="x")
            def event(day):
                return dict(date=day,city_id="x",city="X",country_iso3="XXX",
                            window_hours=1,direction="warming",delta_c=2,end_local=day)
            latest="2026-12-05"
            old="2017-01-02"
            write_csv(root/"daily_weatherflip.csv",[daily(latest)])
            write_csv(root/"daily_events.csv",[event(latest)])
            args=(read_csv,write_csv,merge,leaderboard)
            publish(root,[daily(old)],[event(old)],*args)
            self.assertEqual(read_csv(root/"daily_weatherflip.csv"),[daily(latest)])
            self.assertEqual(read_csv(month_path(root,"2017-01")/"daily_weatherflip.csv"),[daily(old)])
            self.assertEqual(read_csv(month_path(root,"2026-12")/"daily_weatherflip.csv"),[daily(latest)])
            publish(root,[daily(old)],[event(old)],*args)
            self.assertEqual(coverage(root,[dict(city_id="x")],date(2017,1,2),date(2017,1,3)),(1,2))
            self.assertEqual(len(read_csv(month_path(root,"2017-01")/"daily_events.csv")),1)
    def test_month_intervals(self):
        self.assertEqual(list(intervals(date(2020,2,28),date(2020,3,2))),
                         [(date(2020,2,28),date(2020,2,29)),(date(2020,3,1),date(2020,3,2))])

if __name__=="__main__":
    unittest.main()
