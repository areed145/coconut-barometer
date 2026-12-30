"""Grafana from the site (web/grafana.py): the glance, and old /grafana/ links sent on to Grafana's own address."""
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
from coconut_barometer.web.security import hash_password

PASSWORD = "correct horse battery"


class GrafanaTest(unittest.TestCase):
    def setUp(self):
        path = os.path.join(tempfile.mkdtemp(), "db.duckdb")
        store = Store(path)
        store.set_password_hash("owner", hash_password(PASSWORD))
        store.close()
        self.seen = []

        def fake_grafana(req: httpx.Request) -> httpx.Response:
            self.seen.append(req)
            if req.url.path == "/api/search":
                return httpx.Response(200, json=[{"uid": "topology", "title": "Topology", "folderTitle": "Homelab"},
                                                 {"uid": "home", "title": "Home", "folderTitle": "Homelab"},
                                                 {"uid": "energy", "title": "Retired · Energy", "tags": ["retired"]},
                                                 {"uid": "device", "title": "Device", "tags": ["detail"]}])
            return httpx.Response(404)

        env = mock.patch.dict(os.environ, {"GRAFANA_URL": "http://grafana.test:3000/",
                                           "GRAFANA_PUBLIC_URL": "https://grafana.example.net/"})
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

    def test_signed_out_sees_nothing(self):
        self.assertEqual(self.c.get("/api/grafana/glance").json(), {"enabled": False})
        self.assertEqual(self.seen, [])

    def test_glance(self):
        self.login()
        self.assertEqual(self.c.get("/api/grafana/glance").json(), {
            "enabled": True, "name": "Grafana", "url": "https://grafana.example.net", "up": True, "dashboards": 2, "items": [
                {"uid": "home", "title": "Home", "folder": "Homelab"}, {"uid": "topology", "title": "Topology", "folder": "Homelab"}]})
        self.assertNotIn("x-webauth-user", self.seen[-1].headers)      # no credentials: Grafana lets the LAN look

    def test_named_as_in_places(self):
        self.login()
        with mock.patch.dict(os.environ, {"PLACES": "Entity=https://e.example.net, Trends=https://grafana.example.net/"}):
            self.assertEqual(self.c.get("/api/grafana/glance").json()["name"], "Trends")

    def test_old_links_go_to_grafanas_own_address(self):
        r = self.c.get("/grafana/d/home?orgId=1", follow_redirects=False)
        self.assertEqual((r.status_code, r.headers["location"]), (301, "https://grafana.example.net/d/home?orgId=1"))
        self.assertEqual(self.c.post("/grafana/api/ds/query", json={}).status_code, 405)

    def test_off_without_a_public_url(self):
        self.login()
        with mock.patch.dict(os.environ, {"GRAFANA_PUBLIC_URL": ""}):
            self.assertEqual(self.c.get("/grafana/").status_code, 404)
            self.assertEqual(self.c.get("/api/grafana/glance").json(), {"enabled": False})


if __name__ == "__main__":
    unittest.main()
