"""Portes du Soleil: live data from the Intermaps interactive map."""
import html
import re

import skilib

RESORT = {
    "id": "portes-du-soleil",
    "name": "Portes du Soleil",
    "lat": 46.19, "lon": 6.77,
    "elev_top": 2254,
    "elev_base": 1000,
    "maps": [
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


def fetch():
    d = skilib.get_json("https://winter.intermaps.com/portes_du_soleil/data?lang=en")
    lifts = [
        skilib.lift(x["popup"]["title"].title(), x.get("subtitle"), _STATUS.get(x["status"], "unknown"), _NOTE.get(x["status"], ""))
        for x in d["lifts"]
    ]
    slopes = d.get("slopes", [])
    slope_list = []
    for x in slopes:
        route = (x.get("subtitle") or "").lower().startswith("ski route")
        slope_list.append(skilib.slope(
            x["popup"]["title"].title(), x.get("number"),
            "yellow" if route else _DIFF.get(x["popup"].get("difficulty"), ""),
            _STATUS.get(x["status"], "unknown"), _NOTE.get(x["status"], "")))
    return {
        "updated": d.get("lastUpdate"),
        "lifts": lifts,
        "slopes": {"open": sum(1 for s in slopes if s["status"] == "open"), "total": len(slopes), "open_km": None, "total_km": None},
        "snow": None,
        "notes": [],
        "slope_list": slope_list,
        "webcams": _webcams(),
    }
