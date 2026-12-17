"""Copy current weather warnings and nearby fires into one small JSON file.

Phones can't read BOM or NSW RFS files directly (no cross-site access), so this
runs on GitHub with the observations job and saves warnings.json next to
obs.json. Sources (free, personal non-commercial use, linked back in the app):
  - BOM land warnings RSS for NSW/ACT (IDZ00061) and Victoria (IDZ00066),
    plus the text of each warning page (to see which districts it covers)
  - NSW RFS major incidents (Fires Near Me) GeoJSON, CC BY
  - NSW RFS fire danger ratings and total fire bans
  - VicEmergency incidents and warnings (fires, floods, storms) for Victoria
  - Geoscience Australia earthquakes (last 7 days), CC BY
  - CFA fire danger ratings and total fire bans, Central district (Melbourne)
  - BOM city forecast text (Sydney IDN10064, Melbourne IDV10450) for days that
    mention a southerly / cool change, from the anonymous FTP feed
"""
import ftplib, html, io, json, re, sys, time, urllib.request
import xml.etree.ElementTree as ET

UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
FEEDS = {"NSW": "https://www.bom.gov.au/fwo/IDZ00061.warnings_land_nsw.xml",
         "VIC": "https://www.bom.gov.au/fwo/IDZ00066.warnings_land_vic.xml"}
# which warning districts count as "your area", checked only in the lines that
# say who a warning is for (not in the rest of the text)
REGIONS = {"sydney": ("NSW", re.compile(r"\b(Metropolitan|Sydney)\b")),
           "melbourne": ("VIC", re.compile(r"(?<!North )\bCentral\b|\bMelbourne\b"))}


def get(url, timeout=25):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def page_lines(raw):
    """Warning page HTML -> plain text lines, starting at the product id."""
    raw = re.sub(r"data:image[^\"']*", "", raw)
    raw = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", raw)
    raw = re.sub(r"(?i)<br\s*/?>|</(p|h\d|div|li)>", "\n", raw)
    text = html.unescape(re.sub(r"<[^>]+>", " ", raw))
    lines = [re.sub(r"\s+", " ", l).strip() for l in text.split("\n")]
    lines = [l for l in lines if l]
    start = next((i for i, l in enumerate(lines) if re.fullmatch(r"ID[A-Z]\d{5}", l)), 0)
    return lines[start:start + 80]


def level(kind, clause, title):
    t = (title + " " + clause).lower()
    if kind == "heatwave":
        return "red" if re.search(r"\b(extreme|severe) heatwave", clause.lower()) else "amber"
    if kind == "flood":
        return "red" if re.search(r"\b(major|moderate)\b", t) else "amber"
    if kind in ("storm", "severe", "fire", "tsunami", "cyclone"):
        return "red"
    return "amber"


def kind_of(title):
    t = title.lower()
    for k, w in (("storm", "thunderstorm"), ("heatwave", "heatwave"), ("severe", "severe weather"),
                 ("fire", "fire weather"), ("flood", "flood"), ("tsunami", "tsunami"),
                 ("cyclone", "cyclone"), ("frost", "frost"), ("wind", "wind")):
        if w in t:
            return k
    return "other"


