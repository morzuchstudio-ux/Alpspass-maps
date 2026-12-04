"""Shared parser for resorts published through infosnow.ch (APG|SGA Mountain).

Not an adapter itself (no RESORT) - used by adelboden.py and verbier.py.

infosnow has, per resort id, an interactive map (tab=map-wi, a 4-5 MB page) and a much
smaller plain "snow report" list view. We read the list view. It exists in two layouts:

  * "web-wi-js"  (Adelboden, Lenk): a JS file that fills a <div>; rows look like
        <div class="isRec"><img .../pics/state/3/1.svg" alt="open"><img .../svg/color/9.svg">
        <div class="isTxt">C01 &bull; Geils - Hahnenmoos</div>
    grouped by <div class="isH3">sector</div> and <div class="isH1">Lifts (6/12 open)</div>.
  * "web-wi"     (Nendaz / 4 Vallées): an HTML page with tables; rows look like
        <td><img .../data/status/10/3.gif"></td><td><img .../data/anlage/1/10.gif"></td><td>Name</td>
    grouped by <h1>Lifts (1 from 75 installations in service)</h1> and <h2>sector</h2>.

Both use the same numbering:
  state icon  0 = no info, 1 = open, 2 = in preparation, 3 = closed
              (the map additionally uses 4 = out of service)
  type icon   the number of pub/pics/svg/color/<n>.svg, see LIFT_TYPES (lifts) and
              13/14/15 = blue/red/black slope, 16 = freeride/ski route, 17 = yellow route.

LIVE MAP (see "Live map" below): the interactive map page (tab=map-wi) is a painted
panorama cut into tiles (t1.isnow.ch/data/<map>/<z>/<x>/<y>.png) with ONE inline SVG drawn
over it that holds every lift and slope line, in the panorama's own pixel coordinates.
Each object's elements carry the infosnow object id (<g id="2052">, <path id="2353_1">).
The map's search (tab=map-<map>/search&q=%) lists every object with its element ids,
name and type icon, so we read the lines from the SVG and the names from the search.
"""
import math
import re
import unicodedata
import xml.etree.ElementTree as ET
from collections import Counter

import skilib

BASE = "https://www.infosnow.ch/~apgmontagne/"

# Read off the icon drawings (pub/pics/svg/color/<n>.svg); infosnow gives no text label.
LIFT_TYPES = {
    "1": "Beginner lift",
    "2": "Ski lift",
    "4": "Chairlift (2 seats)",
    "6": "Chairlift (4 seats)",
    "7": "Chairlift (6 seats)",
    "9": "Gondola",
    "10": "Cable car",
    "39": "Funitel",
    "41": "Group gondola",
    "58": "Magic carpet",
    "122": "Combined chair/gondola",
}

# Slope icons are plain colour discs (pub/pics/svg/color/<n>.svg): 13 is filled blue (#0c6eb4),
# 14 red (#e4021c), 15 black, 16 yellow (#fcea04, used for the "Freeride slopes" groups).
# Cross-checked with known pistes (Verbier "Mont Fort" = 15 black, "Vallon d'Arbi" = 16 itinerary).
# Others stay without difficulty: 17 = half red / half blue, 30 = orange (fun / speed slopes),
# 23 = grey (race pistes).
SLOPE_DIFFICULTY = {"13": "blue", "14": "red", "15": "black", "16": "yellow"}

_STATE = {"0": ("unknown", ""), "1": ("open", ""), "2": ("soon", "In preparation"),
          "3": ("closed", ""), "4": ("closed", "Out of service")}

_TOKEN = re.compile(
    r'<div class="isH3"[^>]*>(?P<h3>.*?)</div>'
    r'|<div[^>]*class="isH1"[^>]*>(?P<jh1>.*?)</div>'
    r'|<h1>(?P<h1>.*?)</h1>'
    r'|<div class="h1">(?P<dh1>.*?)</div>'
    r'|<h2>(?P<h2>.*?)</h2>'
    r'|<img[^>]*?/(?:state|status)/\d+/(?P<state>\d+)\.(?:svg|gif)"[^>]*>'
    r'(?:\s*</td>\s*<td[^>]*>)?\s*'
    r'(?:<img[^>]*?/(?P<ico>\d+)(?:-\d+)?\.(?:svg|gif)"[^>]*>)?'       # "9.svg", also "9-6.svg" (6-seat gondola)
    r'(?:\s*</td>\s*<td[^>]*>|\s*<div class="isTxt">)(?P<name>.*?)(?:</td>|</div>)',
    re.S,
)


