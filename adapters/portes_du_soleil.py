"""Portes du Soleil: live data from the Intermaps interactive map."""
import html
import json
import re
import xml.etree.ElementTree as ET

import skilib

_MAP = "https://winter.intermaps.com"
_PAGE = _MAP + "/portes_du_soleil?lang=en"

RESORT = {
    "id": "portes-du-soleil",
    "name": "Portes du Soleil",
    "lat": 46.19, "lon": 6.77,
    "elev_top": 2254,
    "elev_base": 1000,
    "maps": [
        # Drawn by the page itself from fetch()["overlay"]: the Intermaps panorama tiles with the
        # lift/slope lines of the same map (see _overlay below).
        {"label": "Live map", "kind": "overlay"},
        {"label": "Interactive map", "kind": "iframe", "url": "https://winter.intermaps.com/portes_du_soleil?lang=en"},
    ],
    "source_name": "portesdusoleil.com (Intermaps)",
    "source_url": "https://www.portesdusoleil.com/en-hiver/plan-des-pistes/",
}

_STATUS = {"open": "open", "closed": "closed", "closed_outoforder": "closed", "in_preparation": "soon"}
_DIFF = {"very-easy": "blue", "easy": "blue", "medium": "red", "difficult": "black"}   # the source's own grades
_NOTE = {"closed_outoforder": "Out of order", "in_preparation": "In preparation"}


def _webcams():
    """Per-village webcam pages listed on portesdusoleil.com (links only: the cams are embedded players,
    there is no stable still-image link). A failure here must never break the adapter."""
    try:
        page = skilib.get("https://en.portesdusoleil.com/webcams/", timeout=15)
        cams, seen = [], set()
        for m in re.finditer(r'(?s)href="(https&#x3A;&#x2F;&#x2F;en\.portesdusoleil\.com&#x2F;webcams&#x2F;[^"]+)"(.*?)</a>', page):
            url = html.unescape(m.group(1))
            title = re.search(r'(?s)<span class="card-title[^"]*">(.*?)</span>', m.group(2))
            if url in seen or not title:
                continue
            seen.add(url)
            name = re.sub(r"(?i)^webcam\s+|\s+webcam$", "", skilib.text(title.group(1)))
            cams.append(skilib.webcam(name, url, None))
        return sorted(cams, key=lambda c: c["name"])[:16]
    except Exception:
        return []


_SVG = "{http://www.w3.org/2000/svg}"
_NUM = re.compile(r"[-+]?(?:\d*\.\d+|\d+\.?)(?:[eE][-+]?\d+)?|[A-Za-z]")


def _path_lines(d):
    """SVG path data -> list of polylines (one per subpath), curves flattened, in SVG units."""
    toks, lines, cur = _NUM.findall(d or ""), [], []
    i, cmd, x, y, sx, sy, px, py = 0, None, 0.0, 0.0, 0.0, 0.0, None, None

    def nums(n):
        nonlocal i
        v = [float(t) for t in toks[i:i + n]]
        if len(v) < n:
            raise ValueError("bad path data")
        i += n
        return v

    def bez(pts):                       # pts: control points incl. start; sampled in 8 steps
        out = []
        for k in range(1, 9):
            t = k / 8.0
            q = list(pts)
            while len(q) > 1:
                q = [((1 - t) * a[0] + t * b[0], (1 - t) * a[1] + t * b[1]) for a, b in zip(q, q[1:])]
            out.append(q[0])
        return out

    while i < len(toks):
        if toks[i].isalpha():
            cmd = toks[i]
            i += 1
            if cmd in "Zz":
                if cur:
                    cur.append((sx, sy))
                x, y, px, py = sx, sy, None, None
                continue
        elif cmd is None:
            raise ValueError("bad path data")
        rel, c = cmd.islower(), cmd.upper()
        ox, oy = (x, y) if rel else (0.0, 0.0)
        if c == "M":
            a, b = nums(2)
            if len(cur) > 1:
                lines.append(cur)
            x, y = ox + a, oy + b
            sx, sy, cur, px, py = x, y, [(x, y)], None, None
            cmd = "l" if rel else "L"            # extra pairs after M are line-tos
            continue
        if not cur:
            cur = [(x, y)]
        if c == "L":
            a, b = nums(2)
            x, y = ox + a, oy + b
            cur.append((x, y))
            px = py = None
        elif c == "H":
            x = (x if rel else 0.0) + nums(1)[0]
            cur.append((x, y))
            px = py = None
        elif c == "V":
            y = (y if rel else 0.0) + nums(1)[0]
            cur.append((x, y))
            px = py = None
        elif c in "CS":
            if c == "C":
                a = nums(6)
                c1 = (ox + a[0], oy + a[1])
                c2, e = (ox + a[2], oy + a[3]), (ox + a[4], oy + a[5])
            else:
                a = nums(4)
                c1 = (2 * x - px, 2 * y - py) if px is not None else (x, y)
                c2, e = (ox + a[0], oy + a[1]), (ox + a[2], oy + a[3])
            cur.extend(bez([(x, y), c1, c2, e]))
            (px, py), (x, y) = c2, e
        elif c in "QT":
            if c == "Q":
                a = nums(4)
                c1, e = (ox + a[0], oy + a[1]), (ox + a[2], oy + a[3])
            else:
                a = nums(2)
                c1 = (2 * x - px, 2 * y - py) if px is not None else (x, y)
                e = (ox + a[0], oy + a[1])
            cur.extend(bez([(x, y), c1, e]))
            (px, py), (x, y) = c1, e
        else:
            raise ValueError("unsupported path command %s" % cmd)
    if len(cur) > 1:
        lines.append(cur)
    return lines


