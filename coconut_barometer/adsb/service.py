"""The web app's ADS-B poller: reads the receiver's aircraft.json every few seconds (Settings → ADS-B → Feed URL, or
ADSB_FEED_URL), keeps a sample of each plane's positions (feed.py) and remembers the newest picture for the page.
It only reads a receiver on the home network, so it runs in local mode too (a copy that can't reach it just waits)."""
from __future__ import annotations

import threading
import time
from urllib.parse import urljoin

import requests

from .. import activity
from ..errors import caught
from ..store import Store
from .feed import Sampler, parse, receiver

POLL = 5              # seconds between reads of aircraft.json
RECEIVER_EVERY = 3600
PRUNE_EVERY = 6 * 3600


class AdsbService:
    def __init__(self, cfg: dict, db_path: str, get=None):
        self.cfg, self.db_path = cfg, db_path
        self._get = get or (lambda url: requests.get(url, timeout=5))
        self._local = threading.local()
        self.lock = threading.Lock()
        self.live: list[dict] = []          # the newest picture: every plane with a fresh position
        self.status = {"state": "off", "url": "", "last_ok": None, "error": "", "reads": 0, "kept": 0, "aircraft": 0}
        self._thread: threading.Thread | None = None

    def url(self) -> str:
        return str(self.cfg.get("adsb", {}).get("feed_url") or "").strip()

    def store(self) -> Store:
        s = getattr(self._local, "store", None)
        if s is None:
            s = self._local.store = Store(self.db_path)
        return s

    def snapshot(self) -> dict:
        with self.lock:
            return {"status": dict(self.status), "live": list(self.live)}

    def start(self, stop: threading.Event) -> None:
        if not self._thread:
            self._thread = threading.Thread(target=self.run, args=(stop,), name="adsb", daemon=True)
            self._thread.start()

    def run(self, stop: threading.Event) -> None:
        sampler, receiver_at, pruned_at, delay = None, 0.0, 0.0, POLL
        while not stop.is_set():
            url = self.url()
            if not url:
                with self.lock:
                    self.status.update(state="waiting", url="", error="no feed URL")
                stop.wait(10)
                continue
            every = float(self.cfg["adsb"].get("sample_seconds") or 15)
            if sampler is None or sampler.every != every:
                sampler = Sampler(every)
            try:
                now = time.time()
                self.poll(url, sampler, now, want_receiver=now - receiver_at > RECEIVER_EVERY)
                if now - receiver_at > RECEIVER_EVERY:
                    receiver_at = now
                if now - pruned_at > PRUNE_EVERY:
                    pruned_at = now
                    keep = int(self.cfg["adsb"].get("keep_days") or 0)
                    if keep:
                        self.store().adsb_prune(int(now - keep * 86400))
                delay = POLL
            except Exception as e:
                caught(e, "adsb")
                with self.lock:
                    self.status.update(state="unreachable", url=url, error=f"{type(e).__name__}: {e}"[:200])
                activity.log.record("adsb", "read failed", f"{type(e).__name__}: {e}"[:200], "retrying", error=True)
                delay = min(delay * 2, 120)
            stop.wait(delay)

    def poll(self, url: str, sampler: Sampler, now: float, want_receiver: bool = False) -> int:
        """One read: keep the sampled positions, update the live picture. Returns how many were kept."""
        r = self._get(url)
        r.raise_for_status()
        rows = parse(r.json(), now)
        keep = sampler.pick(rows)
        store = self.store()
        if keep:
            store.adsb_save(keep)
        sampler.forget(now - 600)
        if want_receiver:
            try:
                rr = self._get(urljoin(url, "receiver.json"))
                at = receiver(rr.json()) if rr.ok else None
                if at:
                    store.adsb_place(at["lat"], at["lon"])
            except Exception as e:          # older feeds have no receiver.json: Settings' location is used instead
                activity.log.record("adsb", "receiver.json", f"{type(e).__name__}: {e}"[:200], "skipped")
        with self.lock:
            self.live = rows
            self.status.update(state="reading", url=url, last_ok=int(now), error="", aircraft=len(rows))
            self.status["reads"] += 1
            self.status["kept"] += len(keep)
        activity.log.skip("adsb")
        return len(keep)
