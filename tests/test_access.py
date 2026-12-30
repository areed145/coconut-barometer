"""Signing in through Cloudflare Access, and from the home network (web/access.py, web/api/auth.py)."""
import base64
import json
import os
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from coconut_barometer.web import access

AUD, TEAM = "aud-tag", "team.cloudflareaccess.com"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def token(key=KEY, kid="k1", **claims) -> str:
    body = {"aud": [AUD], "iss": f"https://{TEAM}", "email": "owner@example.com", "exp": time.time() + 600, **claims}
    head = b64(json.dumps({"alg": "RS256", "kid": kid}).encode()) + "." + b64(json.dumps(body).encode())
    return head + "." + b64(key.sign(head.encode(), padding.PKCS1v15(), hashes.SHA256()))


class Base(unittest.TestCase):
    def setUp(self):
        env = mock.patch.dict(os.environ, {"ACCESS_TEAM_DOMAIN": TEAM, "ACCESS_AUD": AUD,
                                           "TRUSTED_NETWORKS": "192.168.4.0/22, 100.64.0.0/10"})
        env.start()
        self.addCleanup(env.stop)
        keys = mock.patch.object(access, "_fetch_keys", return_value={"k1": KEY.public_key()})
        keys.start()
        self.addCleanup(keys.stop)
        access._keys.clear()


class VerifyTest(Base):
    def test_good(self):
        self.assertEqual(access.verify(token())["email"], "owner@example.com")

    def test_refused(self):
        for bad in (token(aud=["another-app"]), token(iss="https://other.cloudflareaccess.com"),
                    token(exp=time.time() - 3600), token(nbf=time.time() + 3600), token(key=OTHER),
                    token(kid="unknown"), "not.a.token", "x"):
            with self.subTest(bad=bad[:40]), self.assertRaises(access.AccessError):
                access.verify(bad)

    def test_none_algorithm(self):
        head = b64(json.dumps({"alg": "none", "kid": "k1"}).encode()) + "." + b64(json.dumps({"aud": AUD}).encode())
        with self.assertRaises(access.AccessError):
            access.verify(head + ".")

    def test_off_without_settings(self):
        with mock.patch.dict(os.environ, {"ACCESS_AUD": ""}):
            self.assertFalse(access.enabled())
            self.assertTrue(access.password_login())
            with self.assertRaises(access.AccessError):
                access.verify(token())


class HomeTest(Base):
    def req(self, host, **headers):
        return SimpleNamespace(client=SimpleNamespace(host=host), headers={k.lower(): v for k, v in headers.items()})

    def test_home_network(self):
        self.assertTrue(access.from_home(self.req("192.168.4.50")))
        self.assertTrue(access.from_home(self.req("100.101.102.103")))           # Tailscale

    def test_not_home(self):
        self.assertFalse(access.from_home(self.req("203.0.113.9")))
        self.assertFalse(access.from_home(self.req("172.18.0.3")))               # the tunnel's own container
        self.assertFalse(access.from_home(self.req("192.168.4.50", **{"cf-ray": "abc"})))   # came through Cloudflare
        self.assertFalse(access.from_home(self.req("192.168.4.50", **{"cf-connecting-ip": "203.0.113.9"})))
        self.assertFalse(access.from_home(self.req("testclient")))
        with mock.patch.dict(os.environ, {"TRUSTED_NETWORKS": ""}):
            self.assertFalse(access.from_home(self.req("192.168.4.50")))


