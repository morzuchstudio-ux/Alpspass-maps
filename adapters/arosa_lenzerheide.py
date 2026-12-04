"""Arosa Lenzerheide: live lift/slope status from the resort's own map app
(apps.lenzerheide.swiss, an Infosnow feed) plus the snow report from the resort's weather page."""
import re

import skilib

_APP = "https://apps.lenzerheide.swiss/maps/"
_WEATHER = "https://arosalenzerheide.swiss/en/Ski-Area/Up-to-date/Weather"
_IMG = "https://arosalenzerheide.swiss/1-content-hauptseiten/03_bergbahnen/01_infrastruktur/01_winter/bergbahnen/karten-plaene/"

RESORT = {
    "id": "arosa-lenzerheide",
    "name": "Arosa Lenzerheide",
    "lat": 46.75, "lon": 9.61,       # Urdenfürggli / Hörnli ridge between the two sides
    "elev_top": 2865,                # Parpaner Rothorn (as printed on the official piste map)
    "elev_base": 1240,               # Churwalden, valley station Panoramabahn Heidbüel (source data)
    "maps": [
        # The resort's interactive app forbids embedding (frame-ancestors), so the page draws its own
        # live map from the same data: fetch() returns it under "overlay" (see _overlay below).
        {"label": "Live map", "kind": "overlay"},
        {"label": "Official piste map (Arosa excerpt)", "kind": "image", "url": _IMG + "panoramakarte-skigebiet-arosa-lenzerheide-pdf.jpg"},
        {"label": "Official piste map (Lenzerheide excerpt)", "kind": "image", "url": _IMG + "panoramakarte-skigebiet-arosa-lenzerheide-apg.jpg"},
    ],
    "source_name": "arosalenzerheide.swiss",
    "source_url": "https://arosalenzerheide.swiss/en/Ski-Area/Skiing-Snowboarding/Ski-map/Panorama-Map",
}

_STATUS = {"open": "open", "closed": "closed", "preparation": "soon"}
_TYPES = {"Skilift": "Drag lift", "Gondelbahn": "Gondola", "Luftseilbahn": "Cable car", "Sesselbahn": "Chairlift",
          "Standseilbahn": "Funicular", "Förderband": "Magic carpet", "Kabinenbahn": "Gondola"}
_STATE_NOTES = {"Ausser Betrieb": "Out of service", "Geschlossen": "", "Offen": "", "Keine Info": ""}
_REGIONS = {57: "Lenzerheide", 67: "Arosa"}


def _type(f):
    label = ((f.get("cartography") or {}).get("sourceTypeLabel") or "").strip()
    m = re.match(r"(\d+)er-Sesselbahn$", label)
    if m:
        return "%s-seater chairlift" % m.group(1)
    return _TYPES.get(label, label)


def _lift(f):
    sem = f.get("stateSemantic") or {}
    status = _STATUS.get(sem.get("category"), "unknown")
    notes = []
    label = f.get("stateLabel") or ""
    notes.append(_STATE_NOTES.get(label, label))
    ot = f.get("operationTime") or {}
    if status != "closed" and ot.get("start") and ot.get("end"):
        notes.append("%s-%s" % (ot["start"], ot["end"]))
    if f.get("statusRemarks"):
        r = f["statusRemarks"]
        notes.append(r if isinstance(r, str) else skilib.json.dumps(r, ensure_ascii=False))
    notes.append(_REGIONS.get(f.get("resortId"), ""))
    return skilib.lift(f.get("name"), _type(f), status, ", ".join(n for n in notes if n))


def _iso(s):
    """'04.12.2026 18:34' or '04.12.2026, 15:41' (Swiss local time) -> ISO."""
    m = re.search(r"(\d{2})\.(\d{2})\.(\d{4}),?\s+(\d{1,2}):(\d{2})", s or "")
    if not m:
        return None
    d, mo, y, h, mi = m.groups()
    return "%s-%s-%sT%02d:%s:00" % (y, mo, d, int(h), mi)


def _snow(notes):
    """Snow report from the resort's weather page: one block per side (Arosa, Lenzerheide)."""
    try:
        t = skilib.text(skilib.get(_WEATHER))
    except Exception as e:  # the lift data is still worth showing
        notes.append("Snow report unavailable (%s)" % e)
        return None
    heads = [(m.start(), m.group(1)) for m in re.finditer(r"weather in (Arosa|Lenzerheide)", t)]
    blocks = []
    for m in re.finditer(
        r"Snow \(Mountain \| Valley\)\s*(\d+)\s*\|\s*(\d+)\s*cm\s*"
        r"Snow conditions \| Fresh snow\s*([^|]*?)\s*\|\s*(\d+)\s*cm", t):
        before = [name for pos, name in heads if pos < m.start()]
        blocks.append({"region": before[-1] if before else "?", "top": int(m.group(1)), "base": int(m.group(2)),
                       "condition": m.group(3).strip() or None, "new": int(m.group(4))})
    if not blocks:
        notes.append("Snow report not found on the resort's weather page (page layout may have changed)")
        return None
    for b in blocks:
        notes.append("Snow %s: mountain %d cm, valley %d cm, %s, fresh snow %d cm"
                     % (b["region"], b["top"], b["base"], b["condition"] or "no condition given", b["new"]))
    best = max(blocks, key=lambda b: b["top"])  # headline = the side with more snow on the mountain
    if len(blocks) > 1:
        notes.append("Headline snow figures are for the %s side; the source does not say which period 'fresh snow' covers" % best["region"])
    upd = re.search(r"Last update:\s*([\d.]+,?\s+[\d:]+)", t)
    return {"top_cm": best["top"], "base_cm": best["base"], "new_cm": best["new"],
            "condition": best["condition"], "updated": _iso(upd.group(1)) if upd else None}


