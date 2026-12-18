"""Shared helpers for resort adapters. Python 3.9, standard library only.

ADAPTER CONTRACT
================
Each file in adapters/ is one resort. It must define:

RESORT = {
    "id": "laax",                    # url-safe, unique
    "name": "Laax",
    "lat": 46.84, "lon": 9.22,       # a point high in the ski area (for the weather forecast)
    "elev_top": 3018,                # metres, highest lift station
    "elev_base": 1100,               # metres, valley station
    "maps": [                        # at least one; shown as tabs above the map
        {"label": "Panorama", "kind": "iframe", "url": "https://..."},   # kind: "iframe" or "image"
    ],
    "source_name": "laax.com",       # shown to the user as the data source
    "source_url": "https://www.laax.com/map",
}

def fetch() -> dict:                 # called by the server, result cached a few minutes
    return {
        "updated": "2026-12-04T18:25:00",   # when THE SOURCE says its data last changed,
                                            # Swiss local time, ISO without timezone. None if unknown.
        "lifts": [                          # every lift, open or not
            {"name": "Eiger Express", "type": "Cable car", "status": "open", "note": ""},
        ],                                  # status: one of skilib.STATUSES
        "slopes": {"open": 10, "total": 293, "open_km": None, "total_km": None},  # or None
        "snow": {                           # or None if the source has no snow report
            "top_cm": 120, "base_cm": 30,   # snow depth mountain / valley, None if unknown
            "new_cm": 5,                    # fresh snow (last 24h unless noted), None if unknown
            "condition": "Powder",          # snow quality text from the source, None if unknown
            "updated": None,                # ISO local time of the snow report if separate, else None
        },
        "notes": [],                        # short human-readable caveats / resort messages
        "slope_list": [                     # every individual slope the source lists, open or not; [] if none
            {"name": "Lauberhorn", "number": "41", "difficulty": "red", "status": "open", "note": ""},
        ],                                  # build with skilib.slope(); number = piste number as printed on the map
        "webcams": [                        # the resort's webcams; [] if none found. Build with skilib.webcam()
            {"name": "Kleine Scheidegg", "url": "https://...", "image": "https://.../current.jpg"},
        ],                                  # url = page to open on click (https). image = direct link to the
                                            # CURRENT still picture (jpg/png/webp, https) for a preview, or None
    }

Raise an exception if the source is unreachable or the format changed: the server
shows the error on the resort tab. Never return invented data.
"""
import html as _html
import json
import os
import re
import subprocess
import time

STATUSES = ("open", "closed", "soon", "unknown")
# "soon" = opening later today / in preparation; "unknown" = source gives no information

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"


def _get_urllib(url, timeout, headers):
    """Fallback for hosts without curl (e.g. serverless runtimes)."""
    import gzip
    import urllib.error
    import urllib.request
    import zlib
    h = {"User-Agent": UA, "Accept": "*/*", "Accept-Encoding": "gzip, deflate"}
    h.update(headers or {})
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=timeout) as r:
            raw, enc = r.read(), (r.headers.get("Content-Encoding") or "").lower()
    except urllib.error.HTTPError as e:
        raise RuntimeError("%s answered with HTTP %s" % (url, e.code))
    except Exception as e:
        raise RuntimeError("Could not reach %s (%s)" % (url, e))
    if "gzip" in enc:
        raw = gzip.decompress(raw)
    elif "deflate" in enc:
        try:
            raw = zlib.decompress(raw)
        except zlib.error:
            raw = zlib.decompress(raw, -zlib.MAX_WBITS)
    return raw.decode("utf-8", "replace")

