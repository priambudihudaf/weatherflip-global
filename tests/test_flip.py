import unittest
from datetime import date,datetime,timedelta,timezone
from zoneinfo import ZoneInfo
from src.update import endpoints,summarize,merge,leaderboard,HOUR

class TestFlip(unittest.TestCase):
    def test_dst(self):
        self.assertEqual(len(endpoints(date(2025,3,30),ZoneInfo("Europe/Vienna"))),23)
        self.assertEqual(len(endpoints(date(2025,10,26),ZoneInfo("Europe/Vienna"))),25)
    def test_flip_and_gap(self):
        day=date(2025,1,1)
        ends=endpoints(day,ZoneInfo("UTC"))
        rows={t:(20,1,70,2) for t in [ends[0]-i*HOUR for i in (1,2,3)]+ends}
        rows[ends[0]]=(25,1,80,3)
        rows[ends[1]]=(18,2,85,4)
        c=dict(city_id="test",city="Test",country_iso3="XXX",timezone="UTC",proposed_climate_group="test")
        d,e=summarize(c,day,rows,{},"test")
        self.assertEqual(d["max_warming_1h_c"],5)
        self.assertEqual(d["max_cooling_1h_c"],-7)
        self.assertEqual(len(e),6)
        self.assertEqual(next(x for x in e if x["window_hours"]==1 and x["direction"]=="cooling")["precip_mm"],2)
        ranks,cov=leaderboard([d],e)
        self.assertEqual(cov[str(day)],1)
        self.assertEqual(len(ranks),3)
        del rows[ends[0]-3*HOUR]
        self.assertIsNone(summarize(c,day,rows,{},"test")[0])
    def test_upsert(self):
        self.assertEqual(merge([dict(id="x",v=1)],[dict(id="x",v=2)],("id",)),[dict(id="x",v=2)])
if __name__=="__main__":
    unittest.main()
