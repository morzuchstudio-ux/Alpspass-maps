"""Flims Laax Falera: live data from the resort's own map (xplores platform)."""
import math

import skilib

_MAP = "b09f74b0-e9e6-4683-91fe-1d97efcb104b"
_API = "https://www.laax.com/api/public/maps/" + _MAP

RESORT = {
    "id": "laax",
    "name": "Laax",
    "lat": 46.853, "lon": 9.215,
    "elev_top": 3018,
    "elev_base": 1100,
    "maps": [
        # Drawn by the page from the same xplores map document: fetch() returns it under "overlay".
        {"label": "Live map", "kind": "overlay"},
        {"label": "Interactive map", "kind": "iframe", "url": "https://www.laax.com/map"},
    ],
    "source_name": "laax.com",
    "source_url": "https://www.laax.com/map",
}

_TYPES = [("LSB", "Cable car"), ("GB", "Gondola"), ("SB", "Chairlift"), ("SL", "Ski lift"), ("FlemX", "FlemXpress gondola")]


def _type(name):
    for prefix, label in _TYPES:
        if name.startswith(prefix):
            return label
    return ""


# Piste colours as drawn on the resort's own map.
_COLOURS = {"#3DAAEF": "blue", "#FF311F": "red", "#1A1919": "black", "#FFDA1C": "yellow"}


def _webcams(snap):
    """Webcams as listed on the resort's map, mountain cams first (the map's own priority order)."""
    try:
        cams = []
        for o in snap["objects"]:
            if o.get("kind") != "webcam" or (o.get("webcam") or {}).get("isGatecam"):
                continue
            cat = o.get("catalog") or {}
            img = ((cat.get("images") or [{}])[0]).get("url")
            page = (cat.get("cta") or {}).get("url") or "https://www.laax.com/webcams"
            cams.append(((o.get("webcam") or {}).get("priority") or 999,
                         skilib.webcam(o["name"].get("en") or o["name"].get("de"), page, img)))
        return [c for _, c in sorted(cams, key=lambda x: x[0])][:16]
    except Exception:
        return []


def _merc(lat):
    """Web-Mercator y of a latitude (the projection the resort's MapLibre map draws in)."""
    lat = max(-85.0511, min(85.0511, lat))
    return math.log(math.tan(math.pi / 4 + math.radians(lat) / 2))


def _overlay(snap, status_by_id, colour):
    """Lift and slope lines of the resort's own map, on its panorama painting, with live status.

    The xplores map is a MapLibre map in pseudo lng/lat: the painting is placed with its corners at
    background.rendererCorners (an image source, i.e. linear in Web-Mercator) and every line is a
    LineString in the same coordinates. We use the painting's single-picture rendition
    (background.publicUrl, the source's own fallback when it does not use tiles) and project each
    point into fractions of that picture exactly as MapLibre does."""
    try:
        bg = snap["background"]
        c = bg["rendererCorners"]
        xs = [c["topLeft"][0], c["topRight"][0], c["bottomRight"][0], c["bottomLeft"][0]]
        ys = [c["topLeft"][1], c["topRight"][1], c["bottomRight"][1], c["bottomLeft"][1]]
        if len(set(xs)) != 2 or len(set(ys)) != 2:      # rotated/skewed placement: not a plain rectangle
            return None
        west, east, south, north = min(xs), max(xs), min(ys), max(ys)
        mn, ms = _merc(north), _merc(south)
        url = bg.get("publicUrl") or ""
        if not url.startswith("https://") or not bg.get("width") or not bg.get("height"):
            return None

        def pt(q):
            return [round((q[0] - west) / (east - west), 5), round((mn - _merc(q[1])) / (mn - ms), 5)]

        objs = {o["publicId"]: o for o in snap["objects"]}
        feats, labels = {}, []
        for f in (snap.get("featureCollection") or {}).get("features", []):
            p, g = f.get("properties") or {}, f.get("geometry") or {}
            if p.get("layerId") == "labels" and g.get("type") == "Point":
                lab = (p.get("presentation") or {}).get("label") or {}
                name = lab.get("en") or lab.get("de")
                if name:
                    x, y = pt(g["coordinates"])
                    labels.append({"name": name, "x": x, "y": y})
                continue
            oid = p.get("resortObjectPublicId")
            o = objs.get(oid)
            if not o or o.get("kind") not in ("lift", "slope"):
                continue
            lines = [g["coordinates"]] if g.get("type") == "LineString" else \
                g.get("coordinates") if g.get("type") == "MultiLineString" else None
            if not lines:
                continue
            out = []
            for ln in lines:
                pts = []
                for q in ln:
                    r = pt(q)
                    if not pts or pts[-1] != r:
                        pts.append(r)
                if len(pts) >= 2:
                    out.append(pts)
            if not out:
                continue
            if oid in feats:                            # a few slopes are drawn as two pieces
                feats[oid]["lines"].extend(out)
                continue
            feats[oid] = {"key": oid, "t": o["kind"],
                          "name": (o["name"].get("en") or o["name"].get("de") or "").strip(),
                          "number": str(o.get("publicCode") or "") if o["kind"] == "slope" else "",
                          "cat": _COLOURS.get(colour.get(oid), "") if o["kind"] == "slope" else "",
                          "status": status_by_id.get(oid, "unknown"), "lines": out}
        if not feats:
            return None
        return {"image": {"url": url, "width": int(bg["width"]), "height": int(bg["height"])},
                "features": list(feats.values()), "labels": labels}
    except Exception:
        return None


