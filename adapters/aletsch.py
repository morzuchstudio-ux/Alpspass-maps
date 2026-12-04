"""Aletsch Arena: winter status report page of aletscharena.ch (server-rendered)."""
import html
import re
import urllib.parse

import skilib
from adapters import _osm

RESORT = {
    "id": "aletsch",
    "name": "Aletsch Arena",
    "lat": 46.41, "lon": 8.08,       # Bettmerhorn
    "elev_top": 2869,                # Eggishorn
    "elev_base": 759,                # Mörel valley station
    "maps": [
        # The resort's own map (SISAG sismap) does not give its data to other sites, so the page draws its own:
        # OpenStreetMap lines bent onto the resort's panorama picture (see adapters/_osm.py, tools/pano_fit.py).
        {"label": "Live map", "kind": "overlay"},
        {"label": "Interactive map", "kind": "iframe", "url": "https://www.siscontrol.ch/b006/sismap/aletsch/2?language=en"},
    ],
    "source_name": "aletscharena.ch",
    "source_url": "https://www.aletscharena.ch/en/here-now/live/status-report/status-report-winter",
}

# data-status on each tile: 2 = open, 1 = closed, 3 = in preparation, 0 = out of service
_STATUS = {"2": "open", "1": "closed", "3": "soon", "0": "closed"}
_TYPES = {   # the page gives lift types in German even on the English version
    "Gondelbahn": "Gondola", "Pendelbahn": "Cable car", "Standseilbahn": "Funicular",
    "Sesselbahn 4er": "Chairlift (4)", "Sesselbahn 6er": "Chairlift (6)", "Sesselbahn 2er": "Chairlift (2)",
    "Skilift": "Ski lift", "Förderband": "Magic carpet", "Kinderlift": "Children's lift",
}
# difficulty class on each slope tile: 1 easy, 2 moderate, 3 difficult, 13 yellow freeride; 14 (race course) has none
_DIFFICULTY = {"1": "blue", "2": "red", "3": "black", "13": "yellow"}
_MONTHS = {m: i + 1 for i, m in enumerate(
    "january february march april may june july august september october november december".split())}


def _updated(page):
    m = re.search(r"Last update:\s*(\d{1,2})\.?\s+([A-Za-z]+)\s+(\d{4}),\s*(\d{1,2}):(\d{2})", page)
    if not m or m.group(2).lower() not in _MONTHS:
        return None
    return "%s-%02d-%02dT%02d:%s:00" % (m.group(3), _MONTHS[m.group(2).lower()], int(m.group(1)), int(m.group(4)), m.group(5))


def _cm(s):
    m = re.search(r"(\d+)\s*cm", s)
    return int(m.group(1)) if m else None


_URL_CAMS = "https://www.aletscharena.ch/en/here-now/live/webcams"


def _webcams():
    """Webcam tiles of aletscharena.ch. A failure here must never break the adapter."""
    try:
        page = skilib.get(_URL_CAMS, timeout=15)
        cams, seen = [], set()
        for m in re.finditer(r'(?s)<a href="(https://www\.aletscharena\.ch/en/webcam/[^"]+)"[^>]*title="([^"]*)"(.*?)</a>', page):
            if m.group(1) in seen:
                continue
            seen.add(m.group(1))
            # the tile background is the live still, wrapped in an image proxy: ...?url=<encoded original>&...
            src = re.search(r"remote/\.webp\?url=([^&\s]+)&", m.group(3))
            name = re.sub(r"(?i)^webcam\s+", "", html.unescape(m.group(2))).strip()
            cams.append(skilib.webcam(name[:1].upper() + name[1:], m.group(1),
                                      urllib.parse.unquote(src.group(1)) if src else None))
        cams.sort(key=lambda c: "valley station" in c["name"].lower())    # mountain cams first
        return cams[:16]
    except Exception:
        return []


# Aletsch list name (start) -> OpenStreetMap lift name, where the two differ too much to pair by name.
_OSM_ALIASES = {
    "E - Riederalp – Moosfluh": "Gletscherbahn Moosfluh",
    "H1 - Bettmeralp Talstation – Betten Dorf": "Betten Talstation - Betten Dorf",
    "H2 - Betten Dorf – Bettmeralp": "Betten Dorf - Bettmeralp",
    "H3 - Bettmeralp Talstation – Bettmeralp": "Betten - Bettmeralp",
    "D1 - Trainerlift Alpenrose I": "Trainerlift Alpenrose I",
    "D2 - Trainerlift Alpenrose II": "Trainerlift Alpenrose II",
    "P - Trainerlift Bettmeralp": "Trainerlift",
    "T1 - Trainerlift I Fiescheralp": "Trainerlift I",
    "T2 - Trainerlift II Fiescheralp": "Trainerlift II",
    "Q - Schräglift Alpmatten": "Schräglift Alpmatten",
}