def url(resort_id, view):
    if view == "web-wi-js":
        return "%s?type=ajax&tab=web-wi-js&lang=en&id=%s&saison=1&cat=" % (BASE, resort_id)
    return "%s?id=%s&lang=en&tab=%s" % (BASE, resort_id, view)


def _cm(value):
    m = re.search(r"\d+", value or "")
    return int(m.group(0)) if m else None


def _parse_rows(doc):
    """Walk the document in order and return (lifts, slopes) as lists of dicts."""
    lifts, slopes = [], []
    sector, block = "", ""
    for m in _TOKEN.finditer(doc):
        if m.group("h3") is not None:
            sector = skilib.text(m.group("h3"))
        elif m.group("h2") is not None:
            # "Mont Fort" under Lifts, "Mont Fort: Slopes" / "Verbier: Freeride slopes" under Slopes
            sector = skilib.text(m.group("h2")).split(":")[0].strip()
        elif m.group("state") is None:
            title = skilib.text(m.group("jh1") or m.group("h1") or m.group("dh1") or "").lower()
            block = "lifts" if title.startswith("lifts") else "slopes" if title.startswith("slopes") else ""
        elif block:
            raw = m.group("name")
            km = re.search(r"\((\d+(?:\.\d+)?)\s*km\)", skilib.text(raw))
            name = re.sub(r"\(\d+(?:\.\d+)?\s*km\)", "", skilib.text(raw)).strip()
            code = ""
            if "•" in name:                                   # "C01 • Geils - Hahnenmoos"
                code, name = [p.strip() for p in name.split("•", 1)]
            if not name:
                continue
            row = {"name": name, "code": code, "sector": sector, "ico": m.group("ico") or "",
                   "state": m.group("state"), "km": float(km.group(1)) if km else None}
            (lifts if block == "lifts" else slopes).append(row)
    return lifts, slopes


def _parse_snow(doc):
    """Snow stations as dicts: name, alt (m or None), depth_cm, fresh_cm, last (text or None)."""
    out = []
    # web-wi-js layout; generic labels ("in place", "In the ski area above") get the sector name
    sectors = [(h.start(), skilib.text(h.group(1))) for h in re.finditer(r'<div class="isH3"[^>]*>(.*?)</div>', doc, re.S)]
    for m in re.finditer(r'<div class="isM isM1">(.*?)</div>(.*?)(?=<div class="isM isM1">|<div class="isH|<div class="isBreakBox">|$)', doc, re.S):
        label = skilib.text(m.group(1))
        vals = {}
        for k, v in re.findall(r'<div class="isM0">([^<:]*):\s*</div>([^<]*)</div>', m.group(2)):
            vals[k.strip().lower()] = skilib.text(v)
        if "snow height" not in vals:
            continue
        alt = re.search(r"\((\d+)\s*m", label)
        last = vals.get("last snowfall")
        name = re.sub(r"\s*\(\d+\s*m[^)]*\)", "", label).strip()
        if name.lower().startswith("in "):
            sector = ([""] + [n for pos, n in sectors if pos < m.start()])[-1]
            name = ("%s, %s" % (sector, name[0].lower() + name[1:])).strip(", ")
        out.append({"name": name, "alt": int(alt.group(1)) if alt else None,
                    "depth_cm": _cm(vals.get("snow height")), "fresh_cm": _cm(vals.get("fresh snow")),
                    "last": last if last and last != "-" else None})
    # web-wi (table) layout: block headed "Snow | m a.s.l. | Snow height | Fresh snow"
    m = re.search(r'<div class="h1">\s*<div[^>]*>\s*Snow\b.*?Snow height.*?</table>', doc, re.S)
    if m:
        for name, alt, depth, fresh in re.findall(
                r"<tr>\s*<td[^>]*>([^<]+)</td>\s*<td[^>]*>\s*(\d+)\s*m\s*</td>\s*<td[^>]*>([^<]*)</td>\s*<td[^>]*>([^<]*)</td>\s*</tr>", m.group(0)):
            out.append({"name": skilib.text(name), "alt": int(alt), "depth_cm": _cm(depth), "fresh_cm": _cm(fresh), "last": None})
    return out


def _parse_conditions(doc):
    """'Snow condition' texts from the slope remarks (web-wi-js layout only)."""
    out = []
    for v in re.findall(r"Snow condition</div>\s*<div class=\"isReport\">(.*?)</div>", doc, re.S):
        v = skilib.text(v)
        if v and v.lower() not in ("-", "no info"):
            out.append(v)
    return out


