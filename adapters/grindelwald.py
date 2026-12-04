"""Grindelwald–Wengen (Jungfrau Ski Region): live status from jungfrau.ch.

Lifts, pistes, snow and resort messages come from jungfrau.ch's resort API, the data the Jungfrau
Railways' own map app (maps.jungfrau.ch) and slope-data page load. It covers three sectors:
Grindelwald-Wengen, Grindelwald-First and Mürren-Schilthorn, each with its own "lastUpdated".
(grindelwald.swiss also publishes a report, but it is updated far less often.)

The live maps are drawn from maps.jungfrau.ch: for every sheet it lays an SVG overlay (lines of lifts /
pistes, ids "resort_<r>_lift_<id>" / "_rail_" / "_track_<id>") over one painted background picture, both
stretched to the same 1600x1000 box. <r> and <id> are the SISmedia ids the API gives every lift and
track, so a list row and its line share the key "<r>:lift:<id>" / "<r>:track:<id>" exactly.
Webcams are listed from grindelwald.swiss.
"""
import html
import re
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor

import skilib

WEBCAM_PAGE = "https://grindelwald.swiss/en/service/webcams.html"

RESORT = {
    "id": "grindelwald",
    "name": "Grindelwald–Wengen",
    "lat": 46.585, "lon": 7.961,     # Kleine Scheidegg
    "elev_top": 2970,                # Schilthorn (highest lift station used for skiing)
    "elev_base": 943,                # Grindelwald Grund
    "maps": [
        # Drawn by the page from fetch()["overlays"][id] (see _overlays below).
        {"label": "Live map — Grindelwald–Wengen", "kind": "overlay", "id": "grindelwald-wengen"},
        {"label": "Live map — Grindelwald–First", "kind": "overlay", "id": "grindelwald-first"},
        {"label": "Live map — Mürren–Schilthorn", "kind": "overlay", "id": "muerren-schilthorn"},
        {"label": "Grindelwald–Wengen", "kind": "iframe", "url": "https://maps.jungfrau.ch/winter/iframe/grindelwald-wengen/"},
        {"label": "Grindelwald–First", "kind": "iframe", "url": "https://maps.jungfrau.ch/winter/iframe/grindelwald-first/"},
        {"label": "Mürren–Schilthorn", "kind": "iframe", "url": "https://maps.jungfrau.ch/winter/iframe/muerren-schilthorn/"},
    ],
    "source_name": "jungfrau.ch",
    "source_url": "https://www.jungfrau.ch/en-gb/live/slope-data/",
}

_MAPS = "https://maps.jungfrau.ch/"
_API = "https://www.jungfrau.ch/api/resort/v01/winter/overview"   # what maps.jungfrau.ch itself loads
# overlay id -> file name used by maps.jungfrau.ch, pixel size of its background picture
# (the app stretches picture and SVG to the same box; all three pictures have the SVG's 16:10 aspect)
_SHEETS = (
    ("grindelwald-wengen", "winter_grindelwald_wengen", (1600, 1000)),
    ("grindelwald-first", "winter_grindelwald_first", (1600, 1000)),
    ("muerren-schilthorn", "winter_muerren_schilthorn", (2400, 1500)),
)

_STATUS = {"OPEN": "open", "CLOSED": "closed", "IN_PREPARATION": "soon", "UNAVAILABLE": "unknown"}
_SKIP_LIFTS = ("BUS", "SKI_BUS", "AVALANCHE_INFO")      # not lifts: bus lines and the avalanche-level "lights"
_LIFT_TYPES = {"RACK_RAILWAY": "Rack railway", "FUNICULAR": "Funicular", "CABLE_CAR": "Gondola",
               "AERIAL_TRAMWAY": "Cable car", "SKI_LIFT": "Ski lift", "CONVEYOR_BELT": "Magic carpet"}
