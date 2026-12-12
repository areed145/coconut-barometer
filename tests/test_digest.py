"""The home digest's archive (web/digest.py): signed in only, the days newest first, a day's digest as a tree of
allowed tags (never HTML), its charts' data and pictures, and nothing outside the archive reachable."""
import json
import os
import tempfile
import unittest
from unittest import mock

from fastapi.testclient import TestClient

from fakes import FakeFlickr, CFG
from coconut_barometer.config import from_dict
from coconut_barometer.store import Store
from coconut_barometer.web import digest
from coconut_barometer.web.app import create_app
from coconut_barometer.web.security import hash_password

PASSWORD = "correct horse battery"
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32
BODY = ('<h1>Home digest</h1><p class="lede" style="x" onclick="steal()">Quiet day. <a href="https://www.kk6gpv.net/grafana/d/home">'
        'Grafana</a> <a href="javascript:alert(1)">bad</a></p><div class="attention evil"><h2>Needs attention</h2><ul><li>Door</li>'
        '</ul></div><script>alert(1)</script><style>p{}</style><img src=x onerror=alert(1)><div data-chart="activity"></div>'
        '<div data-chart="../etc"></div><table class="t"><tr><th>Room</th><td>Kitchen</td></tr></table><iframe src="https://x"></iframe>')


def day(root, date, body=BODY, charts=None):
    d = os.path.join(root, date)
    os.makedirs(os.path.join(d, "charts"), exist_ok=True)
    charts = charts if charts is not None else {"activity": {"title": "House activity", "png": "charts/activity.png",
                                                             "data": {"x": "time", "xs": [1, 2], "panels": []}}}
    for cid in charts:
        open(os.path.join(d, "charts", f"{cid}.png"), "wb").write(PNG)
    json.dump({"date": date, "generated": f"{date}T07:05:00-06:00", "window": "w", "lede": "Quiet day.",
               "attention": ["Door"], "body": body, "charts": charts}, open(os.path.join(d, "digest.json"), "w"))


class DigestArchiveTest(unittest.TestCase):
    def setUp(self):
        path = os.path.join(tempfile.mkdtemp(), "db.duckdb")
        store = Store(path)
        store.set_password_hash("owner", hash_password(PASSWORD))
        store.close()
        self.root = tempfile.mkdtemp()
        day(self.root, "2026-12-03")
        day(self.root, "2026-12-04")
        os.makedirs(os.path.join(self.root, "not-a-day"))
        open(os.path.join(os.path.dirname(self.root), "secret.txt"), "w").write("no")
        env = mock.patch.dict(os.environ, {"DIGEST_DIR": self.root})
        env.start()
        self.addCleanup(env.stop)
        digest._cache.clear()
        cfg = from_dict({**CFG, "database": path, "web": {"allowed_hosts": ["testserver"]}})
        self.c = TestClient(create_app(cfg, FakeFlickr(), scheduler=False, background=False), base_url="https://testserver")
        self.addCleanup(self.c.close)

    def login(self):
        r = self.c.post("/api/auth/login", json={"username": "owner", "password": PASSWORD})
        self.assertEqual(r.status_code, 200, r.text)

    def test_signed_in_only(self):
        self.assertEqual(self.c.get("/api/digest/glance").json(), {"enabled": False})
        for url in ("/api/digest/runs", "/api/digest/runs/2026-12-04", "/api/digest/runs/2026-12-04/charts/activity.png"):
            self.assertEqual(self.c.get(url).status_code, 401, url)

    def test_days_newest_first(self):
        self.login()
        self.assertEqual(self.c.get("/api/digest/glance").json(), {"enabled": True, "latest": "2026-12-04", "count": 2, "weeks": 0, "weather": 0})
        runs = self.c.get("/api/digest/runs").json()["runs"]
        self.assertEqual([r["date"] for r in runs], ["2026-12-04", "2026-12-03"])
        self.assertEqual(runs[0]["attention"], ["Door"])

    def test_a_day_is_a_tree_of_allowed_tags(self):
        self.login()
        d = self.c.get("/api/digest/runs/2026-12-04").json()
        self.assertEqual((d["newer"], d["older"]), (None, "2026-12-03"))
        flat = json.dumps(d["nodes"])
        for bad in ("script", "alert", "onclick", "onerror", "style", "javascript:", "iframe", "img", "steal", "evil", "../etc"):
            self.assertNotIn(bad, flat, bad)
        lede = d["nodes"][1]
        self.assertEqual((lede["tag"], lede["attrs"]), ("p", {"class": "lede"}))
        links = [n for n in lede["children"] if isinstance(n, dict) and n["tag"] == "a"]
        self.assertEqual(links[0]["attrs"], {"href": "https://www.kk6gpv.net/grafana/d/home"})
        self.assertEqual(links[1]["attrs"], {})                                   # a javascript: link keeps only its text
        self.assertEqual(d["nodes"][2]["attrs"], {"class": "attention"})
        self.assertIn({"chart": "activity"}, d["nodes"])
        self.assertEqual(d["charts"]["activity"]["png"], "/api/digest/runs/2026-12-04/charts/activity.png")
        self.assertEqual(d["charts"]["activity"]["data"]["x"], "time")

    def test_pictures_and_nothing_else(self):
        self.login()
        r = self.c.get("/api/digest/runs/2026-12-04/charts/activity.png")
        self.assertEqual((r.status_code, r.headers["content-type"], r.content), (200, "image/png", PNG))
        for url in ("/api/digest/runs/2026-12-04/charts/missing.png", "/api/digest/runs/2026-12-04/charts/activity.txt",
                    "/api/digest/runs/2026-12-04/charts/..%2Fdigest.json", "/api/digest/runs/not-a-day",
                    "/api/digest/runs/..%2Fsecret.txt", "/api/digest/runs/2026-12-05"):
            self.assertEqual(self.c.get(url).status_code, 404, url)

    def test_off_without_digest_dir(self):
        self.login()
        with mock.patch.dict(os.environ, {"DIGEST_DIR": ""}):
            self.assertEqual(self.c.get("/api/digest/glance").json(), {"enabled": False})
            self.assertEqual(self.c.get("/api/digest/runs").json(), {"enabled": False, "runs": []})

    def test_a_rewritten_day_is_read_again(self):
        self.login()
        self.c.get("/api/digest/runs/2026-12-04")
        day(self.root, "2026-12-04", body="<p>Second run</p>", charts={})
        path = os.path.join(self.root, "2026-12-04", "digest.json")
        os.utime(path, (os.path.getmtime(path) + 5,) * 2)
        self.assertEqual(self.c.get("/api/digest/runs/2026-12-04").json()["nodes"], [{"tag": "p", "attrs": {}, "children": ["Second run"]}])


