"""Local server for the ski resort dashboard.

Run:  python3 server.py     then open http://localhost:8765
Serves the page from web/ and fetches live data from each resort (adapters/).
"""
import importlib
import json
import os
import pkgutil
import sys
import threading
import time
import traceback
from datetime import datetime
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlparse
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
import skilib  # noqa: E402
from adapters import _edits  # noqa: E402

PORT = int(os.environ.get("PORT", "8765"))
RESORT_TTL = 5 * 60      # seconds a resort's live data is reused before fetching again
WEATHER_TTL = 30 * 60
MIN_REFRESH = 60         # a forced refresh (the page's Refresh button) reuses data younger than this

# Shared caches (Vercel's edge, or any proxy) keep each answer for a while, so however many people open the
# page, every resort's own servers see at most about one request per resort every few minutes.
# stale-while-revalidate: an expired answer is still served at once while one request fetches a fresh one.
CACHE_RESORT = "public, max-age=60, s-maxage=%d, stale-while-revalidate=1800" % RESORT_TTL
CACHE_REFRESH = "public, max-age=0, s-maxage=%d" % MIN_REFRESH
CACHE_ERROR = "public, max-age=0, s-maxage=60"
CACHE_LIST = "public, max-age=300, s-maxage=3600"
ZURICH = ZoneInfo("Europe/Zurich")

# Tab order. Resorts not listed here are appended alphabetically.
ORDER = ["grindelwald", "laax", "arosa-lenzerheide", "davos", "engelberg", "aletsch", "verbier", "adelboden", "portes-du-soleil"]


def load_adapters():
    found = {}
    import adapters
    for m in pkgutil.iter_modules(adapters.__path__):
        if m.name.startswith("_"):
            continue
        try:
            mod = importlib.import_module("adapters." + m.name)
            found[mod.RESORT["id"]] = mod
        except Exception:
            print("Could not load adapter %s:\n%s" % (m.name, traceback.format_exc()))
    ids = [i for i in ORDER if i in found] + sorted(i for i in found if i not in ORDER)
    return {i: found[i] for i in ids}


ADAPTERS = load_adapters()
_cache = {}
_locks = {}


def cached(key, ttl, fn, force=False):
    lock = _locks.setdefault(key, threading.Lock())
    with lock:
        hit = _cache.get(key)
        if hit and time.time() - hit[0] < (MIN_REFRESH if force else ttl):
            return hit[1]
        value = fn()
        _cache[key] = (time.time(), value)
        return value


def now_swiss():
    return datetime.now(ZURICH).replace(tzinfo=None)