_PISTES = {"PISTE_EASY", "PISTE_MEDIUM", "PISTE_HARD", "PISTE_VARIANT", "PISTE_COMBINED", "VALLEY_RUN"}
_DIFFICULTY = {"EASY": "blue", "MEDIUM": "red", "HARD": "black", "VARIANT": "yellow"}
_CONDITIONS = {"POWDER": "Powder", "HARD_PACKED": "Hard packed", "PACKED": "Packed", "WET": "Wet", "SPRING": "Spring snow",
               "ICY": "Icy", "VARIABLE": "Variable", "GRANULAR": "Granular", "SLUSHY": "Slushy", "UNAVAILABLE": None}
_AVALANCHE = {"LOW": "low", "MODERATE": "moderate", "CONSIDERABLE": "considerable", "HIGH": "high", "VERY_HIGH": "very high"}
_CACHE = {}            # static map geometry, kept for a few hours on a warm instance
_CACHE_S = 6 * 3600
_SVG = "{http://www.w3.org/2000/svg}"
_XLINK = "{http://www.w3.org/1999/xlink}href"
_NUM = re.compile(r"[-+]?(?:\d*\.\d+|\d+\.?)(?:[eE][-+]?\d+)?")


def _webcams():
    """Live list from grindelwald.swiss: each card has a link, a name and a current still
    (mostly Roundshot: backend.roundshot.com/cams/<id>/default; we ask for the lighter /quarter)."""
    try:
        page = skilib.get(WEBCAM_PAGE, timeout=25)
        cams = []
        for link, name, img in re.findall(r'<a href="([^"]+)" title="Learn more about ([^"]*)"[^>]*>\s*<img src="([^"]+)"', page):
            link, img = html.unescape(link), html.unescape(img)
            img = re.sub(r"^(https://backend\.roundshot\.com/cams/[0-9a-f]+)/default$", r"\1/quarter", img)
            cams.append(skilib.webcam(skilib.text(name), link, img))
        # lift-company cams in the ski area first, then huts / hotels / village
        ski = ("jungfrau.roundshot.com", "maennlichen.roundshot.com", "feratel.com")
        cams.sort(key=lambda c: 0 if any(h in (c["url"] or "") for h in ski) else 1)
        return cams[:16]
    except Exception:
        return []          # webcams must never break the lift report



# ---------------------------------------------------------------- live maps (maps.jungfrau.ch)

def _cached(key, make):
    hit = _CACHE.get(key)
    if hit and time.time() - hit[0] < _CACHE_S:
        return hit[1]
    val = make()
    _CACHE[key] = (time.time(), val)
    return val


def _mul(m, n):
    a, b, c, d, e, f = m
    a2, b2, c2, d2, e2, f2 = n
    return (a * a2 + c * b2, b * a2 + d * b2, a * c2 + c * d2, b * c2 + d * d2, a * e2 + c * f2 + e, b * e2 + d * f2 + f)


def _transform(s):
    """SVG transform attribute -> affine matrix (a, b, c, d, e, f)."""
    import math
    m = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    for name, args in re.findall(r"(matrix|translate|scale|rotate|skewX|skewY)\s*\(([^)]*)\)", s or ""):
        v = [float(x) for x in _NUM.findall(args)]
        if name == "matrix" and len(v) == 6:
            t = tuple(v)
        elif name == "translate":
            t = (1, 0, 0, 1, v[0], v[1] if len(v) > 1 else 0)
        elif name == "scale":
            t = (v[0], 0, 0, v[1] if len(v) > 1 else v[0], 0, 0)
        elif name == "rotate":
            r = math.radians(v[0])
            t = (math.cos(r), math.sin(r), -math.sin(r), math.cos(r), 0, 0)
            if len(v) == 3:
                t = _mul(_mul((1, 0, 0, 1, v[1], v[2]), t), (1, 0, 0, 1, -v[1], -v[2]))
        elif name == "skewX":
            t = (1, 0, math.tan(math.radians(v[0])), 1, 0, 0)
        elif name == "skewY":
            t = (1, math.tan(math.radians(v[0])), 0, 1, 0, 0)
        else:
            continue
        m = _mul(m, t)
    return m


