"""The ADS-B page: the receiver's live picture and what's been kept (adsb/). Public, like the APRS page: ADS-B is
broadcast in the clear and the big aggregators publish the same positions."""
from __future__ import annotations

import math
import time

from fastapi import APIRouter, Body, Depends, HTTPException, Query

from ...adsb.feed import Sampler
from ...aprs.igate import parse_location
from ..deps import runtime, session, store
from .weather import _window

router = APIRouter(prefix="/api/adsb", tags=["adsb"])


def receiver_at(cfg: dict, db) -> dict | None:
    """Where the receiver is: Settings → ADS-B → Receiver location, else its own receiver.json."""
    try:
        fixed = parse_location(cfg["adsb"].get("location") or "")
    except ValueError:
        fixed = None
    if fixed:
        return {"lat": fixed[0], "lon": fixed[1], "from": "settings"}
    placed = db.adsb_placed()
    return {"lat": placed["lat"], "lon": placed["lon"], "from": "receiver"} if placed else None


@router.get("/live")
def live(rt=Depends(runtime), db=Depends(store)):
    """Every plane with a fresh position now, the feed's state, where the receiver is and how much is kept."""
    snap = rt.adsb.snapshot()
    st = snap["status"]
    st.pop("url", None)                  # a LAN address: nothing a visitor needs
    return {"units": rt.cfg["display"]["units"], "now": int(time.time()), "feed": st, "aircraft": snap["live"],
            "receiver": receiver_at(rt.cfg, db), "kept": db.adsb_summary()}


@router.get("/track")
def track(hex: str = Query(..., min_length=1, max_length=16), start: int | None = None, end: int | None = None,
          hours: float = Query(24, gt=0, le=24 * 3650), db=Depends(store)):
    """One plane's kept positions in order, `start`/`end` (epoch seconds) or the last `hours`."""
    start, end = _window(start, end, hours)
    return {"hex": hex.lower(), "start": start, "end": end, "points": db.adsb_track(hex, start, end)}


IMPORT_MAX = 20000
_NUMS = {"altitude": (-500, 30000), "speed": (0, 1000), "track": (0, 360), "vrate": (-200, 200), "rssi": (-100, 10)}


def _clean(r: dict) -> dict | None:
    """An imported position, checked: hex, ts, lat and lon are needed; the rest are dropped when out of range."""
    try:
        hexid, ts, lat, lon = str(r["hex"]).strip().lower()[:16], int(r["ts"]), float(r["lat"]), float(r["lon"])
    except (KeyError, TypeError, ValueError):
        return None
    if not hexid or not (-90 <= lat <= 90 and -180 <= lon <= 180) or not (1_500_000_000 < ts < time.time() + 3600):
        return None
    out = {"hex": hexid, "ts": ts, "lat": round(lat, 5), "lon": round(lon, 5), "ground": bool(r.get("ground"))}
    for k, (lo, hi) in _NUMS.items():
        v = r.get(k)
        out[k] = float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and lo <= v <= hi else None
    for k, n in (("flight", 12), ("squawk", 4), ("category", 2)):
        out[k] = (str(r.get(k) or "").strip()[:n]) or None
    return out


@router.post("/import")
def import_positions(rows: list[dict] = Body(..., embed=True, max_length=IMPORT_MAX), rt=Depends(runtime),
                     db=Depends(store), _=Depends(session)):
    """Positions from elsewhere (the homelab's InfluxDB, for the hours before the site read the feed), in the shape
    the feed's are kept (metric). Thinned the same way, per plane in time order; a position already kept is left."""
    clean = sorted((c for c in map(_clean, rows) if c), key=lambda c: (c["hex"], c["ts"]))
    if rows and not clean:
        raise HTTPException(422, "no usable positions")
    keep = Sampler(float(rt.cfg["adsb"].get("sample_seconds") or 15)).pick(clean)
    before = db.adsb_summary()["positions"]
    db.adsb_save(keep)
    return {"received": len(rows), "usable": len(clean), "kept": db.adsb_summary()["positions"] - before}
