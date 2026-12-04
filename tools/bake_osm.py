"""Download lift and piste lines from OpenStreetMap for the resorts drawn on an OSM live map.

Run:  python3 tools/bake_osm.py            (all resorts)   or   python3 tools/bake_osm.py davos
Writes adapters/osm/<resort>.json, read by adapters/_osm.py. Lifts and pistes rarely move, so this
only needs to run again when a resort builds something new. Data © OpenStreetMap contributors (ODbL).
"""
import json
import math
import os
import sys
import time
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "adapters", "osm")
OVERPASS = "https://overpass-api.de/api/interpreter"

# south, west, north, east: the ski area with some margin (lines outside the resort are dropped later
# because they match no row of the resort's list)
BOXES = {
    "davos": (46.70, 9.70, 46.93, 10.00),
    "engelberg": (46.74, 8.33, 46.86, 8.50),
    "aletsch": (46.34, 7.98, 46.45, 8.16),
}
SKIP_AERIALWAYS = {"goods", "station", "zip_line", "pylon"}


def _simplify(pts, tol_m=3.0):
    """Douglas-Peucker on lon/lat, tolerance in metres."""
    if len(pts) < 3:
        return pts
    ky = 111320.0
    kx = ky * math.cos(math.radians(pts[0][1]))
    keep, stack = {0, len(pts) - 1}, [(0, len(pts) - 1)]
    while stack:
        a, b = stack.pop()
        ax, ay, bx, by = pts[a][0] * kx, pts[a][1] * ky, pts[b][0] * kx, pts[b][1] * ky
        dx, dy = bx - ax, by - ay
        ln = math.hypot(dx, dy) or 1e-9
        best, idx = 0.0, None
        for k in range(a + 1, b):
            d = abs(dy * (pts[k][0] * kx - ax) - dx * (pts[k][1] * ky - ay)) / ln
            if d > best:
                best, idx = d, k
        if idx is not None and best > tol_m:
            keep.add(idx)
            stack += [(a, idx), (idx, b)]
    return [pts[k] for k in sorted(keep)]


def _line(geom):
    return _simplify([[round(p["lon"], 6), round(p["lat"], 6)] for p in geom])


def bake(name):
    s, w, n, e = BOXES[name]
    bb = "%s,%s,%s,%s" % (s, w, n, e)
    q = ('[out:json][timeout:90];(way["piste:type"="downhill"](%s);relation["piste:type"="downhill"](%s);'
         'way[aerialway](%s);way[railway=funicular](%s););out geom tags;') % (bb, bb, bb, bb)
    req = urllib.request.Request(OVERPASS, data=urllib.parse.urlencode({"data": q}).encode(),
                                 headers={"User-Agent": "alpspass-maps/1.0 (OSM bake script)"})
    for attempt in range(5):
        try:
            data = json.loads(urllib.request.urlopen(req, timeout=150).read())
            break
        except Exception as ex:
            print("  retry %s: %s" % (name, ex))
            time.sleep(10 * (attempt + 1))
    else:
        raise SystemExit("Overpass did not answer for %s" % name)

    feats, by_way = [], {}
    for el in data["elements"]:
        t = el.get("tags") or {}
        if el["type"] != "way" or len(el.get("geometry") or []) < 2:
            continue
        if "piste:type" in t:
            f = {"id": "w%d" % el["id"], "k": "piste", "name": t.get("piste:name") or t.get("name") or "",
                 "ref": t.get("piste:ref") or t.get("ref") or "", "diff": t.get("piste:difficulty") or "",
                 "pts": _line(el["geometry"])}
        elif t.get("aerialway") and t["aerialway"] not in SKIP_AERIALWAYS or t.get("railway") == "funicular":
            f = {"id": "w%d" % el["id"], "k": "lift", "name": t.get("name") or "", "ref": t.get("ref") or "",
                 "type": t.get("aerialway") or "funicular", "pts": _line(el["geometry"])}
        else:
            continue
        feats.append(f)
        by_way[el["id"]] = f
    # piste relations: their name / number apply to member ways that have none of their own
    for el in data["elements"]:
        t = el.get("tags") or {}
        if el["type"] != "relation" or "piste:type" not in t:
            continue
        for m in el.get("members") or []:
            if m.get("type") != "way" or len(m.get("geometry") or []) < 2:
                continue
            f = by_way.get(m["ref"])
            if f is None:
                f = {"id": "w%d" % m["ref"], "k": "piste", "name": "", "ref": "", "diff": "", "pts": _line(m["geometry"])}
                feats.append(f)
                by_way[m["ref"]] = f
            f["name"] = f["name"] or t.get("piste:name") or t.get("name") or ""
            f["ref"] = f["ref"] or t.get("piste:ref") or t.get("ref") or ""
            f["diff"] = f["diff"] or t.get("piste:difficulty") or ""
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, name + ".json"), "w") as fh:
        json.dump({"source": "© OpenStreetMap contributors (ODbL)", "baked": time.strftime("%Y-%m-%d"),
                   "box": BOXES[name], "features": feats}, fh, ensure_ascii=False, separators=(",", ":"))
    print("%s: %d lifts, %d piste ways" % (name, sum(f["k"] == "lift" for f in feats), sum(f["k"] == "piste" for f in feats)))


if __name__ == "__main__":
    for name in sys.argv[1:] or BOXES:
        bake(name)
        time.sleep(3)
