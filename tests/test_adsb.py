"""ADS-B: reading aircraft.json, which positions are kept, storage, the poller, settings and the API."""
import os
import time
import tempfile
import threading
import unittest

from fastapi.testclient import TestClient

from fakes import FakeFlickr, FakeVision, CFG
from coconut_barometer.adsb.feed import FT, KT, Sampler, parse, receiver
from coconut_barometer.adsb.service import AdsbService
from coconut_barometer.config import apply_env, from_dict, validate
from coconut_barometer.store import Store
from coconut_barometer.web.app import create_app
from coconut_barometer.web.security import hash_password

NOW = 1_700_000_000


def plane(hexid="a1b2c3", lat=30.5, lon=-95.4, seen=0.5, **kw):
    return {"hex": hexid, "flight": "UAL1432 ", "alt_baro": 34000, "alt_geom": 35000, "gs": 450.0, "track": 90.0,
            "geom_rate": -640, "squawk": "1200", "category": "A3", "lat": lat, "lon": lon, "seen_pos": seen,
            "rssi": -21.3, **kw}


def db():
    return Store(os.path.join(tempfile.mkdtemp(), "db.duckdb"))


class ParseTest(unittest.TestCase):
    def test_metric_and_timed_by_seen_pos(self):
        (r,) = parse({"now": NOW, "aircraft": [plane(seen=2.4)]})
        self.assertEqual((r["hex"], r["ts"], r["lat"], r["lon"], r["flight"], r["squawk"], r["category"]),
                         ("a1b2c3", NOW - 2, 30.5, -95.4, "UAL1432", "1200", "A3"))
        self.assertAlmostEqual(r["altitude"], 35000 * FT, 1)          # geometric altitude first
        self.assertAlmostEqual(r["speed"], 450 * KT, 1)
        self.assertAlmostEqual(r["vrate"], -640 * FT / 60, 2)
        self.assertFalse(r["ground"])

    def test_without_a_position_stale_or_junk_is_skipped(self):
        rows = parse({"now": NOW, "aircraft": [{"hex": "abc123", "alt_baro": 1000}, plane(seen=30), plane(lat=95),
                                               plane(hexid=""), "junk", plane(lat=float("nan"))]})
        self.assertEqual(rows, [])
        self.assertEqual(parse("nope"), [])
        self.assertEqual(parse({"aircraft": None}), [])

    def test_on_the_ground_has_no_altitude(self):
        (r,) = parse({"now": NOW, "aircraft": [plane(alt_baro="ground", alt_geom=None)]})
        self.assertTrue(r["ground"])
        self.assertIsNone(r["altitude"])

    def test_baro_when_no_geometric(self):
        (r,) = parse({"now": NOW, "aircraft": [plane(alt_geom=None, geom_rate=None, baro_rate=128)]})
        self.assertAlmostEqual(r["altitude"], 34000 * FT, 1)
        self.assertAlmostEqual(r["vrate"], 128 * FT / 60, 2)

    def test_receiver(self):
        self.assertEqual(receiver({"lat": 30.37, "lon": -95.62, "refresh": 1000}), {"lat": 30.37, "lon": -95.62})
        self.assertIsNone(receiver({"refresh": 1000}))
        self.assertIsNone(receiver([]))


class SamplerTest(unittest.TestCase):
    def row(self, ts, track=90.0, alt=10000.0, hexid="a1"):
        return {"hex": hexid, "ts": ts, "track": track, "altitude": alt, "ground": False}

    def test_every_n_seconds_and_at_turns_and_climbs(self):
        s = Sampler(15)
        kept = [r["ts"] for t in range(0, 61, 5) for r in s.pick([self.row(NOW + t)])]
        self.assertEqual(kept, [NOW, NOW + 15, NOW + 30, NOW + 45, NOW + 60])
        self.assertEqual(len(s.pick([self.row(NOW + 62, track=120)])), 1)        # a turn: kept at once
        self.assertEqual(len(s.pick([self.row(NOW + 64, track=120, alt=9800)])), 1)   # a 200 m descent
        self.assertEqual(s.pick([self.row(NOW + 64)]), [])                          # not newer: never twice

    def test_planes_are_separate_and_forgotten(self):
        s = Sampler(15)
        self.assertEqual(len(s.pick([self.row(NOW, hexid="a1"), self.row(NOW, hexid="b2")])), 2)
        s.forget(NOW + 1)
        self.assertEqual(s.last, {})


