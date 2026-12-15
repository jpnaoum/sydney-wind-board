"""Copy the latest BOM Sydney (Terrey Hills) and Melbourne (Laverton) rain radar frames.

BOM doesn't let other websites show its radar pictures, and too many requests
from a phone get blocked. So this runs on GitHub every 10 minutes, copies the
last few frames from BOM's public FTP server (free, non-commercial use) plus
the map layers, and the app shows them from GitHub instead.
"""
import ftplib, io, json, os, re, sys, time, urllib.request

OUT = sys.argv[1]
PRODUCTS = ["IDR714", "IDR713", "IDR712",  # Sydney (Terrey Hills) 64, 128, 256 km
            "IDR024", "IDR023", "IDR022"]  # Melbourne (Laverton) 64, 128, 256 km
FRAMES = 7
LAYERS = ["background", "topography", "catchments", "range", "locations"]
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
os.makedirs(OUT, exist_ok=True)


def http(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


def save(name, data):
    with open(os.path.join(OUT, name), "wb") as f:
        f.write(data)


manifest, errs = {"fetched_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "products": {}}, []
ftp = ftplib.FTP("ftp.bom.gov.au", timeout=30)
ftp.login()
names = ftp.nlst("/anon/gen/radar")
names = [n.rsplit("/", 1)[-1] for n in names]


def ftp_get(path):
    buf = io.BytesIO()
    ftp.retrbinary("RETR " + path, buf.write)
    return buf.getvalue()


for p in PRODUCTS:
    frames = sorted(n for n in names if re.fullmatch(p + r"\.T\.\d{12}\.png", n))[-FRAMES:]
    got = []
    for n in frames:
        try:
            save(n, ftp_get("/anon/gen/radar/" + n))
            got.append({"t": n.split(".")[2], "f": n})
        except Exception as e:
            errs.append(f"{n}: {e}")
    layers = []
    for l in LAYERS:
        n = f"{p}.{l}.png"
        try:
            save(n, ftp_get("/anon/gen/radar_transparencies/" + n))
            layers.append(l)
        except Exception as e:
            try:  # same files are on the website
                save(n, http("https://www.bom.gov.au/products/radar_transparencies/" + n))
                layers.append(l)
            except Exception as e2:
                errs.append(f"{n}: {e} / {e2}")
    manifest["products"][p] = {"frames": got, "layers": layers}
    print(f"{p}: {len(got)} frames, layers {layers}")
try:  # rain-rate colour scale
    save("IDR.legend.0.png", ftp_get("/anon/gen/radar_transparencies/IDR.legend.0.png"))
    manifest["legend"] = "IDR.legend.0.png"
except Exception as e:
    errs.append(f"legend: {e}")
ftp.quit()
for e in errs:
    print("  failed", e)
if not any(v["frames"] for v in manifest["products"].values()):
    sys.exit(1)
json.dump(manifest, open(os.path.join(OUT, "radar.json"), "w"), separators=(",", ":"))