def fetch():
    snap = skilib.get_json("https://www.xplores.ch/api/public/maps/" + _MAP)["snapshot"]
    names = {o["publicId"]: o for o in snap["objects"]}
    colour = {}
    for f in (snap.get("featureCollection") or {}).get("features", []):
        p = f.get("properties") or {}
        c = ((p.get("presentation") or {}).get("line") or {}).get("color")
        if c and p.get("resortObjectPublicId"):
            colour[p["resortObjectPublicId"]] = c.upper()
    ops = skilib.get_json(_API + "/operations")
    lifts, slope_list, status_by_id = [], [], {}
    for s in ops["operatingStates"]:
        o = names.get(s["resortObjectPublicId"])
        if not o or o.get("kind") not in ("lift", "slope"):
            continue
        e = s["effective"]
        if o["kind"] == "slope":
            sname = (o["name"].get("en") or o["name"].get("de") or "").strip()
            snote = (e.get("message") or {}).get("en") or e.get("closureReason") or ""
            if o.get("slopeCategory") == "snowpark":
                snote = "Snowpark" + (", " + snote if snote else "")
            row = skilib.slope(sname, o.get("publicCode"), _COLOURS.get(colour.get(o["publicId"]), ""), e.get("status"), snote)
            slope_list.append(dict(row, key=o["publicId"]))   # key = its line on the live map
            status_by_id[o["publicId"]] = row["status"]
            continue
        name = (o["name"].get("en") or o["name"].get("de") or "").strip()
        note = (e.get("message") or {}).get("en") or e.get("closureReason") or ""
        row = skilib.lift(name, _type(name), e.get("status"), note)
        lifts.append(dict(row, key=o["publicId"]))
        status_by_id[o["publicId"]] = row["status"]

    slopes = None
    for m in ops.get("networkMetrics", {}).get("metrics", []):
        if m["category"] == "ski-slopes":
            km = lambda v: round(v / 1000.0, 1) if v is not None else None
            slopes = {"open": m["openCount"], "total": m["totalCount"],
                      "open_km": km(m.get("openDistanceMeters")), "total_km": km(m.get("totalDistanceMeters"))}

    overlay = _overlay(snap, status_by_id, colour)
    drawn = {f["key"] for f in overlay["features"]} if overlay else set()
    for row in lifts + slope_list:   # only rows that actually have a line on the live map keep a key
        if row.get("key") not in drawn:
            row.pop("key", None)

    w = skilib.get_json(_API + "/weather?locale=en")
    st = {x["id"]: x for x in w.get("weather", {}).get("stations", [])}
    top, base, mid = st.get("vorab", {}).get("snow") or {}, st.get("laax", {}).get("snow") or {}, st.get("crap-sogn-gion", {}).get("snow") or {}
    notes = []
    if mid.get("height") is not None:
        place = mid.get("place") or {}
        notes.append("Measured snow depth: %s cm at %s (%s m). Depths at the top and in the valley are the resort's estimates." % (
            mid["height"], place.get("label", "Crap Sogn Gion"), place.get("elevationMeters", 2252)))
    snow = {
        "top_cm": top.get("height"), "base_cm": base.get("height"),
        "new_cm": mid.get("new24h", top.get("new24h")),
        "condition": None,
        "updated": skilib.utc_to_swiss(mid.get("updatedAt") or top.get("updatedAt")),
    }
    return {
        "updated": skilib.utc_to_swiss((w.get("summary") or {}).get("observedAt")),
        "lifts": lifts,
        "slopes": slopes,
        "snow": snow,
        "notes": notes,
        "overlay": overlay,
        "slope_list": slope_list,
        "webcams": _webcams(snap),
    }
