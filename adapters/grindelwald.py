"""Grindelwald–Wengen (Jungfrau Ski Region): winter sports report from grindelwald.swiss.

The page is server-rendered HTML ("wispo" report) with one accordion section per topic:
lifts, snow report, piste, ... Each lift/piste is a "wispo-status" block holding a label,
a value in brackets (lift type / piste length) and a "wispo-state--open|closed|unknown" marker.
"""
import html
import re

import skilib

WEBCAM_PAGE = "https://grindelwald.swiss/en/service/webcams.html"

URL = "https://grindelwald.swiss/en/service/operating-status/winter-sports-report.html"

RESORT = {
    "id": "grindelwald",
    "name": "Grindelwald–Wengen",
    "lat": 46.585, "lon": 7.961,     # Kleine Scheidegg
    "elev_top": 2970,                # Schilthorn (highest lift station used for skiing)
    "elev_base": 943,                # Grindelwald Grund
    "maps": [
        {"label": "Grindelwald–Wengen", "kind": "iframe", "url": "https://maps.jungfrau.ch/winter/iframe/grindelwald-wengen/"},
        {"label": "Grindelwald–First", "kind": "iframe", "url": "https://maps.jungfrau.ch/winter/iframe/grindelwald-first/"},
        {"label": "Mürren–Schilthorn", "kind": "iframe", "url": "https://maps.jungfrau.ch/winter/iframe/muerren-schilthorn/"},
    ],
    "source_name": "grindelwald.swiss",
    "source_url": URL,
}

_STATE = {"open": "open", "closed": "closed", "unknown": "unknown"}

_DIFFICULTY = {"slope blue": "blue", "slope red": "red", "slope black": "black",
               "slope yellow (not prepared)": "yellow"}

_ITEM = re.compile(
    r'(?:class="wispo-status-icon"[^>]*?data-bs-title="([^"]*)"[^>]*>(?:(?!wispo-status-icon).)*?)?'
    r'class="wispo-status-label">(.*?)</span>'
    r'(?:\s*<span class="wispo-status-value">(.*?)</span>)?'
    r'.*?wispo-state--([a-z-]+)"(?:[^>]*?data-bs-title="([^"]*)")?',
    re.S,
)


def _sections(page):
    """Split the report into {section-key: html}, e.g. 'lifts', 'snow-report', 'piste'."""
    marks = [(m.start(), m.group(1)) for m in re.finditer(r'<div id="wispo-report-\d+-([a-z-]+)"', page)]
    out = {}
    for i, (pos, key) in enumerate(marks):
        end = marks[i + 1][0] if i + 1 < len(marks) else len(page)
        out[key] = page[pos:end]
    return out


def _table(section):
    """Label -> value for the two-column wispo tables."""
    rows = {}
    for label, value in re.findall(r"<tr>\s*<td[^>]*>(.*?)</td>\s*<td[^>]*>(.*?)</td>\s*</tr>", section, re.S):
        rows[skilib.text(label)] = skilib.text(value)
    return rows


def _items(section):
    out = []
    for kind, name, value, state, title in _ITEM.findall(section):
        value = skilib.text(value or "").strip("()").strip()
        out.append((skilib.text(name), value, state, skilib.text(title or ""), skilib.text(kind or "")))
    return out


def _num(value):
    """'126 cm' -> 126, '200.41 km' -> 200.41, '-' / 'no info' -> None."""
    m = re.search(r"\d+(?:[.,]\d+)?", value or "")
    if not m:
        return None
    n = float(m.group(0).replace(",", "."))
    return int(n) if n == int(n) else n


def _real(value):
    """Text value, or None for the placeholders the report uses."""
    v = (value or "").strip()
    return None if v.lower() in ("", "-", "no info", "undefined") else v


def _find(rows, prefix):
    for label, value in rows.items():
        if label.lower().startswith(prefix.lower()):
            return value
    return None


