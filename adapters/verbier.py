"""Verbier 4 Vallées: infosnow.ch list report.

The 4 Vallées map is infosnow id 45, but id 45 has no list view. The list report of
Nendaz (id 36) covers the whole 4 Vallées area (Mont Fort, Verbier, Savoleyres, Bruson,
Nendaz, Thyon, Veysonnaz), so that is what we read. Parsing lives in _infosnow.py.
"""
import html
import re

import skilib
from adapters import _infosnow

WEBCAM_PAGE = "https://verbier4vallees.ch/en/useful-information/webcams"

# Roundshot cam ids, read from the og:image tag of each cam page linked on WEBCAM_PAGE.
_ROUNDSHOT = {
    "verbier.roundshot.com/les-attelas": "1473",
    "verbier.roundshot.com/fontanets": "1378",
    "verbier.roundshot.com/savoleyres": "1022",
    "verbier.roundshot.com/croix-de-coeur": "1569",
    "verbier.roundshot.com/tzoumaz": "1311",
    "verbier.roundshot.com/bruson": "1433",
    "verbier.roundshot.com/montfort": "1132",
    "nendaz.roundshot.com/coldesgentianes": "1348",
    "nendaz.roundshot.com/plandufou": "1216",
    "nendaz.roundshot.com/combatseline": "1214",
    "nendaz.roundshot.com/lacdetracouet": "1257",
    "nendaz.roundshot.com/siviez": "1218",
    "thyon.roundshot.com/trabanta": "1336",
    "thyon.roundshot.com/matze": "1634",
    "thyon.roundshot.com/snowpark": "1464",
}


def _webcams():
    """Live list from verbier4vallees.ch. Preview: Roundshot's latest frame where the cam is a
    Roundshot, otherwise the preview picture the official page itself shows."""
    page = skilib.get(WEBCAM_PAGE, timeout=25)
    cams = []
    for part in re.split(r'<section class="webcam-item', page)[1:]:
        part = part.split("</section>")[0]
        a = re.search(r'<a href="([^"]+)"[^>]*>(.*?)</a>', part, re.S)
        if not a:
            continue
        link = html.unescape(a.group(1))
        name = re.sub(r"^Webcam\s+", "", skilib.text(a.group(2)))
        image = _infosnow.roundshot_image(link, _ROUNDSHOT)
        if not image:
            img = re.search(r'"default":\s*"([^"]+)"', part) or re.search(r'<img[^>]*\ssrc="([^"]+)"', part)
            if img and img.group(1).startswith("/"):
                image = "https://verbier4vallees.ch" + html.unescape(img.group(1))
        cams.append(skilib.webcam(name, link, image))
    return cams[:16]

RESORT = {
    "id": "verbier",
    "name": "Verbier 4 Vallées",
    "lat": 46.085, "lon": 7.297,     # Col des Gentianes
    "elev_top": 3330,                # Mont Fort
    "elev_base": 821,                # Le Châble
    "maps": [
        # Drawn by the page from infosnow's own 4 Vallées map (id 45), see _infosnow.py.
        {"label": "Live map", "kind": "overlay", "id": "4vallees"},
        {"label": "Interactive map", "kind": "iframe", "url": "https://www.infosnow.ch/~apgmontagne/?id=45&lang=en&tab=map-wi"},
    ],
    "source_name": "infosnow.ch (4 Vallées)",
    "source_url": "https://www.infosnow.ch/~apgmontagne/?id=36&lang=en&tab=web-wi",
}


def fetch():
    return _infosnow.fetch(
        [(36, "web-wi")],
        snow_top="Mont-Fort",        # 3330 m
        snow_base="Verbier",         # 1500 m
        webcams=_webcams,
        # At zoom 4 the 4 Vallées map's tiles exist in rows 0..7, so 8 rows are shown.
        maps=[{"id": "4vallees", "resort": 45, "zoom": 4, "rows": 8}],
    )
