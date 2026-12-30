"""Grafana from the site: the Home card, the Grafana page's list of dashboards, and /grafana/ links.

Grafana has its own address behind Cloudflare Access (GRAFANA_PUBLIC_URL, e.g. https://trends.kk6gpv.net); the site
links there rather than showing Grafana inside itself. GRAFANA_URL is where this server reads the list of dashboards
(e.g. http://192.168.4.23:3000): Grafana lets the home network look without a login, so no credentials go with it.
Old /grafana/... links (digests, bookmarks) are sent on to the same page at GRAFANA_PUBLIC_URL.
What the pages call it is its name in PLACES ("Trends=https://..."), or Grafana.
Without GRAFANA_PUBLIC_URL, the card and page don't show and /grafana/ is a 404.
"""
from __future__ import annotations

import os

import httpx2 as httpx   # httpx2 ships with the app (via anthropic); plain httpx is only a dev dependency
from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, RedirectResponse

from .deps import viewer

router = APIRouter(include_in_schema=False)
_client: httpx.AsyncClient | None = None


def base_url() -> str:
    return os.environ.get("GRAFANA_URL", "").strip().rstrip("/")


def public_url() -> str:
    return os.environ.get("GRAFANA_PUBLIC_URL", "").strip().rstrip("/")


def name() -> str:
    """What PLACES (the owner's other apps, web/api/auth.py) calls the address Grafana is at."""
    for part in os.environ.get("PLACES", "").split(","):
        label, _, url = part.partition("=")
        if label.strip() and public_url() and url.strip().rstrip("/") == public_url():
            return label.strip()
    return "Grafana"


def _http() -> httpx.AsyncClient:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(timeout=httpx.Timeout(10, connect=5), follow_redirects=False)
    return _client


@router.get("/api/grafana/glance")
async def glance(sess=Depends(viewer)):
    """For the Home card and the Grafana page: whether Grafana is linked here, its address, and its dashboards (Home
    first, then by folder and title). Ones tagged "retired" are kept in Grafana but left out here, and so are "detail"
    pages (one device's data, say), which are opened from links on other dashboards, not picked from a list."""
    if not sess or not public_url():
        return JSONResponse({"enabled": False})
    out = {"enabled": True, "name": name(), "url": public_url(), "up": None, "dashboards": None, "items": []}
    if not base_url():
        return out                       # linked, but the list isn't read here
    try:
        r = await _http().get(base_url() + "/api/search", params={"type": "dash-db", "limit": 500})
        r.raise_for_status()
        items = [{"uid": d["uid"], "title": d.get("title") or d["uid"], "folder": d.get("folderTitle") or ""}
                 for d in r.json() if d.get("uid") and not {"retired", "detail"} & set(d.get("tags") or [])]
        items.sort(key=lambda d: (d["uid"] != "home", d["folder"].lower(), d["title"].lower()))
        return {**out, "up": True, "dashboards": len(items), "items": items}
    except Exception:
        return {**out, "up": False}


@router.api_route("/grafana", methods=["GET", "HEAD"])
@router.api_route("/grafana/{path:path}", methods=["GET", "HEAD"])
def moved(request: Request, path: str = ""):
    """Grafana used to be served here; its pages are now at GRAFANA_PUBLIC_URL (Access asks who you are there)."""
    if not public_url():
        return JSONResponse({"detail": "not found"}, status_code=404)
    return RedirectResponse(f"{public_url()}/{path}" + (f"?{request.url.query}" if request.url.query else ""), status_code=301)