class AppTest(Base):
    def setUp(self):
        super().setUp()
        from fastapi.testclient import TestClient
        from fakes import FakeFlickr, CFG
        from coconut_barometer.config import from_dict
        from coconut_barometer.store import Store
        from coconut_barometer.web.app import create_app
        from coconut_barometer.web.security import hash_password
        path = os.path.join(tempfile.mkdtemp(), "db.duckdb")
        store = Store(path)
        store.set_password_hash("owner", hash_password("correct horse battery"))
        store.close()
        cfg = from_dict({**CFG, "database": path, "web": {"allowed_hosts": ["testserver"]}})
        self.c = TestClient(create_app(cfg, FakeFlickr(), scheduler=False, background=False), base_url="https://testserver")

    def test_methods_and_no_password(self):
        self.assertEqual(self.c.get("/api/auth/methods").json(), {"access": True, "password": False})
        r = self.c.post("/api/auth/login", json={"username": "owner", "password": "correct horse battery"})
        self.assertEqual(r.status_code, 403)
        with mock.patch.dict(os.environ, {"PASSWORD_LOGIN": "1"}):
            r = self.c.post("/api/auth/login", json={"username": "owner", "password": "correct horse battery"})
            self.assertEqual(r.status_code, 200)

    def test_access_starts_a_session(self):
        self.assertEqual(self.c.get("/api/auth/session").status_code, 401)
        r = self.c.get("/auth/access?next=%23%2Fdigest", headers={access.TOKEN_HEADER: token()}, follow_redirects=False)
        self.assertEqual((r.status_code, r.headers["location"]), (303, "/#/digest"))
        s = self.c.get("/api/auth/session")
        self.assertEqual((s.status_code, s.json()["username"]), (200, "owner"))

    def test_places(self):
        self.assertEqual(self.c.get("/api/auth/places").status_code, 401)            # signed in only
        with mock.patch.object(access, "from_home", return_value=True), \
                mock.patch.dict(os.environ, {"GRAFANA_PUBLIC_URL": "https://trends.example.net/",
                                             "PLACES": "Trends=https://trends.example.net, Bad=http://x, Entities=https://e.example.net",
                                             "NAV_PLACES": "entities"}):
            self.assertEqual(self.c.get("/api/auth/places").json(), [
                {"name": "Trends", "url": "https://trends.example.net", "nav": False, "grafana": True},
                {"name": "Entities", "url": "https://e.example.net", "nav": True, "grafana": False}])

    def test_the_session_says_which_commit_runs(self):
        login = {"username": "owner", "password": "correct horse battery"}
        with mock.patch.dict(os.environ, {"RENDER_GIT_COMMIT": "", "PASSWORD_LOGIN": "1"}):
            self.assertNotIn("commit", self.c.post("/api/auth/login", json=login).json())
        with mock.patch.dict(os.environ, {"RENDER_GIT_COMMIT": "0123abc", "PASSWORD_LOGIN": "1"}):
            self.assertEqual(self.c.post("/api/auth/login", json=login).json()["commit"], "0123abc")
            self.assertEqual(self.c.get("/api/auth/session").json()["commit"], "0123abc")

    def test_switcher(self):
        self.assertEqual(self.c.get("/api/auth/switcher").status_code, 401)       # signed in only
        with mock.patch.object(access, "from_home", return_value=True), tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "switcher.js")
            for env in ({}, {"SWITCHER_FILE": path}):                                  # not set, or not there yet
                with mock.patch.dict(os.environ, env):
                    r = self.c.get("/api/auth/switcher")
                    self.assertEqual((r.status_code, r.content), (200, b""))
            with open(path, "w") as f:
                f.write("window.KKSwitcher = {};")
            with mock.patch.dict(os.environ, {"SWITCHER_FILE": path}):
                r = self.c.get("/api/auth/switcher")
            self.assertEqual((r.text, r.headers["content-type"].split(";")[0]), ("window.KKSwitcher = {};", "text/javascript"))
            self.assertIn("no-store", r.headers["cache-control"])

    def test_access_refuses(self):
        self.assertEqual(self.c.get("/auth/access").status_code, 403)                      # no token
        self.assertEqual(self.c.get("/auth/access", headers={access.TOKEN_HEADER: token(aud=["x"])}).status_code, 403)
        self.assertEqual(self.c.get("/api/auth/session").status_code, 401)

    def test_access_only_returns_into_the_site(self):
        r = self.c.get("/auth/access?next=https://evil.example/", headers={access.TOKEN_HEADER: token()}, follow_redirects=False)
        self.assertEqual(r.headers["location"], "/#/")

    def test_home_network_signs_in_without_a_password(self):
        with mock.patch.object(access, "from_home", return_value=True):
            s = self.c.get("/api/auth/session")
            self.assertEqual((s.status_code, s.json()["username"], s.json()["home"]), (200, "owner", True))
            self.assertNotIn("set-cookie", s.headers)                                    # works over plain http too
            csrf = s.json()["csrf"]
            self.assertEqual(self.c.get("/api/auth/session").json()["csrf"], csrf)      # the same session each time
            self.assertEqual(self.c.post("/api/auth/logout").status_code, 403)          # still needs the CSRF token
            self.assertEqual(self.c.post("/api/auth/logout", headers={"X-CSRF-Token": csrf}).status_code, 200)
        self.assertEqual(self.c.get("/api/auth/session").status_code, 401)              # not from home: signed out

if __name__ == "__main__":
    unittest.main()
