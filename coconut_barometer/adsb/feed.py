"""Reading a readsb (tar1090, adsb.im, PiAware's dump1090-fa) aircraft.json and deciding what to keep.

aircraft.json is the receiver's whole picture, rewritten about once a second: {"now": unix seconds, "aircraft":
[{"hex", "flight", "alt_baro" (ft, or "ground"), "alt_geom" (ft), "gs" (kt), "track" (°), "baro_rate"/"geom_rate"
(ft/min), "squawk", "category", "lat", "lon", "seen_pos" (s since the position), "rssi" (dBFS), …}]}. An aircraft
without lat/lon (Mode S only) has nothing to place. receiver.json beside it says where the receiver is.

Stored metric, like the weather and APRS: altitude in m, speed in m/s, vertical rate in m/s. A plane reports about
twice a second, far more than a map needs, so a position is kept when SAMPLE seconds have passed since the last one kept
for that plane, or sooner when it turned (TURN_DEG) or climbed or descended (CLIMB_M): a track keeps its corners."""
from __future__ import annotations

import math
import time

FT, KT, FPM = 0.3048, 0.514444, 0.3048 / 60
STALE = 10            # a position older than this (seen_pos) is the plane's last one, already kept
TURN_DEG, CLIMB_M = 15, 150


def _num(v):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None


def parse(doc: dict, now: float | None = None) -> list[dict]:
    """aircraft.json -> one row per aircraft with a fresh position: hex, ts, lat, lon, altitude (m, None on the
    ground or unknown), ground, speed (m/s), track, vrate (m/s), flight, squawk, category, rssi."""
    if not isinstance(doc, dict):
        return []
    base = _num(doc.get("now")) or (now if now is not None else time.time())
    out = []
    for a in doc.get("aircraft") or []:
        if not isinstance(a, dict):
            continue
        lat, lon, seen = _num(a.get("lat")), _num(a.get("lon")), _num(a.get("seen_pos"))
        hexid = str(a.get("hex") or "").strip().lower()
        if lat is None or lon is None or not hexid or not (-90 <= lat <= 90 and -180 <= lon <= 180):
            continue
        if seen is not None and seen > STALE:
            continue
        ground = a.get("alt_baro") == "ground"
        alt = _num(a.get("alt_geom"))
        if alt is None:
            alt = _num(a.get("alt_baro"))
        rate = _num(a.get("geom_rate"))
        if rate is None:
            rate = _num(a.get("baro_rate"))
        gs, track = _num(a.get("gs")), _num(a.get("track"))
        out.append({"hex": hexid[:16], "ts": int(round(base - (seen or 0))), "lat": round(lat, 5), "lon": round(lon, 5),
                    "altitude": None if ground or alt is None else round(alt * FT, 1), "ground": ground,
                    "speed": None if gs is None else round(gs * KT, 2), "track": None if track is None else round(track % 360, 1),
                    "vrate": None if rate is None else round(rate * FPM, 2),
                    "flight": (str(a.get("flight") or "").strip()[:12]) or None,
                    "squawk": (str(a.get("squawk") or "").strip()[:4]) or None,
                    "category": (str(a.get("category") or "").strip()[:2]) or None, "rssi": _num(a.get("rssi"))})
    return out


def receiver(doc: dict) -> dict | None:
    """receiver.json -> {lat, lon}, or None when it doesn't say."""
    if not isinstance(doc, dict):
        return None
    lat, lon = _num(doc.get("lat")), _num(doc.get("lon"))
    return {"lat": lat, "lon": lon} if lat is not None and lon is not None else None


def _turned(a: float | None, b: float | None) -> bool:
    if a is None or b is None:
        return False
    d = abs(a - b) % 360
    return min(d, 360 - d) >= TURN_DEG


class Sampler:
    """Which positions to keep: per plane, the last one kept."""

    def __init__(self, every: float):
        self.every = every
        self.last: dict[str, dict] = {}

    def pick(self, rows: list[dict]) -> list[dict]:
        keep = []
        for r in rows:
            prev = self.last.get(r["hex"])
            if prev is not None:
                if r["ts"] <= prev["ts"]:
                    continue
                climbed = (r["altitude"] is not None and prev["altitude"] is not None
                           and abs(r["altitude"] - prev["altitude"]) >= CLIMB_M)
                if r["ts"] - prev["ts"] < self.every and not climbed and not _turned(r["track"], prev["track"]) \
                        and r["ground"] == prev["ground"]:
                    continue
            self.last[r["hex"]] = r
            keep.append(r)
        return keep

    def forget(self, older_than: float) -> None:
        """Planes not kept since this (unix seconds): gone, so the dict doesn't grow for ever."""
        for k in [k for k, v in self.last.items() if v["ts"] < older_than]:
            del self.last[k]