def _shape_lines(el):
    """Polylines of every path/line/polyline inside an SVG element (no transforms in this source)."""
    out = []
    for e in el.iter():
        tag = e.tag.replace(_SVG, "")
        if e.get("transform"):
            raise ValueError("transformed SVG element: format changed")
        if tag == "path":
            out.extend(_path_lines(e.get("d")))
        elif tag == "line":
            out.append([(float(e.get("x1", 0)), float(e.get("y1", 0))), (float(e.get("x2", 0)), float(e.get("y2", 0)))])
        elif tag == "polyline":
            v = [float(t) for t in re.findall(r"[-+]?(?:\d*\.\d+|\d+\.?)(?:[eE][-+]?\d+)?", e.get("points") or "")]
            if len(v) >= 4:
                out.append(list(zip(v[0::2], v[1::2])))
    return out


def _svg(url):
    root = ET.fromstring(skilib.get(url, timeout=20).encode("utf-8"))
    vb = [float(v) for v in (root.get("viewBox") or "").replace(",", " ").split()]
    if len(vb) != 4 or vb[2] <= 0 or vb[3] <= 0:
        raise ValueError("SVG without viewBox")
    return root, vb


def _norm(lines, vb, eps=0.0005):
    """SVG units -> fractions 0..1 of the panorama (the source stretches the SVG over the whole picture),
    rounded to 5 decimals, dropping points closer than eps to the previous kept one."""
    out = []
    for ln in lines:
        pts = [((p[0] - vb[0]) / vb[2], (p[1] - vb[1]) / vb[3]) for p in ln]
        keep = [pts[0]]
        for q in pts[1:-1]:
            if abs(q[0] - keep[-1][0]) + abs(q[1] - keep[-1][1]) >= eps:
                keep.append(q)
        if len(pts) > 1:
            keep.append(pts[-1])
        if len(keep) > 1:
            out.append([[round(q[0], 5), round(q[1], 5)] for q in keep])
    return out


def _labels(vb_root):
    """Resort/village names from the map's own text layer (group "1" of the first text set). Source text is
    start-anchored at x: "anchor": "start" says so. Altitude lines ("1050m") are skipped; a name split over
    two lines (same x) is joined."""
    root, vb = vb_root
    grp = None
    for g in root.iter(_SVG + "g"):
        if g.get("id") == "txt_group_1":
            grp = next((c for c in g if c.get("id") == "1"), None)
            break
    if grp is None:
        return []
    out = []
    for t in grp.iter(_SVG + "text"):
        name = " ".join("".join(t.itertext()).split())
        if not name or re.fullmatch(r"\d+\s*m", name) or t.get("x") is None:
            continue
        x, y = float(t.get("x")), float(t.get("y"))
        if out and out[-1]["_x"] == x and 0 < y - out[-1]["_y"] < 12:
            out[-1]["name"] += " " + name
            continue
        out.append({"name": name, "_x": x, "_y": y})
    return [{"name": o["name"], "x": round((o["_x"] - vb[0]) / vb[2], 5), "y": round((o["_y"] - vb[1]) / vb[3], 5),
             "anchor": "start"} for o in out]