def bom_warnings(errs):
    out = []
    for state, url in FEEDS.items():
        try:
            root = ET.fromstring(get(url))
        except Exception as e:
            errs.append(f"{state} feed: {e}")
            continue
        for it in root.iter("item"):
            title = re.sub(r"^\d+/\d+:\d+ \w+ ", "", re.sub(r"\s+", " ", it.findtext("title") or "").strip()).rstrip(". ")
            link = (it.findtext("link") or "").strip()
            if not title or re.search(r"cancel", title, re.I):
                continue
            w = {"state": state, "title": title, "link": link.replace("http://", "https://", 1),
                 "pub": it.findtext("pubDate"), "kind": kind_of(title), "regions": {}}
            lines = []
            try:
                # the old-style site still serves the warning text; the new one redirects
                lines = page_lines(get(re.sub(r"^https?://(www\.|reg\.)?bom\.gov\.au", "https://reg.bom.gov.au", link)))
                time.sleep(0.5)
            except Exception as e:
                errs.append(f"{title[:40]}: {e}")
            clauses = [title] + [l for l in lines if re.search(r"(?i)^for people in|warning for\b", l)]
            issued = next((l for l in lines if l.lower().startswith("issued at")), "")
            after = lines[lines.index(issued) + 1:] if issued else []
            if "Weather Situation" in lines:  # heatwave pages: the forecast paragraph
                after = lines[lines.index("Weather Situation") + 1:]
            after = [l for l in after if not re.search(r"(?i)^valid for|warning for\b|^heatwave situation", l)]
            w["issued"] = issued
            w["headline"] = next((l for l in lines if re.match(r"(?i)^for (damaging|destructive|large|heavy|intense)", l)), "")
            summ = after[0] if after else ""
            if len(summ) > 200:  # keep whole sentences, never cut mid-word
                cut = summ[:200].rfind(". ")
                summ = summ[:cut + 1] if cut > 40 else summ[:200].rsplit(" ", 1)[0] + "…"
            w["summary"] = summ
            if w["kind"] == "tsunami":
                # tsunami bulletins cover the whole coast of the state: show any that isn't "no threat"
                if not re.search(r"(?i)no threat", " ".join([title] + lines[:15])):
                    for name, (st, rx) in REGIONS.items():
                        if st == state:
                            w["regions"][name] = {"level": "red" if re.search(r"(?i)land", title + " ".join(lines[:15])) else "amber",
                                                  "for": next((l for l in lines if re.search(r"(?i)coast", l)), title)[:300]}
                out.append(w)
                continue
            for name, (st, rx) in REGIONS.items():
                if st != state:
                    continue
                hit = next((c for c in clauses if rx.search(c)), None)
                if hit:
                    w["regions"][name] = {"level": level(w["kind"], hit, title), "for": hit[:300]}
                elif name == "sydney" and "Detailed Severe Thunderstorm" in title:
                    # the Sydney-area detailed storm warning: storms close by but not over Sydney itself
                    w["regions"][name] = {"level": "amber", "for": clauses[1] if len(clauses) > 1 else title, "nearby": True}
            out.append(w)
    return out


def rfs_fires(errs):
    try:
        j = json.loads(get("https://www.rfs.nsw.gov.au/feeds/majorIncidents.json"))
    except Exception as e:
        errs.append(f"RFS incidents: {e}")
        return []
    out = []
    for f in j.get("features", []):
        g, p = f.get("geometry") or {}, f.get("properties") or {}
        pt = g.get("coordinates") if g.get("type") == "Point" else next(
            (x.get("coordinates") for x in g.get("geometries", []) if x.get("type") == "Point"), None)
        if not pt:
            continue
        d = dict(re.findall(r"([A-Z ]+):\s*([^<]*?)\s*(?:<br\s*/?>|$)", p.get("description", "")))
        out.append({"lat": round(pt[1], 4), "lon": round(pt[0], 4), "title": p.get("title", "").title(),
                    "cat": p.get("category", ""), "status": d.get("STATUS", ""), "type": d.get("TYPE", ""),
                    "fire": d.get("FIRE", ""), "size": d.get("SIZE", ""), "updated": d.get("UPDATED", "")[-5:],
                    "src": "NSW RFS Fires Near Me", "link": "https://www.rfs.nsw.gov.au/fire-information/fires-near-me"})
    return out