def _apply(m, p):
    return (m[0] * p[0] + m[2] * p[1] + m[4], m[1] * p[0] + m[3] * p[1] + m[5])


def _bez(p0, pts, out):
    """Append points of a quadratic/cubic Bezier from p0 through control points pts (end point last)."""
    ctrl = [p0] + pts
    span = sum(((ctrl[i + 1][0] - ctrl[i][0]) ** 2 + (ctrl[i + 1][1] - ctrl[i][1]) ** 2) ** .5 for i in range(len(ctrl) - 1))
    n = max(2, min(24, int(span / 3)))
    for k in range(1, n + 1):
        t = k / n
        q = ctrl
        while len(q) > 1:
            q = [((1 - t) * q[i][0] + t * q[i + 1][0], (1 - t) * q[i][1] + t * q[i + 1][1]) for i in range(len(q) - 1)]
        out.append(q[0])


def _path(d):
    """SVG path data -> list of polylines (Bezier curves flattened) in the path's own coordinates."""
    toks = re.findall(r"[MmLlHhVvCcSsQqTtAaZz]|" + _NUM.pattern, d or "")
    lines, cur, i = [], [], 0
    x = y = sx = sy = 0.0
    cmd, last_ctrl = None, None
    while i < len(toks):
        if toks[i].isalpha():
            cmd = toks[i]
            i += 1
            if cmd in "Zz":
                if cur:
                    cur.append((sx, sy))
                x, y, last_ctrl = sx, sy, None
                continue
        if cmd is None:
            break
        rel, C = cmd.islower(), cmd.upper()
        need = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "T": 2, "A": 7}[C]
        if i + need > len(toks):
            break
        v = [float(t) for t in toks[i:i + need]]
        i += need
        ox, oy = (x, y) if rel else (0.0, 0.0)
        if C == "M":
            if len(cur) > 1:
                lines.append(cur)
            x, y = ox + v[0], oy + v[1]
            sx, sy, cur = x, y, [(x, y)]
            cmd = "l" if rel else "L"           # further pairs are line-tos
            last_ctrl = None
            continue
        if not cur:
            cur = [(x, y)]
        if C in "LHVTA":
            if C == "L":
                x, y = ox + v[0], oy + v[1]
            elif C == "H":
                x = ox + v[0] if rel else v[0]
            elif C == "V":
                y = oy + v[0] if rel else v[0]
            elif C == "A":                      # not used by this map; keep the end point
                x, y = ox + v[5], oy + v[6]
            else:                               # T: smooth quadratic
                c1 = (2 * x - last_ctrl[0], 2 * y - last_ctrl[1]) if last_ctrl else (x, y)
                e = (ox + v[0], oy + v[1])
                _bez((x, y), [c1, e], cur)
                x, y, last_ctrl = e[0], e[1], c1
                continue
            cur.append((x, y))
            last_ctrl = None
        else:
            if C == "C":
                c1, c2, e = (ox + v[0], oy + v[1]), (ox + v[2], oy + v[3]), (ox + v[4], oy + v[5])
            elif C == "S":
                c1 = (2 * x - last_ctrl[0], 2 * y - last_ctrl[1]) if last_ctrl else (x, y)
                c2, e = (ox + v[0], oy + v[1]), (ox + v[2], oy + v[3])
            else:                               # Q
                c1, e = (ox + v[0], oy + v[1]), (ox + v[2], oy + v[3])
                _bez((x, y), [c1, e], cur)
                x, y, last_ctrl = e[0], e[1], c1
                continue
            _bez((x, y), [c1, c2, e], cur)
            x, y, last_ctrl = e[0], e[1], c2
    if len(cur) > 1:
        lines.append(cur)
    return lines


