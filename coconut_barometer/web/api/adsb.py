"""The ADS-B page: each house's receiver's live picture and what's been kept (adsb/); `house` picks one (Lake's when
left out, as on Home's card and for imports), since range and coverage only mean something from one antenna. Public, like the APRS page: ADS-B is
broadcast in the clear and the big aggregators publish the same positions."""
from __future__ import annotations

import math
import re
import time

from fastapi import APIRouter, Body, Depends, HTTPException, Query

from ...adsb.feed import Sampler
from ...store.adsb import HOUSES
from ...aprs.igate import bin_width, parse_location, weibull_fit
from ..deps import runtime, session, store
from .aprs import CELLS, _utc_offset
from .weather import _window

router = APIRouter(prefix="/api/adsb", tags=["adsb"])


House = Query(HOUSES[0], pattern="^(" + "|".join(HOUSES) + ")$", description="Whose receiver")


def receiver_at(cfg: dict, db, house: str = HOUSES[0]) -> dict | None:
    """Where a house's receiver is: Settings → ADS-B → Receiver location (Lake's), else its own receiver.json."""
    try:
        fixed = parse_location(cfg["adsb"].get("location") or "") if house == HOUSES[0] else None
    except ValueError:
        fixed = None
    if fixed:
        return {"lat": fixed[0], "lon": fixed[1], "from": "settings"}
    placed = db.adsb_placed(house)
    return {"lat": placed["lat"], "lon": placed["lon"], "from": "receiver"} if placed else None


KEPT_TTL = 60


def kept(db, house: str) -> dict:
    """How much a house has kept (db.adsb_summary), worked out at most once a minute (kept on the store): it counts
    every position kept, and /live is asked every 5 s by each open page."""
    cache, now = db.__dict__.setdefault("_adsb_kept", {}), time.monotonic()
    hit = cache.get(house)
    if not hit or now - hit[0] > KEPT_TTL:
        hit = cache[house] = (now, db.adsb_summary(house))
    return hit[1]


@router.get("/live")
def live(house: str = House, rt=Depends(runtime), db=Depends(store)):
    """Every plane with a fresh position now at one house, the feed's state, where the receiver is, how much is kept,
    and the houses there are to choose from."""
    snap = rt.adsb_at[house].snapshot()
    st = snap["status"]
    st.pop("url", None)                  # a LAN address: nothing a visitor needs
    return {"units": rt.cfg["display"]["units"], "now": int(time.time()), "feed": st, "aircraft": snap["live"],
            "house": house, "houses": [h for h, a in rt.adsb_at.items() if h == HOUSES[0] or a.url()],
            "receiver": receiver_at(rt.cfg, db, house), "kept": kept(db, house)}


def _blip(home: dict, a: dict) -> list:
    """[bearing°, km, track°, altitude m] of a plane from the receiver: where it is on Home's scope, without the
    receiver's own place."""
    r = math.radians
    dlat, dlon = r(a["lat"] - home["lat"]), r(a["lon"] - home["lon"])
    h = math.sin(dlat / 2) ** 2 + math.cos(r(home["lat"])) * math.cos(r(a["lat"])) * math.sin(dlon / 2) ** 2
    km = 2 * 6371 * math.asin(math.sqrt(h))
    y = math.sin(dlon) * math.cos(r(a["lat"]))
    x = math.cos(r(home["lat"])) * math.sin(r(a["lat"])) - math.sin(r(home["lat"])) * math.cos(r(a["lat"])) * math.cos(dlon)
    return [round((math.degrees(math.atan2(y, x)) + 360) % 360, 1), round(km, 1), a.get("track"), a.get("altitude")]