if __name__ == "__main__":
    unittest.main()

    def test_camera_pictures(self):
        """<div data-snaps> becomes a picture node with checked ids; the JPEGs are served signed in, nothing else."""
        d = os.path.join(self.root, "2026-12-04")
        os.makedirs(os.path.join(d, "snaps"))
        jpg = b"\xff\xd8\xff" + b"0" * 32
        for n in ("s1.jpg", "s1-full.jpg"):
            open(os.path.join(d, "snaps", n), "wb").write(jpg)
        rec = json.load(open(os.path.join(d, "digest.json")))
        rec["body"] = '<p>A van.</p><div data-snaps="s1 ../x s2 bad"></div>'
        rec["snaps"] = {"s1": {"label": "Front Yard · 11:31 am · vehicle", "kind": "vehicle", "time": "t",
                               "thumb": "snaps/s1.jpg", "full": "snaps/s1-full.jpg"}, "../x": {"label": "no"}}
        json.dump(rec, open(os.path.join(d, "digest.json"), "w"))
        digest._cache.clear()
        self.assertEqual(self.c.get("/api/digest/runs/2026-12-04/snaps/s1.jpg").status_code, 401)
        self.login()
        r = self.c.get("/api/digest/runs/2026-12-04").json()
        self.assertIn({"snaps": ["s1", "s2"]}, r["nodes"])                  # the page draws only ids it has
        self.assertEqual(list(r["snaps"]), ["s1"])
        self.assertEqual(r["snaps"]["s1"]["full"], "/api/digest/runs/2026-12-04/snaps/s1-full.jpg")
        got = self.c.get("/api/digest/runs/2026-12-04/snaps/s1.jpg")
        self.assertEqual((got.status_code, got.headers["content-type"], got.content), (200, "image/jpeg", jpg))
        for url in ("/api/digest/runs/2026-12-04/snaps/s2.jpg", "/api/digest/runs/2026-12-04/snaps/s1.png",
                    "/api/digest/runs/2026-12-04/snaps/..%2Fdigest.json", "/api/digest/runs/2026-12-04/snaps/x1.jpg"):
            self.assertEqual(self.c.get(url).status_code, 404, url)


