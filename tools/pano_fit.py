"""Lay OpenStreetMap lift / piste lines onto a resort's own panorama picture.

A panorama is a painting, not a map projection, so the lines are bent onto it with a smooth warp
(thin-plate spline) through hand-placed control points: for each control lift, where its bottom and top
stations are on the picture (read off the resort's own map viewer), paired with the same stations'
positions in OpenStreetMap (adapters/osm/<resort>.json, see tools/bake_osm.py). Extra landmarks
(a lake, a peak, a village) can be added as plain lon/lat/x/y points.

Control file adapters/pano/<map>.json:
    {"resort": "aletsch",                          # which adapters/osm/<resort>.json to read
     "image": {"url": "https://...", "width": 2532, "height": 1200},
     "lifts": [["Fiesch-Fiescheralp", [x, y], [x, y]], ...],   # OSM lift name (or "name#ref"),
                                                               # bottom station, top station (picture px);
                                                               # null for an end that can't be placed
     "points": [[lon, lat, x, y, "label"], ...]}               # optional landmarks

    python3 tools/pano_fit.py fit aletsch                 -> adapters/pano/aletsch.lines.json
    python3 tools/pano_fit.py fit aletsch --preview ref.png out.png   (lines drawn on a reference image)
    python3 tools/pano_fit.py grid ref.png out_prefix [cols rows]     (reference tiles with a px grid)
    python3 tools/pano_fit.py stations aletsch            (OSM lift names and their two end points)

Needs numpy, scipy and Pillow; only this tool does (the site reads the .lines.json it writes).
"""
import json
import math
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PANO = os.path.join(ROOT, "adapters", "pano")
OSM = os.path.join(ROOT, "adapters", "osm")


def _osm(resort):
    with open(os.path.join(OSM, resort + ".json")) as fh:
        return json.load(fh)["features"]


def _chain_ends(pieces):
    """End points of a lift drawn as several OSM pieces: points that end exactly one piece.
    Returned in OSM drawing order (aerialways are drawn uphill), i.e. (bottom, top)."""
    from collections import Counter
    ends = Counter()
    for p in pieces:
        ends[tuple(p["pts"][0])] += 1
        ends[tuple(p["pts"][-1])] += 1
    starts = [tuple(p["pts"][0]) for p in pieces if ends[tuple(p["pts"][0])] == 1]
    stops = [tuple(p["pts"][-1]) for p in pieces if ends[tuple(p["pts"][-1])] == 1]
    if len(starts) != 1 or len(stops) != 1:
        raise SystemExit("cannot find the two ends of %s (%d pieces)" % (pieces[0]["name"], len(pieces)))
    return starts[0], stops[0]


def _lift_pieces(feats, key):
    name, _, ref = key.partition("#")
    ps = [f for f in feats if f["k"] == "lift" and f["name"] == name and (not ref or f.get("ref") == ref)]
    if not ps:
        raise SystemExit("no OSM lift named %r" % key)
    return ps


def _metres(lon, lat, lat0):
    return lon * 111320.0 * math.cos(math.radians(lat0)), lat * 110540.0


def fit(name, preview=None, out_png=None):
    import numpy as np
    from scipy.interpolate import RBFInterpolator
    from scipy.spatial import Delaunay

    cfg = json.load(open(os.path.join(PANO, name + ".json")))
    feats = _osm(cfg["resort"])
    W, H = cfg["image"]["width"], cfg["image"]["height"]
    geo, px, labels = [], [], []
    for key, bottom, top in cfg.get("lifts", []):
        b, t = _chain_ends(_lift_pieces(feats, key))
        for g, p, end in ((b, bottom, "bottom"), (t, top, "top")):
            if p:                                          # null: that end is not visible / not sure
                geo.append(g); px.append(p); labels.append("%s %s" % (key, end))
    for lon, lat, x, y, label in cfg.get("points", []):
        geo.append((lon, lat)); px.append((x, y)); labels.append(label)
    lat0 = sum(g[1] for g in geo) / len(geo)
    G = np.array([_metres(lon, lat, lat0) for lon, lat in geo])
    P = np.array(px, dtype=float)
    # Duplicate stations (two lifts sharing one) must agree, or the spline has to bend wildly.
    rbf = RBFInterpolator(G, P, kernel="thin_plate_spline", smoothing=cfg.get("smoothing", 0.0))
    hull = Delaunay(G)
    buf = cfg.get("buffer_m", 600.0)

    def near_hull(m):
        if hull.find_simplex(m) >= 0:
            return True
        d = np.min(np.hypot(G[:, 0] - m[0], G[:, 1] - m[1]))
        return d <= buf

    out, kept = {}, 0
    for f in feats:
        if f["k"] == "lift" and not f["name"]:
            continue
        m = np.array([_metres(lon, lat, lat0) for lon, lat in f["pts"]])
        inside = sum(1 for p in m if near_hull(p))
        if inside < 0.8 * len(m):
            continue
        xy = rbf(m)
        if not ((xy[:, 0] > -0.02 * W).all() and (xy[:, 0] < 1.02 * W).all() and (xy[:, 1] > -0.02 * H).all() and (xy[:, 1] < 1.02 * H).all()):
            continue
        out[f["id"]] = [[round(float(x) / W, 5), round(float(y) / H, 5)] for x, y in xy]
        kept += 1
    # how far each control point lands from where it was placed (0 unless smoothing is used)
    resid = np.hypot(*(rbf(G) - P).T)
    json.dump({"image": cfg["image"], "made": time.strftime("%Y-%m-%d"), "control_points": len(G), "lines": out},
              open(os.path.join(PANO, name + ".lines.json"), "w"), separators=(",", ":"))
    print("%s: %d control points (max residual %.1f px), %d lines placed" % (name, len(G), resid.max(), kept))
    if preview:
        _preview(preview, out_png or os.path.join(PANO, name + ".preview.png"), feats, out, P, labels, W, H)


