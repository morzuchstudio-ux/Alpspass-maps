"""Hand-made corrections to the live maps, drawn in the map editor (web/editor.html).

One file per resort: adapters/edits/<resort id>.json

{"version": 1,
 "sheets": {                      # "" = the resort's single live map (data["overlay"]),
   "<sheet id>": {                # otherwise the id of one of data["overlays"]
     "features": {
       "<key>": {                 # key of the lift/slope line this drawing replaces. "edit:<t>|<number>|<name>"
                                  # = a list row that had no line; "custom:..." = an item the resort does not list
         "t": "slope", "name": "...", "number": "12", "cat": "red",
         "paths": [[[x, y, in_dx, in_dy, out_dx, out_dy, smooth], ...]],   # pen-tool points, for editing again
         "lines": [[[x, y], ...]]                                          # the same curves as plain lines, for drawing
       }},
     "hidden": ["<key>", ...]     # lines taken off the map
   }}}

All coordinates are fractions of the map picture (0..1), like the overlay features.
Statuses are never stored here: they always come from the resort's live data.
"""
import json
import math
import os

DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "edits")
_cache = {}


def _path(rid):
    return os.path.join(DIR, rid + ".json")


def load(rid):
    try:
        mtime = os.path.getmtime(_path(rid))
    except OSError:
        return None
    hit = _cache.get(rid)
    if hit and hit[0] == mtime:
        return hit[1]
    with open(_path(rid), encoding="utf-8") as f:
        doc = json.load(f)
    _cache[rid] = (mtime, doc)
    return doc


def _num(v):
    v = float(v)
    if not math.isfinite(v) or not -2 <= v <= 3:
        raise ValueError("coordinate out of range")
    return round(v, 5)


def _text(v, limit):
    return ("" if v is None else str(v))[:limit]


def clean(doc):
    """Rebuild an uploaded document from scratch, keeping only what the format allows."""
    sheets = {}
    if not isinstance(doc, dict) or not isinstance(doc.get("sheets"), dict):
        raise ValueError("not an edits document")
    for sid, sh in list(doc["sheets"].items())[:50]:
        feats = {}
        for key, e in list((sh.get("features") or {}).items())[:3000]:
            if e.get("t") not in ("lift", "slope"):
                raise ValueError("unknown item type")
            paths = [[[_num(a[0]), _num(a[1]), _num(a[2]), _num(a[3]), _num(a[4]), _num(a[5]), 1 if a[6] else 0]
                      for a in p[:3000]] for p in (e.get("paths") or [])[:100]]
            lines = [[[_num(q[0]), _num(q[1])] for q in l[:20000]] for l in (e.get("lines") or [])[:100]]
            cat = e.get("cat")
            feats[_text(key, 300)] = {
                "t": e["t"], "name": _text(e.get("name"), 200), "number": _text(e.get("number"), 30),
                "cat": cat if cat in ("blue", "red", "black", "yellow") else None,
                "paths": [p for p in paths if len(p) > 1], "lines": [l for l in lines if len(l) > 1],
            }
        hidden = sorted({_text(k, 300) for k in (sh.get("hidden") or [])[:3000]})
        if feats or hidden:
            sheets[_text(sid, 100)] = {"features": feats, "hidden": hidden}
    return {"version": 1, "sheets": sheets}


def save(rid, doc):
    doc = clean(doc)
    os.makedirs(DIR, exist_ok=True)
    tmp = _path(rid) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    os.replace(tmp, _path(rid))
    return doc


def apply(rid, data):
    """Return the resort's data with the saved corrections laid over its live maps. Never changes `data`."""
    doc = load(rid)
    if not doc or not data or not doc.get("sheets"):
        return data
    out = dict(data)
    lists = {"lift": [dict(r) for r in data.get("lifts") or []],
             "slope": [dict(r) for r in data.get("slope_list") or []]}
    by_key, keyless, seen = {}, {}, {}
    for t in ("lift", "slope"):
        for r in lists[t]:
            if r.get("key"):
                by_key.setdefault(r["key"], r)
                continue
            base = "edit:%s|%s|%s" % (t, r.get("number") or "", r.get("name") or "")
            n = seen.get(base, 0)
            seen[base] = n + 1
            keyless[base + ("#%d" % n if n else "")] = r

    def patched(overlay, sh):
        edited, hidden = sh.get("features") or {}, set(sh.get("hidden") or [])
        first = {}
        for f in overlay.get("features") or []:
            first.setdefault(f.get("key"), f)
        feats = [f for f in overlay.get("features") or [] if f.get("key") not in hidden and f.get("key") not in edited]
        for key, e in edited.items():
            if key in hidden or not e.get("lines"):
                continue
            src, row = first.get(key), by_key.get(key) or keyless.get(key)
            if row is not None and not row.get("key"):
                row["key"] = key                     # the list row now has a line on the map
            feats.append({
                "t": e["t"], "key": key,
                "name": (src or row or e).get("name") or e.get("name") or "",
                "number": (src or row or e).get("number") or e.get("number") or "",
                "cat": (src or {}).get("cat") or (row or {}).get("difficulty") or e.get("cat"),
                "status": (src or row or {}).get("status") or "unknown",
                "lines": e["lines"],
            })
        o = dict(overlay)
        o["features"] = feats
        return o

    for sid, sh in doc["sheets"].items():
        if sid == "":
            if data.get("overlay"):
                out["overlay"] = patched(data["overlay"], sh)
        elif (data.get("overlays") or {}).get(sid):
            if out.get("overlays") is data.get("overlays"):
                out["overlays"] = dict(data["overlays"])
            out["overlays"][sid] = patched(data["overlays"][sid], sh)
    out["lifts"], out["slope_list"] = lists["lift"], lists["slope"]
    return out