def fetch():
    page = skilib.get(RESORT["source_url"])

    lifts = []
    for tile in re.split(r'<div class="report-connector__tile" ', page)[1:]:
        if 'data-element-type="lifts"' not in tile[:400]:
            continue
        st = re.search(r'data-status="(\d+)"', tile)
        name = re.search(r'data-title="([^"]*)" data-label="([^"]*)"', tile)
        typ = re.search(r'tile-title-icon" title="([^"]*)"', tile)
        if not (st and name):
            continue
        desc = re.search(r'(?s)additional-info-description">(.*?)</div>', tile)
        note = skilib.text(desc.group(1)) if desc else ""
        if re.match(r"\d{2}\.\d{2}\.\d{2,4}\s*-", note):
            note = ""      # leftover season date ranges (e.g. summer operating period), not a status remark
        if st.group(1) == "0":
            note = ("Out of service. " + note).strip()
        if len(note) > 160:
            note = note[:157].rstrip() + "..."
        label, title = html.unescape(name.group(2)).strip(), html.unescape(name.group(1)).strip()
        t = html.unescape(typ.group(1)).strip() if typ else ""
        lifts.append(skilib.lift("%s - %s" % (label, title) if label else title, _TYPES.get(t, t),
                                 _STATUS.get(st.group(1), "unknown"), note))
    if not lifts:
        raise RuntimeError("aletscharena.ch: no lifts found (page format changed?)")

    # The page does not say which village/mountain a slope belongs to, so note stays empty
    # apart from "Out of service".
    slope_list = []
    for tile in re.split(r'<div class="report-connector__tile" ', page)[1:]:
        if 'data-element-type="slopes"' not in tile[:400]:
            continue
        st = re.search(r'data-status="(\d+)"', tile)
        name = re.search(r'data-title="([^"]*)" data-label="([^"]*)"', tile)
        if not (st and name):
            continue
        diff = re.search(r'meta-info-difficulty--(\d+)"', tile)
        slope_list.append(skilib.slope(html.unescape(name.group(1)), html.unescape(name.group(2)),
                                       _DIFFICULTY.get(diff.group(1), "") if diff else "",
                                       _STATUS.get(st.group(1), "unknown"),
                                       "Out of service" if st.group(1) == "0" else ""))

    # Summary tiles: "Slopes 0 out of 121 open"
    slopes = None
    m = re.search(r'(?s)status-tile-title">\s*Slopes\s*</div>\s*<div class="report-connector__status-tile-text"[^>]*>\s*(\d+) out of (\d+) open', page)
    if m:
        slopes = {"open": int(m.group(1)), "total": int(m.group(2)), "open_km": None, "total_km": None}

    # Snow table: columns are Plateau (Bettmeralp 1950 m) and Hill (Eggishorn 2869 m)
    snow, notes = None, []
    block = re.search(r'(?s)<div class="report-connector__stats" id="meteo">(.*?)<section', page)
    if block:
        rows = {}
        cols = re.findall(r'stats-item-label"[^>]*title="([^"]*)"', block.group(1))
        for item in re.split(r'<div class="report-connector__stats-item">', block.group(1))[1:]:
            label = re.search(r'(?s)stats-item-label">(.*?)</div>', item)
            vals = [skilib.text(v) for v in re.findall(r'(?s)stats-item-value">(.*?)</div>', item)]
            if label and len(vals) == 2:
                rows[skilib.text(label.group(1)).rstrip(":").strip().lower()] = vals
        if "snow height" in rows:
            base, top = rows["snow height"]
            fresh = rows.get("fresh snow", ["", ""])
            snow = {"top_cm": _cm(top), "base_cm": _cm(base), "new_cm": _cm(fresh[1]), "condition": None, "updated": None}
            if len(cols) == 2:
                notes.append("Snow depth measured at %s." % " and ".join(html.unescape(c) for c in cols))
            if "last snowfall" in rows and rows["last snowfall"][1]:
                notes.append("Last snowfall: %s." % rows["last snowfall"][1])

    overlay = _osm.overlay("aletsch", lifts, slope_list, None, _OSM_ALIASES, pano="aletsch")
    return {"updated": _updated(page), "lifts": lifts, "slopes": slopes, "slope_list": slope_list, "webcams": _webcams(), "snow": snow, "notes": notes,
            "overlay": overlay}