def _headline(doc, word):
    """Table layout only: totals from '<h1>Lifts (1 from 75 installations in service)</h1>'."""
    m = re.search(r"<h1>(?:(?!</h1>).)*?%s\s*\((\d+) from (\d+)" % word, doc, re.S)
    return (int(m.group(1)), int(m.group(2))) if m else None


def _parse_updated(doc):
    m = re.search(r"Last changes:\s*(\d{2})\.(\d{2})\.(\d{4})\s+(\d{1,2}):(\d{2})", doc)
    if not m:
        return None
    d, mo, y, h, mi = m.groups()
    return "%s-%s-%sT%02d:%s:00" % (y, mo, d, int(h), mi)


def _station(stations, wanted):
    if not wanted:
        return None
    for s in stations:
        if s["name"].lower() == wanted.lower():
            return s
    for s in stations:
        if wanted.lower() in s["name"].lower():
            return s
    return None


def roundshot_image(link, cam_ids):
    """Latest still of a Roundshot cam, or None. cam_ids maps 'host/path' of the cam page
    (e.g. 'verbier.roundshot.com/les-attelas') to the numeric cam id that page declares in
    its og:image tag ("/cams/1473"). backend.roundshot.com/cams/<id>/quarter redirects to
    the newest picture."""
    key = re.sub(r"^https?://", "", link or "").split("#")[0].strip("/").lower()
    cam = cam_ids.get(key)
    return "https://backend.roundshot.com/cams/%s/quarter" % cam if cam else None


def safe_webcams(loader):
    """Webcams are a nice-to-have: never let them break the lift report."""
    try:
        return loader()
    except Exception:
        return []


# ---------------------------------------------------------------- Live map
#
# How the infosnow map page draws itself (tab=map-wi, inline script):
#   initZoom=3; ... new MO.TileLayer('https://t1.isnow.ch/data/11/{z}/{x}/{y}.png', {maxZoom: 6, ...})
#   m1.svgLayer1=new MO.Overlay(1920 ,1080 ,'<svg viewBox="0 0 1920 1080" ...>...</svg>')
# The map uses 256 px web-mercator tiles; the SVG overlay covers world pixels 0..1920 x 0..1080
# at zoom 3 (the page also sets maxBounds to exactly that box). So one SVG unit = one pixel of
# zoom 3, origin = top-left of tile 0/0, and at zoom z the same point is 2**(z-3) times further out.
#
# Inside the SVG, lifts are drawn as a thin filled ribbon (the outline of a stroked line) plus
# station dots and an icon; slopes are either plain stroked paths (Adelboden) or filled ribbons
# (4 Vallées). A ribbon's centre line is recovered from its outline (_spine); a stroked path is
# used as it is. Nothing is added: every point comes from the source's own path data.

LIFT_ICOS = set(LIFT_TYPES)
SLOPE_ICOS = {"13", "14", "15", "16", "17", "23", "30"}   # 23 = race piste, 30 = fun slope
_NUM = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
_SVG = "{http://www.w3.org/2000/svg}"
_ID = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def _mul(a, b):
    return (a[0] * b[0] + a[2] * b[1], a[1] * b[0] + a[3] * b[1], a[0] * b[2] + a[2] * b[3],
            a[1] * b[2] + a[3] * b[3], a[0] * b[4] + a[2] * b[5] + a[4], a[1] * b[4] + a[3] * b[5] + a[5])


def _transform(t):
    m = _ID
    for name, args in re.findall(r"(\w+)\s*\(([^)]*)\)", t or ""):
        v = [float(x) for x in _NUM.findall(args)]
        if name == "matrix" and len(v) == 6:
            x = tuple(v)
        elif name == "translate" and v:
            x = (1, 0, 0, 1, v[0], v[1] if len(v) > 1 else 0)
        elif name == "scale" and v:
            x = (v[0], 0, 0, v[1] if len(v) > 1 else v[0], 0, 0)
        elif name == "rotate" and v:
            c, s = math.cos(math.radians(v[0])), math.sin(math.radians(v[0]))
            x = (c, s, -s, c, 0, 0)
            if len(v) == 3:
                x = _mul(_mul((1, 0, 0, 1, v[1], v[2]), x), (1, 0, 0, 1, -v[1], -v[2]))
        else:
            raise ValueError("unsupported SVG transform %r" % name)
        m = _mul(m, x)
    return m


