# Alpspass maps

A local dashboard of Swiss ski resorts: live map, open lifts and slopes, webcams, 4-day weather and snow — taken straight from each resort's own site.

## Run

Double-click `start.command` (macOS), or:

```bash
python3 server.py
```

Then open http://localhost:8765. Needs Python 3.9+ and `curl`; no other dependencies.

## Structure

- `server.py` — small local server: serves the page and fetches the data
- `adapters/` — one file per resort (the contract is described in `skilib.py`)
- `web/index.html` — the page