class StoreTest(unittest.TestCase):
    def test_save_summary_track_prune_and_place(self):
        store = db()
        rows = parse({"now": NOW, "aircraft": [plane(), plane(hexid="ffeedd", lat=30.0)]})
        store.adsb_save(rows)
        store.adsb_save(rows)                         # the same second again: kept once
        store.adsb_save(parse({"now": NOW + 86400 * 3, "aircraft": [plane()]}))
        self.assertEqual(store.adsb_summary(), {"positions": 3, "aircraft": 2, "first_ts": NOW, "last_ts": NOW + 86400 * 3})
        track = store.adsb_track("A1B2C3", NOW - 10, NOW + 86400 * 4)
        self.assertEqual([p["ts"] for p in track], [NOW, NOW + 86400 * 3])
        self.assertEqual(store.adsb_prune(NOW + 86400), 2)
        self.assertEqual(store.adsb_summary()["positions"], 1)
        self.assertIsNone(store.adsb_placed())
        store.adsb_place(30.37, -95.62, NOW)
        self.assertEqual(store.adsb_placed(), {"lat": 30.37, "lon": -95.62, "ts": NOW})

    def test_v22_drops_the_primary_key_and_keeps_the_rows(self):
        path = os.path.join(tempfile.mkdtemp(), "db.duckdb")
        store = Store(path)
        store.db.execute("DROP TABLE adsb_positions")
        store.db.execute("CREATE TABLE adsb_positions (hex TEXT, ts BIGINT, lat DOUBLE, lon DOUBLE, altitude DOUBLE, ground BOOLEAN, "
                         "speed DOUBLE, track DOUBLE, vrate DOUBLE, flight TEXT, squawk TEXT, category TEXT, rssi DOUBLE, PRIMARY KEY (hex, ts))")
        store.db.execute("INSERT INTO adsb_positions (hex, ts, lat, lon) VALUES ('abc', 1, 30, -95)")
        store.set_meta("schema_version", 21)
        store.close()
        store = Store(path)
        self.assertEqual(store.adsb_summary()["positions"], 1)
        self.assertFalse(store.db.execute("SELECT 1 FROM duckdb_constraints() WHERE table_name = 'adsb_positions' "
                                          "AND constraint_type = 'PRIMARY KEY'").fetchone())
        self.assertEqual(store.get_meta("schema_version"), "22")

    def test_save_in_bulk(self):
        store = db()
        rows = [{"hex": f"h{k % 50}", "ts": NOW + k, "lat": 30.0, "lon": -95.0, "ground": False, "flight": "X"} for k in range(20000)]
        self.assertEqual(store.adsb_save(rows + rows[:10]), 20000)        # the same plane and second twice: once
        self.assertEqual(store.adsb_save(rows[:100]), 0)

    def test_window_stats(self):
        store = db()
        rows = []
        for i, h in enumerate(("aaa001", "aaa002", "aaa003")):
            for t in range(0, 100, 10):      # due north of the receiver, 15, 25 and 35 km out and climbing
                rows.append({"hex": h, "ts": NOW + t, "lat": 30.0 + (i + 1.5) * 0.0899 + t * 1e-4, "lon": -95.0,
                             "altitude": 1000.0 * (i + 1) + t, "ground": False, "flight": f"T{i}"})
        rows.append({"hex": "bad001", "ts": NOW, "lat": 40.0, "lon": -95.0, "altitude": 9000.0, "ground": False})   # 1100 km: a bad decode
        store.adsb_save(rows)
        at = (30.0, -95.0)
        self.assertEqual(store.adsb_totals(NOW, NOW + 100)["aircraft"], 4)
        q = store.adsb_quantiles(at, NOW, NOW + 100, True)
        self.assertEqual(q["n"], 3)                                         # the bad decode left out
        self.assertAlmostEqual(q["max"], 36.0, delta=0.3)
        far = store.adsb_farthest(at, NOW, NOW + 100)
        self.assertEqual([f["hex"] for f in far], ["aaa003", "aaa002", "aaa001"])
        self.assertEqual((far[0]["flight"], far[0]["ts"], far[0]["altitude"]), ("T2", NOW + 90, 3090.0))
        self.assertEqual(sum(store.adsb_histogram(at, NOW, NOW + 100, False, 5).values()), 30)
        h = store.adsb_heights(at, NOW, NOW + 100, 10)
        self.assertEqual([r["low"] for r in h], [1000.0, 2000.0, 3000.0])
        cells = store.adsb_cells(NOW, NOW + 100, 1, 1)
        self.assertEqual(sorted((c["n"], c["aircraft"]) for c in cells), [(1, 1), (30, 3)])
        self.assertEqual(store.adsb_days(NOW, NOW + 100), [[time.strftime("%Y-%m-%d", time.gmtime(NOW)), 4, 31]])
        t = store.adsb_tracks(NOW, NOW + 100, limit=12)                     # 31 positions → every 3rd, plus each last
        self.assertEqual(t["step"], 3)
        a = next(x for x in t["tracks"] if x["hex"] == "aaa001")
        self.assertEqual([p[0] - NOW for p in a["pts"]], [0, 30, 60, 90])
        self.assertEqual((a["flight"], a["pts"][0][3], a["pts"][0][4]), ("T0", 1000, 0))