def _flatten(d, steps=6):
    """SVG path data -> list of subpaths (lists of (x, y)); curves sampled at `steps` points."""
    toks = re.findall(r"[MmLlHhVvCcSsQqTtAaZz]|" + _NUM.pattern, d)
    subs, cur, cmd, i = [], None, None, 0
    x = y = sx = sy = 0.0
    ctrl = None
    while i < len(toks):
        if toks[i].isalpha():
            cmd = toks[i]
            i += 1
        if cmd is None:
            raise ValueError("bad path data")
        if cmd in "Zz":
            if cur:
                cur.append((sx, sy))
            x, y, cur, ctrl = sx, sy, None, None
            if i < len(toks) and not toks[i].isalpha():
                raise ValueError("bad path data")   # numbers after Z: malformed, stop here
            continue
        need = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "T": 2, "A": 7}[cmd.upper()]
        if i + need > len(toks) or any(t.isalpha() for t in toks[i:i + need]):
            raise ValueError("bad path data")
        v = [float(t) for t in toks[i:i + need]]
        i += need
        rel, c = cmd.islower(), cmd.upper()
        if c == "M":
            x, y = (x + v[0], y + v[1]) if rel else (v[0], v[1])
            sx, sy, cur, ctrl = x, y, [(x, y)], None
            subs.append(cur)
            cmd = "l" if rel else "L"                 # further pairs are implicit line-tos
            continue
        if cur is None:
            cur = [(x, y)]
            subs.append(cur)
        if c in "LHVA":
            if c == "H":
                x = x + v[0] if rel else v[0]
            elif c == "V":
                y = y + v[0] if rel else v[0]
            else:
                x, y = (x + v[-2], y + v[-1]) if rel else (v[-2], v[-1])
            cur.append((x, y))
            ctrl = None
            continue
        if c in "CS":
            if c == "C":
                x1, y1 = (x + v[0], y + v[1]) if rel else (v[0], v[1])
                v = v[2:]
            else:
                x1, y1 = (2 * x - ctrl[0], 2 * y - ctrl[1]) if ctrl else (x, y)
            x2, y2, ex, ey = (x + v[0], y + v[1], x + v[2], y + v[3]) if rel else tuple(v)
            for k in range(1, steps + 1):
                u = k / steps
                w = 1 - u
                cur.append((w * w * w * x + 3 * w * w * u * x1 + 3 * w * u * u * x2 + u * u * u * ex,
                            w * w * w * y + 3 * w * w * u * y1 + 3 * w * u * u * y2 + u * u * u * ey))
            ctrl, x, y = (x2, y2), ex, ey
            continue
        if c == "Q":
            x1, y1 = (x + v[0], y + v[1]) if rel else (v[0], v[1])
            ex, ey = (x + v[2], y + v[3]) if rel else (v[2], v[3])
        else:  # T
            x1, y1 = (2 * x - ctrl[0], 2 * y - ctrl[1]) if ctrl else (x, y)
            ex, ey = (x + v[0], y + v[1]) if rel else (v[0], v[1])
        for k in range(1, steps + 1):
            u = k / steps
            w = 1 - u
            cur.append((w * w * x + 2 * w * u * x1 + u * u * ex, w * w * y + 2 * w * u * y1 + u * u * ey))
        ctrl, x, y = (x1, y1), ex, ey
    return [s for s in subs if len(s) > 1]


def _style(el):
    st = dict(kv.split(":", 1) for kv in (el.get("style") or "").split(";") if ":" in kv)
    st = {k.strip(): v.strip().lower() for k, v in st.items()}
    for k in ("fill", "stroke"):
        if el.get(k):
            st.setdefault(k, el.get(k).strip().lower())
    return st


def _svg_paths(svg, width, height):
    """{element id: [(style, [subpath, ...]), ...]} for every <path> below an element whose id
    starts with a digit (the infosnow object ids). Points are in overlay pixels (zoom 3)."""
    if "<!ENTITY" in svg:
        raise ValueError("unexpected entity declaration in the map SVG")
    root = ET.fromstring(svg)
    vb = [float(v) for v in _NUM.findall(root.get("viewBox") or "")]
    m0 = _ID
    if len(vb) == 4 and vb[2] and vb[3]:
        m0 = (width / vb[2], 0, 0, height / vb[3], -vb[0] * width / vb[2], -vb[1] * height / vb[3])
    out = {}

    def walk(el, m, owners):
        tag = el.tag.replace(_SVG, "")
        if tag in ("defs", "clipPath", "mask", "metadata", "filter", "pattern", "symbol", "title"):
            return
        m = _mul(m, _transform(el.get("transform")))
        eid = el.get("id")
        if eid and eid[0].isdigit():
            owners = owners + [eid]
        if tag == "path" and owners and el.get("d"):
            try:
                subs = _flatten(el.get("d"))
            except ValueError:
                subs = []
            subs = [[(m[0] * px + m[2] * py + m[4], m[1] * px + m[3] * py + m[5]) for px, py in sp] for sp in subs]
            st = _style(el)
            for o in owners:
                out.setdefault(o, []).append((st, subs))
        for c in el:
            walk(c, m, owners)

    walk(root, m0, [])
    return out


