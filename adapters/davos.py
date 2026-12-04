"""Davos Klosters: "Lifts and Piste Report" of davos.ch, read from the site's own JSON backend (api.davos.ch)."""
import re

import skilib
from adapters import _osm

RESORT = {
    "id": "davos",
    "name": "Davos Klosters",
    "lat": 46.833, "lon": 9.806,     # Weissfluhjoch (Parsenn)
    "elev_top": 2844,                # Weissfluhgipfel
    "elev_base": 1124,               # Klosters Dorf (Madrisa valley station)
    "maps": [
        # The resort's own map (SISAG sismap) does not give its data to other sites, so the page draws its own:
        # OpenStreetMap lines bent onto the resort's panorama picture (see adapters/_osm.py, tools/pano_fit.py).
        {"label": "Live map — North (Parsenn/Madrisa)", "kind": "overlay", "id": "north"},
        {"label": "Live map — South (Jakobshorn/Rinerhorn/Pischa)", "kind": "overlay", "id": "south"},
        {"label": "North — Parsenn/Madrisa", "kind": "iframe", "url": "https://www.siscontrol.ch/d001/sismap/davos-nord/2"},
        {"label": "South — Pischa/Jakobshorn/Rinerhorn", "kind": "iframe", "url": "https://www.siscontrol.ch/d001/sismap/davos-sued/2"},
    ],
    "source_name": "davos.ch",
    "source_url": "https://www.davos.ch/en/discover/mountains-in-davos-klosters/winter-sports-report/lifts-and-piste-report",
}

_URL = "https://api.davos.ch/en/discover/mountains-in-davos-klosters/winter-sports-report/lifts-and-piste-report"

_STATUS = {"OPEN": "open", "CLOSED": "closed", "PREPARATION": "soon", "IN_PREPARATION": "soon"}
_SLOPE_TYPES = ("SLOPE", "VALLEY_RUN")     # not sledding runs or the speed-check track
_TOP_STATION, _BASE_STATION = "Weissfluhjoch", "Davos"


def _metres(s):
    m = re.match(r"\s*(\d+)\s*m\b", s or "")
    return int(m.group(1)) if m else None


def _local(iso_utc):
    """'2026-12-04T17:00:00Z' -> Swiss local time. The report only exists in winter, so UTC+1 (CET)."""
    import datetime
    try:
        t = datetime.datetime.strptime(iso_utc, "%Y-%m-%dT%H:%M:%SZ")
    except (TypeError, ValueError):
        return None
    summer = datetime.datetime(t.year, 3, 31), datetime.datetime(t.year, 10, 31)
    start = summer[0] - datetime.timedelta(days=(summer[0].weekday() + 1) % 7, hours=-1)   # last Sunday of March 01:00 UTC
    end = summer[1] - datetime.timedelta(days=(summer[1].weekday() + 1) % 7, hours=-1)     # last Sunday of October 01:00 UTC
    return (t + datetime.timedelta(hours=2 if start <= t < end else 1)).strftime("%Y-%m-%dT%H:%M:%S")


_URL_CAMS = "https://api.davos.ch/en/information/news/livecams"
_PAGE_CAMS = "https://www.davos.ch/en/information/news/livecams"


def _webcams():
    """"Mountains" tab of davos.ch's livecam page. A failure here must never break the adapter."""
    try:
        d = skilib.get_json(_URL_CAMS, timeout=15)
        cams = []
        for block in d.get("content", []):
            if block.get("type") != "spotsanity_webcam":
                continue
            for tab in block["content"].get("tabs", []):
                if tab.get("idTab") != "mountains":
                    continue
                for x in sorted(tab.get("items") or [], key=lambda i: i.get("priority") or 0):
                    img = x.get("images") or {}
                    name = x.get("title") or ""
                    if x.get("mountain") and x["mountain"].lower() not in name.lower():
                        name = "%s: %s" % (x["mountain"], name)
                    cams.append(skilib.webcam(name, _PAGE_CAMS, img.get("thumbnail") or img.get("default")))
        return cams[:16]
    except Exception:
        return []


# Davos list name (start) -> OpenStreetMap lift name, where the two differ too much to pair by name.
# "name#ref" picks one section of a lift that OSM draws under one name.
_OSM_ALIASES = {
    "Davos – Höhenweg I 1st section": "Parsennbahn#E1",
    "Höhenweg – Weissfluhjoch I 2nd section": "Parsennbahn#E2",
    "Weissfluhjoch – Weissfluhgipfel": "Gipfelbahn",
    "Parsennhütte – Weissfluhjoch": "Parsennhüttenbahn",
    "Rapid (Dorftäli)": "Parsenn Rapid",
    "Schifer – Obersäss I 1st section": "Schiferbahn 1",
    "Obersäss – Weissfluhjoch I 2nd section": "Schiferbahn 2",
    "Davos - Ischalp I 1st section": "Jakobshornbahn Sektion 1",
    "Jschalp - Jakobshorn I 2nd section": "Jakobshornbahn Sektion 2",
    "Glaris – Jatzmeder": "Rinerhornbahn",
    "Nülli |": ["Nüllisch I", "Nüllisch II"],
    "Juonli |": ["Juonli I", "Juonli II"],
    "Trainer |": "Juonlimeder Trainer",
    "4seater gondola lift Madrisa": "Madrisabahn",
    "Heidlift": "Heid",
    "Dörfji – Pischa": "Pischabahn",
    "Gessloch – Bolgen": "Geissloch",
    "Standseilbahn Davos Platz - Schatzalp": "Schatzalp-Bahn",
}


