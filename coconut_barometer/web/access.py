"""Signing in through Cloudflare Access, and no sign-in at all from the home network.

Cloudflare Access (ACCESS_TEAM_DOMAIN, ACCESS_AUD): an Access app guards one path on this site, /auth/access. Getting
there means passing Access's login (an email code, say); Access then sends the request on with a signed token,
Cf-Access-Jwt-Assertion. This app checks the token's signature against the team's published keys, its audience (the
app's tag) and issuer, and starts its ordinary session for the site's user (SITE_USER, or the only user there is).
Everything else on the site is unchanged: public pages stay public, private APIs still need that session. With Access
on, the password form is off unless PASSWORD_LOGIN=1.

Home network (TRUSTED_NETWORKS, e.g. "192.168.4.0/22,100.64.0.0/10"): a browser there is signed in without a
password. It's decided by the address the request came from, and never for a request that came through Cloudflare
(its Cf-Ray / Cf-Connecting-IP headers), since the tunnel itself runs on the home network. That only holds if the
address can't be forged: web.trusted_proxies must name the tunnel's own address (TRUSTED_PROXIES, e.g. the Docker
network 172.16.0.0/12), never "*", so uvicorn takes the client from X-Forwarded-For only when the tunnel sent it, and
then the rightmost address, the one Cloudflare saw.
"""
from __future__ import annotations

import base64
import hashlib
import ipaddress
import json
import os
import secrets
import threading
import time

import requests
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa

TOKEN_HEADER = "Cf-Access-Jwt-Assertion"
TOKEN_COOKIE = "CF_Authorization"
CLOUDFLARE_HEADERS = ("cf-ray", "cf-connecting-ip", "cf-access-jwt-assertion")
LEEWAY = 60                       # seconds of clock difference allowed on exp / nbf
KEYS_TTL = 3600

_keys: dict[str, rsa.RSAPublicKey] = {}
_keys_at = 0.0
_lock = threading.Lock()


class AccessError(Exception):
    pass


def team_domain() -> str:
    d = os.environ.get("ACCESS_TEAM_DOMAIN", "").strip().lower()
    return d.removeprefix("https://").rstrip("/")


def audience() -> str:
    return os.environ.get("ACCESS_AUD", "").strip()


def enabled() -> bool:
    return bool(team_domain() and audience())


def password_login() -> bool:
    """The username/password form: on unless Access is on (then only with PASSWORD_LOGIN=1)."""
    return not enabled() or os.environ.get("PASSWORD_LOGIN", "").strip() == "1"


def _b64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _int(s: str) -> int:
    return int.from_bytes(_b64(s), "big")


def _fetch_keys() -> dict[str, rsa.RSAPublicKey]:
    r = requests.get(f"https://{team_domain()}/cdn-cgi/access/certs", timeout=10)
    r.raise_for_status()
    out = {}
    for k in r.json().get("keys", []):
        if k.get("kty") == "RSA" and k.get("kid"):
            out[k["kid"]] = rsa.RSAPublicNumbers(_int(k["e"]), _int(k["n"])).public_key()
    return out


def _key(kid: str) -> rsa.RSAPublicKey:
    """The team's key with this id: cached for an hour, fetched again for an id not seen yet (Access rotates keys)."""
    global _keys, _keys_at
    with _lock:
        if kid not in _keys or time.time() - _keys_at > KEYS_TTL:
            try:
                _keys, _keys_at = _fetch_keys(), time.time()
            except Exception as e:
                if kid not in _keys:
                    raise AccessError(f"couldn't fetch Access's keys: {e}") from None
        if kid not in _keys:
            raise AccessError("token signed with an unknown key")
        return _keys[kid]


def verify(token: str, now: float | None = None) -> dict:
    """The token's claims, if Access signed it for this app and it's current; AccessError otherwise."""
    if not enabled():
        raise AccessError("Access isn't set up here")
    try:
        head_b64, body_b64, sig_b64 = token.split(".")
        head, claims = json.loads(_b64(head_b64)), json.loads(_b64(body_b64))
        sig = _b64(sig_b64)
    except Exception:
        raise AccessError("not a token") from None
    if head.get("alg") != "RS256":
        raise AccessError("unexpected signing algorithm")
    try:
        _key(str(head.get("kid", ""))).verify(sig, f"{head_b64}.{body_b64}".encode(), padding.PKCS1v15(), hashes.SHA256())
    except InvalidSignature:
        raise AccessError("bad signature") from None
    now = time.time() if now is None else now
    aud = claims.get("aud")
    if audience() not in (aud if isinstance(aud, list) else [aud]):
        raise AccessError("token is for another app")
    if claims.get("iss") != f"https://{team_domain()}":
        raise AccessError("token is from another team")
    if not isinstance(claims.get("exp"), (int, float)) or claims["exp"] < now - LEEWAY:
        raise AccessError("token has expired")
    if isinstance(claims.get("nbf"), (int, float)) and claims["nbf"] > now + LEEWAY:
        raise AccessError("token isn't valid yet")
    return claims


def token_from(request) -> str | None:
    return request.headers.get(TOKEN_HEADER) or request.cookies.get(TOKEN_COOKIE)


def _networks() -> list:
    out = []
    for part in os.environ.get("TRUSTED_NETWORKS", "").split(","):
        if part.strip():
            try:
                out.append(ipaddress.ip_network(part.strip(), strict=False))
            except ValueError:
                pass
    return out


def from_home(request) -> bool:
    """A request straight from the home network (TRUSTED_NETWORKS), not through Cloudflare."""
    nets = _networks()
    if not nets or not request.client:
        return False
    if any(h in request.headers for h in CLOUDFLARE_HEADERS):
        return False
    try:
        ip = ipaddress.ip_address(request.client.host)
    except ValueError:
        return False
    return any(ip in n for n in nets)


def site_user(db) -> str | None:
    """Who Access and the home network sign in as: SITE_USER if it exists, else the only user."""
    names = db.usernames()
    want = os.environ.get("SITE_USER", "").strip()
    if want:
        return want if want in names else None
    return names[0] if len(names) == 1 else None


# The home network's session: one per process, found by a random token that's never sent anywhere (so no cookie can
# name it), for the browsers on the LAN that reach the site over plain http, where a Secure cookie isn't kept.
_HOME_TOKEN_HASH = hashlib.sha256(secrets.token_urlsafe(32).encode()).hexdigest()


def home_session(db, rt) -> dict | None:
    """The session for requests from the home network: started the first time, kept for the site's session length."""
    user = site_user(db)
    if not user:
        return None
    sess = db.session(_HOME_TOKEN_HASH)
    if not sess or sess["username"] != user:
        days = rt.cfg["web"]["session_days"]
        db.create_session(_HOME_TOKEN_HASH, user, secrets.token_urlsafe(32), int(time.time()) + days * 86400,
                          "home network", "")
        sess = db.session(_HOME_TOKEN_HASH)
    return sess
