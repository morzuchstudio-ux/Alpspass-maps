"""Live map from OpenStreetMap lines on swisstopo's winter map, for resorts whose own map data can't be read.

Not an adapter itself (no RESORT): used by davos.py, engelberg.py and aletsch.py.

The lines come from adapters/osm/<resort>.json, baked from OpenStreetMap by tools/bake_osm.py (lifts and
pistes rarely move). On every fetch they are linked to the resort's live list:
  * lifts by name (generic words like "chairlift" / "Sessellift" / "1st section" are ignored), and
  * pistes by piste number first, then by name; where a resort numbers each sub-area from 1 (Davos),
    a line belongs to the area whose linked lifts are nearest to it.
A line takes the status of the list row it is linked to. Lines that link to no row are drawn grey
("unknown") when they lie inside the area of the linked lines, and left out otherwise.

Base picture: the resort's own panorama where adapters/pano/<map>.lines.json exists (the OSM lines bent onto
the painting by tools/pano_fit.py through hand-placed control points), else swisstopo's national map, winter
edition (Web Mercator tiles, free to use with credit).
"""
import json
import math
import os
import re
import unicodedata
from difflib import SequenceMatcher

import skilib

_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "osm")
TILES = "https://wmts.geo.admin.ch/1.0.0/ch.swisstopo.pixelkarte-farbe-winter/default/current/3857/{z}/{x}/{y}.jpeg"
CREDIT = "Map © swisstopo · lines © OpenStreetMap contributors"
PANO_CREDIT = "lines © OpenStreetMap contributors, fitted by hand to the resort's panorama"
_PANO = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pano")
_DIFF = {"novice": "blue", "easy": "blue", "intermediate": "red", "advanced": "black", "expert": "black",
         "freeride": "yellow", "extreme": "yellow"}

# Words that say what kind of lift or piste something is, not which one.
_GENERIC = set("""
sessellift sesselbahn sessel skilift schlepplift tellerlift bugellift luftseilbahn seilbahn gondelbahn standseilbahn
kabinenbahn pendelbahn bahn lift lifts chairlift chair seater seat people gondola cable car cablecar funicular railroad
railway tram aerial t bar tbar platter ski valley double children childrens kids magic carpet trainerlift trainer
section sektion 1st 2nd 3rd st nd rd of the and to und lift view point bahn eingestellt
piste skipiste slope run descent abfahrt talabfahrt valley descent km
""".split())


def _norm(s):
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", s).split())


def _tokens(s):
    return {t for t in _norm(s).split() if t not in _GENERIC and not re.fullmatch(r"\d+(km)?", t)}


def _name_score(a, b):
    """0..1 similarity of two lift / piste names, ignoring generic words."""
    ta, tb = _tokens(a), _tokens(b)
    if not ta or not tb:
        return 0.0
    overlap = len(ta & tb) / min(len(ta), len(tb))
    jac = len(ta & tb) / len(ta | tb)
    seq = SequenceMatcher(None, " ".join(sorted(ta)), " ".join(sorted(tb))).ratio()
    return max(overlap * 0.9, jac, seq * 0.85)


def _num(s):
    """Leading piste number of a name or ref: '9a Graustock' -> '9a', '18 a Giltsteina' -> '18a'."""
    m = re.match(r"\s*(\d{1,3})\s?([a-e])?\b", s or "")
    return (m.group(1) + (m.group(2) or "")).lower() if m else ""


def _merc(lon, lat, z):
    """Lon/lat -> world pixel at zoom z (256 px tiles)."""
    n = 256 * 2 ** z
    x = (lon + 180.0) / 360.0 * n
    s = math.sin(math.radians(lat))
    y = (0.5 - math.log((1 + s) / (1 - s)) / (4 * math.pi)) * n
    return x, y