# Two live maps, as the resort splits its own: areas (see _area) drawn on each.
_SHEETS = {"north": ["Parsenn", "Madrisa", "Valley lifts Klosters"],
           "south": ["Jakobshorn", "Rinerhorn", "Pischa", "Schatzalp", "Valley lifts Davos"]}


def _area(row):
    """Sub-area of a row ("Parsenn Davos. remark" -> "Parsenn"): pistes are numbered per area, and Parsenn's
    Davos and Klosters sides share one numbering."""
    a = row["note"].split(".")[0].strip()
    return "Parsenn" if a.startswith("Parsenn") else a


def fetch():
    d = skilib.get_json(_URL)
    tabs = None
    for block in d.get("content", []):
        if block.get("type") == "spotintegrations_reports":
            tabs = {t["key"]: t for t in block["content"]["tabs"]}
    if not tabs or "lifts" not in tabs:
        raise RuntimeError("davos.ch: lift report not found (format changed?)")

    lifts = []
    for area in tabs["lifts"]["content"]:
        for x in area.get("items", []):
            note = area.get("title", "")
            if x.get("remarks"):
                note = "%s. %s" % (note, x["remarks"])
            lifts.append(skilib.lift(x["title"], x.get("typeName"), _STATUS.get(x.get("status"), "unknown"), note))
    if not lifts:
        raise RuntimeError("davos.ch: no lifts in report (format changed?)")

    notes = []
    slopes = None
    items = [x for area in tabs.get("slopes", {}).get("content", []) for x in area.get("items", [])
             if x.get("type") in _SLOPE_TYPES]
    if items:
        is_open = [x for x in items if x.get("status") == "OPEN"]
        lengths = [_metres(x.get("length")) for x in items]
        slopes = {
            "open": len(is_open), "total": len(items),
            "open_km": round(sum(_metres(x.get("length")) or 0 for x in is_open) / 1000.0, 1),
            "total_km": round(sum(n or 0 for n in lengths) / 1000.0, 1),
        }
        notes.append("Slope km are the sum of the individual slope lengths in the report, not an official total.")

    slope_list = []
    for area in tabs.get("slopes", {}).get("content", []):
        for x in area.get("items", []):
            if x.get("type") not in _SLOPE_TYPES:
                continue
            note = area.get("title", "")
            if x.get("remarks"):
                note = "%s. %s" % (note, x["remarks"])
            slope_list.append(skilib.slope(x.get("title"), x.get("label"), (x.get("color") or "").lower(),
                                           _STATUS.get(x.get("status"), "unknown"), note))

    snow = None
    stations = {s.get("title"): s for s in (tabs.get("stations", {}).get("content") or {}).get("stations", [])}
    top, base = stations.get(_TOP_STATION), stations.get(_BASE_STATION)
    if top or base:
        def val(st, key):
            if not st or st.get("isOutdated"):
                return None
            for v in st.get("values", []):
                if v.get("key") == key and isinstance(v.get("value"), (int, float)):
                    return int(round(v["value"]))
            return None
        snow = {
            "top_cm": val(top, "snowDepth"),
            "base_cm": val(base, "snowDepth"),
            "new_cm": val(top, "freshSnow24h"),
            "condition": None,
            "updated": _local((top or base).get("measuredAt")),
        }
        notes.append("Snow: SLF measuring stations %s (%s) and %s (%s)." % (
            _TOP_STATION, (top or {}).get("elevationLabel", "?"), _BASE_STATION, (base or {}).get("elevationLabel", "?")))

    for tab in (tabs["lifts"], tabs.get("slopes", {})):
        for msg in tab.get("alertMessages") or []:
            t = skilib.text(msg if isinstance(msg, str) else " ".join(
                str(msg.get(k, "")) for k in ("title", "text", "message") if msg.get(k)))
            if t and t not in notes:
                notes.append(t)

    # The lift report itself carries no "last changed" time.
    overlays = _osm.overlay("davos", lifts, slope_list, _area, _OSM_ALIASES, sheets=_SHEETS,
                            pano={"north": "davos-north", "south": "davos-south"})
    return {"updated": None, "lifts": lifts, "slopes": slopes, "slope_list": slope_list, "webcams": _webcams(), "snow": snow, "notes": notes,
            "overlays": overlays}