def get(url, timeout=30, headers=None):
    """GET a URL and return the body as text. Uses curl (always present on macOS), else urllib."""
    import shutil
    if not shutil.which("curl"):
        return _get_urllib(url, timeout, headers)
    cmd =["curl", "-sS", "-L", "--compressed", "-m", str(timeout), "-A", UA]
    for k, v in (headers or {}).items():
        cmd += ["-H", "%s: %s" % (k, v)]
    cmd += ["-w", "\n%{http_code}", "--", url]
    p = subprocess.run(cmd, capture_output=True, timeout=timeout + 5)
    if p.returncode != 0:
        raise RuntimeError("Could not reach %s (%s)" % (url, p.stderr.decode("utf-8", "replace").strip()))
    body, _, code = p.stdout.decode("utf-8", "replace").rpartition("\n")
    if not code.startswith("2"):
        raise RuntimeError("%s answered with HTTP %s" % (url, code))
    return body


def get_json(url, timeout=30, headers=None):
    return json.loads(get(url, timeout, headers))


def text(fragment):
    """Strip tags and collapse whitespace from an HTML fragment."""
    t = re.sub(r"(?is)<(script|style).*?</\1>", " ", fragment)
    t = re.sub(r"<[^>]+>", " ", t)
    return re.sub(r"\s+", " ", _html.unescape(t)).strip()


def lift(name, type_="", status="unknown", note=""):
    if status not in STATUSES:
        status = "unknown"
    return {"name": (name or "").strip(), "type": (type_ or "").strip(), "status": status, "note": (note or "").strip()}


def utc_to_swiss(iso_utc):
    """'2026-12-04T17:26:23.783Z' -> '2026-12-04T18:26:23' (Swiss local time, no timezone)."""
    from datetime import datetime, timezone
    from zoneinfo import ZoneInfo
    if not iso_utc:
        return None
    dt = datetime.strptime(iso_utc[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
    return dt.astimezone(ZoneInfo("Europe/Zurich")).strftime("%Y-%m-%dT%H:%M:%S")


DIFFICULTIES = ("blue", "red", "black", "yellow")   # yellow = ski route / freeride / itinerary; "" if unknown


def slope(name, number="", difficulty="", status="unknown", note=""):
    if status not in STATUSES:
        status = "unknown"
    if difficulty not in DIFFICULTIES:
        difficulty = ""
    return {"name": (name or "").strip(), "number": str(number or "").strip(), "difficulty": difficulty,
            "status": status, "note": (note or "").strip()}


def row_keys(lifts, slopes):
    """A lasting key for every list row, made of its number and name: [(key, kind, row), ...]. Never use a row's
    position instead: resorts reorder their lists, and saved map corrections would move to other lines."""
    seen, out = {}, []
    for kind, rows in (("lift", lifts), ("slope", slopes)):
        for r in rows or []:
            base = "edit:%s|%s|%s" % (kind, r.get("number") or "", r.get("name") or "")
            n = seen.get(base, 0)
            seen[base] = n + 1
            out.append((base + ("#%d" % n if n else ""), kind, r))
    return out


_GEO = os.path.join(os.path.dirname(os.path.abspath(__file__)), "adapters", "geo")
_static = {}


def static(name, build, max_age=24 * 3600):
    """Map geometry that rarely changes (lift / piste lines, tile grids): read from adapters/geo/<name>.json,
    which tools/bake_geometry.py writes, so a request never downloads the resort's big map files. Without
    that file it is built live once and kept in memory for max_age seconds. Returns a fresh copy each time
    (callers may change it). With the environment variable ALPSPASS_BAKE set, builds live and writes the file."""
    path = os.path.join(_GEO, name + ".json")
    if os.environ.get("ALPSPASS_BAKE"):
        value = build()
        os.makedirs(_GEO, exist_ok=True)
        with open(path, "w") as fh:
            json.dump(value, fh, ensure_ascii=False, separators=(",", ":"))
        _static[name] = (None, value)
    hit = _static.get(name)
    if hit is None or (hit[0] is not None and time.time() - hit[0] > max_age):
        if os.path.exists(path):
            with open(path) as fh:
                hit = (None, json.load(fh))           # baked: never expires
        else:
            hit = (time.time(), build())
        _static[name] = hit
    return json.loads(json.dumps(hit[1]))


def webcam(name, url, image=None):
    ok = lambda u: u if isinstance(u, str) and u.startswith("https://") else None
    return {"name": (name or "").strip(), "url": ok(url), "image": ok(image)}
