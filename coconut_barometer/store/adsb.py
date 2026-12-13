"""ADS-B positions from the receiver's feed (adsb/), metric like the weather and APRS.
  adsb_positions   a sample of each aircraft's positions, keyed by (hex, ts): where, altitude (m; NULL on the
                   ground or unknown), whether on the ground, speed (m/s), track, vertical rate (m/s), callsign,
                   squawk, emitter category and signal (dBFS). The receiver's place is meta adsb_receiver."""
from __future__ import annotations

import json
import time

from .db import Database

COLS = ("hex", "ts", "lat", "lon", "altitude", "ground", "speed", "track", "vrate", "flight", "squawk", "category", "rssi")


class AdsbStore(Database):
    def adsb_save(self, rows: list[dict]) -> None:
        """Positions from feed.parse(); one already stored for that plane and second is kept as it was."""
        if not rows:
            return
        with self.db:
            self.db.executemany(f"INSERT OR IGNORE INTO adsb_positions ({', '.join(COLS)}) VALUES ({', '.join('?' * len(COLS))})",
                                [tuple(r.get(c) for c in COLS) for r in rows])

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
