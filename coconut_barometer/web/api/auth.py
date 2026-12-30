"""Login and logout. With the first-run setup page, the only routes that work without a session.

Three ways in (web/access.py): the password form; Cloudflare Access (/auth/access, which Access guards, starts a
session from its signed token); and the home network, which needs no sign-in (deps.session finds its session)."""
from __future__ import annotations

import os
import time
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel, Field

from .. import access
from ..deps import client_ip, runtime, session, store
from ..security import COOKIE, new_token, token_hash, verify_password
from .visitors import mark_owner

router = APIRouter(prefix="/api/auth", tags=["auth"])
access_router = APIRouter(include_in_schema=False)


class Login(BaseModel):
    username: str = Field(max_length=100)
    password: str = Field(max_length=1000)


@router.post("/login")
def login(body: Login, request: Request, response: Response, db=Depends(store), rt=Depends(runtime)):
    if not access.password_login():
        raise HTTPException(403, "password sign-in is off: sign in through Cloudflare Access")
    ip = client_ip(request)
    keys = (f"ip:{ip}", f"user:{body.username.lower()}")
    throttle = rt.login_throttle
    wait = throttle.retry_after(*keys)
    if wait:
        raise HTTPException(429, "too many failed logins; try again later", headers={"Retry-After": str(wait)})
    ok, upgraded = verify_password(db.password_hash(body.username), body.password)
    if not ok:
        throttle.failed(*keys)
        raise HTTPException(401, "wrong username or password")
    throttle.succeeded(*keys)
    if upgraded:
        db.set_password_hash(body.username, upgraded)
    return start_session(rt, db, request, response, body.username)


def start_session(rt, db, request: Request, response: Response, username: str) -> dict:
    token, csrf = new_token(), new_token()
    days = rt.cfg["web"]["session_days"]
    db.create_session(token_hash(token), username, csrf, int(time.time()) + days * 86400, client_ip(request),
                      request.headers.get("user-agent", ""))
    response.set_cookie(COOKIE, token, max_age=days * 86400, httponly=True, samesite="strict",
                        secure=rt.cfg["web"]["secure_cookies"], path="/")
    mark_owner(response, rt)
    return {"username": username, "csrf": csrf, **running()}


def running() -> dict:
    """The commit this server runs, for the menu: from the environment (RENDER_GIT_COMMIT), so not in a run by hand."""
    commit = os.environ.get("RENDER_GIT_COMMIT", "")
    return {"commit": commit} if commit else {}


@router.get("/session")
def current(request: Request, response: Response, db=Depends(store), rt=Depends(runtime)):
    """The session, or 401. From the home network (access.from_home) a missing session is started instead."""
    token = request.cookies.get(COOKIE)
    sess = db.session(token_hash(token)) if token else None
    if not sess and access.from_home(request) and (sess := access.home_session(db, rt)):
        return {"username": sess["username"], "csrf": sess["csrf"], "expires_at": sess["expires_at"], "home": True, **running()}
    if not sess:
        raise HTTPException(401, "not logged in")
    mark_owner(response, rt)            # also devices signed in before visitors were counted
    return {"username": sess["username"], "csrf": sess["csrf"], "expires_at": sess["expires_at"], **running()}


@router.get("/places")
def places(sess=Depends(session)):
    """The owner's other apps, for the menu (PLACES: "Name=https://…" pairs, comma-separated), signed in only. Those
    named in NAV_PLACES (comma-separated names) also get a tab in the top bar ("nav": true). "grafana" marks the one at
    GRAFANA_PUBLIC_URL, whatever it's called: its tab replaces the Grafana page's."""
    nav = {n.strip().lower() for n in os.environ.get("NAV_PLACES", "").split(",") if n.strip()}
    grafana = os.environ.get("GRAFANA_PUBLIC_URL", "").strip().rstrip("/")
    out = []
    for part in os.environ.get("PLACES", "").split(","):
        name, _, url = part.partition("=")
        if name.strip() and url.strip().startswith("https://"):
            out.append({"name": name.strip(), "url": url.strip(), "nav": name.strip().lower() in nav,
                        "grafana": bool(grafana) and url.strip().rstrip("/") == grafana})
    return out


@router.get("/switcher")
def switcher(sess=Depends(session)):
    """The menu of all the owner's sites, a script made elsewhere (SWITCHER_FILE), signed in only: it can hold private
    addresses. No .js in its address, so no proxy caches it by its name. It gives the page KKSwitcher.mount(element, site). Empty where there's none."""
    path = os.environ.get("SWITCHER_FILE", "")
    try:
        script = Path(path).read_bytes() if path else b""
    except OSError:
        script = b""
    return Response(script, media_type="text/javascript", headers={"Cache-Control": "private, no-store"})


@router.get("/methods")
def methods():
    """Which ways to sign in the login page offers."""
    return {"access": access.enabled(), "password": access.password_login()}


def _page(status: int, text: str) -> HTMLResponse:
    return HTMLResponse(f'<!doctype html><meta charset="utf-8"><title>Sign in</title><p>{text}</p><p><a href="/">Back to the site</a></p>',
                        status_code=status)


@access_router.get("/auth/access")
def access_login(request: Request, next: str = "", db=Depends(store), rt=Depends(runtime)):
    """Where Cloudflare Access sends you after its login (it guards this path): a session from its token, then back."""
    if not access.enabled():
        return _page(404, "Cloudflare Access isn't set up on this server.")
    token = access.token_from(request)
    if not token:
        return _page(403, "This page is reached through Cloudflare Access, which didn't send a token.")
    try:
        access.verify(token)
    except access.AccessError as e:
        return _page(403, f"Cloudflare Access's token wasn't accepted ({e}).")
    user = access.site_user(db)
    if not user:
        return _page(409, "This site has no single user to sign in as: set SITE_USER.")
    target = "/" + next if next.startswith("#/") else "/#/"            # only back into this site
    response = RedirectResponse(target, status_code=303)
    start_session(rt, db, request, response, user)
    return response


@router.post("/logout")
def logout(request: Request, response: Response, sess=Depends(session), db=Depends(store), rt=Depends(runtime)):
    if request.cookies.get(COOKIE):           # the home network's session has no cookie: there's nothing to end
        db.delete_session(token_hash(request.cookies[COOKIE]))
    response.delete_cookie(COOKIE, path="/", secure=rt.cfg["web"]["secure_cookies"], httponly=True, samesite="strict")
    return {"ok": True}
