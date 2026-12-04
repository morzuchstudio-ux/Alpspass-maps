"""Engelberg-Titlis: "Open trails" page of engelberg.ch (server-rendered SISAG/SisMedia lists)."""
import re

import skilib
from adapters import _osm

RESORT = {
    "id": "engelberg",
    "name": "Engelberg-Titlis",
    "lat": 46.775, "lon": 8.42,      # between Stand and Klein Titlis
    "elev_top": 3020,                # Klein Titlis station
    "elev_base": 1003,               # Engelberg valley station
    "maps": [
        # The resort's own map (SISAG sismap) does not give its data to other sites, so the page draws its own:
        # OpenStreetMap lines bent onto the resort's panorama picture (see adapters/_osm.py, tools/pano_fit.py).
        {"label": "Live map", "kind": "overlay"},
        {"label": "Interactive map", "kind": "iframe", "url": "https://www.siscontrol.ch/e014/sismap/engelberg/2"},
    ],
    "source_name": "engelberg.ch",
    "source_url": "https://www.engelberg.ch/en/open-trails/",
}

_URL_EN = "https://www.engelberg.ch/en/open-trails/"
_URL_DE = "https://www.engelberg.ch/offene-anlagen/"

# legend on the page: check = open, error = closed, ongoing = "in Vorbereitung" (in preparation)
_STATUS = {"check": "open", "error": "closed", "ongoing": "soon"}
_TYPES = {
    "gondelbahn": "Gondola", "pendelbahn": "Cable car", "standseilbahn": "Funicular",
    "sesselbahn3": "Chairlift (3)", "sesselbahn4": "Chairlift (4)", "sesselbahn6": "Chairlift (6)",
    "skilift": "Ski lift", "foerderband": "Magic carpet",
}
# slope icons; "talabfahrt" (valley run) carries no difficulty
_DIFFICULTY = {"pisteleicht": "blue", "pistemittel": "red", "pisteschwer": "black"}
# Small farm cableways down the valley; listed by the source but not part of the ski area.
_SKIP_AREAS = ("Engelbergertal",)

_ITEM = re.compile(
    r'(?s)<h4 class="h3">(?P<area>.*?)</h4>'
    r'|icon-status-(?P<st>[\w-]+)"></i></div>\s*<div class="parts-cell"><img src="[^"]*/(?P<icon>[\w-]+)\.svg"\s*/?></div>'
    r'\s*<div class="parts-cell">(?P<name>.*?)</div>'
)


def _group(page, name):
    """HTML of one <a name="..."> group (lifts, pisten, ...)."""
    m = re.search(r'<a name="%s"[^>]*>' % name, page)
    if not m:
        raise RuntimeError("engelberg.ch: section '%s' not found (page format changed?)" % name)
    rest = page[m.end():]
    end = re.search(r'<a name="\w+"|<div class="legend"', rest)
    return rest[:end.start()] if end else rest


def _items(fragment):
    area, out = "", []
    for m in _ITEM.finditer(fragment):
        if m.group("area") is not None:
            area = skilib.text(m.group("area"))
        else:
            out.append((area, m.group("st"), m.group("icon"), skilib.text(m.group("name"))))
    return out


def _cm(value):
    m = re.search(r"(\d+)\s*cm", value)
    return int(m.group(1)) if m else None


def _snow(page):
    """Snow boxes: [(station, elevation_m, depth_cm, fresh24h_cm)]."""
    out = []
    for box in re.findall(r'(?s)<div class="snowinfo-box.*?</table>', page):
        h = re.search(r"(?s)<h3[^>]*>(.*?)<small>(.*?)</small>", box)
        if not h:
            continue
        elev = re.sub(r"\D", "", skilib.text(h.group(2)))
        rows = {skilib.text(k).rstrip(":").strip().lower(): skilib.text(v)
                for k, v in re.findall(r"(?s)<th>(.*?)</th>\s*<td>(.*?)</td>", box)}
        out.append((skilib.text(h.group(1)), int(elev) if elev else None,
                    _cm(rows.get("snow depth", "")), _cm(rows.get("fresh snow (24h)", ""))))
    return out


def _updated():
    # The English page prints its date in a scrambled year/day/month order, so the
    # timestamp is read from the German page ("Letzte Aktualisierung: 2026.12.04, 18:33 Uhr").
    try:
        de = skilib.get(_URL_DE)
    except Exception:
        return None
    m = re.search(r"Letzte Aktualisierung:\s*(\d{4})\.(\d{2})\.(\d{2}),\s*(\d{1,2}):(\d{2})", de)
    if not m:
        return None
    return "%s-%s-%sT%02d:%s:00" % (m.group(1), m.group(2), m.group(3), int(m.group(4)), m.group(5))


