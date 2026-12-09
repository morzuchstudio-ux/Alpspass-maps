"""Take a screenshot of a resort's own interactive map, cut to the panorama picture, as a tracing reference
for the map editor (web/editor.html shows web/ref/<name>.jpg under the lines when the file exists).

    python3 tools/ref_shot.py                 # all maps listed in SHOTS
    python3 tools/ref_shot.py aletsch         # one of them

Works for maps whose page shows the whole panorama on a white page (SisControl "sismap"): the picture is
found as the non-white rectangle in the middle of the screenshot. Needs Google Chrome and macOS `sips`.
The pictures are the resorts' own artwork: they stay on this computer (web/ref/ is not in git).
"""
import json
import os
import struct
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "web", "ref")
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

# file name (= "<resort id>" or "<resort id>__<map id>") -> page, picture size of our base map,
# and optionally (browser window width, height, pixel density, "full" if the map fills the whole window,
# or a number: the resort's picture is shorter than our base map and starts this many base-map pixels below
# its top edge. infosnow centres its picture in a 3840x2160 sheet and our base map starts at tile row y0, so
# the number is (2160 - picture height) / 2 - 256 * y0.)
SHOTS = {
    "aletsch": ("https://www.siscontrol.ch/b006/sismap/aletsch/2?language=en", 2532, 1200),
    "davos__north": ("https://www.siscontrol.ch/d001/sismap/davos-nord/2?language=en", 2365, 1200),
    "davos__south": ("https://www.siscontrol.ch/d001/sismap/davos-sued/2?language=en", 2500, 1200),
    "engelberg": ("https://www.siscontrol.ch/e014/sismap/engelberg/2?language=en", 1728, 1200),
    "grindelwald__grindelwald-wengen": ("https://maps.jungfrau.ch/winter/iframe/grindelwald-wengen/", 1600, 1000, 1600, 1000, 2, "full"),
    "grindelwald__grindelwald-first": ("https://maps.jungfrau.ch/winter/iframe/grindelwald-first/", 1600, 1000, 1600, 1000, 2, "full"),
    "grindelwald__muerren-schilthorn": ("https://maps.jungfrau.ch/winter/iframe/muerren-schilthorn/", 2400, 1500, 2400, 1500, 2, "full"),
    "adelboden__adelboden-lenk": ("https://www.infosnow.ch/~apgmontagne/?id=62&lang=en&tab=map-wi", 3840, 1536, 4400, 2200, 1, 176.5),
    "verbier__4vallees": ("https://www.infosnow.ch/~apgmontagne/?id=45&lang=en&tab=map-wi", 3840, 2048, 4400, 2600, 1, 116.5),
    # Not here: Laax, Arosa Lenzerheide and Portes du Soleil. Their pages open zoomed into a part of the map
    # that fills the whole window, so the picture cannot be found and cut out this way.
}


def _bmp(path):
    with open(path, "rb") as f:
        d = f.read()
    off, = struct.unpack_from("<I", d, 10)
    w, h, _, bpp = struct.unpack_from("<iiHH", d, 18)
    step, row = bpp // 8, ((bpp * w + 31) // 32) * 4
    flip = h > 0
    h = abs(h)

    def px(x, y):
        o = off + ((h - 1 - y) if flip else y) * row + x * step
        return d[o], d[o + 1], d[o + 2]
    bg = px(3, h // 2)                                         # the page colour around the map

    def white(x, y):
        p = px(x, y)
        return abs(p[0] - bg[0]) < 7 and abs(p[1] - bg[1]) < 7 and abs(p[2] - bg[2]) < 7
    return w, h, white


def shot(name):
    url, bw, bh = SHOTS[name][:3]
    ww, wh, dpr, mode = (list(SHOTS[name][3:]) + [bw, bh, 2, ""][len(SHOTS[name]) - 3:])[:4]
    os.makedirs(OUT, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        png, bmp = os.path.join(tmp, "s.png"), os.path.join(tmp, "s.bmp")
        subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--force-device-scale-factor=%d" % dpr,
                        "--user-data-dir=" + os.path.join(tmp, "profile"), "--window-size=%d,%d" % (ww, wh),
                        "--virtual-time-budget=25000", "--screenshot=" + png, url],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=180)
        subprocess.run(["sips", "-s", "format", "bmp", png, "--out", bmp], check=True, stdout=subprocess.DEVNULL)
        w, h, white = _bmp(bmp)
        if mode == "full":
            white = lambda x, y: False
        xs, ys = [], []
        for y in (h * 3 // 10, h // 2, h * 7 // 10):          # rows and columns well away from the page's buttons
            row = [x for x in range(w) if not white(x, y)]
            xs += [row[0], row[-1]]
        for x in (w * 3 // 10, w // 2, w * 7 // 10):
            col = [y for y in range(h) if not white(x, y)]
            ys += [col[0], col[-1]]
        x0, x1, y0, y1 = min(xs), max(xs) + 1, min(ys), max(ys) + 1
        if mode != "full" and x1 - x0 >= w - 2 and y1 - y0 >= h - 2:
            raise RuntimeError("%s: the map fills the whole window, so its edges cannot be found" % name)
        got, want = (x1 - x0) / float(y1 - y0), bw / float(bh)
        if abs(got - want) / want > 0.01 and not (isinstance(mode, float) and got > want and abs(x1 - x0 - bw * dpr) <= 2):
            raise RuntimeError("%s: found a %dx%d picture, its shape does not match the base map %dx%d"
                               % (name, x1 - x0, y1 - y0, bw, bh))
        out = os.path.join(OUT, name + ".jpg")
        subprocess.run(["sips", "-c", str(y1 - y0), str(x1 - x0), "--cropOffset", str(y0), str(x0),
                        "-s", "format", "jpeg", "-s", "formatOptions", "82", png, "--out", out],
                       check=True, stdout=subprocess.DEVNULL)
        place = os.path.join(OUT, name + ".json")                # where the editor puts the picture on the base map
        if isinstance(mode, float):
            with open(place, "w") as f:
                json.dump({"y": mode}, f)
        elif os.path.exists(place):
            os.remove(place)
        print("%s: %dx%d -> %s" % (name, x1 - x0, y1 - y0, out))


if __name__ == "__main__":
    for n in sys.argv[1:] or SHOTS:
        try:
            shot(n)
        except Exception as e:
            print("%s: FAILED (%s)" % (n, e))
