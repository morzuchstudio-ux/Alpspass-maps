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
"""
import re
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


def fetch(sources, snow_top=None, snow_base=None, webcams=None):
    """sources: list of (infosnow id, view) with view "web-wi-js" or "web-wi".
    snow_top / snow_base: names of the snow stations (as written by the source) to report
    as mountain / valley depth. Without them no depth is reported (stations go to notes only).
    """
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

    lifts = []
    for r in dedupe(lifts_raw):
        status, note = _STATE.get(r["state"], ("unknown", ""))
        name = "%s (%s)" % (r["name"], r["code"]) if r["code"] else r["name"]
        item = skilib.lift(name, LIFT_TYPES.get(r["ico"], ""), status, note)
        item["sector"] = r["sector"]          # extra field, not part of the base contract
        lifts.append(item)

    slopes = None
    srows = dedupe(slopes_raw)
    slope_list = []
    for r in srows:
        status, note = _STATE.get(r["state"], ("unknown", ""))
        note = " · ".join(x for x in (r["sector"], note) if x)
        slope_list.append(skilib.slope(r["name"], r["code"], SLOPE_DIFFICULTY.get(r["ico"], ""), status, note))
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
            "snow": snow, "notes": notes}