def rfs_danger(errs):
    try:
        root = ET.fromstring(get("https://www.rfs.nsw.gov.au/feeds/fdrToban.xml"))
    except Exception as e:
        errs.append(f"RFS fire danger: {e}")
        return {}
    for d in root.iter("District"):
        if (d.findtext("Name") or "").strip() == "Greater Sydney Region":
            return {"district": "Greater Sydney Region", "link": "https://www.rfs.nsw.gov.au/fire-information/fdr-and-tobans", "today": d.findtext("DangerLevelToday"),
                    "tomorrow": d.findtext("DangerLevelTomorrow"), "banToday": d.findtext("FireBanToday"),
                    "banTomorrow": d.findtext("FireBanTomorrow")}
    return {}


def vic_events(errs):
    """VicEmergency: fires and planned burns, plus every official warning, in the same shape as RFS."""
    try:
        j = json.loads(get("https://emergency.vic.gov.au/public/events-geojson.json"))
    except Exception as e:
        errs.append(f"VicEmergency: {e}")
        return []
    out = []
    for f in j.get("features", []):
        g, p = f.get("geometry") or {}, f.get("properties") or {}
        warn = p.get("feedType") == "warning"
        c1 = p.get("category1") or ""
        if not warn and c1 not in ("Fire", "Planned Burn"):
            continue
        pt = g.get("coordinates") if g.get("type") == "Point" else next(
            (x.get("coordinates") for x in g.get("geometries", []) if x.get("type") == "Point"), None)
        if not pt:
            continue
        name = p.get("name") or ""
        cat = next((c for c in ("Emergency Warning", "Watch and Act", "Advice") if c.lower() in name.lower()), "Not Applicable")
        typ = ((p.get("cap") or {}).get("event") if warn else None) or p.get("category2") or c1
        out.append({"lat": round(pt[1], 4), "lon": round(pt[0], 4), "title": p.get("location") or p.get("sourceTitle") or "",
                    "cat": cat, "status": p.get("status") if p.get("status") not in (None, "Unknown") else "",
                    "type": typ, "fire": "Yes" if (c1 in ("Fire", "Planned Burn") or "fire" in typ.lower()) else "No",
                    "size": p.get("sizeFmt") or "", "updated": (p.get("updated") or "")[11:16],
                    "src": "VicEmergency", "link": "https://emergency.vic.gov.au/respond/"})
    return out


def cfa_danger(errs, district="central"):
    try:
        root = ET.fromstring(get(f"https://www.cfa.vic.gov.au/cfa/rssfeed/{district}-firedistrict_rss.xml"))
    except Exception as e:
        errs.append(f"CFA fire danger: {e}")
        return {}
    days = []
    for it in list(root.iter("item"))[:2]:
        d = html.unescape(it.findtext("description") or "")
        m = re.search(r"Central:\s*([A-Z][A-Z ]*[A-Z])", d)
        days.append((m.group(1) if m else "", "No" if re.search(r"not (currently )?a day of Total Fire Ban", d, re.I)
                     else "Yes" if re.search(r"day of Total Fire Ban", d, re.I) else "No"))
    if not days:
        return {}
    days += [("", "No")] * (2 - len(days))
    return {"district": "Central fire district", "today": days[0][0], "tomorrow": days[1][0],
            "banToday": days[0][1], "banTomorrow": days[1][1],
            "link": "https://www.cfa.vic.gov.au/warnings-and-restrictions/fire-bans-ratings-and-restrictions/total-fire-bans-fire-danger-ratings/central-fire-district"}


def quakes(errs):
    """Geoscience Australia: earthquakes of the last seven days (the app keeps those near you)."""
    url = ("https://earthquakes.ga.gov.au/geoserver/earthquakes/wfs?service=WFS&request=getfeature"
           "&typeNames=earthquakes:earthquakes_seven_days&outputFormat=application/json")
    try:
        j = json.loads(get(url))
    except Exception as e:
        errs.append(f"GA earthquakes: {e}")
        return []
    out = []
    for f in j.get("features", []):
        p = f.get("properties") or {}
        if p.get("latitude") is None or p.get("preferred_magnitude") is None:
            continue
        out.append({"lat": round(p["latitude"], 3), "lon": round(p["longitude"], 3),
                    "mag": round(p["preferred_magnitude"], 1), "time": p.get("origin_time"),
                    "place": p.get("description") or p.get("nearby_place1") or "",
                    "link": f"https://earthquakes.ga.gov.au/event/{p.get('event_id')}"})
    return out


