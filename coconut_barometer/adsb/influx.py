"""Hewie's ADS-B receiver, read from InfluxDB. The receiver is at the other house, where the site can't reach it, so
Telegraf beside it writes its aircraft.json to a bucket at Lake every 2 seconds (the homelab repo's
radio/telegraf-adsb-hewie.conf) and this reads the newest of it every POLL seconds, as Lake's feed is read directly.

Set by the environment: ADSB_HEWIE_INFLUX_URL (http://192.168.4.22:8086) and ADSB_HEWIE_INFLUX_TOKEN (reads that bucket
only); optional ADSB_HEWIE_INFLUX_BUCKET and ADSB_HEWIE_INFLUX_ORG. Without the first two there is no second house.

The bucket holds measurement "aircraft" (tags hex and flight; fields named as in aircraft.json, alt_baro as text because
it can be "ground"), "feed" (now: written at every look, so an empty sky differs from a silent receiver) and
"receiver" (lat, lon)."""
from __future__ import annotations

import csv
import io
import os
import re
from datetime import datetime

import requests

from .service import AdsbService

RECENT = "20s"         # nothing written for this long: the receiver, its Pi or the link to it is down
TEXT = {"squawk", "category"}


def _env(name: str, default: str = "") -> str:
    return os.environ.get(f"ADSB_HEWIE_INFLUX_{name}", "").strip() or default


def _time(s: str) -> float:
    """InfluxDB's RFC 3339 times, which can have nanoseconds (Python reads up to microseconds)."""
    return datetime.fromisoformat(re.sub(r"(\.\d{6})\d+", r"\1", s).replace("Z", "+00:00")).timestamp()


def rows(text: str) -> list[dict]:
    """InfluxDB's CSV answer: one or more tables, a blank line between those whose columns differ, each with a header."""
    out = []
    for part in re.split(r"\r?\n\r?\n", text.strip()):
        table = list(csv.DictReader(io.StringIO(part.strip())))
        if table and "error" in table[0] and "_value" not in table[0]:
            raise RuntimeError(f"InfluxDB: {table[0]['error']}"[:200])
        out += table
    return out


def aircraft(records: list[dict]) -> list[dict]:
    """The last value of every field of every plane -> aircraft.json's aircraft, each as Telegraf last saw it: a field
    missing from that look (an altitude no longer sent) is left out, not carried over from an earlier one. `at` is when
    Telegraf looked."""
    planes: dict[str, dict[str, dict]] = {}                       # hex -> time -> that look
    for r in records:
        look = planes.setdefault(r.get("hex") or "", {}).setdefault(r["_time"], {})
        if (r.get("flight") or "").strip():
            look["flight"] = r["flight"]
        field, value = r["_field"], r["_value"]
        if field in TEXT or value == "ground":
            look[field] = value
        else:
            try:
                look[field] = float(value)
            except ValueError:
                continue
    out = []
    for hexid, looks in planes.items():
        t = max((t for t, look in looks.items() if "lat" in look and "lon" in look), key=_time, default=None)
        if hexid and t is not None:
            out.append({"hex": hexid, "at": _time(t), **looks[t]})
    return out


def picture(planes: list[dict], now: float) -> dict:
    """aircraft.json as of the newest look: each plane's seen_pos counted from there, so one Telegraf stopped reporting
    ages like one the receiver stopped hearing."""
    return {"now": now, "aircraft": [{**p, "seen_pos": p.get("seen_pos", 0.0) + now - p["at"]} for p in planes]}


class InfluxAdsb(AdsbService):
    house, name, keep_setting = "hewie", "adsb hewie", "hewie_keep_days"

    def __init__(self, cfg: dict, db_path: str, post=None):
        super().__init__(cfg, db_path)
        self._post = post or (lambda url, **kw: requests.post(url, timeout=10, **kw))

    def url(self) -> str:
        return _env("URL").rstrip("/") if _env("TOKEN") else ""

    def query(self, url: str, measurements: list[str], since: str) -> list[dict]:
        which = " or ".join(f'r._measurement == "{m}"' for m in measurements)
        flux = (f'from(bucket: "{_env("BUCKET", "adsb_hewie")}") |> range(start: -{since}) '
                f'|> filter(fn: (r) => {which}) |> last()')
        r = self._post(f"{url}/api/v2/query", params={"org": _env("ORG", "home")},
                       headers={"Authorization": f"Token {_env('TOKEN')}", "Accept": "application/csv"},
                       json={"query": flux, "dialect": {"header": True, "annotations": []}})
        r.raise_for_status()
        return rows(r.text)

    def read(self, url: str) -> dict:
        records = self.query(url, ["aircraft", "feed"], RECENT)
        looks = [_time(r["_time"]) for r in records if r["_measurement"] == "feed"]
        if not looks:
            raise RuntimeError("nothing from Hewie's receiver in the last 20 seconds")
        return picture(aircraft([r for r in records if r["_measurement"] == "aircraft"]), max(looks))

    def read_receiver(self, url: str) -> dict | None:
        at = {r["_field"]: float(r["_value"]) for r in self.query(url, ["receiver"], "1d")}
        return at or None
