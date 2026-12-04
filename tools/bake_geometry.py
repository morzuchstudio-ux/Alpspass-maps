"""Download the static map geometry once and store it in adapters/geo/, so a request never has to.

Run:  python3 tools/bake_geometry.py            (all resorts)   or   python3 tools/bake_geometry.py verbier
Every adapter that keeps its map geometry through skilib.static() (lift / piste lines, tile grids) writes
adapters/geo/<name>.json. Re-run it when a resort changes its map (new lifts, a new panorama).
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["ALPSPASS_BAKE"] = "1"

import server  # noqa: E402  (loads every adapter)

for rid, mod in server.ADAPTERS.items():
    if sys.argv[1:] and rid not in sys.argv[1:]:
        continue
    try:
        mod.fetch()
        print("%-20s ok" % rid)
    except Exception as e:
        print("%-20s FAILED: %s" % (rid, e))
geo = os.path.join(ROOT, "adapters", "geo")
for name in sorted(os.listdir(geo)) if os.path.isdir(geo) else []:
    print("  adapters/geo/%-40s %6d KB" % (name, os.path.getsize(os.path.join(geo, name)) // 1024))
