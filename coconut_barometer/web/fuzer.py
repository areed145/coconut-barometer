"""fuzer on the Home page (signed in only): a card with fuzer's logo that opens it.

fuzer lives at https://fuzer.kk6gpv.net, so the card needs no setup. FUZER_URL overrides the address (empty hides
the card); FUZER_HEALTH_URL, if set, is where to ask whether it's up (on the Lake rack, http://fuzer:10000/health,
straight to the container beside this one), else <address>/health.
fuzer keeps its own sign-in (Microsoft), so this is only a link: nothing of this site's session goes to fuzer.
"""
from __future__ import annotations

import os

import httpx2 as httpx   # httpx2 ships with the app (via anthropic); plain httpx is only a dev dependency
from fastapi import APIRouter, Depends

from .deps import viewer

router = APIRouter(include_in_schema=False)


DEFAULT_URL = "https://fuzer.kk6gpv.net"


def public_url() -> str:
    return os.environ.get("FUZER_URL", DEFAULT_URL).strip().rstrip("/")


def health_url() -> str:
    return os.environ.get("FUZER_HEALTH_URL", "").strip() or (public_url() + "/health")


@router.get("/api/fuzer/glance")
async def glance(sess=Depends(viewer)):
    """For the Home card: whether fuzer is linked here, where it is, and whether it answers its health check."""
    url = public_url()
    if not sess or not url:
        return {"enabled": False}
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(5, connect=3), follow_redirects=False) as client:
            r = await client.get(health_url())
        up = r.status_code == 200 and r.json().get("ok") is True
    except Exception:
        up = False
    return {"enabled": True, "url": url, "up": up}
