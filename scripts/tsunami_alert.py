"""Send a loud phone alert (ntfy) when BOM issues a tsunami warning for NSW or Victoria.

Runs after bom_warnings.py in the 10-minute job. The ntfy topic is a private name kept as the
GitHub secret NTFY_TOPIC (never in this public repo); subscribe to the same name in the ntfy app.
Each warning is sent once: the ones already sent are remembered in warnings.json ("alerted").
The first run after the secret is added sends a short "alerts are on" test message.
"""
import hashlib, json, os, re, sys, urllib.request

PREV = "https://raw.githubusercontent.com/jpnaoum/sydney-wind-board/bom-data/warnings.json"


def send(topic, title, body, priority, link=None):
    h = {"Title": title.encode("utf-8"), "Priority": priority, "Tags": "ocean,warning"}
    if link:
        h["Click"] = link
    req = urllib.request.Request(f"https://ntfy.sh/{topic}", data=body.encode("utf-8"), headers=h, method="POST")
    urllib.request.urlopen(req, timeout=20).read()


def main(path):
    topic = os.environ.get("NTFY_TOPIC", "").strip()
    try:
        cur = json.load(open(path))
    except Exception:
        return
    try:
        prev = json.loads(urllib.request.urlopen(PREV, timeout=20).read())
    except Exception:
        prev = {}
    alerted = set(prev.get("alerted", []))
    tag = hashlib.sha256(topic.encode()).hexdigest()[:12] if topic else ""
    cur["ntfy"] = prev.get("ntfy", "")
    if topic and cur["ntfy"] != tag:
        try:
            send(topic, "Weather app alerts are on", "You'll get a loud alert here if BOM issues a tsunami warning for NSW or Victoria.", "default")
            cur["ntfy"] = tag
        except Exception as e:
            print("ntfy test failed:", e)
    now = set()
    for w in cur.get("bom", []):
        text = " ".join([w.get("title", ""), w.get("summary", "")])
        if w.get("kind") != "tsunami" or re.search(r"(?i)no threat|cancel", text):
            continue
        key = w.get("link") or w.get("title")
        now.add(key)
        if key in alerted or not topic:
            continue
        urgent = re.search(r"(?i)warning", w.get("title", ""))
        try:
            send(topic, ("TSUNAMI WARNING " if urgent else "Tsunami watch ") + w.get("state", ""),
                 (w.get("summary") or w.get("title", "")) + " Check BOM and follow emergency advice.",
                 "urgent" if urgent else "high", w.get("link"))
            print("sent tsunami alert:", w.get("title"))
        except Exception as e:
            print("ntfy send failed:", e)
            now.discard(key)  # try again next run
    # remember what is still current (and already sent), so each warning alerts once
    cur["alerted"] = sorted(k for k in now if k in alerted or topic)
    json.dump(cur, open(path, "w"), separators=(",", ":"))


if __name__ == "__main__":
    main(sys.argv[1])
