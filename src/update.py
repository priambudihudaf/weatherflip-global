"""WeatherFlip ingestion and daily aggregation. No synthetic production records."""
import argparse
import csv
import math
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
import requests
from src.raw_hourly import records as hourly_records, persist as persist_hourly

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
API = "https://archive-api.open-meteo.com/v1/archive"
MODEL = "ecmwf_ifs"
VARS = ["temperature_2m", "precipitation", "relative_humidity_2m", "wind_speed_10m"]
HOUR = timedelta(hours=1)
UTC = timezone.utc

def read_csv(path):
    if not path.exists():
        return []
    with path.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))

def number(v):
    return isinstance(v, (int, float)) and math.isfinite(v)

def rounded(v):
    return round(v, 3) if number(v) else ""

def fetch(city, start, end, session):
    params = dict(latitude=city["latitude"], longitude=city["longitude"],
                  start_date=str(max(date(2017,1,1),start-timedelta(days=2))), end_date=str(end+timedelta(days=1)),
                  hourly=",".join(VARS), models=MODEL, timezone="GMT",
                  temperature_unit="celsius", wind_speed_unit="ms", precipitation_unit="mm",
                  cell_selection="land")
    # A single location and model per request keeps attribution unambiguous.
    for attempt in range(4):
        try:
            r = session.get(API, params=params, timeout=90)
            if r.status_code == 429:
                raise RuntimeError("API rate limit reached; retry in a later run")
            if r.status_code >= 500:
                raise requests.RequestException("Upstream HTTP "+str(r.status_code))
            r.raise_for_status()
            p = r.json()
            if p.get("error"):
                raise RuntimeError(str(p.get("reason")))
            hourly = p["hourly"]
            units = p["hourly_units"]
            expected = ["°C", "mm", "%", "m/s"]
            if any(units.get(v) != u for v,u in zip(VARS,expected)):
                raise ValueError("Unexpected units: "+str(units))
            times = hourly["time"]
            if any(len(hourly[v]) != len(times) for v in VARS):
                raise ValueError("Unequal hourly series lengths")
            rows = {datetime.fromisoformat(t).replace(tzinfo=UTC): tuple(hourly[v][i] for v in VARS)
                    for i,t in enumerate(times)}
            if len(rows) != len(times):
                raise ValueError("Duplicate timestamps")
            return rows,p
        except (requests.ConnectionError, requests.Timeout) as exc:
            if attempt == 3:
                raise
            time.sleep(2**attempt)
        except requests.RequestException as exc:
            if attempt == 3 or getattr(exc.response, "status_code", 500) < 500:
                raise
            time.sleep(2**attempt)
    raise RuntimeError("fetch failed")

def endpoints(day, tz):
    # Enumerate actual UTC hours; works across DST and fractional UTC offsets.
    base = datetime.combine(day, datetime.min.time(), UTC)
    return [base + k*HOUR for k in range(-24,49)
            if (base+k*HOUR).astimezone(tz).date() == day]

def summarize(city, day, rows, meta, retrieved):
    tz = ZoneInfo(city["timezone"])
    ends = endpoints(day,tz)
    empty = (None,)*4
    required = {t-k*HOUR for t in ends for k in range(4)}
    if not ends or any(not number(rows.get(t,empty)[0]) for t in required):
        return None, []
    common = dict(date=str(day),city_id=city["city_id"],city=city["city"],
                  country_iso3=city["country_iso3"])
    daily = dict(common, proposed_climate_group=city["proposed_climate_group"],
                 koppen_verified=city.get("koppen_verified",""), expected_hours=len(ends),
                 valid_hours=len(ends), source_model=MODEL,
                 returned_latitude=meta.get("latitude",""), returned_longitude=meta.get("longitude",""),
                 returned_elevation_m=meta.get("elevation",""), retrieved_at_utc=retrieved)
    events=[]
    for h in (1,2,3):
        ds=[(round(rows[t][0]-rows[t-h*HOUR][0], 6),t) for t in ends]
        for direction in ("warming","cooling"):
            matches=[(d,t) for d,t in ds if (d>0 if direction=="warming" else d<0)]
            event=dict(common,window_hours=h,direction=direction,delta_c="",start_utc="",end_utc="",
                       start_local="",end_local="",start_temp_c="",end_temp_c="",precip_mm="",
                       rh_change_pp="",max_wind_ms="")
            if matches:
                d,t=(max(matches,key=lambda x:x[0]) if direction=="warming"
                     else min(matches,key=lambda x:x[0]))
                s=t-h*HOUR
                rain=[rows.get(s+k*HOUR,empty)[1] for k in range(1,h+1)]
                wind=[rows.get(s+k*HOUR,empty)[3] for k in range(h+1)]
                rh0,rh1=rows[s][2],rows[t][2]
                event.update(delta_c=rounded(d), start_utc=s.isoformat(),end_utc=t.isoformat(),
                             start_local=s.astimezone(tz).isoformat(),end_local=t.astimezone(tz).isoformat(),
                             start_temp_c=rounded(rows[s][0]),end_temp_c=rounded(rows[t][0]),
                             precip_mm=rounded(sum(rain)) if all(number(v) for v in rain) else "",
                             rh_change_pp=rounded(rh1-rh0) if number(rh0) and number(rh1) else "",
                             max_wind_ms=rounded(max(wind)) if all(number(v) for v in wind) else "")
            daily[f"max_{direction}_{h}h_c"]=event["delta_c"]
            events.append(event)
    return daily,events