def _webcams():
    """Live list from grindelwald.swiss: each card has a link, a name and a current still
    (mostly Roundshot: backend.roundshot.com/cams/<id>/default; we ask for the lighter /quarter)."""
    try:
        page = skilib.get(WEBCAM_PAGE, timeout=25)
        cams = []
        for link, name, img in re.findall(r'<a href="([^"]+)" title="Learn more about ([^"]*)"[^>]*>\s*<img src="([^"]+)"', page):
            link, img = html.unescape(link), html.unescape(img)
            img = re.sub(r"^(https://backend\.roundshot\.com/cams/[0-9a-f]+)/default$", r"\1/quarter", img)
            cams.append(skilib.webcam(skilib.text(name), link, img))
        # lift-company cams in the ski area first, then huts / hotels / village
        ski = ("jungfrau.roundshot.com", "maennlichen.roundshot.com", "feratel.com")
        cams.sort(key=lambda c: 0 if any(h in (c["url"] or "") for h in ski) else 1)
        return cams[:16]
    except Exception:
        return []          # webcams must never break the lift report


def fetch():
    page = skilib.get(URL, timeout=40)
    sections = _sections(page)
    if "lifts" not in sections:
        raise RuntimeError("grindelwald.swiss: lift section not found (page format changed?)")
    notes = []

    # --- last update: "Last updated: 01.12.2026, 14:05" (dd.mm.yyyy)
    updated = None
    m = re.search(r"Last updated:\s*(\d{2})\.(\d{2})\.(\d{4}),?\s*(\d{1,2}):(\d{2})", skilib.text(page[:page.find('<div id="wispo-report-')][-3000:]))
    if m:
        d, mo, y, h, mi = m.groups()
        updated = "%s-%s-%sT%02d:%s:00" % (y, mo, d, int(h), mi)

    # --- lifts
    lifts = []
    for name, type_, state, title, _kind in _items(sections["lifts"]):
        if type_.lower() == "undefined":
            type_ = ""
        status = _STATE.get(state, "unknown")
        note = "" if title.lower() in ("open", "closed", "no information available", "") else title
        lifts.append(skilib.lift(name, type_, status, note))
    if not lifts:
        raise RuntimeError("grindelwald.swiss: no lifts parsed (page format changed?)")
    # cross-check with the page's own "Lifts (25/62)" heading
    head = re.search(r"Lifts\s*\((\d+|-)\s*/\s*(\d+)\)", skilib.text(page))
    if head and int(head.group(2)) != len(lifts):
        notes.append("Parsed %d lifts but the source heading says %s." % (len(lifts), head.group(2)))

    # --- slopes
    slopes = None
    slope_list = []
    piste = sections.get("piste")
    if piste:
        items = _items(piste)
        for name, _km, state, title, kind in items:
            # the source has no piste numbers; difficulty is the icon tooltip ("Slope blue", ...)
            note = "" if title.lower() in ("open", "closed", "no info", "") else title.capitalize()
            slope_list.append(skilib.slope(name, "", _DIFFICULTY.get(kind.lower(), ""), _STATE.get(state, "unknown"), note))
        if items:
            head = re.search(r"Piste\s*\(\s*([\d.,]+|-)\s*/\s*([\d.,]+)\s*km\s*\)", skilib.text(page))
            slopes = {
                "open": sum(1 for i in items if i[2] == "open"),
                "total": len(items),
                "open_km": _num(head.group(1)) if head else None,
                "total_km": _num(head.group(2)) if head else None,
            }
        cond = _real(_find(_table(piste), "Slope condition"))
        if cond:
            notes.append("Slope condition: %s" % cond)

    # --- snow report
    snow = None
    if "snow-report" in sections:
        rows = _table(sections["snow-report"])
        top = _num(_find(rows, "Depth of snow on upper runs"))
        base = _num(_find(rows, "Depth of snow in resort"))
        new = _num(_find(rows, "New snow in ski area"))
        cond = _real(_find(rows, "Snow condition"))
        if any(v is not None for v in (top, base, new, cond)):
            snow = {"top_cm": top, "base_cm": base, "new_cm": new, "condition": cond, "updated": None}
        last = _real(_find(rows, "Last snowfall in ski area"))
        if last:
            notes.append("Last snowfall in ski area: %s" % last)

    return {"updated": updated, "lifts": lifts, "slopes": slopes, "slope_list": slope_list,
            "webcams": _webcams(), "snow": snow, "notes": notes}