@router.get("/glance")
def glance(rt=Depends(runtime), db=Depends(store)):
    """For Home's card: planes in the air now (each as bearing and distance from the receiver, never its place),
    the highest, planes heard in the last 24 hours and the farthest of them."""
    now = int(time.time())
    snap, home = rt.adsb.snapshot(), receiver_at(rt.cfg, db)
    air = [a for a in snap["live"] if a.get("lat") is not None]
    out = {"units": rt.cfg["display"]["units"], "now": now, "state": snap["status"]["state"], "airborne": len(air),
           "highest": max((a["altitude"] for a in air if a.get("altitude") is not None), default=None),
           "planes_24h": db.adsb_planes(now - 86400, now), "farthest_24h": None, "blips": []}
    if home:
        out["blips"] = [_blip(home, a) for a in air]
        far = db.adsb_farthest((home["lat"], home["lon"]), now - 86400, now, limit=1)
        if far:
            f = far[0]
            out["farthest_24h"] = {"km": f["km"], "flight": f["flight"], "hex": f["hex"], "ts": f["ts"], "altitude": f["altitude"]}
    return out


@router.get("/track")
def track(hex: str = Query(..., min_length=1, max_length=16), start: int | None = None, end: int | None = None,
          hours: float = Query(24, gt=0, le=24 * 3650), house: str = House, db=Depends(store)):
    """One plane's kept positions in order, `start`/`end` (epoch seconds) or the last `hours`."""
    start, end = _window(start, end, hours)
    return {"hex": hex.lower(), "start": start, "end": end, "points": db.adsb_track(hex, start, end, house)}


@router.get("/history")
def history(start: int | None = None, end: int | None = None, hours: float = Query(24, gt=0, le=24 * 3650),
            count: str = Query("aircraft", pattern="^(positions|aircraft)$"),
            cell: str = Query("0.1", pattern="^(" + "|".join(re.escape(c) for c in CELLS) + ")$"),
            house: str = House, rt=Depends(runtime), db=Depends(store)):
    """What was kept over the window: totals, positions on a lat/lon grid, and from the receiver: how far planes
    were (`count=aircraft`: each at its farthest), binned with the Weibull fit whose 90% distance is the effective
    range (as the igate's), altitude against distance, the farthest planes, and planes per day."""
    start, end = _window(start, end, hours)
    dlat, dlon = CELLS[cell]
    home = receiver_at(rt.cfg, db, house)
    out = {"units": rt.cfg["display"]["units"], "now": int(time.time()), "house": house, "start": start, "end": end, "home": home,
           "totals": db.adsb_totals(start, end, house), "days": db.adsb_days(start, end, _utc_offset(db, end), house),
           "cells": {"dlat": dlat, "dlon": dlon,
                     "rows": [[r["lat"], r["lon"], r["n"], r["aircraft"], r["low"], r["high"]] for r in db.adsb_cells(start, end, dlat, dlon, house)]}}
    if not home:
        return out
    at = (home["lat"], home["lon"])
    q = db.adsb_quantiles(at, start, end, count == "aircraft", house)
    dist = {"count": count, "n": q["n"], "p50_km": q["p50"], "p90_km": q["p90"], "max_km": q["max"], "fit": None}
    heights = None
    if q["n"]:
        width = bin_width(q["p99"])
        nbins = max(1, math.ceil(q["p99"] / width + 1e-9))
        hist = db.adsb_histogram(at, start, end, count == "aircraft", width, house)
        counts = [hist.get(i, 0) for i in range(nbins)]
        dist |= {"bin_km": width, "counts": counts, "beyond": q["n"] - sum(counts), "fit": weibull_fit(width, counts, q["n"])}
        hw = bin_width(q["max"] or 1, 40)
        heights = {"bin_km": hw, "rows": [[(r["b"] + 0.5) * hw, r["n"], r["low"], r["mid"], r["high"]] for r in db.adsb_heights(at, start, end, hw, house)]}
    return out | {"distance": dist, "heights": heights, "farthest": db.adsb_farthest(at, start, end, house=house)}


@router.get("/tracks")
def tracks(start: int | None = None, end: int | None = None, hours: float = Query(24, gt=0, le=24 * 3650),
           limit: int = Query(60000, ge=1000, le=200000), house: str = House, db=Depends(store)):
    """Every plane's kept positions over the window, for the map (2D and 3D): thinned evenly to about `limit`."""
    start, end = _window(start, end, hours)
    return {"start": start, "end": end} | db.adsb_tracks(start, end, limit, house)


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
    return {"received": len(rows), "usable": len(clean), "kept": db.adsb_save(keep)}