def _simplify(pts, tol):
    """Douglas-Peucker in map pixels (drops points that change the line by less than tol)."""
    if len(pts) < 3:
        return pts
    keep, stack = [0, len(pts) - 1], [(0, len(pts) - 1)]
    while stack:
        a, b = stack.pop()
        (ax, ay), (bx, by) = pts[a], pts[b]
        dx, dy = bx - ax, by - ay
        ln = (dx * dx + dy * dy) ** .5 or 1e-9
        best, idx = 0.0, None
        for k in range(a + 1, b):
            dist = abs(dy * (pts[k][0] - ax) - dx * (pts[k][1] - ay)) / ln
            if dist > best:
                best, idx = dist, k
        if idx is not None and best > tol:
            keep.append(idx)
            stack += [(a, idx), (idx, b)]
    return [pts[k] for k in sorted(set(keep))]


def _shape(e, m):
    """Polylines of one <path>/<line>/<polyline> element, in SVG user space."""
    m = _mul(m, _transform(e.get("transform")))
    tag = e.tag.replace(_SVG, "")
    if tag == "path":
        lines = _path(e.get("d"))
    elif tag == "line":
        lines = [[(float(e.get("x1", 0)), float(e.get("y1", 0))), (float(e.get("x2", 0)), float(e.get("y2", 0)))]]
    elif tag in ("polyline", "polygon"):
        v = [float(n) for n in _NUM.findall(e.get("points") or "")]
        lines = [list(zip(v[0::2], v[1::2]))]
    else:
        return []
    return [[_apply(m, p) for p in ln] for ln in lines if len(ln) > 1]


def _text(e, defs):
    """Visible text of a label group: inline <text> or <use> of a <text> in <defs>."""
    for t in e.iter():
        if t.tag == _SVG + "text":
            return " ".join(" ".join((s.text or "").split()) for s in t.iter(_SVG + "tspan")).strip(), t
        if t.tag == _SVG + "use" and (t.get(_XLINK) or "").lstrip("#") in defs:
            d = defs[(t.get(_XLINK) or "").lstrip("#")]
            return " ".join(" ".join((s.text or "").split()) for s in d.iter(_SVG + "tspan")).strip(), d
    return "", None


def _sheet(name):
    """Parse one overlay SVG -> geometry of every lift / rail / piste line and the place labels.
    Coordinates are fractions of the SVG's viewBox, which the app stretches over the background picture."""
    svg = skilib.get(_MAPS + "images/overlays/winter/online/%s.svg" % name, timeout=20)
    root = ET.fromstring(svg.encode("utf-8"))
    vb = [float(v) for v in _NUM.findall(root.get("viewBox") or "")]
    if len(vb) != 4 or vb[2] <= 0 or vb[3] <= 0:
        raise RuntimeError("overlay %s has no usable viewBox" % name)
    x0, y0, vw, vh = vb
    defs = {d.get("id"): d for d in root.iter() if d.tag == _SVG + "text" and d.get("id")}
    frac = lambda p: [round((p[0] - x0) / vw, 5), round((p[1] - y0) / vh, 5)]
    items, labels = {}, []

    def walk(e, m):
        m = _mul(m, _transform(e.get("transform")))
        gid = e.get("id") or ""
        hit = re.match(r"resort_(\d+)_(lift|rail|track)_(\d+)$", gid)
        if hit:
            r, kind, num = hit.groups()
            want = ("blue",) if kind == "rail" else ("path",)      # visible line; "ha" = hit area, "path_ar" = arrow head
            lines = []
            for c in e:
                if c.get("id") in want:
                    lines += [_simplify(ln, 0.3) for ln in _shape(c, m)]
            if lines:
                key = "%s:%s:%s" % (r, "track" if kind == "track" else "lift", num)
                items.setdefault(key, []).extend([frac(p) for p in ln] for ln in lines)
            return
        if gid.startswith("location_"):
            txt, el = "", None
            for c in e:                                            # big label first, then the small one
                if c.get("id") in ("label", "label_small"):
                    txt, el = _text(c, defs)
                    if txt:
                        break
            if txt:
                dot = next((c for c in e if c.get("id") == "location_dot"), None)
                if dot is not None:                                # the place's dot (circle r=8 at 8,8)
                    p = _apply(_mul(m, _transform(dot.get("transform"))), (8, 8))
                else:                                              # start of the label text
                    ts = next(iter(el.iter(_SVG + "tspan")), None)
                    p = _apply(m, (float((ts if ts is not None else el).get("x") or 0), float((ts if ts is not None else el).get("y") or 0)))
                if txt.isupper():
                    txt = txt.title()
                labels.append({"name": txt, "x": frac(p)[0], "y": frac(p)[1]})
            return
        for c in e:
            if c.tag == _SVG + "g":
                walk(c, m)

    for c in root:
        if c.tag == _SVG + "g":
            walk(c, (1.0, 0.0, 0.0, 1.0, 0.0, 0.0))
    return {"items": items, "labels": labels}