_URL_CAMS = "https://www.engelberg.ch/en/webcams/"
_CAM_ORDER = ("category5", "category9", "category13", "category15")   # Titlis, Brunni, Fürenalp, Bannalp side first


def _webcams():
    """Webcam tiles of engelberg.ch. A failure here must never break the adapter."""
    try:
        page = skilib.get(_URL_CAMS, timeout=15)
        cams = []
        for m in re.finditer(r'(?s)<div\s+class="masonry-item (category\d+)">\s*<article class="tile">\s*<a ([^>]*)>(.*?)</a>', page):
            href = re.search(r'href="([^"]*)"', m.group(2))
            img = re.search(r'<img src="(/uploads/tx_fmdwebcams/[\w-]+\.jpg)', m.group(3))
            name = re.search(r"(?s)<h3[^>]*>(.*?)</h3>", m.group(3))
            if not (href and name):
                continue
            link = href.group(1).replace("&amp;", "&")
            if not link.startswith("https://"):          # tile opens the still image itself
                link = _URL_CAMS
            rank = _CAM_ORDER.index(m.group(1)) if m.group(1) in _CAM_ORDER else len(_CAM_ORDER)
            cams.append((rank, skilib.webcam(skilib.text(name.group(1)).replace("\xad", ""), link,
                                             "https://www.engelberg.ch" + img.group(1) if img else None)))
        cams.sort(key=lambda c: c[0])                    # stable: keeps page order inside a group
        return [c for _, c in cams][:16]
    except Exception:
        return []


# Engelberg list name (start) -> OpenStreetMap lift name, where the two differ too much to pair by name.
_OSM_ALIASES = {
    "TITLIS Xpress Engelberg – Trübsee": "TITLIS Xpress (Engelberg-Trübsee-Stand)",
    "TITLIS Xpress Trübsee – Stand": "Gondelbahn Trübsee-Stand (TITLIS-Xpress)",
    "TITLIS Connect Stand – Titlis": "Titlis Connect",
    "TITLIS Rotair Stand – Titlis": "Luftseilbahn Titlis-Rotair",
    "Engelberg – Gerschnialp": "Standseilbahn Engelberg-Gerschnialp",
    "Cable car Untertrübsee – Trübsee": "Älplerseil (Luftseilbahn Untertrübsee-Trübsee)",
    "Bordbahn": "Luftseilbahn Kilchbühl-Bord",
    "Globis Winterland Klostermatte": "Kinderskilift Klostermatte",
}


def fetch():
    page = re.sub(r"(?s)<!--.*?-->", "", skilib.get(_URL_EN))   # the page carries commented-out template rows

    lifts = [
        skilib.lift(name, _TYPES.get(icon, icon), _STATUS.get(st, "unknown"), area)
        for area, st, icon, name in _items(_group(page, "lifts"))
        if area not in _SKIP_AREAS
    ]
    if not lifts:
        raise RuntimeError("engelberg.ch: no lifts found (page format changed?)")

    pistes = _items(_group(page, "pisten"))
    slopes = {"open": sum(1 for p in pistes if p[1] == "check"), "total": len(pistes),
              "open_km": None, "total_km": None} if pistes else None

    slope_list = []
    for area, st, icon, name in pistes:
        m = re.match(r"(\d+[a-z]?(?:-\d+)?)\s+(.+)", name)      # "2a Stand - Rindertitlis" -> number "2a"
        number, title = (m.group(1), m.group(2)) if m else ("", name)
        slope_list.append(skilib.slope(title, number, _DIFFICULTY.get(icon, ""), _STATUS.get(st, "unknown"), area))

    notes = []
    snow = None
    stations = _snow(page)
    if stations:
        with_depth = [s for s in stations if s[2] is not None and s[1] is not None]
        top = max(with_depth, key=lambda s: s[1]) if with_depth else None
        base = min(with_depth, key=lambda s: s[1]) if with_depth else None
        if top is base:
            base = None
        snow = {
            "top_cm": top[2] if top else None,
            "base_cm": base[2] if base else None,
            "new_cm": top[3] if top else None,
            "condition": None,
            "updated": None,
        }
        notes.append("Snow: " + "; ".join(
            "%s %s m: %s" % (n, e, ("%d cm" % d) if d is not None else "n.a.") for n, e, d, _ in stations))

    for head, body in re.findall(r'(?s)<div class="ticker-item[^"]*">\s*<h3>(.*?)</h3>(.*?)</div>', page):
        t = skilib.text(body)
        if t:
            notes.append("%s: %s" % (skilib.text(head), t))

    overlay = _osm.overlay("engelberg", lifts, slope_list, lambda r: r["note"].split(".")[0].strip(), _OSM_ALIASES, pano="engelberg")
    return {"updated": _updated(), "lifts": lifts, "slopes": slopes, "slope_list": slope_list, "webcams": _webcams(), "snow": snow, "notes": notes,
            "overlay": overlay}
