"""Monthly derived history; root CSVs are a recent 31-local-date view."""
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

def month_key(day):
    return str(day)[:7]

def month_path(root, month):
    year, mm = month.split("-")
    return Path(root) / "history" / year / mm

def groups(rows):
    out = defaultdict(list)
    for row in rows:
        out[month_key(row["date"])].append(row)
    return out

def publish(root, daily, events, read_csv, write_csv, merge, leaderboard):
    """Seed old root CSVs once, then upsert monthly local-date partitions."""
    root = Path(root)
    history = root / "history"
    if not history.exists():
        daily = merge(read_csv(root/"daily_weatherflip.csv"),daily,("date","city_id"))
        events = merge(read_csv(root/"daily_events.csv"),events,("date","city_id","window_hours","direction"))
    ds, es = groups(daily), groups(events)
    for month in sorted(ds):
        p = month_path(root,month)
        p.mkdir(parents=True,exist_ok=True)
        dp,ep,lp = (p/"daily_weatherflip.csv",p/"daily_events.csv",p/"daily_leaderboard.csv")
        d = merge(read_csv(dp),ds[month],("date","city_id"))
        e = merge(read_csv(ep),es[month],("date","city_id","window_hours","direction"))
        ranks,_ = leaderboard(d,e)
        write_csv(dp,d)
        write_csv(ep,e)
        write_csv(lp,ranks)
    daily_paths = sorted(history.glob("*/*/daily_weatherflip.csv"))
    latest = max(r["date"] for r in read_csv(daily_paths[-1]))
    cutoff = date.fromisoformat(latest)-timedelta(days=30)
    recent_daily, recent_events = [], []
    for path in daily_paths:
        if path.parent.parent.name+"-"+path.parent.name < month_key(cutoff):
            continue
        recent_daily.extend(r for r in read_csv(path) if r["date"] >= str(cutoff))
        recent_events.extend(r for r in read_csv(path.parent/"daily_events.csv") if r["date"] >= str(cutoff))
    ranks, coverage = leaderboard(recent_daily,recent_events)
    write_csv(root/"daily_weatherflip.csv",recent_daily)
    write_csv(root/"daily_events.csv",recent_events)
    write_csv(root/"daily_leaderboard.csv",ranks)
    return recent_daily,ranks,coverage