def _geometry():
    """Static part of the live map (baked by tools/bake_geometry.py): panorama tiles, every lift / slope line
    by its source id ("L_58662"), place labels. The map page's config says where the panorama tiles and the SVG
    line layers are; the viewer (Leaflet, CRS.Simple) stretches each SVG over the whole panorama, so SVG units /
    viewBox = fraction."""
    page = skilib.get(_PAGE, timeout=20)
    m = re.search(r"\bconfig\s*=\s*(\{.*\});\s*$", page, re.M)
    cfg = json.loads(m.group(1))
    levels = cfg["zoomLevels"]
    min_zoom = int(cfg.get("maxZoom") or 20) + 1 - len(levels)   # as the viewer computes it
    idx = max(i for i, lv in enumerate(levels) if lv["size"][0] <= 4096)   # ~4096 px wide is plenty
    w, h = int(levels[idx]["size"][0]), int(levels[idx]["size"][1])
    tpl = cfg["panorama"].replace("{z}", str(min_zoom + idx))
    if not tpl.startswith("https://") or "{x}" not in tpl or "{y}" not in tpl:
        raise RuntimeError("Intermaps panorama tile URL not understood")
    size = 256                                                     # Leaflet's default tile size
    lines = {}
    for path in [cfg["svgLayers"]["lift"]] + [p for p in cfg["svgLayers"]["others"] if re.search(r"/[LR]\.svg$", p)]:
        root, vb = _svg(_MAP + path)
        for g in root:
            mm = re.fullmatch(r"([LR]_\d+)_group", g.get("id") or "")
            if not mm:
                continue
            pg = next((c for c in g if c.get("id") == mm.group(1) + "_path"), None)
            ln = _norm(_shape_lines(pg), vb) if pg is not None else []
            if ln:
                lines[mm.group(1)] = ln
    try:
        labels = _labels(_svg(_MAP + next(p for p in cfg["svgLayers"]["others"] if p.endswith("/text.svg"))))
    except Exception:
        labels = []
    return {"tiles": {"template": tpl, "size": size, "cols": -(-w // size), "rows": -(-h // size), "width": w, "height": h},
            "lines": lines, "labels": labels}


def _overlay(rows):
    """Lift and slope lines of the Intermaps map on its own panorama painting, with live status.
    rows: {"L_58662": (feature dict without lines), ...} keyed by the source id used in the SVG layers."""
    try:
        geo = skilib.static("intermaps-portes-du-soleil", _geometry)
        feats = [dict(rows[sid], lines=ln) for sid, ln in geo["lines"].items() if sid in rows]
        if not feats:
            return None
        return {"tiles": geo["tiles"], "features": feats, "labels": geo["labels"]}
    except Exception:
        return None


def fetch():
    d = skilib.get_json("https://winter.intermaps.com/portes_du_soleil/data?lang=en")
    lifts, rows = [], {}
    for x in d["lifts"]:
        lf = skilib.lift(x["popup"]["title"].title(), x.get("subtitle"), _STATUS.get(x["status"], "unknown"), _NOTE.get(x["status"], ""))
        lifts.append(lf)
        rows[x["id"]] = (lf, {"key": x["id"], "t": "lift", "name": lf["name"], "number": "", "cat": "", "status": lf["status"]})
    slopes = d.get("slopes", [])
    slope_list = []
    for x in slopes:
        route = (x.get("subtitle") or "").lower().startswith("ski route")
        sl = skilib.slope(
            x["popup"]["title"].title(), x.get("number"),
            "yellow" if route else _DIFF.get(x["popup"].get("difficulty"), ""),
            _STATUS.get(x["status"], "unknown"), _NOTE.get(x["status"], ""))
        slope_list.append(sl)
        rows[x["id"]] = (sl, {"key": x["id"], "t": "slope", "name": sl["name"], "number": sl["number"],
                              "cat": sl["difficulty"], "status": sl["status"]})
    # "key" links a list row to its line on the live map: the Intermaps id ("L_58662", "R_58669"),
    # which is also the id of the line's group in the map's SVG layers. Rows without a line get no key.
    overlay = _overlay({k: v[1] for k, v in rows.items()})
    if overlay:
        drawn = {f["key"] for f in overlay["features"]}
        for k, (row, _) in rows.items():
            if k in drawn:
                row["key"] = k
    return {
        "updated": d.get("lastUpdate"),
        "lifts": lifts,
        "slopes": {"open": sum(1 for s in slopes if s["status"] == "open"), "total": len(slopes), "open_km": None, "total_km": None},
        "snow": None,
        "notes": [],
        "overlay": overlay,
        "slope_list": slope_list,
        "webcams": _webcams(),
    }