class DigestDownloadTest(DigestArchiveTest):
    def test_download(self):
        """The email as one file: its pictures inlined from the day's folder, a download or a sandboxed print view."""
        d = os.path.join(self.root, "2026-12-04")
        os.makedirs(os.path.join(d, "snaps"))
        open(os.path.join(d, "snaps", "s1.jpg"), "wb").write(b"\xff\xd8\xff")
        open(os.path.join(d, "email.html"), "w").write(
            '<html><head></head><body><img src="cid:activity@digest"><img src="cid:snap-s1@digest">'
            '<img src="cid:snap-..%2Fx@digest"><img src="cid:nochart@digest"><script>alert(1)</script></body></html>')
        url = "/api/digest/runs/2026-12-04/download.html"
        self.assertEqual(self.c.get(url).status_code, 401)
        self.login()
        r = self.c.get(url)
        self.assertEqual(r.status_code, 200)
        self.assertIn('attachment; filename="home-digest-2026-12-04.html"', r.headers["content-disposition"])
        self.assertIn("data:image/png;base64,", r.text)
        self.assertIn("data:image/jpeg;base64,/9j/", r.text)
        self.assertNotIn("cid:activity", r.text)
        self.assertIn('src=""', r.text)                                      # an unknown picture is left out
        csp = r.headers["content-security-policy"]
        self.assertTrue(csp.startswith("sandbox"), csp)
        self.assertIn("script-src 'nonce-", csp)
        p = self.c.get(url + "?print=1")
        self.assertNotIn("content-disposition", p.headers)
        nonce = p.headers["content-security-policy"].split("'nonce-")[1].split("'")[0]
        self.assertIn(f'<script nonce="{nonce}">', p.text)
        self.assertIn("<title>Home digest 2026-12-04</title>", p.text)
        for bad in ("/api/digest/runs/2026-12-03/download.html", "/api/digest/runs/..%2F/download.html", "/api/digest/runs/x/download.html"):
            self.assertEqual(self.c.get(bad).status_code, 404, bad)


class DigestPdfTest(DigestArchiveTest):
    def test_pdf_download(self):
        """digest.pdf beside the day downloads as a file, signed in; the day says whether there is one."""
        open(os.path.join(self.root, "2026-12-04", "digest.pdf"), "wb").write(b"%PDF-1.7 test")
        url = "/api/digest/runs/2026-12-04/download.pdf"
        self.assertEqual(self.c.get(url).status_code, 401)
        self.login()
        r = self.c.get(url)
        self.assertEqual((r.status_code, r.headers["content-type"], r.content), (200, "application/pdf", b"%PDF-1.7 test"))
        self.assertIn('home-digest-2026-12-04.pdf', r.headers["content-disposition"])
        self.assertTrue(self.c.get("/api/digest/runs/2026-12-04").json()["pdf"])
        self.assertFalse(self.c.get("/api/digest/runs/2026-12-03").json()["pdf"])
        self.assertEqual(self.c.get("/api/digest/runs/2026-12-03/download.pdf").status_code, 404)