def _mid(f):
    p = f["pts"][len(f["pts"]) // 2]
    return p[0], p[1]


def _dist2(a, b):
    kx = math.cos(math.radians(a[1]))
    return ((a[0] - b[0]) * kx) ** 2 + (a[1] - b[1]) ** 2


def _alias_hit(alias, f):
    """alias: an OSM lift name, "name#ref" (one section of a lift drawn as one name), or a list of those."""
    for a in (alias if isinstance(alias, list) else [alias]):
        name, _, ref = a.partition("#")
        if _norm(name) == _norm(f["name"]) and (not ref or ref == f.get("ref")):
            return True
    return False


def _seg_d2(p, lines):
    """Squared distance (in degrees, longitude scaled) from point p to the nearest segment of lines."""
    kx = math.cos(math.radians(p[1]))
    best = float("inf")
    for ln in lines:
        for a, b in zip(ln, ln[1:]):
            ax, ay, bx, by = (a[0] - p[0]) * kx, a[1] - p[1], (b[0] - p[0]) * kx, b[1] - p[1]
            dx, dy = bx - ax, by - ay
            u = max(0.0, min(1.0, -(ax * dx + ay * dy) / ((dx * dx + dy * dy) or 1e-18)))
            best = min(best, (ax + u * dx) ** 2 + (ay + u * dy) ** 2)
    return best


def _foreign(f, own, other):
    """A piste piece of a neighbouring resort: nearer to lifts this resort does not list than to its own,
    and more than about 1.5 km from its own lifts."""
    m = _mid(f)
    d_own = _seg_d2(m, own)
    return d_own > 0.0135 ** 2 and _seg_d2(m, other) < d_own


def _link_lifts(osm, lifts, aliases):
    """{osm feature id: lift row index}. Best pairs first, one row per line and one line per row
    (a lift drawn as several pieces in OSM keeps all pieces that carry the same name)."""
    pairs = []
    for fi, f in enumerate(osm):
        for ri, row in enumerate(lifts):
            alias = next((v for k, v in aliases.items() if _norm(row["name"]).startswith(_norm(k))), None)
            if alias is not None:
                score = 2.0 if _alias_hit(alias, f) else 0.0
            else:
                score = _name_score(f["name"], row["name"])
            if score >= 0.6:
                pairs.append((-score, fi, ri))
    out, used_r, row_name = {}, set(), {}
    for s, fi, ri in sorted(pairs):
        f = osm[fi]
        if f["id"] in out:
            continue
        if ri in used_r and row_name.get(ri) != _norm(f["name"]) and s > -2.0:   # aliases may name several lines
            continue
        out[f["id"]] = ri
        used_r.add(ri)
        row_name[ri] = _norm(f["name"])
    return out


def _link_pistes(osm, slopes, area_of, area_pts):
    """{osm feature id: slope row index}: every OSM piste piece goes to its best row (rows collect many pieces)."""
    rows = []
    for ri, r in enumerate(slopes):
        rows.append((ri, (r.get("number") or "").lower().replace(" ", ""), r["name"], area_of(r) if area_of else "",
                     r.get("difficulty") or ""))
    out = {}
    for f in osm:
        nums = {n for n in (_num(f["ref"]), _num(f["name"]), (f["ref"] or "").lower().replace(" ", "")) if n}
        fname = re.sub(r"^\s*\d{1,3}\s?[a-e]?\b", "", f["name"]).strip()
        # area of this piece: the area whose linked lifts are nearest
        area = None
        if area_pts:
            m = _mid(f)
            area = min(area_pts, key=lambda a: min(_dist2(m, p) for p in area_pts[a]))
        colour = _DIFF.get(f.get("diff"), "")
        best, best_s = None, 0.0
        for ri, num, name, rarea, rdiff in rows:
            ns = _name_score(fname, name) if fname else 0.0
            hit = bool(num and num in nums)
            if not hit and ns < 0.75:
                continue
            s = (1.0 if hit else 0.0) + ns
            if area_pts and rarea in area_pts:                 # same number, other area: needs a name to win
                s += 0.6 if rarea == area else -0.6
            if colour and rdiff:
                s += 0.3 if colour == rdiff else 0.0
            if s >= (1.0 if hit else 0.75) and s > best_s:
                best, best_s = ri, s
        if best is not None:
            out[f["id"]] = best
    return out


def overlay(resort, lifts, slopes, area_of=None, aliases=None, sheets=None, pano=None, max_tiles=200, max_px=4600):
    """Build the live map and give linked list rows a "key". Never raises.
    Without sheets: returns one overlay dict (or None).
    With sheets = {sheet id: [area, ...]}: returns {sheet id: overlay}, one map per group of areas
    (area_of must then be given); a list row's key is kept if its line is on any sheet.
    pano: name of an adapters/pano/<name>.lines.json to draw on the resort's panorama instead of swisstopo,
    or with sheets {sheet id: name}."""
    try:
        return _build(resort, lifts, slopes, area_of, aliases or {}, sheets, pano, max_tiles, max_px)
    except Exception:
        for r in lifts + slopes:
            r.pop("key", None)
        return {} if sheets else None


def _build(resort, lifts, slopes, area_of, aliases, sheets, pano, max_tiles, max_px):
    with open(os.path.join(_DIR, resort + ".json")) as fh:
        osm = json.load(fh)["features"]
    olifts = [f for f in osm if f["k"] == "lift" and f["name"]]
    opistes = [f for f in osm if f["k"] == "piste"]

    lift_link = _link_lifts(olifts, lifts, aliases)
    own = [f["pts"] for f in olifts if f["id"] in lift_link]
    other = [f["pts"] for f in osm if f["k"] == "lift" and f["id"] not in lift_link]
    opistes = [f for f in opistes if not _foreign(f, own, other)]
    area_pts = {}
    if area_of:
        for f in olifts:
            if f["id"] in lift_link:
                area_pts.setdefault(area_of(lifts[lift_link[f["id"]]]), []).extend(map(tuple, f["pts"]))
    if area_of:                                            # only areas that have pistes of their own
        slope_areas = {area_of(r) for r in slopes}
        area_pts = {a: v for a, v in area_pts.items() if a in slope_areas}
    piste_link = _link_pistes(opistes, slopes, area_of, area_pts)

    # one feature per linked row (all its OSM pieces); unlinked pieces are candidates for grey lines
    linked, by_key = [], {}
    key_of = {id(r): k for k, _, r in skilib.row_keys(lifts, slopes)}
    for kind, link, rows, src in (("lift", lift_link, lifts, olifts), ("slope", piste_link, slopes, opistes)):
        for f in src:
            ri = link.get(f["id"])
            if ri is None:
                continue
            row = rows[ri]
            key = key_of[id(row)]
            row["key"] = key
            if key not in by_key:
                by_key[key] = {"key": key, "t": kind, "name": row["name"].split(" | ")[0],   # "Totalp | 4-seater chairlift"
                               "number": row.get("number", "") if kind == "slope" else "",
                               "cat": row.get("difficulty", "") if kind == "slope" else "", "status": row["status"], "lines": [], "ids": [],
                               "area": area_of(row) if area_of else ""}
                linked.append(by_key[key])
            by_key[key]["lines"].append(f["pts"])
            by_key[key]["ids"].append(f["id"])
    if not linked:
        raise RuntimeError("no OSM line could be linked to the list")
    extras = []
    for f in olifts + opistes:
        if f["id"] in lift_link or f["id"] in piste_link:
            continue
        slope = f["k"] == "piste"
        extras.append({"key": "%s:osm:%s" % (resort, f["id"]), "t": "slope" if slope else "lift",
                       "name": f["name"] or ("Piste %s" % f["ref"] if f["ref"] else "Unnamed piste" if slope else "Lift"),
                       "number": f["ref"] if slope else "", "cat": _DIFF.get(f.get("diff"), "") if slope else "",
                       "status": "unknown", "lines": [f["pts"]], "ids": [f["id"]]})
    def one(sid, group):
        name = pano.get(sid) if isinstance(pano, dict) else pano
        if name and os.path.exists(os.path.join(_PANO, name + ".lines.json")):
            return _pano_sheet(linked + extras, name)              # every line the panorama has room for
        return _sheet(group, extras, max_tiles, max_px)

    if not sheets:
        return one(None, linked)
    out = {}
    for sid, areas in sheets.items():
        o = one(sid, [f for f in linked if f["area"] in areas])
        if o:
            out[sid] = o
    drawn = {f["key"] for o in out.values() for f in o["features"]}
    for r in lifts + slopes:
        if r.get("key") and r["key"] not in drawn:
            del r["key"]
    return out


def _pano_sheet(feats, name):
    """One map on the resort's panorama: each OSM piece is drawn where tools/pano_fit.py placed it;
    a feature none of whose pieces is on this panorama is left out. None if nothing is left."""
    with open(os.path.join(_PANO, name + ".lines.json")) as fh:
        pano = json.load(fh)
    placed = pano["lines"]
    out = []
    for f in feats:
        lines = [placed[i] for i in f["ids"] if i in placed]
        if lines:
            g = {k: v for k, v in f.items() if k not in ("ids", "area")}
            g["lines"] = lines
            out.append(g)
    if not any(":osm:" not in f["key"] for f in out):
        return None
    return {"image": pano["image"], "features": out, "labels": [], "credit": PANO_CREDIT}


def _sheet(linked, extras, max_tiles, max_px):
    """One map: the linked lines, plus unlinked lines that lie wholly inside their area. None if empty."""
    if not linked:
        return None
    lons = [p[0] for f in linked for ln in f["lines"] for p in ln]
    lats = [p[1] for f in linked for ln in f["lines"] for p in ln]
    w, e, s, n = min(lons), max(lons), min(lats), max(lats)
    padx, pady = (e - w) * 0.04, (n - s) * 0.04
    w, e, s, n = w - padx, e + padx, s - pady, n + pady
    inside = lambda p: w <= p[0] <= e and s <= p[1] <= n
    feats = [dict(f) for f in linked] + [dict(f) for f in extras if all(inside(p) for ln in f["lines"] for p in ln)]
    for f in feats:
        f.pop("ids", None)

    # tile grid: the largest zoom that stays within the tile / pixel budget
    for z in range(16, 10, -1):
        x0, y0 = _merc(w, n, z)
        x1, y1 = _merc(e, s, z)
        tx0, ty0, tx1, ty1 = int(x0 // 256), int(y0 // 256), int(x1 // 256), int(y1 // 256)
        cols, nrows = tx1 - tx0 + 1, ty1 - ty0 + 1
        if cols * nrows <= max_tiles and cols * 256 <= max_px:
            break
    W, H = cols * 256, nrows * 256
    for f in feats:
        f.pop("area", None)
        f["lines"] = [[[round((x - tx0 * 256) / W, 5), round((y - ty0 * 256) / H, 5)]
                       for x, y in (_merc(lon, lat, z) for lon, lat in ln)] for ln in f["lines"]]
    # weight: lines a little heavier than on a painted panorama, fade: white veil over the busy topographic map
    return {"tiles": {"template": TILES.replace("{z}", str(z)), "size": 256, "cols": cols, "rows": nrows,
                      "width": W, "height": H, "x0": tx0, "y0": ty0},
            "features": feats, "labels": [], "credit": CREDIT, "weight": 1.6, "fade": 0.35}