def _overlay(mapdoc, fac):
    """Lines of every lift and slope on the resort's panorama painting, with live status.
    Coordinates are fractions (0..1) of the panorama, origin top-left, as the resort's app stores them."""
    pano = mapdoc["map"]["panorama"]
    tiles = pano.get("tiles") or {}
    if not tiles.get("enabled"):
        return None
    z = max(0, int(tiles["maxZoom"]) - 1)                      # one level below full size is plenty
    shrink = 2 ** (int(tiles["maxZoom"]) - z)
    w, h = -(-int(tiles["width"]) // shrink), -(-int(tiles["height"]) // shrink)
    size = int(tiles["tileSize"])
    live = {(f.get("resortId"), f.get("id")): f for f in fac}
    feats, labels = [], []
    for x in mapdoc.get("features", []):
        g = x.get("panoramaGeometry") or {}
        if x.get("type") == "label" and g.get("type") == "Point" and x.get("name"):
            labels.append({"name": x["name"], "x": g["coordinates"][0], "y": g["coordinates"][1]})
            continue
        if x.get("type") not in ("lift", "slope") or x.get("visible") is False:
            continue
        lines = [g["coordinates"]] if g.get("type") == "LineString" else g.get("coordinates") if g.get("type") == "MultiLineString" else None
        if not lines:
            continue
        f = live.get((x.get("sourceResortId"), x.get("sourceId")))
        status = _STATUS.get(((f or {}).get("stateSemantic") or {}).get("category"), "unknown")
        feats.append({"key": "%s:%s" % (x.get("sourceResortId"), x.get("sourceId")), "t": x["type"], "name": x.get("name") or "", "number": x.get("number") or "",
                      "cat": x.get("category") or "", "status": status,
                      "lines": [[[round(p[0], 5), round(p[1], 5)] for p in ln] for ln in lines]})
    return {
        "tiles": {"base": _APP + "assets/panorama-tiles/tiles/%d/" % z, "ext": tiles.get("format", "webp"),
                  "size": size, "cols": -(-w // size), "rows": -(-h // size), "width": w, "height": h},
        "features": feats, "labels": labels,
    }


def _webcams(mapdoc):
    """Webcams placed on the resort's own map (Roundshot panoramas)."""
    try:
        out = []
        for x in mapdoc.get("features", []):
            w = x.get("webcam") or {}
            if x.get("type") != "webcam" or not w.get("detailUrl"):
                continue
            img = w.get("thumbnailUrl") or ""
            out.append(skilib.webcam(x.get("name"), w["detailUrl"], img.replace("/thumbnail", "/quarter") or None))
        return out[:20]
    except Exception:
        return []


def fetch():
    reg = skilib.get_json(_APP + "data/maps/index.json")
    mapdoc = skilib.get_json(_APP + "api/map.php?map=" + reg["defaultMapId"])
    cfg = mapdoc["map"]["infosnow"]
    d = skilib.get_json(_APP + "api/infosnow.php?season=%s&resorts=%s"
                        % (cfg["season"], ",".join(str(i) for i in cfg["resortIds"])))
    if d.get("ok") is not True or not isinstance(d.get("facilities"), list):
        raise RuntimeError("Arosa Lenzerheide live feed answered with an error: %s" % d.get("error"))
    fac = d["facilities"]
    # "key" links a row in the list to its line on the live map (same id as in _overlay).
    lifts = [dict(_lift(f), key="%s:%s" % (f.get("resortId"), f.get("id"))) for f in fac if f.get("group") == "ANLAGE"]
    if not lifts:
        raise RuntimeError("Arosa Lenzerheide live feed contains no lifts (format changed?)")
    slopes = [f for f in fac if f.get("group") == "SKIPISTE"]

    # Piste number and colour come from the resort's map document, status from the live feed.
    meta = {(x.get("sourceResortId"), x.get("sourceId")): x for x in mapdoc.get("features", []) if x.get("type") == "slope"}
    slope_list = []
    for f in slopes:
        m = meta.get((f.get("resortId"), f.get("id"))) or {}
        number = m.get("number") or f.get("initial") or ""
        name = m.get("name") or f.get("name") or ""
        if name == number:
            name = "Piste " + number
        cat = m.get("category") if m.get("category") in skilib.DIFFICULTIES else ""
        slope_list.append(dict(skilib.slope(name, number, cat,
                                            _STATUS.get((f.get("stateSemantic") or {}).get("category"), "unknown"),
                                            _REGIONS.get(f.get("resortId"), "")),
                               key="%s:%s" % (f.get("resortId"), f.get("id"))))

    notes = []
    if d.get("stale"):
        notes.append("The resort's live feed is marked as stale (not refreshed recently)")
    km = lambda key: round(sum(f.get(key) or 0 for f in slopes) / 1000.0, 1)
    return {
        "updated": _iso(d.get("updatedAt")),
        "lifts": lifts,
        "slopes": {
            "open": sum(1 for f in slopes if (f.get("stateSemantic") or {}).get("category") == "open"),
            "total": len(slopes),
            "open_km": km("lengthOpenM"),
            "total_km": km("lengthTotalM"),
        } if slopes else None,
        "snow": _snow(notes),
        "notes": notes,
        "overlay": _overlay(mapdoc, fac),
        "slope_list": slope_list,
        "webcams": _webcams(mapdoc),
    }
