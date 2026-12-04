"""/grafana/: Grafana behind the site's login (web/grafana.py), against a fake Grafana."""
import json
import os
import tempfile
import unittest
from unittest import mock

import httpx2 as httpx   # httpx2 ships with the app (via anthropic); plain httpx is only a dev dependency
from fastapi.testclient import TestClient

from fakes import FakeFlickr, CFG
from coconut_barometer.config import from_dict
from coconut_barometer.store import Store
from coconut_barometer.web import grafana
from coconut_barometer.web.app import create_app
from coconut_barometer.web.security import COOKIE, hash_password

PASSWORD = "correct horse battery"


class GrafanaProxyTest(unittest.TestCase):
    def setUp(self):
        path = os.path.join(tempfile.mkdtemp(), "db.duckdb")
        store = Store(path)
        store.set_password_hash("owner", hash_password(PASSWORD))
        store.close()
        self.seen = []

        def fake_grafana(req: httpx.Request) -> httpx.Response:
            self.seen.append(req)
            if req.url.path == "/grafana/api/search":
                return httpx.Response(200, json=[{"uid": "topology", "title": "Topology", "folderTitle": "Homelab"},
                                                 {"uid": "home", "title": "Home", "folderTitle": "Homelab"},
                                                 {"uid": "energy", "title": "Retired · Energy", "tags": ["retired"]},
                                                 {"uid": "device", "title": "Device", "tags": ["detail"]}])
            return httpx.Response(200, headers=[("content-type", "text/html"), ("set-cookie", "grafana_session=a; Path=/grafana"),
                                                ("set-cookie", "grafana_session_expiry=1; Path=/grafana")],
                                  text="<html><head><title>Grafana</title></head>grafana " + req.url.path + "</html>")

        env = mock.patch.dict(os.environ, {"GRAFANA_URL": "http://grafana.test:3000/"})
        env.start()
        self.addCleanup(env.stop)
        client = mock.patch.object(grafana, "_client", httpx.AsyncClient(transport=httpx.MockTransport(fake_grafana)))
        client.start()
        self.addCleanup(client.stop)
        cfg = from_dict({**CFG, "database": path, "web": {"allowed_hosts": ["testserver"]}})
        self.c = TestClient(create_app(cfg, FakeFlickr(), scheduler=False, background=False), base_url="https://testserver")

    def login(self):
        r = self.c.post("/api/auth/login", json={"username": "owner", "password": PASSWORD})
        self.assertEqual(r.status_code, 200)
        return r.json()["csrf"]

    def test_signed_out_goes_to_login(self):
        r = self.c.get("/grafana/d/home?orgId=1", headers={"accept": "text/html"}, follow_redirects=False)
        self.assertEqual((r.status_code, r.headers["location"]), (303, "/#/login?next=%2Fgrafana%2Fd%2Fhome%3ForgId%3D1"))
        self.assertEqual(self.c.post("/grafana/api/ds/query", json={}).status_code, 401)
        self.assertEqual(self.c.get("/api/grafana/glance").json(), {"enabled": False})
        self.assertEqual(self.seen, [])                                       # nothing reached Grafana

    def test_signed_in_is_passed_on_as_the_user(self):
        self.login()
        r = self.c.get("/grafana/d/home?orgId=1", headers={"X-WEBAUTH-USER": "admin", "X-WEBAUTH-ROLE": "Admin"},
                       cookies={"grafana_session": "x"})
        self.assertEqual(r.status_code, 200)
        self.assertIn("grafana /grafana/d/home", r.text)
        sent = self.seen[-1]
        self.assertEqual(str(sent.url), "http://grafana.test:3000/grafana/d/home?orgId=1")
        self.assertEqual(sent.headers["x-webauth-user"], "owner")             # not the one the browser sent
        self.assertNotIn("x-webauth-role", sent.headers)
        self.assertEqual(sent.headers["host"], "testserver")                  # Grafana's CSRF check compares Host and Origin
        self.assertEqual(sent.headers["x-forwarded-proto"], "https")
        self.assertIn("grafana_session=x", sent.headers["cookie"])
        self.assertNotIn(COOKIE, sent.headers["cookie"])                     # the site's session stays here
        self.assertEqual(len(r.headers.get_list("set-cookie")), 2)            # both of Grafana's cookies come back
        self.assertNotIn("content-security-policy", r.headers)                # Grafana's pages need their inline scripts
        self.assertEqual(r.headers["x-frame-options"], "SAMEORIGIN")          # framed on the site's Grafana page only
        self.assertIn('<link rel="stylesheet" href="/static/css/grafana-theme.css"></head>', r.text)   # the site's look
        self.assertEqual(r.headers["x-content-type-options"], "nosniff")

    def test_posts_need_no_site_csrf_token(self):
        self.login()                       # Grafana's own requests can't send it; SameSite=Strict covers cross-site
        r = self.c.post("/grafana/api/ds/query", json={"queries": []})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(json.loads(self.seen[-1].content), {"queries": []})

    def test_headers_that_arent_ascii_pass_through(self):
        self.login()                       # Grafana names the panel in a header: "NUC · Lake" (Nov 30: these 500'd)
        r = self.c.post("/grafana/api/ds/query", json={}, headers={"X-Panel-Title": "NUC \u00b7 Lake".encode()})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.seen[-1].headers.raw[[k.lower() for k, _ in self.seen[-1].headers.raw].index(b"x-panel-title")][1],
                         "NUC \u00b7 Lake".encode())

    def test_glance(self):
        self.login()
        self.assertEqual(self.c.get("/api/grafana/glance").json(), {"enabled": True, "up": True, "dashboards": 2, "items": [
            {"uid": "home", "title": "Home", "folder": "Homelab"}, {"uid": "topology", "title": "Topology", "folder": "Homelab"}]})   # retired and detail pages left out

    def test_off_without_grafana_url(self):
        self.login()
        with mock.patch.dict(os.environ, {"GRAFANA_URL": ""}):
            self.assertEqual(self.c.get("/grafana/").status_code, 404)
            self.assertEqual(self.c.get("/api/grafana/glance").json(), {"enabled": False})


if __name__ == "__main__":
    unittest.main()
