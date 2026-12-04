"""Flims Laax Falera: live data from the resort's own map (xplores platform)."""
import skilib

_MAP = "b09f74b0-e9e6-4683-91fe-1d97efcb104b"
_API = "https://www.laax.com/api/public/maps/" + _MAP

RESORT = {
    "id": "laax",
    "name": "Laax",
    "lat": 46.853, "lon": 9.215,
    "elev_top": 3018,
    "elev_base": 1100,
    "maps": [{"label": "Interactive map", "kind": "iframe", "url": "https://www.laax.com/map"}],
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
    lifts, slope_list = [], []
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
            slope_list.append(skilib.slope(sname, o.get("publicCode"), _COLOURS.get(colour.get(o["publicId"]), ""), e.get("status"), snote))
            continue
        name = (o["name"].get("en") or o["name"].get("de") or "").strip()
        note = (e.get("message") or {}).get("en") or e.get("closureReason") or ""
        lifts.append(skilib.lift(name, _type(name), e.get("status"), note))

    slopes = None
    for m in ops.get("networkMetrics", {}).get("metrics", []):
        if m["category"] == "ski-slopes":
            km = lambda v: round(v / 1000.0, 1) if v is not None else None
            slopes = {"open": m["openCount"], "total": m["totalCount"],
                      "open_km": km(m.get("openDistanceMeters")), "total_km": km(m.get("totalDistanceMeters"))}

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
        "slope_list": slope_list,
        "webcams": _webcams(snap),
    }
