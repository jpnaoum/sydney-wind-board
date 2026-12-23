"""Copy the latest BOM station observations into one small JSON file.

Phones can't read bom.gov.au directly (BOM's files don't allow cross-site
reads), so this runs on GitHub every few minutes and saves the latest reading
for every station listed in index.html. The app reads the saved file instead.
"""
import json, re, sys, time, urllib.request

ids = sorted(set(re.findall(r"'(ID[A-Z]\d{5}\.\d{5})'", open("index.html").read())))
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
KEEP = ["name", "local_date_time", "local_date_time_full", "aifstime_utc", "air_temp",
        "apparent_t", "rel_hum", "press_msl", "wind_dir", "wind_spd_kt", "gust_kt", "rain_trace"]
out, errs = {}, []
for sid in ids:
    url = f"https://www.bom.gov.au/fwo/{sid.split('.')[0]}/{sid}.json"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=20) as r:
            rows = json.load(r)["observations"]["data"]
        row = next((x for x in rows if x.get("air_temp") is not None), rows[0])
        out[sid] = {k: row.get(k) for k in KEEP}
        # this morning's 5:30 am reading (rows are newest first), for the app's Gym card
        g = next((x for x in rows if str(x.get("local_date_time", "")).endswith("05:30am")), None)
        if g:
            out[sid]["at0530"] = {k: g.get(k) for k in ("local_date_time", "aifstime_utc", "air_temp", "apparent_t")}
        # what the station really measured so far today (since midnight, station time), for today's high and low.
        # Left out if readings are missing for more than about a quarter of the hours, as the peak could be lost.
        today = str(row.get("local_date_time_full") or "")[:8]
        seen = [x for x in rows if today and str(x.get("local_date_time_full", "")).startswith(today)
                and x.get("air_temp") is not None]
        hours = {str(x["local_date_time_full"])[8:10] for x in seen}
        if seen and len(hours) >= 0.75 * (int(str(row["local_date_time_full"])[8:10]) + 1):
            feels = [x["apparent_t"] for x in seen if x.get("apparent_t") is not None]
            top = max(seen, key=lambda x: x["air_temp"])
            out[sid]["day"] = {"date": today, "max": top["air_temp"], "max_at": top["local_date_time"],
                               "min": min(x["air_temp"] for x in seen), "feels_max": max(feels) if feels else None}
        # pressure about 3 hours before the latest reading, so the app can show rising/falling
        t0 = row.get("aifstime_utc")
        if t0 and row.get("press_msl") is not None:
            ts = lambda u: time.mktime(time.strptime(u, "%Y%m%d%H%M%S"))
            old = [x for x in rows if x.get("press_msl") is not None and x.get("aifstime_utc")
                   and 2.5 * 3600 <= ts(t0) - ts(x["aifstime_utc"]) <= 4 * 3600]
            if old:
                out[sid]["press_3h"] = old[0]["press_msl"]
    except Exception as e:
        errs.append(f"{sid}: {e}")
    time.sleep(0.5)
print(f"{len(out)} of {len(ids)} stations ok")
for e in errs:
    print("  failed", e)
if not out:
    sys.exit(1)
json.dump({"fetched_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "stations": out},
          open(sys.argv[1], "w"), separators=(",", ":"))