def _plen(p):
    return sum(math.hypot(p[k][0] - p[k - 1][0], p[k][1] - p[k - 1][1]) for k in range(1, len(p)))


def _area(p):
    return abs(sum(p[k - 1][0] * p[k][1] - p[k][0] * p[k - 1][1] for k in range(1, len(p)))) / 2


def _resample(p, n):
    """n points evenly spaced along the open polyline p."""
    seg = [math.hypot(p[k][0] - p[k - 1][0], p[k][1] - p[k - 1][1]) for k in range(1, len(p))]
    total, out, k, acc = sum(seg), [], 0, 0.0
    for j in range(n):
        t = total * j / (n - 1) if n > 1 else 0
        while k < len(seg) - 1 and acc + seg[k] < t:
            acc += seg[k]
            k += 1
        f = min(1.0, max(0.0, (t - acc) / seg[k])) if seg[k] else 0.0
        out.append((p[k][0] + (p[k + 1][0] - p[k][0]) * f, p[k][1] + (p[k + 1][1] - p[k][1]) * f))
    return out


def _simplify(p, tol):
    """Douglas-Peucker: drop points closer than tol to the line through their neighbours."""
    if len(p) < 3:
        return p
    keep, stack = {0, len(p) - 1}, [(0, len(p) - 1)]
    while stack:
        a, b = stack.pop()
        (ax, ay), (bx, by) = p[a], p[b]
        dx, dy = bx - ax, by - ay
        ln = math.hypot(dx, dy)
        best, bi = 0.0, None
        for i in range(a + 1, b):
            d = abs((p[i][0] - ax) * dy - (p[i][1] - ay) * dx) / ln if ln else math.hypot(p[i][0] - ax, p[i][1] - ay)
            if d > best:
                best, bi = d, i
        if bi is not None and best > tol:
            keep.add(bi)
            stack += [(a, bi), (bi, b)]
    return [p[i] for i in sorted(keep)]


def _spine(loop, s_arc=5.0, maxw=6.0):
    """Centre line of a thin closed ribbon (a stroked line the map maker converted to a filled
    outline), or None if the outline is not such a ribbon. The outline runs along one side of
    the line, turns back at the far end cap and returns along the other side. At a cap the
    outline points an arc distance s before and after lie about one ribbon width apart, along
    the sides they lie ~2s apart. Split the outline at the best pair of such points about half
    the perimeter apart (a tight hairpin also looks like a cap, so the split whose two sides run
    closest together wins) and average the two sides point by point. Units: overlay pixels."""
    pts = [loop[0]]
    for q in loop[1:]:
        if math.hypot(q[0] - pts[-1][0], q[1] - pts[-1][1]) > 1e-6:
            pts.append(q)
    if math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1]) > 1e-6:
        pts.append(pts[0])
    total = _plen(pts)
    if total < 4 or len(pts) < 4:
        return None
    n = max(32, min(1000, int(total / 0.5)))
    r = _resample(pts, n + 1)[:-1]
    h = max(1, int(min(s_arc, total / 8) / (total / n)))
    f = [math.hypot(r[(i - h) % n][0] - r[(i + h) % n][0], r[(i - h) % n][1] - r[(i + h) % n][1]) for i in range(n)]
    cand = sorted((i for i in range(n) if all(f[i] <= f[(i + k) % n] for k in range(-h, h + 1))), key=lambda i: f[i])[:16]
    lo, hi = int(0.35 * n), int(0.65 * n)
    pairs = sorted((f[i] + f[j], i, j) for i in cand for j in cand if lo <= (j - i) % n <= hi)
    best = None
    for _, i, j in pairs[:12]:
        a = [r[k % n] for k in range(i, i + (j - i) % n + 1)]
        b = [r[k % n] for k in range(j, j + (i - j) % n + 1)][::-1]
        m = max(2, int(min(_plen(a), _plen(b))))
        a, b = _resample(a, m), _resample(b, m)
        gaps = [math.hypot(p[0] - q[0], p[1] - q[1]) for p, q in zip(a, b)]
        g = sum(gaps) / m
        if g <= maxw and max(gaps) <= 2.5 * maxw and (best is None or g < best[0]):
            best = (g, [((p[0] + q[0]) / 2, (p[1] + q[1]) / 2) for p, q in zip(a, b)])
    return best[1] if best else None


