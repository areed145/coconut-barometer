"""The fuzer Home card's glance (web/fuzer.py), against a fake fuzer health check."""
import os
import tempfile
import unittest
from unittest import mock

import httpx2 as httpx   # httpx2 ships with the app (via anthropic); plain httpx is only a dev dependency
from fastapi.testclient import TestClient

from fakes import FakeFlickr, CFG
from coconut_barometer.config import from_dict
from coconut_barometer.store import Store
from coconut_barometer.web.app import create_app
from coconut_barometer.web.security import hash_password

PASSWORD = "correct horse battery"
REAL_CLIENT = httpx.AsyncClient


class FuzerCardTest(unittest.TestCase):
    def setUp(self):
        path = os.path.join(tempfile.mkdtemp(), "db.duckdb")
        store = Store(path)
        store.set_password_hash("owner", hash_password(PASSWORD))
        store.close()
        self.seen, self.health = [], (200, {"ok": True, "pack": "okan"})

        def fake_fuzer(req: httpx.Request) -> httpx.Response:
            self.seen.append(str(req.url))
            code, body = self.health
            return httpx.Response(code, json=body)

        transport = httpx.MockTransport(fake_fuzer)
        client = mock.patch("coconut_barometer.web.fuzer.httpx.AsyncClient",
                            lambda **kw: REAL_CLIENT(transport=transport, **kw))
        client.start()
        self.addCleanup(client.stop)
        env = mock.patch.dict(os.environ, {"FUZER_URL": "https://fuzer.example/", "FUZER_HEALTH_URL": ""})
        env.start()
        self.addCleanup(env.stop)
        cfg = from_dict({**CFG, "database": path, "web": {"allowed_hosts": ["testserver"]}})
        self.c = TestClient(create_app(cfg, FakeFlickr(), scheduler=False, background=False), base_url="https://testserver")
        self.addCleanup(self.c.close)

    def login(self):
        r = self.c.post("/api/auth/login", json={"username": "owner", "password": PASSWORD})
        self.assertEqual(r.status_code, 200, r.text)

    def test_hidden_when_signed_out(self):
        self.assertEqual(self.c.get("/api/fuzer/glance").json(), {"enabled": False})
        self.assertEqual(self.seen, [])

    def test_up(self):
        self.login()
        self.assertEqual(self.c.get("/api/fuzer/glance").json(), {"enabled": True, "url": "https://fuzer.example", "up": True})
        self.assertEqual(self.seen, ["https://fuzer.example/health"])

    def test_health_url_override(self):
        self.login()
        with mock.patch.dict(os.environ, {"FUZER_HEALTH_URL": "http://fuzer:10000/health"}):
            self.assertTrue(self.c.get("/api/fuzer/glance").json()["up"])
        self.assertEqual(self.seen, ["http://fuzer:10000/health"])

    def test_down(self):
        self.login()
        self.health = (502, {"detail": "bad gateway"})
        self.assertEqual(self.c.get("/api/fuzer/glance").json()["up"], False)
        self.health = (200, {"ok": False})
        self.assertEqual(self.c.get("/api/fuzer/glance").json()["up"], False)

    def test_off_with_empty_fuzer_url(self):
        self.login()
        with mock.patch.dict(os.environ, {"FUZER_URL": ""}):
            self.assertEqual(self.c.get("/api/fuzer/glance").json(), {"enabled": False})

    def test_default_address_without_settings(self):
        self.login()
        env = {k: v for k, v in os.environ.items() if k not in ("FUZER_URL", "FUZER_HEALTH_URL")}
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual(self.c.get("/api/fuzer/glance").json(), {"enabled": True, "url": "https://fuzer.kk6gpv.net", "up": True})
        self.assertEqual(self.seen, ["https://fuzer.kk6gpv.net/health"])


if __name__ == "__main__":
    unittest.main()
