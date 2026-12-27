"""ADS-B positions from the receiver's feed (adsb/), metric like the weather and APRS.
  adsb_positions   a sample of each aircraft's positions, one per (hex, ts) (kept so in adsb_save: no primary key,
                   whose index DuckDB holds in memory, and this table grows by ~100,000 rows a day): where, altitude (m; NULL on the
                   ground or unknown), whether on the ground, speed (m/s), track, vertical rate (m/s), callsign,
                   squawk, emitter category and signal (dBFS), and the house whose receiver heard it (HOUSES): a plane
                   both receivers hear is kept once for each, so each house's range and coverage are its own.
                   The receiver's place is meta adsb_receiver (Lake) and adsb_receiver_<house>."""
from __future__ import annotations

import json
import math
import time

from .aprs import KM
from .db import Database

MAX_KM = 700          # farther than a receiver on the ground hears a plane at 45,000 ft: a bad decode, left out of range stats
COLS = ("hex", "ts", "lat", "lon", "altitude", "ground", "speed", "track", "vrate", "flight", "squawk", "category", "rssi")
HOUSES = ("lake", "hewie")   # the first is the receiver read directly (Settings → ADS-B), and the default
TYPES = ("VARCHAR", "BIGINT", "DOUBLE", "DOUBLE", "DOUBLE", "BOOLEAN", "DOUBLE", "DOUBLE", "DOUBLE", "VARCHAR", "VARCHAR", "VARCHAR", "DOUBLE")


def _place_key(house: str) -> str:
    return "adsb_receiver" if house == HOUSES[0] else f"adsb_receiver_{house}"


