"""ADS-B positions from the receiver's feed (adsb/), metric like the weather and APRS.
  adsb_positions   a sample of each aircraft's positions, one per (hex, ts) (kept so in adsb_save: no primary key,
                   whose index DuckDB holds in memory, and this table grows by ~100,000 rows a day): where, altitude (m; NULL on the
                   ground or unknown), whether on the ground, speed (m/s), track, vertical rate (m/s), callsign,
                   squawk, emitter category and signal (dBFS). The receiver's place is meta adsb_receiver."""
from __future__ import annotations

import json
import time

from .db import Database

COLS = ("hex", "ts", "lat", "lon", "altitude", "ground", "speed", "track", "vrate", "flight", "squawk", "category", "rssi")
TYPES = ("VARCHAR", "BIGINT", "DOUBLE", "DOUBLE", "DOUBLE", "BOOLEAN", "DOUBLE", "DOUBLE", "DOUBLE", "VARCHAR", "VARCHAR", "VARCHAR", "DOUBLE")


class AdsbStore(Database):
    def adsb_save(self, rows: list[dict]) -> int:
        """Positions from feed.parse(), in one statement, passed as JSON (a row at a time is ~1 ms each in DuckDB, and
        lists as parameters are slow to convert). A position already kept for that plane and second is left as it
        was. Returns how many were added."""
        if not rows:
            return 0
        shape = json.dumps({c: t for c, t in zip(COLS, TYPES)})
        stamps = [r["ts"] for r in rows]
        with self.db:
            before = self.db.execute("SELECT COUNT(*) FROM adsb_positions").fetchone()[0]
            self.db.execute(
                f"INSERT INTO adsb_positions ({', '.join(COLS)}) SELECT DISTINCT ON (n.hex, n.ts) {', '.join('n.' + c for c in COLS)} "
                f"FROM (SELECT unnest(from_json(?, '[{shape}]'), recursive := true)) n "
                "ANTI JOIN (SELECT hex, ts FROM adsb_positions WHERE ts BETWEEN ? AND ?) p ON p.hex = n.hex AND p.ts = n.ts",
                (json.dumps([{c: r.get(c) for c in COLS} for r in rows]), min(stamps), max(stamps)))
            return self.db.execute("SELECT COUNT(*) FROM adsb_positions").fetchone()[0] - before

    def adsb_place(self, lat: float, lon: float, ts: int | None = None) -> None:
        """Where the receiver says it is (its receiver.json)."""
        self.set_meta("adsb_receiver", json.dumps({"lat": lat, "lon": lon, "ts": int(ts or time.time())}))

    def adsb_placed(self) -> dict | None:
        return json.loads(self.get_meta("adsb_receiver", "null"))

    def adsb_prune(self, before: int) -> int:
        n = self.db.execute("SELECT COUNT(*) FROM adsb_positions WHERE ts < ?", (before,)).fetchone()[0]
        if n:
            self.db.execute("DELETE FROM adsb_positions WHERE ts < ?", (before,))
        return n

    def adsb_summary(self) -> dict:
        """How much is kept: positions, aircraft and since when."""
        n, planes, first, last = self.db.execute(
            "SELECT COUNT(*), COUNT(DISTINCT hex), MIN(ts), MAX(ts) FROM adsb_positions").fetchone()
        return {"positions": n, "aircraft": planes, "first_ts": first, "last_ts": last}

    def adsb_track(self, hexid: str, start: int, end: int) -> list[dict]:
        return [dict(r) for r in self.db.execute(
            f"SELECT {', '.join(COLS)} FROM adsb_positions WHERE hex=? AND ts BETWEEN ? AND ? ORDER BY ts",
            (hexid.lower(), start, end))]