class DigestWeeklyTest(DigestArchiveTest):
    def test_weekly(self):
        """The weekly digests (DIGEST_DIR/weekly/<Sunday>/) through the same routes under /api/digest/weeks/; the days'
        list never shows the weekly folder, and an unknown kind is a 404."""
        weekly = os.path.join(self.root, "weekly")
        day(weekly, "2026-11-22")
        day(weekly, "2026-11-29")
        rec = json.load(open(os.path.join(weekly, "2026-11-29", "digest.json")))
        rec["week_end"] = "2026-12-05"
        json.dump(rec, open(os.path.join(weekly, "2026-11-29", "digest.json"), "w"))
        open(os.path.join(weekly, "2026-11-29", "digest.pdf"), "wb").write(b"%PDF-1.7 week")
        open(os.path.join(weekly, "2026-11-29", "email.html"), "w").write('<html><head></head><body><img src="cid:activity@digest"></body></html>')
        for url in ("/api/digest/weeks", "/api/digest/weeks/2026-11-29", "/api/digest/weeks/2026-11-29/download.pdf"):
            self.assertEqual(self.c.get(url).status_code, 401, url)
        self.login()
        self.assertEqual(self.c.get("/api/digest/glance").json()["weeks"], 2)
        self.assertEqual([r["date"] for r in self.c.get("/api/digest/runs").json()["runs"]], ["2026-12-04", "2026-12-03"])
        weeks = self.c.get("/api/digest/weeks").json()["runs"]
        self.assertEqual([(r["date"], r["week_end"]) for r in weeks], [("2026-11-29", "2026-12-05"), ("2026-11-22", "")])
        w = self.c.get("/api/digest/weeks/2026-11-29").json()
        self.assertEqual((w["kind"], w["week_end"], w["older"], w["newer"], w["pdf"]), ("weeks", "2026-12-05", "2026-11-22", None, True))
        self.assertEqual(w["charts"]["activity"]["png"], "/api/digest/weeks/2026-11-29/charts/activity.png")
        self.assertNotIn("script", json.dumps(w["nodes"]))
        self.assertEqual(self.c.get(w["charts"]["activity"]["png"]).content, PNG)
        r = self.c.get("/api/digest/weeks/2026-11-29/download.pdf")
        self.assertEqual((r.status_code, r.content), (200, b"%PDF-1.7 week"))
        self.assertIn("weekly-home-digest-2026-11-29.pdf", r.headers["content-disposition"])
        h = self.c.get("/api/digest/weeks/2026-11-29/download.html")
        self.assertIn("data:image/png;base64,", h.text)
        self.assertIn('filename="weekly-home-digest-2026-11-29.html"', h.headers["content-disposition"])
        for bad in ("/api/digest/weeks/2026-12-04", "/api/digest/weeks/2026-11-22/download.pdf", "/api/digest/months",
                    "/api/digest/other/2026-12-04", "/api/digest/weekly/2026-11-29", "/api/digest/runs/weekly"):
            self.assertEqual(self.c.get(bad).status_code, 404, bad)


class DigestWeatherTest(DigestArchiveTest):
    def test_weather(self):
        """The evening weather reports (DIGEST_DIR/weather/<day>/) under /api/digest/weather/: the number tiles (stats) survive
        as allowed classes, the rose is a chart like any other, and the full page (report.html) is what downloads,
        before the email beside it."""
        wx = os.path.join(self.root, "weather")
        body = ('<h1>Weather report</h1><div class="stats"><div class="stat"><div class="stat-k">Rain</div>'
                '<div class="stat-v">0.37 in</div><div class="stat-n">dry</div></div></div><div data-chart="rose"></div>')
        day(wx, "2026-12-10", body=body, charts={"rose": {"title": "Wind rose", "png": "charts/rose.png",
                                                          "data": {"x": "rose", "petals": [], "buckets": [], "calm": 0}}})
        open(os.path.join(wx, "2026-12-10", "email.html"), "w").write("<html><body>the short email</body></html>")
        open(os.path.join(wx, "2026-12-10", "report.html"), "w").write(
            '<html><head></head><body>the full page<img src="cid:rose@digest"></body></html>')
        self.assertEqual(self.c.get("/api/digest/weather").status_code, 401)
        self.login()
        self.assertEqual(self.c.get("/api/digest/glance").json()["weather"], 1)
        self.assertEqual([r["date"] for r in self.c.get("/api/digest/runs").json()["runs"]], ["2026-12-04", "2026-12-03"])
        w = self.c.get("/api/digest/weather/2026-12-10").json()
        self.assertEqual((w["kind"], w["title"]), ("weather", "Weather report"))
        tiles = json.dumps(w["nodes"])
        for cls in ('"stats"', '"stat"', '"stat-k"', '"stat-v"', '"stat-n"'):
            self.assertIn(cls, tiles)
        self.assertIn({"chart": "rose"}, w["nodes"])
        self.assertEqual(w["charts"]["rose"]["data"]["x"], "rose")
        h = self.c.get("/api/digest/weather/2026-12-10/download.html")
        self.assertIn("the full page", h.text)
        self.assertIn("data:image/png;base64,", h.text)
        self.assertIn('filename="weather-report-2026-12-10.html"', h.headers["content-disposition"])
        self.assertIn("font-src data:", h.headers["content-security-policy"])
        p = self.c.get("/api/digest/weather/2026-12-10/download.html?print=1")
        self.assertIn("<title>Weather report 2026-12-10</title>", p.text)
        self.assertEqual(self.c.get("/api/digest/weather/2026-12-09").status_code, 404)