def age_minutes(iso_local):
    try:
        return int((now_swiss() - datetime.strptime(iso_local[:19], "%Y-%m-%dT%H:%M:%S")).total_seconds() // 60)
    except Exception:
        try:
            return int((now_swiss() - datetime.strptime(iso_local[:16], "%Y-%m-%dT%H:%M")).total_seconds() // 60)
        except Exception:
            return None


def _forecast(lat, lon, elevation):
    q = urlencode({
        "latitude": lat, "longitude": lon, "elevation": elevation,
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,snowfall_sum,precipitation_sum,wind_gusts_10m_max,sunshine_duration",
        "current": "snow_depth,temperature_2m",
        "timezone": "Europe/Zurich", "forecast_days": 4,
    })
    return skilib.get_json("https://api.open-meteo.com/v1/forecast?" + q, timeout=20)


def weather(resort):
    top = _forecast(resort["lat"], resort["lon"], resort["elev_top"])
    base = _forecast(resort["lat"], resort["lon"], resort["elev_base"])
    d, b = top["daily"], base["daily"]
    days = []
    for i, date in enumerate(d["time"]):
        days.append({
            "date": date,
            "code": d["weather_code"][i],
            "top_max": d["temperature_2m_max"][i], "top_min": d["temperature_2m_min"][i],
            "base_max": b["temperature_2m_max"][i], "base_min": b["temperature_2m_min"][i],
            "snowfall_cm": d["snowfall_sum"][i],
            "gusts_kmh": d["wind_gusts_10m_max"][i],
            "sun_hours": round((d["sunshine_duration"][i] or 0) / 3600.0, 1),
        })
    depth = top.get("current", {}).get("snow_depth")
    return {
        "days": days,
        "model_snow_top_cm": None if depth is None else int(round(depth * 100)),
        "source_name": "Open-Meteo",
        "source_url": "https://open-meteo.com/",
    }


def resort_payload(rid, force=False, raw=False):
    mod = ADAPTERS[rid]
    out = {"resort": mod.RESORT, "data": None, "error": None, "weather": None, "weather_error": None}

    def live():
        data = mod.fetch()
        return {"data": data, "fetched": now_swiss().strftime("%Y-%m-%dT%H:%M:%S")}

    try:
        got = cached("live:" + rid, RESORT_TTL, live, force)
        out["data"], out["fetched"] = got["data"], got["fetched"]
        if not raw:                              # lay the hand-drawn map corrections over the live maps
            try:
                out["data"] = _edits.apply(rid, got["data"])
            except Exception:
                traceback.print_exc()
        upd = got["data"].get("updated")
        out["updated_age_min"] = age_minutes(upd) if upd else None
    except Exception as e:
        traceback.print_exc()
        out["error"] = str(e) or e.__class__.__name__
    try:
        out["weather"] = cached("wx:" + rid, WEATHER_TTL, lambda: weather(mod.RESORT), force)
    except Exception as e:
        out["weather_error"] = str(e) or e.__class__.__name__
    return out


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=os.path.join(ROOT, "web"), **kw)

    def _json(self, obj, status=200, cache="no-store"):
        body = json.dumps(obj).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u = urlparse(self.path)
        if u.path == "/api/resorts":
            return self._json([m.RESORT for m in ADAPTERS.values()], cache=CACHE_LIST)
        if u.path.startswith("/api/resort/"):
            rid = u.path.rsplit("/", 1)[1]
            if rid not in ADAPTERS:
                return self._json({"error": "Unknown resort"}, 404)
            q = parse_qs(u.query)
            force, raw = q.get("refresh") == ["1"], q.get("raw") == ["1"]   # raw = without map corrections (editor)
            payload = resort_payload(rid, force, raw)
            # On your own computer nothing is cached, so a map correction shows on the next reload.
            cache = "no-store" if raw or not os.environ.get("VERCEL") else CACHE_ERROR if payload["error"] else CACHE_REFRESH if force else CACHE_RESORT
            return self._json(payload, cache=cache)
        if u.path.startswith("/api/edits/"):
            rid = u.path.rsplit("/", 1)[1]
            if rid not in ADAPTERS:
                return self._json({"error": "Unknown resort"}, 404)
            return self._json({"doc": _edits.load(rid) or {"version": 1, "sheets": {}}, "writable": self._can_edit()})
        return super().do_GET()

    def _can_edit(self):
        # Map corrections are saved to files in this folder: only on your own computer, never on the hosted site.
        return not os.environ.get("VERCEL") and self.client_address[0] in ("127.0.0.1", "::1")

    def do_POST(self):
        u = urlparse(self.path)
        rid = u.path.rsplit("/", 1)[1]
        if not u.path.startswith("/api/edits/") or rid not in ADAPTERS:
            return self._json({"error": "Not found"}, 404)
        # The custom header cannot be sent by another website without a permission this server never gives.
        if not self._can_edit() or self.headers.get("X-Alpspass-Edit") != "1":
            return self._json({"error": "Saving map corrections only works on the local server"}, 403)
        try:
            size = int(self.headers.get("Content-Length") or 0)
            if not 0 < size <= 20 * 1024 * 1024:
                raise ValueError("bad size")
            _edits.save(rid, json.loads(self.rfile.read(size).decode("utf-8")))
        except Exception as e:
            return self._json({"error": "Could not save: %s" % (str(e) or e.__class__.__name__)}, 400)
        return self._json({"ok": True})

    def end_headers(self):
        if not self.path.startswith("/api/"):
            self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def log_message(self, fmt, *args):
        pass


if __name__ == "__main__":
    print("Resorts: " + ", ".join(ADAPTERS))
    print("Open http://localhost:%d  (Ctrl+C to stop)" % PORT)
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