class Resp:
    def __init__(self, doc, status=200):
        self.doc, self.status_code, self.ok = doc, status, status < 400

    def json(self):
        return self.doc

    def raise_for_status(self):
        if not self.ok:
            raise RuntimeError(f"HTTP {self.status_code}")


class ServiceTest(unittest.TestCase):
    def test_poll_keeps_a_sample_and_the_live_picture(self):
        path = os.path.join(tempfile.mkdtemp(), "db.duckdb")
        Store(path)
        docs = {"http://r/data/aircraft.json": {"now": NOW, "aircraft": [plane(), plane(hexid="ffeedd")]},
                "http://r/data/receiver.json": {"lat": 30.37, "lon": -95.62}}
        svc = AdsbService({"adsb": {"feed_url": "http://r/data/aircraft.json", "sample_seconds": 15}}, path,
                          get=lambda url: Resp(docs[url]))
        s = Sampler(15)
        self.assertEqual(svc.poll(svc.url(), s, NOW, want_receiver=True), 2)
        self.assertEqual(svc.poll(svc.url(), s, NOW + 5), 0)          # the same positions again: nothing new
        snap = svc.snapshot()
        self.assertEqual((snap["status"]["state"], snap["status"]["aircraft"], snap["status"]["kept"]), ("reading", 2, 2))
        self.assertEqual(len(snap["live"]), 2)
        self.assertEqual(Store(path).adsb_placed()["lat"], 30.37)

    def test_waits_without_a_url_and_survives_an_unreachable_feed(self):
        path = os.path.join(tempfile.mkdtemp(), "db.duckdb")
        Store(path)
        svc = AdsbService({"adsb": {"feed_url": ""}}, path, get=lambda url: Resp({}, 503))
        stop = threading.Event()
        t = threading.Thread(target=svc.run, args=(stop,), daemon=True)
        t.start()
        stop.wait(0.2)
        self.assertEqual(svc.snapshot()["status"]["state"], "waiting")
        stop.set()
        t.join(2)
        svc.cfg["adsb"]["feed_url"] = "http://r/data/aircraft.json"
        with self.assertRaises(RuntimeError):
            svc.poll(svc.url(), Sampler(15), NOW)


class SettingsTest(unittest.TestCase):
    def test_feed_url_and_location_are_checked(self):
        bad = {"adsb": {"feed_url": "file:///etc/passwd", "location": "nowhere"}}
        errors, _ = validate(bad, from_dict({**CFG, **bad}))
        self.assertEqual(len([e for e in errors if e.startswith("adsb")]), 2)
        good = {"adsb": {"feed_url": "http://192.168.7.193:8080/data/aircraft.json", "location": "30.37, -95.62"}}
        errors, _ = validate(good, from_dict({**CFG, **good}))
        self.assertEqual([e for e in errors if e.startswith("adsb")], [])

    def test_the_environment_can_set_the_feed(self):
        self.assertEqual(from_dict(CFG)["adsb"]["feed_url"], "")
        raw = apply_env({}, {"ADSB_FEED_URL": "http://192.168.7.193:8080/data/aircraft.json"})
        self.assertEqual(from_dict({**CFG, **raw})["adsb"]["feed_url"], "http://192.168.7.193:8080/data/aircraft.json")