def _preview(ref, out_png, feats, lines, P, labels, W, H):
    from PIL import Image, ImageDraw
    im = Image.open(ref).convert("RGB").resize((W, H))
    d = ImageDraw.Draw(im, "RGBA")
    col = {"novice": (30, 110, 230), "easy": (30, 110, 230), "intermediate": (220, 40, 40), "advanced": (20, 20, 20),
           "expert": (20, 20, 20), "freeride": (230, 170, 0)}
    by_id = {f["id"]: f for f in feats}
    for fid, ln in lines.items():
        f = by_id[fid]
        pts = [(x * W, y * H) for x, y in ln]
        if f["k"] == "lift":
            d.line(pts, fill=(255, 0, 255, 230), width=5)
        else:
            d.line(pts, fill=col.get(f.get("diff"), (120, 120, 120)) + (200,), width=3)
    for (x, y), label in zip(P, labels):
        d.ellipse((x - 7, y - 7, x + 7, y + 7), outline=(255, 255, 0), width=3)
        d.text((x + 9, y - 6), label, fill=(0, 0, 0))
    im.save(out_png)
    print("preview:", out_png)


def grid(ref, prefix, cols=3, rows=2):
    """Cut a reference image into tiles with a labelled 50 px grid (in the image's own pixels)."""
    from PIL import Image, ImageDraw
    im = Image.open(ref).convert("RGB")
    W, H = im.size
    d = ImageDraw.Draw(im, "RGBA")
    for x in range(0, W, 50):
        d.line([(x, 0), (x, H)], fill=(255, 0, 0, 150 if x % 100 == 0 else 60), width=1)
        if x % 100 == 0:
            for y in range(0, H, 200):
                d.text((x + 2, y + 2), str(x), fill=(200, 0, 0))
    for y in range(0, H, 50):
        d.line([(0, y), (W, y)], fill=(0, 0, 255, 150 if y % 100 == 0 else 60), width=1)
        if y % 100 == 0:
            for x in range(0, W, 200):
                d.text((x + 2, y + 2), str(y), fill=(0, 0, 200))
    tw, th = -(-W // cols), -(-H // rows)
    for j in range(rows):
        for i in range(cols):
            box = (i * tw, j * th, min(W, (i + 1) * tw + 40), min(H, (j + 1) * th + 40))
            im.crop(box).save("%s_%d_%d.png" % (prefix, j, i))
            print("%s_%d_%d.png" % (prefix, j, i), box)


def stations(resort):
    feats = _osm(resort)
    names = sorted({(f["name"], f.get("ref", "")) for f in feats if f["k"] == "lift" and f["name"]})
    for name, ref in names:
        try:
            ps = _lift_pieces(feats, name)
            key = name
            if len({p.get("ref") for p in ps}) > 1:
                key = "%s#%s" % (name, ref)
                ps = _lift_pieces(feats, key)
            b, t = _chain_ends(ps)
            print("%-45s bottom %.5f,%.5f  top %.5f,%.5f  (%s)" % (key, b[0], b[1], t[0], t[1], ps[0].get("type")))
        except SystemExit as e:
            print("%-45s %s" % (name, e))


if __name__ == "__main__":
    cmd, args = sys.argv[1], sys.argv[2:]
    if cmd == "fit":
        pv = args.index("--preview") if "--preview" in args else None
        fit(args[0], *(args[pv + 1:pv + 3] if pv else []))
    elif cmd == "grid":
        grid(args[0], args[1], *map(int, args[2:4]))
    elif cmd == "stations":
        stations(args[0])