def _lift_type(t):
    m = re.match(r"CHAIR_LIFT_(\d+)_SEATS$", t or "")
    if m:
        return "%s-seater chairlift" % m.group(1)
    return _LIFT_TYPES.get(t, (t or "").replace("_", " ").capitalize())


def _hours(info):
    """'... **Betriebszeiten**\ntäglich 09:00 - 16:00 Uhr ...' -> '09:00-16:00' (None if not given)."""
    m = re.search(r"(\d{1,2}[:.]\d{2})\s*[-–]\s*(\d{1,2}[:.]\d{2})", info or "")
    return "%s-%s" % (m.group(1).replace(".", ":"), m.group(2).replace(".", ":")) if m else None


def _sector(res):
    return (res.get("resort") or {}).get("name", "").replace("-", "–")


def _report(api):
    """Lift rows, piste rows (with "km") and per-sector info from the API, each row keyed like its map line."""
    lifts, slopes = [], []
    for res in (api.get("data") or {}).get("resorts") or []:
        sector = _sector(res)
        for l in sorted(res.get("lifts") or [], key=lambda x: x.get("orderInReport") or 0):
            if l.get("liftType") in _SKIP_LIFTS or not l.get("sismediaLiftId"):
                continue
            status = _STATUS.get(l.get("status"), "unknown")
            notes = ["No information" if l.get("status") == "UNAVAILABLE" else ""]
            if status in ("open", "soon"):
                notes.append(_hours(l.get("info")) or "")
            notes.append(sector)
            row = skilib.lift(l.get("name"), _lift_type(l.get("liftType")), status, ", ".join(n for n in notes if n))
            row["key"] = "%s:lift:%s" % (l["sismediaResortId"], l["sismediaLiftId"])
            lifts.append(row)
        for t in sorted(res.get("tracks") or [], key=lambda x: x.get("orderInReport") or 0):
            if t.get("trackType") not in _PISTES or not t.get("sismediaTrackId"):
                continue
            m = re.match(r"(\d+[a-z]?)\s+(.*)$", t.get("name") or "")
            number, name = (m.group(1), m.group(2)) if m else ("", t.get("name") or "")
            notes = ["No information" if t.get("status") == "UNAVAILABLE" else "",
                     "Valley run" if t.get("trackType") == "VALLEY_RUN" else "", sector]
            row = skilib.slope(name, number, _DIFFICULTY.get(t.get("difficulty"), ""),
                               _STATUS.get(t.get("status"), "unknown"), ", ".join(n for n in notes if n))
            row["key"] = "%s:track:%s" % (t["sismediaResortId"], t["sismediaTrackId"])
            row["km"] = (t.get("lengthInMeter") or 0) / 1000.0
            slopes.append(row)
    return lifts, slopes