def _is_white(fill):
    return fill in ("", "none", "#fff", "#ffffff", "white")


def _lift_line(paths):
    """A lift is drawn as [ribbon, station dot, station dot, icon disc, icon glyphs]: take the
    longest elongated filled shape (dots and discs are round: perimeter^2/area ~ 12.6)."""
    cand = [sp for st, sp in paths if not _is_white(st.get("fill", "")) and len(sp) > 3
            and _area(sp) > 0 and _plen(sp) ** 2 / _area(sp) > 20]
    line = _spine(max(cand, key=_plen)) if cand else None
    return [line] if line else []


def _slope_lines(paths, stroked):
    """Stroked sheets: the slope is the stroked path(s); the filled bits are number badges.
    Ribbon sheets: every coloured filled piece is a ribbon (the white ones are its inner
    highlight); stroked paths, if any, are plain line pieces."""
    out = [sp for st, sp in paths if st.get("fill") == "none" and st.get("stroke", "none") != "none"]
    if stroked:
        return out
    for st, sp in paths:
        if _is_white(st.get("fill", "")) or len(sp) < 4 or _plen(sp) < 8:
            continue
        line = _spine(sp)
        if line and _plen(line) >= 2:
            out.append(line)
    return out


def _norm(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "", s)


def _search(doc):
    """Objects listed by the map's search: element ids, state, type icon, name, object id."""
    out, seen = [], set()
    for m in re.finditer(r"zoomTo\(\{[^}]*\},\[([^\]]*)\]\);\">';(.*?)(?=zoomTo\(|$)", doc, re.S):
        body = m.group(2)
        ids = re.findall(r"\\'([^\\']+)\\'", m.group(1))
        ico = re.search(r"svg/white/(\d+)\.svg", body)
        name = re.search(r"width:calc\(100% - 52px\);\">';sb\[sb\.length\]='((?:[^'\\]|\\.)*)'", body)
        oid = re.search(r"dlg&e=(\d+)", body)
        if not (ids and ico and name):
            continue
        oid = oid.group(1) if oid else ids[0]
        if oid in seen:
            continue
        seen.add(oid)
        out.append({"ids": ids, "ico": ico.group(1), "id": oid,
                    "name": skilib.text(name.group(1).replace("\\'", "'"))})
    return out