# BOM's own forecast words: forecasters write "gusty southerly change", "shifting south to
# southwesterly", "cool change" when a front is due. Each day of the city forecast is checked.
CITY_FC = {"sydney": "IDN10064.txt", "melbourne": "IDV10450.txt"}
DAYS = "Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday"
CHANGE = re.compile(r"(?i)\b(?:(?:south(?:erly|westerly| to south(?:east|west)erly)|cool|wind)\s+change"
                    r"|(?:turning|shifting|tending|becoming)\s+south(?:erly|westerly| to south(?:east|west)erly))\b")


def is_change(sentence):
    """A named change ("southerly change", "cool change") always counts. "Turning / shifting southerly" only
    counts when the wind was from the north or west before it (not southeasterly going southerly)."""
    m = CHANGE.search(sentence)
    if not m:
        return False
    if m.group(0).lower().endswith("change"):
        return True
    before = re.findall(r"(?i)\b(north|west|east|south)\w*erly\b", sentence[:m.start()])
    return bool(before) and before[0].lower() in ("north", "west")


def forecast_changes(errs):
    out = {}
    try:
        ftp = ftplib.FTP("ftp.bom.gov.au", timeout=30)
        ftp.login()
    except Exception as e:
        errs.append(f"BOM forecast FTP: {e}")
        return out
    for city, name in CITY_FC.items():
        buf = io.BytesIO()
        try:
            ftp.retrbinary("RETR /anon/gen/fwo/" + name, buf.write)
        except Exception as e:
            errs.append(f"{name}: {e}")
            continue
        text = buf.getvalue().decode("utf-8", "replace").replace("\r", "")
        issued = next((l.strip() for l in text.split("\n") if l.strip().lower().startswith("issued at")), "")
        days, cur = [], None
        for line in text.split("\n"):
            l = line.strip()
            m = re.match(rf"^(?:Forecast for (?:the rest of )?)?((?:{DAYS})\s+\d{{1,2}}\s+[A-Z][a-z]+)(?:\s+\d{{4}})?\.?$", l)
            if m:
                cur = {"day": m.group(1), "rest": l.lower().startswith("forecast for the rest"), "lines": []}
                days.append(cur)
            elif cur is not None and l:
                cur["lines"].append(l)
        hits = []
        for d in days:
            body = re.sub(r"\s+", " ", " ".join(d["lines"]))
            sent = next((x.strip() for x in re.split(r"(?<=\.)\s+", body) if is_change(x)), None)
            if sent:
                hits.append({"day": d["day"], "text": sent[:300]})
        out[city] = {"issued": issued, "days": hits, "n": len(days)}
        print(f"   {city} forecast: {len(days)} days, changes {hits}")
    try:
        ftp.quit()
    except Exception:
        pass
    return out


if __name__ == "__main__":
    errs = []
    res = {"fetched_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
           "bom": bom_warnings(errs), "fires": rfs_fires(errs) + vic_events(errs),
           "quakes": quakes(errs), "danger": {"sydney": rfs_danger(errs), "melbourne": cfa_danger(errs)},
           "change": forecast_changes(errs)}
    print(f"{len(res['bom'])} BOM warnings, {len(res['fires'])} fire/emergency events, danger {res['danger']}")
    for w in res["bom"]:
        print("  ", w["state"], w["title"][:70], w["regions"])
    for e in errs:
        print("  failed", e)
    json.dump(res, open(sys.argv[1], "w"), separators=(",", ":"))