def merge(old,new,keys):
    def key(r): return tuple(str(r[k]) for k in keys)
    combined={key(r):r for r in old}
    combined.update({key(r):r for r in new})
    return [combined[k] for k in sorted(combined)]

def write_csv(path,rows):
    if not rows:
        return
    tmp=path.with_suffix(".tmp")
    with tmp.open("w",encoding="utf-8",newline="") as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]),lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    tmp.replace(path)

def leaderboard(daily,events):
    coverage={}
    for r in daily:
        coverage[r["date"]]=coverage.get(r["date"],0)+1
    best={}
    for e in events:
        if e["delta_c"]=="":
            continue
        k=(e["date"],str(e["window_hours"]),e["city_id"])
        if k not in best or abs(float(e["delta_c"]))>abs(float(best[k]["delta_c"])):
            best[k]=e
    buckets={}
    for (day,h,_),e in best.items():
        buckets.setdefault((day,h),[]).append(e)
    result=[]
    for (day,h),es in sorted(buckets.items()):
        for rank,e in enumerate(sorted(es,key=lambda x:(-abs(float(x["delta_c"])),x["city_id"])),1):
            result.append(dict(date=day,window_hours=h,rank=rank,city_id=e["city_id"],city=e["city"],
                               country_iso3=e["country_iso3"],direction=e["direction"],delta_c=e["delta_c"],
                               cities_available=coverage[day],end_local=e["end_local"]))
    return result,coverage

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--start",type=date.fromisoformat)
    parser.add_argument("--end",type=date.fromisoformat)
    args=parser.parse_args()
    now=datetime.now(UTC)
    cities=read_csv(DATA/"cities.csv")
    assert len(cities)==50 and len({c["city_id"] for c in cities})==50
    latest=min(now.astimezone(ZoneInfo(c["timezone"])).date() for c in cities)-timedelta(days=1)
    end=args.end or latest
    start=args.start or end-timedelta(days=2)
    if start<date(2017,1,1) or end>latest or not 0<=(end-start).days<=30:
        parser.error("Choose 1–31 completed local dates from 2017 onward")
    daily,events,raw=[],[],[]
    with requests.Session() as session:
        for c in cities:
            rows,meta=fetch(c,start,end,session)
            retrieved=datetime.now(UTC).isoformat(timespec="seconds")
            accepted_hours=set()
            tz=ZoneInfo(c["timezone"])
            for i in range((end-start).days+1):
                day=start+timedelta(days=i)
                d,es=summarize(c,day,rows,meta,retrieved)
                if d:
                    daily.append(d); events.extend(es)
                    accepted_hours.update(t-k*HOUR for t in endpoints(day,tz) for k in range(4))
                else:
                    print("Incomplete temperature coverage",c["city_id"],day,flush=True)
            raw.extend(hourly_records(c,rows,accepted_hours,meta,MODEL,retrieved))
            time.sleep(0.3)
    if not daily:
        raise RuntimeError("No complete city-days; nothing published")
    persist_hourly(DATA/"raw_hourly",raw)
    dpath=DATA/"daily_weatherflip.csv"
    epath=DATA/"daily_events.csv"
    daily=merge(read_csv(dpath),daily,("date","city_id"))
    events=merge(read_csv(epath),events,("date","city_id","window_hours","direction"))
    ranks,coverage=leaderboard(daily,events)
    write_csv(dpath,daily);write_csv(epath,events);write_csv(DATA/"daily_leaderboard.csv",ranks)
    day=max(coverage)
    lines=["# Latest WeatherFlip report","",f"Local date: {day} | Cities available: {coverage[day]}/50",
           "", "Model estimates; local dates are not simultaneous. Provisional climate groups.", "",
           "| Window | Rank | City | Direction | Change (°C) | Local end |",
           "|---|---:|---|---|---:|---|"]
    for r in ranks:
        if r["date"]==day and r["rank"]<=5:
            lines.append(f'| {r["window_hours"]}h | {r["rank"]} | {r["city"]} | {r["direction"]} | {r["delta_c"]} | {r["end_local"]} |')
    (DATA/"LATEST.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
    print(f"Stored {len(daily)} complete city-days; latest {day}: {coverage[day]}/50")

if __name__=="__main__":
    main()