class AdsbStore(Database):
    def adsb_save(self, rows: list[dict], house: str = HOUSES[0]) -> int:
        """Positions from feed.parse(), in one statement, passed as JSON (a row at a time is ~1 ms each in DuckDB, and
        lists as parameters are slow to convert). A position already kept for that house, plane and second is left
        as it was. Returns how many were added."""
        if not rows:
            return 0
        shape = json.dumps({c: t for c, t in zip(COLS, TYPES)})
        stamps = [r["ts"] for r in rows]
        with self.db:
            before = self.db.execute("SELECT COUNT(*) FROM adsb_positions").fetchone()[0]
            self.db.execute(
                f"INSERT INTO adsb_positions ({', '.join(COLS)}, house) SELECT DISTINCT ON (n.hex, n.ts) {', '.join('n.' + c for c in COLS)}, ? "
                f"FROM (SELECT unnest(from_json(?, '[{shape}]'), recursive := true)) n "
                "ANTI JOIN (SELECT hex, ts FROM adsb_positions WHERE ts BETWEEN ? AND ? AND house = ?) p ON p.hex = n.hex AND p.ts = n.ts",
                (house, json.dumps([{c: r.get(c) for c in COLS} for r in rows]), min(stamps), max(stamps), house))
            return self.db.execute("SELECT COUNT(*) FROM adsb_positions").fetchone()[0] - before

    def adsb_place(self, lat: float, lon: float, ts: int | None = None, house: str = HOUSES[0]) -> None:
        """Where the receiver says it is (its receiver.json)."""
        self.set_meta(_place_key(house), json.dumps({"lat": lat, "lon": lon, "ts": int(ts or time.time())}))

    def adsb_placed(self, house: str = HOUSES[0]) -> dict | None:
        return json.loads(self.get_meta(_place_key(house), "null"))

    def adsb_prune(self, before: int, house: str = HOUSES[0]) -> int:
        n = self.db.execute("SELECT COUNT(*) FROM adsb_positions WHERE ts < ? AND house = ?", (before, house)).fetchone()[0]
        if n:
            self.db.execute("DELETE FROM adsb_positions WHERE ts < ? AND house = ?", (before, house))
        return n

    def adsb_summary(self, house: str = HOUSES[0]) -> dict:
        """How much is kept: positions, aircraft and since when."""
        n, planes, first, last = self.db.execute(
            "SELECT COUNT(*), COUNT(DISTINCT hex), MIN(ts), MAX(ts) FROM adsb_positions WHERE house = ?", (house,)).fetchone()
        return {"positions": n, "aircraft": planes, "first_ts": first, "last_ts": last}

    def adsb_track(self, hexid: str, start: int, end: int, house: str = HOUSES[0]) -> list[dict]:
        return [dict(r) for r in self.db.execute(
            f"SELECT {', '.join(COLS)} FROM adsb_positions WHERE hex=? AND ts BETWEEN ? AND ? AND house = ? ORDER BY ts",
            (hexid.lower(), start, end, house))]

    # ---- the page's window (web/api/adsb.py): epoch seconds start..end ----
    def adsb_totals(self, start: int, end: int, house: str = HOUSES[0]) -> dict:
        n, planes, first, last, top = self.db.execute(
            "SELECT COUNT(*), COUNT(DISTINCT hex), MIN(ts), MAX(ts), MAX(altitude) FROM adsb_positions WHERE ts BETWEEN ? AND ? AND house = ?",
            (start, end, house)).fetchone()
        return {"positions": n, "aircraft": planes, "first_ts": first, "last_ts": last, "max_altitude": top}

    def adsb_cells(self, start: int, end: int, dlat: float, dlon: float, house: str = HOUSES[0]) -> list[dict]:
        """Positions counted on a lat/lon grid, each cell by its south-west corner: how many, how many planes, and the
        lowest and highest altitude seen in it (m, airborne)."""
        return [dict(r) for r in self.db.execute(
            "SELECT floor(lat / ?) * ? AS lat, floor(lon / ?) * ? AS lon, COUNT(*) AS n, COUNT(DISTINCT hex) AS aircraft, "
            "MIN(altitude) AS low, MAX(altitude) AS high FROM adsb_positions WHERE ts BETWEEN ? AND ? AND house = ? GROUP BY 1, 2 ORDER BY n DESC",
            (dlat, dlat, dlon, dlon, start, end, house))]

    def adsb_tracks(self, start: int, end: int, limit: int = 60000, house: str = HOUSES[0]) -> dict:
        """Each plane's positions in order, thinned evenly (every k-th per plane, its first and last kept) to about
        `limit` in all: {"step": k, "tracks": [{hex, flight, pts: [[ts, lat, lon, altitude, ground], …]}]}."""
        n = self.db.execute("SELECT COUNT(*) FROM adsb_positions WHERE ts BETWEEN ? AND ? AND house = ?", (start, end, house)).fetchone()[0]
        k = max(1, math.ceil(n / max(1, limit)))
        rows = self.db.execute(
            "SELECT hex, ts, lat, lon, altitude, ground, flight FROM (SELECT *, row_number() OVER w AS i, count(*) OVER (PARTITION BY hex) AS c "
            "FROM adsb_positions WHERE ts BETWEEN ? AND ? AND house = ? WINDOW w AS (PARTITION BY hex ORDER BY ts)) "
            "WHERE (i - 1) % ? = 0 OR i = c ORDER BY hex, ts", (start, end, house, k)).fetchall()
        tracks, cur = [], None
        for h, ts, lat, lon, alt, ground, flight in rows:
            if not cur or cur["hex"] != h:
                cur = {"hex": h, "flight": None, "pts": []}
                tracks.append(cur)
            cur["flight"] = flight or cur["flight"]
            cur["pts"].append([ts, lat, lon, None if alt is None else round(alt), 1 if ground else 0])
        return {"step": k, "positions": n, "tracks": tracks}

    def _adsb_km(self, per_plane: bool) -> str:
        """The distances (km) from the receiver (?, ?, ? = lat, lat, lon) of the window's positions (start, end, house
        after those), believable ones only; with per_plane, each plane's farthest."""
        rows = (f"SELECT * FROM (SELECT hex, ts, lat, lon, altitude, flight, {KM} AS km FROM adsb_positions "
                f"WHERE ts BETWEEN ? AND ? AND house = ?) WHERE km <= {MAX_KM}")
        return f"SELECT max(km) AS km FROM ({rows}) GROUP BY hex" if per_plane else rows

    def adsb_quantiles(self, at: tuple[float, float], start: int, end: int, per_plane: bool, house: str = HOUSES[0]) -> dict:
        lat, lon = at
        return dict(self.db.execute(
            f"SELECT COUNT(*) AS n, quantile_cont(km, 0.5) AS p50, quantile_cont(km, 0.9) AS p90, quantile_cont(km, 0.99) AS p99, "
            f"max(km) AS max FROM ({self._adsb_km(per_plane)})", (lat, lat, lon, start, end, house)).fetchone())

    def adsb_histogram(self, at: tuple[float, float], start: int, end: int, per_plane: bool, width: float,
                       house: str = HOUSES[0]) -> dict[int, int]:
        """{bin: count}, bin i holding [i·width, (i+1)·width) km."""
        lat, lon = at
        return {int(r[0]): r[1] for r in self.db.execute(
            f"SELECT floor(km / ?) AS b, COUNT(*) FROM ({self._adsb_km(per_plane)}) GROUP BY 1", (width, lat, lat, lon, start, end, house))}

    def adsb_heights(self, at: tuple[float, float], start: int, end: int, width: float, house: str = HOUSES[0]) -> list[dict]:
        """Altitude against distance: per distance bin, the lowest, median and highest altitude heard (m, airborne).
        The lowest traces the radio horizon: nearer the ground than that, the curve of the earth hides a plane."""
        lat, lon = at
        return [dict(r) for r in self.db.execute(
            f"SELECT floor(km / ?) AS b, COUNT(*) AS n, MIN(altitude) AS low, quantile_cont(altitude, 0.5) AS mid, MAX(altitude) AS high "
            f"FROM ({self._adsb_km(False)}) WHERE altitude IS NOT NULL GROUP BY 1 ORDER BY 1", (width, lat, lat, lon, start, end, house))]

    def adsb_farthest(self, at: tuple[float, float], start: int, end: int, limit: int = 15,
                      house: str = HOUSES[0]) -> list[dict]:
        """The planes heard farthest away, each at its farthest position."""
        lat, lon = at
        return [dict(r) for r in self.db.execute(
            f"SELECT hex, max(flight) AS flight, arg_max(ts, km) AS ts, arg_max(lat, km) AS lat, arg_max(lon, km) AS lon, "
            f"arg_max(altitude, km) AS altitude, max(km) AS km, COUNT(*) AS positions FROM ({self._adsb_km(False)}) "
            f"GROUP BY hex ORDER BY km DESC LIMIT ?", (lat, lat, lon, start, end, house, limit))]

    def adsb_days(self, start: int, end: int, offset: int = 0, house: str = HOUSES[0]) -> list[list]:
        """Per local day (UTC + `offset` seconds): ["YYYY-MM-DD", planes, positions]."""
        return [[time.strftime("%Y-%m-%d", time.gmtime(r[0] * 86400)), r[1], r[2]] for r in self.db.execute(
            "SELECT CAST(floor((ts + ?) / 86400) AS BIGINT) AS d, COUNT(DISTINCT hex), COUNT(*) FROM adsb_positions "
            "WHERE ts BETWEEN ? AND ? AND house = ? GROUP BY 1 ORDER BY 1", (offset, start, end, house))]

    def adsb_planes(self, start: int, end: int, house: str = HOUSES[0]) -> int:
        return self.db.execute("SELECT COUNT(DISTINCT hex) FROM adsb_positions WHERE ts BETWEEN ? AND ? AND house = ?", (start, end, house)).fetchone()[0]
