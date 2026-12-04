# Alpspass maps

A local dashboard of Swiss ski resorts: live map, open lifts and slopes, webcams, 4-day weather and snow — taken straight from each resort's own site.

## Run

Double-click `start.command` (macOS), or:

```bash
python3 server.py
```

Then open http://localhost:8765. Needs Python 3.9+ and `curl`; no other dependencies.

## Hosting on Vercel

`vercel.json` runs `server.py` as a Python function that serves the page and the API.
Deploy with `vercel deploy --prod`. `skilib.get` falls back to Python's own `urllib` where `curl` is missing.

## Structure

- `server.py` — small local server: serves the page and fetches the data
- `adapters/` — one file per resort (the contract is described in `skilib.py`). Resorts with a "Live map"
  return its picture and lines under `overlay` / `overlays` (see `adapters/arosa_lenzerheide.py`)
- `web/index.html` — the page
- `adapters/osm/` + `tools/bake_osm.py` — OpenStreetMap lift/piste lines for resorts whose own map data
  can't be read (Davos, Engelberg, Aletsch). Re-run the script when a resort builds new lifts
- `adapters/pano/` + `tools/pano_fit.py` — those lines bent onto each resort's own panorama picture through
  hand-placed control points (where lift stations sit on the picture). Without a panorama file the lines
  are drawn on swisstopo's winter map instead
