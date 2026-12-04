"""Adelboden–Lenk: infosnow.ch list reports of Adelboden (id 62) and Lenk (id 59).

Id 62 covers Adelboden village, Silleren-Hahnenmoos-Chuenisbärgli, Engstligenalp, Tschentenalp
and Elsigen-Metsch; id 59 covers Lenk Betelberg and Lenk Metsch. Together that is the
Adelboden-Lenk ski pass area. Parsing lives in _infosnow.py.
"""
import html
import re

import skilib
from adapters import _infosnow

WEBCAM_PAGE = "https://www.adelboden-lenk.ch/en/Service/Webcams"

# Roundshot cam ids, read from the og:image tag of each cam page linked on WEBCAM_PAGE.
_ROUNDSHOT = {
    "adelbodenlenk.roundshot.com": "2002",        # Höchst
    "lenk.roundshot.com/leiterli": "1313",
    "engstligenalp.roundshot.com": "1555",
    "tschentenalp.roundshot.com": "1376",
}


def _webcams():
    """Live list from adelboden-lenk.ch. Preview: Roundshot's latest frame where the cam is a
    Roundshot, otherwise the preview picture the official page itself shows."""
    page = skilib.get(WEBCAM_PAGE, timeout=25)
    cams = []
    for part in re.split(r'<section class="webcam-teaser', page)[1:]:
        part = part.split("</section>")[0]
        name = re.search(r'webcam-teaser__body-text">(.*?)</span>', part, re.S)
        link = re.search(r'<a href="([^"]+)"', part)
        img = re.search(r'<img[^>]*\ssrc="([^"]+)"', part)
        if not name:
            continue
        link = html.unescape(link.group(1)) if link else ""
        if link.startswith("//"):
            link = "https:" + link
        if not link.startswith("https://") or re.search(r"\.(jpg|jpeg|png|webp)$", link):
            link = WEBCAM_PAGE                      # plain picture cams have no page of their own
        image = _infosnow.roundshot_image(link, _ROUNDSHOT)
        if not image and img and img.group(1).startswith("/"):
            image = "https://www.adelboden-lenk.ch" + html.unescape(img.group(1))
        cams.append(skilib.webcam(skilib.text(name.group(1)), link, image))
    return cams[:16]

RESORT = {
    "id": "adelboden",
    "name": "Adelboden–Lenk",
    "lat": 46.455, "lon": 7.493,     # Hahnenmoos pass
    "elev_top": 2362,                # Engstligenalp (Dossen lifts)
    "elev_base": 1068,               # Lenk
    "maps": [
        # Drawn by the page from infosnow's own map (one sheet for Adelboden and Lenk), see _infosnow.py.
        {"label": "Live map", "kind": "overlay", "id": "adelboden-lenk"},
        {"label": "Interactive map", "kind": "iframe", "url": "https://www.infosnow.ch/~apgmontagne/?id=62&lang=en&tab=map-wi"},
    ],
    "source_name": "infosnow.ch (Adelboden-Lenk)",
    "source_url": "https://www.infosnow.ch/~apgmontagne/?id=62&lang=en",
}


def fetch():
    return _infosnow.fetch(
        [(62, "web-wi-js"), (59, "web-wi-js")],
        snow_top="Sillerenbühl",     # 1974 m
        snow_base="Adelboden",       # 1350 m
        webcams=_webcams,
        # infosnow map of id 62 covers Adelboden and Lenk (id 59 has no map of its own).
        # At zoom 4 its tiles exist in rows 0..6 only (row 0 is empty sky), so 7 rows are shown.
        maps=[{"id": "adelboden-lenk", "resort": 62, "zoom": 4, "rows": 7, "row0": 1}],
    )