class ApiTest(unittest.TestCase):
    def setUp(self):
        path = os.path.join(tempfile.mkdtemp(), "db.duckdb")
        store = Store(path)
        store.adsb_save(parse({"now": NOW, "aircraft": [plane()]}))
        store.adsb_place(30.37, -95.62, NOW)
        store.set_password_hash("owner", hash_password("correct horse battery"))
        cfg = from_dict({**CFG, "database": path, "web": {"allowed_hosts": ["testserver"]},
                         "adsb": {"feed_url": "http://192.168.7.193:8080/data/aircraft.json"}})
        self.c = TestClient(create_app(cfg, FakeFlickr(), provider_factory=lambda: FakeVision("m"), scheduler=False),
                            base_url="https://testserver")

    def test_live_is_public_and_hides_the_feed_address(self):
        r = self.c.get("/api/adsb/live")
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertEqual(d["receiver"], {"lat": 30.37, "lon": -95.62, "from": "receiver"})
        self.assertEqual(d["kept"]["positions"], 1)
        self.assertNotIn("url", d["feed"])
        self.assertNotIn("192.168", r.text)

    def test_track(self):
        d = self.c.get("/api/adsb/track", params={"hex": "A1B2C3", "start": NOW - 60, "end": NOW + 60}).json()
        self.assertEqual([p["ts"] for p in d["points"]], [NOW])

    def test_import_needs_sign_in_checks_and_thins(self):
        rows = [{"hex": "ABC123", "ts": NOW + t, "lat": 30.4, "lon": -95.5, "altitude": 3000.0, "speed": 120.0,
                 "track": 45.0, "flight": "N512PB"} for t in range(0, 60, 5)]
        rows += [{"hex": "abc123", "ts": "soon", "lat": 1, "lon": 2}, {"hex": "x", "ts": NOW, "lat": 99, "lon": 0},
                 {"hex": "def456", "ts": NOW, "lat": 30.1, "lon": -95.1, "altitude": 99999, "speed": "fast"}]
        self.assertEqual(self.c.post("/api/adsb/import", json={"rows": rows}).status_code, 401)
        csrf = self.c.post("/api/auth/login", json={"username": "owner", "password": "correct horse battery"}).json()["csrf"]
        r = self.c.post("/api/adsb/import", json={"rows": rows}, headers={"X-CSRF-Token": csrf}).json()
        self.assertEqual((r["received"], r["usable"], r["kept"]), (15, 13, 5))     # 0, 15, 30, 45 s of one; the other once
        d = self.c.get("/api/adsb/track", params={"hex": "def456", "start": NOW - 1, "end": NOW + 1}).json()
        self.assertEqual((d["points"][0]["altitude"], d["points"][0]["speed"]), (None, None))
        again = self.c.post("/api/adsb/import", json={"rows": rows}, headers={"X-CSRF-Token": csrf}).json()
        self.assertEqual(again["kept"], 0)

    def test_glance_has_no_places(self):
        with self.c as c:      # the runtime started, the feed unreachable: nothing in the air
            d = c.get("/api/adsb/glance").json()
        self.assertEqual((d["airborne"], d["blips"]), (0, []))
        self.assertNotIn("lat", str(d))
        from coconut_barometer.web.api.adsb import _blip
        b = _blip({"lat": 30.0, "lon": -95.0}, {"lat": 30.0899, "lon": -95.0, "track": 90.0, "altitude": 3000.0})
        self.assertEqual((round(b[0]), round(b[1]), b[2], b[3]), (0, 10, 90.0, 3000.0))

    def test_history_and_tracks(self):
        d = self.c.get("/api/adsb/history", params={"start": NOW - 60, "end": NOW + 60, "cell": "0.25"}).json()
        self.assertEqual(d["totals"]["positions"], 1)
        self.assertEqual(d["cells"]["dlat"], 0.25)
        self.assertEqual(d["distance"]["n"], 1)
        self.assertEqual(len(d["farthest"]), 1)
        self.assertEqual(self.c.get("/api/adsb/history", params={"cell": "bogus"}).status_code, 422)
        t = self.c.get("/api/adsb/tracks", params={"start": NOW - 60, "end": NOW + 60}).json()
        self.assertEqual([x["hex"] for x in t["tracks"]], ["a1b2c3"])


if __name__ == "__main__":
    unittest.main()
