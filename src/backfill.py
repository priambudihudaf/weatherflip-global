"""Bounded resumable historical acquisition; one checkpoint per local month."""
import argparse
import calendar
import csv
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import subprocess
import sys
from zoneinfo import ZoneInfo
from src.update import DATA, ROOT, read_csv
from src.history import month_path, month_key

FIRST = date(2017,1,2)  # 1 January lacks preceding UTC data at some locations.

def intervals(start,end):
    cur=start
    while cur<=end:
        stop=min(end,date(cur.year,cur.month,calendar.monthrange(cur.year,cur.month)[1]))
        yield cur,stop
        cur=stop+timedelta(days=1)

def coverage(root, cities, start, end):
    expected={(str(start+timedelta(days=i)),c["city_id"])
              for i in range((end-start).days+1) for c in cities}
    path=month_path(root,month_key(start))/"daily_weatherflip.csv"
    present={(r["date"],r["city_id"]) for r in read_csv(path)} & expected
    return len(present),len(expected)

def status(root,cities,end):
    result=[]
    for a,b in intervals(FIRST,end):
        have,need=coverage(root,cities,a,b)
        result.append(dict(month=month_key(a),start=str(a),end=str(b),
                           completed_city_days=have,expected_city_days=need,
                           missing_city_days=need-have,status="complete" if have==need else
                           ("partial" if have else "pending")))
    return result

def save_status(rows):
    path=DATA/"backfill_status.csv"
    tmp=path.with_suffix(".tmp")
    with tmp.open("w",newline="",encoding="utf-8") as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]),lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    tmp.replace(path)

def checkpoint():
    subprocess.run(["git","add","data"],cwd=ROOT,check=True)
    result=subprocess.run(["git","diff","--cached","--quiet"],cwd=ROOT)
    if result.returncode==1:
        subprocess.run(["git","commit","-m","Checkpoint WeatherFlip historical backfill"],cwd=ROOT,check=True)
        subprocess.run(["git","push"],cwd=ROOT,check=True)
    elif result.returncode!=0:
        raise RuntimeError("git diff failed")

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--max-months",type=int,default=2,choices=range(1,5))
    p.add_argument("--publish",action="store_true",help="Commit and push each completed attempt (CI only)")
    args=p.parse_args()
    cities=read_csv(DATA/"cities.csv")
    assert len(cities)==50 and len({c["city_id"] for c in cities})==50
    now=datetime.now(timezone.utc)
    latest=min(now.astimezone(ZoneInfo(c["timezone"])).date() for c in cities)-timedelta(days=1)
    end=latest-timedelta(days=3)  # daily refresh owns the last three days
    initial=status(DATA,cities,end)
    # Prefer untouched months, then partial ones; never retry same month within a run.
    todo=sorted((r for r in initial if r["status"]!="complete"),
                key=lambda r:(r["status"]!="pending",r["month"]))[:args.max_months]
    if not todo:
        save_status(initial)
        if args.publish: checkpoint()
        print("Historical coverage complete through",end)
        return
    for r in todo:
        print("Backfill",r["start"],r["end"],flush=True)
        subprocess.run([sys.executable,"-m","src.update","--start",r["start"],"--end",r["end"]],
                       cwd=ROOT,check=True)
        current=status(DATA,cities,end)
        save_status(current)
        if args.publish: checkpoint()
        actual=next(x for x in current if x["month"]==r["month"])
        print("Coverage",actual,flush=True)
    print("Batch finished; see data/backfill_status.csv",flush=True)

if __name__=="__main__":
    main()
