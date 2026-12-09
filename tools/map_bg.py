#!/usr/bin/env python3
"""Reads the colour of the top edge (the sky) and of the bottom edge of every live map's base picture
and writes them to web/mapbg.json, so the empty space around a map can match its picture.
Needs the local server running and macOS `sips`.   Run:  python3 tools/map_bg.py"""
import json, os, struct, subprocess, tempfile, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
API = "http://localhost:8765"
UA = {"User-Agent": "Mozilla/5.0 (Macintosh) AppleWebKit/537.36 Chrome/120 Safari/537.36"}


def rows(url):
    """Downloads a picture (or opens a local file) and returns (width, height, function row(y) -> list of (r, g, b))."""
    with tempfile.TemporaryDirectory() as tmp:
        src, bmp = os.path.join(tmp, "a"), os.path.join(tmp, "a.bmp")
        open(src, "wb").write(open(url, "rb").read() if os.path.exists(url) else urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30).read())
        subprocess.run(["sips", "-s", "format", "bmp", src, "--out", bmp], check=True, capture_output=True)
        b = open(bmp, "rb").read()
    off, = struct.unpack_from("<I", b, 10)
    w, h = struct.unpack_from("<ii", b, 18)
    bpp, = struct.unpack_from("<H", b, 28)
    step, stride, flip = bpp // 8, (w * bpp + 31) // 32 * 4, h > 0
    h = abs(h)

    def row(y):
        o = off + (h - 1 - y if flip else y) * stride
        px = [(b[o + x * step + 2], b[o + x * step + 1], b[o + x * step], b[o + x * step + 3] if step == 4 else 255) for x in range(w)]
        return [q[:3] for q in px if q[3] > 200 and sum(q[:3]) > 30]      # skip transparent or black padding

    def edge(ys):                                        # first row, going inwards, that is mostly picture
        for y in ys:
            r = row(y)
            if len(r) > w * 0.6:
                return r
        return []
    return w, h, edge


def avg(px):
    if not px:
        return None
    return "#%02x%02x%02x" % tuple(round(sum(p[i] for p in px) / len(px)) for i in range(3))


NAME = ''


def edges(o):
    top, bottom = [], []
    if o.get("image"):
        url = o["image"]["url"]
        if url.endswith(".svg"):                         # sips cannot read SVG: use the editor's reference screenshot
            url = os.path.join(ROOT, "web", "ref", NAME + ".jpg")
        w, h, edge = rows(url)
        top, bottom = edge(range(2, h // 3, 3)), edge(range(h - 3, 2 * h // 3, -3))
    else:
        t = o["tiles"]
        url = lambda x, y: (t["template"].replace("{x}", str(x + t.get("x0", 0))).replace("{y}", str(y + t.get("y0", 0)))
                            if t.get("template") else "%s%d/%d.%s" % (t["base"], x + t.get("x0", 0), y + t.get("y0", 0), t["ext"]))
        last = t["rows"] - 1
        inside = min(t["size"], t["height"] - last * t["size"])       # how much of the last tile row is picture
        for x in sorted({0, t["cols"] // 3, t["cols"] // 2, 2 * t["cols"] // 3, t["cols"] - 1}):
            try:
                w, h, edge = rows(url(x, 0)); top += edge(range(2, h, 3))
                w, h, edge = rows(url(x, last)); bottom += edge(range(max(0, min(h, round(inside * h / t["size"])) - 3), 0, -3))
            except Exception as e:
                print("   tile", x, "skipped:", e)
    return [avg(top), avg(bottom)]


out = {}
for r in json.load(urllib.request.urlopen(API + "/api/resorts")):
    d = json.load(urllib.request.urlopen(API + "/api/resort/%s?raw=1" % r["id"])).get("data") or {}
    sheets = dict(d.get("overlays") or {})
    if d.get("overlay"):
        sheets[""] = d["overlay"]
    for sid, o in sheets.items():
        NAME = r['id'] + ('__' + sid if sid else '')
        try:
            out.setdefault(r["id"], {})[sid] = edges(o)
            print(r["id"], repr(sid), out[r["id"]][sid])
        except Exception as e:
            print(r["id"], repr(sid), "FAILED:", e)
json.dump(out, open(os.path.join(ROOT, "web", "mapbg.json"), "w"), indent=1)