def _snow_and_notes(api):
    """Headline snow = the sector with the most snow on the mountain; every sector's figures go to the notes."""
    notes, best = [], None
    resorts = (api.get("data") or {}).get("resorts") or []
    newest = max((r.get("lastUpdated") or "" for r in resorts), default="")
    for res in resorts:
        s, sector = res.get("summary") or {}, _sector(res)
        peak, valley = s.get("peakSnow") or {}, s.get("valleySnow") or {}
        top, base = peak.get("heightInCm"), valley.get("heightInCm")
        if top is not None or base is not None:
            cond = _CONDITIONS.get(peak.get("condition"), (peak.get("condition") or "").replace("_", " ").capitalize() or None)
            notes.append("Snow %s: mountain %s cm, valley %s cm%s" % (
                sector, "?" if top is None else int(top), "?" if base is None else int(base), ", " + cond.lower() if cond else ""))
            if best is None or (top or 0) > (best["top_cm"] or 0):
                best = {"top_cm": None if top is None else int(top), "base_cm": None if base is None else int(base),
                        "new_cm": None if peak.get("last24hInCm") is None else int(peak["last24hInCm"]),
                        "condition": cond, "updated": None}
        av = s.get("avalancheRisk") or {}
        if av.get("level"):
            notes.append("Avalanche danger %s: level %s (%s)" % (sector, av["level"], _AVALANCHE.get(av.get("name"), (av.get("name") or "").lower())))
        msgs = s.get("messages") or {}
        for msg in (msgs.get("en") or msgs.get("de") or []):
            msg = msg.strip(" *")
            if msg:
                notes.append("%s: %s" % (sector, msg))
        upd = res.get("lastUpdated") or ""
        if upd and newest and upd[:13] < newest[:13]:
            notes.append("%s data last updated %s" % (sector, skilib.utc_to_swiss(upd)[11:16]))
    return best, notes, (skilib.utc_to_swiss(newest) if newest else None)


def _overlays(rows):
    """{sheet id: overlay} for every sheet that could be read. Lines and list rows share their key, so every
    line takes the status of its row; a line with no row (not in the API, or a bus) is left out. Never raises."""
    by_key = {r["key"]: r for r in rows}
    out = {}
    try:
        with ThreadPoolExecutor(max_workers=3) as ex:
            futs = {sid: ex.submit(_cached, "svg:" + name, lambda n=name: _sheet(n)) for sid, name, _size in _SHEETS}
            for sid, name, (w, h) in _SHEETS:
                try:
                    s = futs[sid].result()
                except Exception:
                    continue                                       # a failed sheet is simply left out
                feats = []
                for key, lines in s["items"].items():
                    row = by_key.get(key)
                    if not row:
                        continue
                    slope = ":track:" in key
                    feats.append({"key": key, "t": "slope" if slope else "lift", "name": row["name"],
                                  "number": row.get("number", "") if slope else "",
                                  "cat": row.get("difficulty", "") if slope else "", "status": row["status"], "lines": lines})
                if feats:
                    out[sid] = {"image": {"url": _MAPS + "images/backgrounds/winter/%s.webp" % name, "width": w, "height": h},
                                "features": feats, "labels": s["labels"]}
    except Exception:
        return {}
    return out


def fetch():
    api = skilib.get_json(_API, timeout=25, headers={"Referer": _MAPS})
    lifts, slope_rows = _report(api)
    if not lifts:
        raise RuntimeError("jungfrau.ch resort API: no lifts (format changed?)")
    snow, notes, updated = _snow_and_notes(api)

    overlays = _overlays(lifts + slope_rows)
    drawn = {f["key"] for o in overlays.values() for f in o["features"]}
    for r in lifts + slope_rows:                                   # a key only where there is a line to light up
        if r["key"] not in drawn:
            del r["key"]
    km = lambda rows: round(sum(r["km"] for r in rows), 1)
    slopes = {"open": sum(1 for r in slope_rows if r["status"] == "open"), "total": len(slope_rows),
              "open_km": km([r for r in slope_rows if r["status"] == "open"]), "total_km": km(slope_rows)} if slope_rows else None
    for r in slope_rows:
        del r["km"]

    return {"updated": updated, "lifts": lifts, "slopes": slopes, "slope_list": slope_rows,
            "webcams": _webcams(), "snow": snow, "notes": notes, "overlays": overlays}
