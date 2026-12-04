"""Grafana behind this site's login, at /grafana/.

Set GRAFANA_URL (e.g. http://192.168.4.23:3000) and this app passes /grafana/... to that server for anyone
signed in here, naming them in X-WEBAUTH-USER. Grafana runs in auth-proxy mode and trusts that header only
from this server's address, so the site's login is Grafana's login. Signed-out visitors are sent to the
login page (pages) or get a 401 (anything else). Without GRAFANA_URL, /grafana/ is a 404 and the Home card
doesn't show.

Grafana's own settings (homelab repo, grafana/grafana.ini.snippet):
    [server]      root_url = https://<this site>/grafana/   serve_from_sub_path = true
    [auth.proxy]  enabled = true   header_name = X-WEBAUTH-USER   whitelist = <this server's address>
    [live]        max_connections = 0      (no WebSocket through here; panels refresh over HTTP)

Requests carry the browser's Host (Grafana's CSRF check compares it with Origin) and never this site's
session cookie. Cross-site requests can't use the session at all: its cookie is SameSite=Strict.
"""
from __future__ import annotations

import os
from urllib.parse import quote

import httpx2 as httpx   # httpx2 ships with the app (via anthropic); plain httpx is only a dev dependency
from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response, StreamingResponse
from starlette.background import BackgroundTask

from .deps import client_ip, viewer
from .security import COOKIE

USER_HEADER = "X-WEBAUTH-USER"
THEME = b'<link rel="stylesheet" href="/static/css/grafana-theme.css">'   # the site's look (static/css/grafana-theme.css)
# Not passed on, either way: per-connection headers, plus the ones this proxy sets itself.
HOP = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailer", "trailers",
       "transfer-encoding", "upgrade", "content-length", "content-encoding"}
METHODS = ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]

router = APIRouter(include_in_schema=False)
_client: httpx.AsyncClient | None = None


def base_url() -> str:
    return os.environ.get("GRAFANA_URL", "").strip().rstrip("/")


def _http() -> httpx.AsyncClient:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(timeout=httpx.Timeout(120, connect=5), follow_redirects=False)
    return _client


def _raw(value: str) -> bytes:
    try:
        return value.encode("latin-1")
    except UnicodeEncodeError:        # one this proxy added (a username outside Latin-1)
        return value.encode("utf-8")


def forward_headers(request: Request, username: str) -> dict[str, str]:
    """The browser's headers for Grafana: minus hop-by-hop ones, any X-WEBAUTH-* it sent (only this server
    says who you are), and this site's session cookie; plus who's signed in and where the request came from."""
    out = {k: v for k, v in request.headers.items()
           if k.lower() not in HOP and not k.lower().startswith("x-webauth-") and k.lower() not in ("cookie", "accept-encoding")}
    cookies = "; ".join(f"{k}={v}" for k, v in request.cookies.items() if k != COOKIE)
    if cookies:
        out["cookie"] = cookies
    out.update({USER_HEADER: username, "accept-encoding": "identity",   # this app compresses what goes out
                "x-forwarded-for": client_ip(request), "x-forwarded-proto": request.url.scheme,
                "x-forwarded-host": request.headers.get("host", "")})
    return out


@router.get("/api/grafana/glance")
async def glance(request: Request, sess=Depends(viewer)):
    """For the Home card and the Grafana page's picker: whether Grafana is set up here, and its dashboards (Home first,
    then by folder and title). Ones tagged "retired" are kept in Grafana but left out here, and so are "detail" pages
    (one device's data, say), which are opened from links on other dashboards, not picked from a list."""
    if not sess or not base_url():
        return JSONResponse({"enabled": False})
    try:
        r = await _http().get(base_url() + "/grafana/api/search", params={"type": "dash-db", "limit": 500},
                              headers={USER_HEADER: sess["username"]}, timeout=10)
        r.raise_for_status()
        items = [{"uid": d["uid"], "title": d.get("title") or d["uid"], "folder": d.get("folderTitle") or ""}
                 for d in r.json() if d.get("uid") and not {"retired", "detail"} & set(d.get("tags") or [])]
        items.sort(key=lambda d: (d["uid"] != "home", d["folder"].lower(), d["title"].lower()))
        return {"enabled": True, "up": True, "dashboards": len(items), "items": items}
    except Exception:
        return {"enabled": True, "up": False, "dashboards": None, "items": []}


@router.api_route("/grafana", methods=METHODS)
@router.api_route("/grafana/{path:path}", methods=METHODS)
async def proxy(request: Request, path: str = "", sess=Depends(viewer)):
    base = base_url()
    if not base:
        return JSONResponse({"detail": "not found"}, status_code=404)
    if not sess:
        if request.method in ("GET", "HEAD") and "text/html" in request.headers.get("accept", ""):
            target = request.url.path + (f"?{request.url.query}" if request.url.query else "")
            return RedirectResponse("/#/login?next=" + quote(target, safe=""), status_code=303)
        return JSONResponse({"detail": "not logged in"}, status_code=401)
    url = f"{base}/grafana/{path}" + (f"?{request.url.query}" if request.url.query else "")
    body = request.stream() if request.method not in ("GET", "HEAD", "OPTIONS") else None
    # As bytes: Grafana sends some headers that aren't ASCII (X-Panel-Title: "NUC · Lake"), which httpx won't encode itself.
    # Starlette decoded them as Latin-1, so encoding them back gives the browser's bytes unchanged.
    headers = [(k.encode("latin-1"), _raw(v)) for k, v in forward_headers(request, sess["username"]).items()]
    upstream = _http().build_request(request.method, url, headers=headers, content=body)
    try:
        r = await _http().send(upstream, stream=True)
    except httpx.HTTPError:
        return JSONResponse({"detail": "Grafana isn't answering"}, status_code=502)
    headers = [(k.encode("latin-1"), v.encode("latin-1")) for k, v in r.headers.multi_items() if k.lower() not in HOP]
    if r.status_code == 200 and r.headers.get("content-type", "").startswith("text/html"):
        page = await r.aread()                 # Grafana's app page (small): add the site's stylesheet to it
        await r.aclose()
        response = Response(page.replace(b"</head>", THEME + b"</head>", 1), status_code=200)
        response.raw_headers = [*response.raw_headers, *headers]     # its own content-length, then Grafana's headers
        return response
    # aiter_bytes: undoes any compression Grafana adds anyway (its content-encoding isn't passed on; this app gzips)
    response = StreamingResponse(r.aiter_bytes(), status_code=r.status_code, background=BackgroundTask(r.aclose))
    response.raw_headers = headers
    return response