def _sheet(sheet):
    """Download one map sheet and return (overlay without statuses, features' list-matching info)."""
    page = skilib.get("%s?id=%s&lang=en&tab=map-wi" % (BASE, sheet["resort"]), timeout=20)
    mid = re.search(r"MO\.MapID='(\d+)'", page)
    tl = re.search(r"new MO\.TileLayer\('(https://[^']+)',\s*\{[^}]*?maxZoom:\s*(\d+)", page)
    z0 = re.search(r"var initZoom=(\d+)", page)
    ov = re.search(r"svgLayer1=new MO\.Overlay\(\s*(\d+)\s*,\s*(\d+)\s*,'(.*?)'\);m1\.addLayer", page, re.S)
    if not (mid and tl and z0 and ov) or "{z}/{x}/{y}" not in tl.group(1):
        raise RuntimeError("infosnow map page layout changed")
    fw, fh = int(ov.group(1)), int(ov.group(2))           # overlay size in zoom-z0 pixels
    paths = _svg_paths(ov.group(3).replace("\\'", "'"), fw, fh)
    objs = _search(skilib.get("%s?id=%s&lang=en&tab=map-%s/search&type=ajax-raw&sat=&v=0&q=%%25"
                              % (BASE, sheet["resort"], mid.group(1)), timeout=20))
    if not objs:
        raise RuntimeError("infosnow map search returned no objects")

    z = min(int(tl.group(2)), sheet.get("zoom", 4))
    k = 2 ** (z - int(z0.group(1)))
    size = 256
    w = fw * k
    h = min(fh * k, sheet["rows"] * size) if sheet.get("rows") else fh * k
    top = sheet.get("row0", 0) * size                      # rows above "row0" do not exist at the source: crop them
    h -= top
    slope_objs = [o for o in objs if o["ico"] in SLOPE_ICOS]
    stroked = sum(1 for o in slope_objs if any(st.get("fill") == "none" and st.get("stroke", "none") != "none"
                                               for i in o["ids"] for st, _ in paths.get(i, []))) > len(slope_objs) / 2
    feats = []
    for o in objs:
        if o["ico"] not in LIFT_ICOS and o["ico"] not in SLOPE_ICOS:
            continue
        mine = [p for i in o["ids"] for st, subs in paths.get(i, []) for p in [(st, sp) for sp in subs]]
        lines = _lift_line(mine) if o["ico"] in LIFT_ICOS else _slope_lines(mine, stroked)
        lines = [[[round(x * k / w, 5), round((y * k - top) / h, 5)] for x, y in _simplify(ln, 0.3)] for ln in lines]
        lines = [ln for ln in lines if len(ln) >= 2]
        if lines:
            feats.append({"key": "%s:%s" % (sheet["id"], o["id"]), "t": "lift" if o["ico"] in LIFT_ICOS else "slope",
                          "name": o["name"], "number": "", "ico": o["ico"], "status": "unknown", "lines": lines})
    if not feats:
        raise RuntimeError("no lift or slope lines found on the infosnow map")
    tpl = tl.group(1).replace("{z}", str(z))
    return {"tiles": {"template": tpl, "size": size, "cols": -(-w // size), "rows": -(-h // size),
                      "width": w, "height": h, "y0": sheet.get("row0", 0)},
            "features": feats, "labels": []}


def _link(overlay, rows, kind):
    """Give list rows and map features of one kind (lift/slope) a shared key and the row's status.
    Matched by normalised name + type icon, then by name alone. A name used more than once on
    both sides (e.g. two 'Kinderpiste') becomes one group: all its lines light up together and
    get the rows' status only if those rows agree."""
    groups = {}
    for f in overlay["features"]:
        if f["t"] == kind:
            groups.setdefault((_norm(f["name"]), f["ico"]), []).append(f)
    linked = set()
    for exact in (True, False):
        for gk, feats in groups.items():
            if gk in linked:
                continue
            name, ico = gk
            rs = [r for r in rows if "key" not in r and _norm(r["name"]) == name and (r["ico"] == ico or not exact)]
            if not rs:
                continue
            linked.add(gk)
            key = min((f["key"] for f in feats), key=lambda s: (len(s), s))
            states = {_STATE.get(r["state"], ("unknown", ""))[0] for r in rs}
            status = states.pop() if len(states) == 1 else "unknown"
            for f in feats:
                f.update(key=key, status=status, name=rs[0]["name"], number=rs[0]["code"])
            for r in rs:
                r["key"] = key


def _start_sheets(maps):
    """Build the map sheets in background threads (they download ~1 MB, gzipped) while the
    list report is read. Returns a function that waits and gives {sheet id: overlay or None}."""
    import threading
    import time
    results, threads, deadline = {}, [], time.time() + 30

    def run(sheet):
        try:
            results[sheet["id"]] = skilib.static("infosnow-" + sheet["id"], lambda: _sheet(sheet))
        except Exception:
            results[sheet["id"]] = None        # a broken sheet is left out, never breaks the report

    for sheet in maps or []:
        t = threading.Thread(target=run, args=(sheet,), daemon=True)
        t.start()
        threads.append(t)

    def wait():
        for t in threads:                      # never hold the report back by more than ~30 s
            t.join(max(0.0, deadline - time.time()))
        return {sheet["id"]: results.get(sheet["id"]) for sheet in maps or []}
    return wait


def fetch(sources, snow_top=None, snow_base=None, webcams=None, maps=None):
    """sources: list of (infosnow id, view) with view "web-wi-js" or "web-wi".
    snow_top / snow_base: names of the snow stations (as written by the source) to report
    as mountain / valley depth. Without them no depth is reported (stations go to notes only).
    maps: live map sheets, [{"id": sheet id, "resort": infosnow id of the map, "zoom": tile zoom,
    "rows": tile rows that exist at that zoom (crops empty rows at the bottom),
    "row0": first tile row that exists (crops empty rows at the top; default 0)}]. They are
    returned under "overlays" and their keys are added to the matching lift/slope rows.
    """
    sheets = _start_sheets(maps)
    lifts_raw, slopes_raw, stations, conditions, updates, notes = [], [], [], [], [], []
    for resort_id, view in sources:
        doc = skilib.get(url(resort_id, view), timeout=40).replace("\\'", "'")
        l, s = _parse_rows(doc)
        if not l:
            raise RuntimeError("infosnow id=%s (%s): no lifts found, format changed or report empty" % (resort_id, view))
        lifts_raw += l
        slopes_raw += s
        for word, rows in (("Lifts", l), ("Slopes", s)):
            head = _headline(doc, word)
            if head and head[1] != len(rows):
                notes.append("Source headline counts %d of %d %s open, but lists %d individually."
                             % (head[0], head[1], word.lower(), len(rows)))
        for st in _parse_snow(doc):
            if not any(o["name"] == st["name"] and o["alt"] == st["alt"] for o in stations):
                stations.append(st)
        conditions += _parse_conditions(doc)
        u = _parse_updated(doc)
        if u:
            updates.append(u)

    def dedupe(rows):
        # the same object is sometimes listed under two sectors of one report
        seen, out = set(), []
        for r in rows:
            key = (r["code"], r["name"], r["ico"], r["sector"] if not r["code"] else "")
            if key in seen:
                continue
            seen.add(key)
            out.append(r)
        return out

    lrows, srows = dedupe(lifts_raw), dedupe(slopes_raw)
    overlays = {}
    for sid, ov in sheets().items():
        if not ov:
            continue
        try:
            _link(ov, lrows, "lift")
            _link(ov, srows, "slope")
            for f in ov["features"]:
                ico = f.pop("ico")
                f["cat"] = SLOPE_DIFFICULTY.get(ico, "") if f["t"] == "slope" else ""
            overlays[sid] = ov
        except Exception:
            for r in lrows + srows:
                r.pop("key", None)

    lifts = []
    for r in lrows:
        status, note = _STATE.get(r["state"], ("unknown", ""))
        name = "%s (%s)" % (r["name"], r["code"]) if r["code"] else r["name"]
        item = skilib.lift(name, LIFT_TYPES.get(r["ico"], ""), status, note)
        item["sector"] = r["sector"]          # extra field, not part of the base contract
        if r.get("key"):
            item["key"] = r["key"]            # links the row to its line on the live map
        lifts.append(item)

    slopes = None
    slope_list = []
    for r in srows:
        status, note = _STATE.get(r["state"], ("unknown", ""))
        note = " · ".join(x for x in (r["sector"], note) if x)
        item = skilib.slope(r["name"], r["code"], SLOPE_DIFFICULTY.get(r["ico"], ""), status, note)
        if r.get("key"):
            item["key"] = r["key"]
        slope_list.append(item)
    if srows:
        all_km = all(r["km"] is not None for r in srows)
        slopes = {
            "open": sum(1 for r in srows if r["state"] == "1"),
            "total": len(srows),
            "open_km": round(sum(r["km"] for r in srows if r["state"] == "1"), 1) if all_km else None,
            "total_km": round(sum(r["km"] for r in srows), 1) if all_km else None,
        }

    snow = None
    top, base = _station(stations, snow_top), _station(stations, snow_base)
    condition = None
    if conditions:
        ranked = [c for c, _ in Counter(conditions).most_common()]
        condition = " / ".join(ranked)       # e.g. "powder / hard" when sectors differ
    top_cm = top["depth_cm"] if top else None
    base_cm = base["depth_cm"] if base else None
    new_cm = top["fresh_cm"] if top else None
    if any(v is not None for v in (top_cm, base_cm, new_cm, condition)):
        snow = {"top_cm": top_cm, "base_cm": base_cm, "new_cm": new_cm, "condition": condition, "updated": None}
    if stations:
        parts = []
        for s in stations:
            if s["depth_cm"] is None:
                continue
            where = "%s %d m" % (s["name"], s["alt"]) if s["alt"] else s["name"]
            parts.append("%s: %d cm" % (where, s["depth_cm"]))
        if parts:
            notes.append("Snow depth by station - " + ", ".join(parts))
        last = sorted({s["last"] for s in stations if s["last"]}, key=lambda d: d.split(".")[::-1])
        if last:
            notes.append("Last snowfall: %s" % last[-1])

    return {"updated": max(updates) if updates else None, "lifts": lifts, "slopes": slopes, "slope_list": slope_list,
            "webcams": safe_webcams(webcams) if webcams else [],
            "snow": snow, "notes": notes, "overlays": overlays}
