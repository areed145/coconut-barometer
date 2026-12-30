"""A recipe from a web page: most recipe sites carry it as schema.org Recipe data (JSON-LD) for search engines.

Only public http(s) addresses are fetched (never this network's own machines), at most 5 MB, in 15 seconds.
"""
from __future__ import annotations

import html
import ipaddress
import json
import re
import socket
from urllib.parse import urljoin, urlparse

MAX_BYTES = 5 * 2**20
TIMEOUT = 15
AGENT = "Mozilla/5.0 (compatible; CoconutBarometer recipe import)"


class WebRecipeError(ValueError):
    pass


def _public(url: str) -> None:
    u = urlparse(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        raise WebRecipeError("give a web address starting with https://")
    try:
        infos = socket.getaddrinfo(u.hostname, u.port or (443 if u.scheme == "https" else 80), proto=socket.IPPROTO_TCP)
    except socket.gaierror:
        raise WebRecipeError(f"couldn't find {u.hostname}") from None
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global:
            raise WebRecipeError("that address is on a private network")


def fetch(url: str, get=None) -> str:
    """The page's HTML. get: requests.get, or a stand-in for tests (then the address isn't checked)."""
    url = (url or "").strip()
    if get is None:
        import requests

        get = requests.get
        for _ in range(5):                       # redirects followed by hand, so each one is checked
            _public(url)
            r = get(url, timeout=TIMEOUT, headers={"User-Agent": AGENT, "Accept": "text/html"}, allow_redirects=False, stream=True)
            if r.is_redirect and r.headers.get("location"):
                url = urljoin(url, r.headers["location"])
                r.close()
                continue
            break
        else:
            raise WebRecipeError("too many redirects")
    else:
        r = get(url)
    if getattr(r, "status_code", 200) >= 400:
        raise WebRecipeError(f"the page answered {r.status_code}")
    body = b""
    for chunk in r.iter_content(65536) if hasattr(r, "iter_content") else [r.content]:
        body += chunk
        if len(body) > MAX_BYTES:
            raise WebRecipeError("the page is too large")
    return body.decode(getattr(r, "encoding", None) or "utf-8", errors="replace")


def _recipes_in(node):
    if isinstance(node, list):
        for n in node:
            yield from _recipes_in(n)
    elif isinstance(node, dict):
        kind = node.get("@type")
        kinds = kind if isinstance(kind, list) else [kind]
        if "Recipe" in kinds:
            yield node
        for key in ("@graph", "mainEntity", "itemListElement"):
            if key in node:
                yield from _recipes_in(node[key])


def _clean(text) -> str:
    text = html.unescape(re.sub(r"<[^>]+>", " ", str(text or "")))
    return re.sub(r"[ \t]+", " ", text).strip()


def _duration(iso) -> str:
    """PT1H30M -> '1 hr 30 min'."""
    m = re.fullmatch(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:\d+S)?", str(iso or "").strip())
    if not m or not any(m.groups()):
        return _clean(iso)
    d, h, mins = (int(x or 0) for x in m.groups())
    h += 24 * d
    return " ".join(p for p in (f"{h} hr" if h else "", f"{mins} min" if mins else "") if p)


def _steps(node) -> list[str]:
    if isinstance(node, str):
        return [s for s in (_clean(x) for x in node.split("\n")) if s]
    if isinstance(node, list):
        return [s for n in node for s in _steps(n)]
    if isinstance(node, dict):
        if node.get("@type") == "HowToSection":
            return [_clean(node.get("name")) + ":", *_steps(node.get("itemListElement"))]
        return [s for s in [_clean(node.get("text") or node.get("name"))] if s]
    return []


def _image(node) -> str:
    if isinstance(node, list):
        return _image(node[0]) if node else ""
    if isinstance(node, dict):
        return str(node.get("url") or "")
    return str(node or "")


def recipe_from_html(page: str, url: str) -> dict:
    """The page's first schema.org Recipe, as recipe fields (+ image_url)."""
    for m in re.finditer(r"<script[^>]*application/ld\+json[^>]*>(.*?)</script>", page, re.DOTALL | re.IGNORECASE):
        try:
            data = json.loads(m.group(1).strip())
        except json.JSONDecodeError:
            continue
        for r in _recipes_in(data):
            name = _clean(r.get("name"))
            if not name:
                continue
            ingredients = r.get("recipeIngredient") or r.get("ingredients") or []
            cats = r.get("recipeCategory") or []
            cats = [cats] if isinstance(cats, str) else cats
            servings = r.get("recipeYield")
            servings = servings[0] if isinstance(servings, list) and servings else servings
            author = r.get("author")
            author = author[0] if isinstance(author, list) and author else author
            site = urlparse(url).hostname or ""
            return {
                "name": name[:300], "description": _clean(r.get("description")),
                "ingredients": "\n".join(_clean(i) for i in ingredients if _clean(i)),
                "directions": "\n".join(_steps(r.get("recipeInstructions"))),
                "notes": "", "servings": _clean(servings)[:100],
                "prep_time": _duration(r.get("prepTime"))[:100], "cook_time": _duration(r.get("cookTime"))[:100],
                "total_time": _duration(r.get("totalTime"))[:100],
                "source": (_clean(author.get("name")) if isinstance(author, dict) else "") or site.removeprefix("www."),
                "source_url": url, "image_url": urljoin(url, _image(r.get("image")))[:2000] if r.get("image") else "",
                "categories": sorted({_clean(c)[:100] for c in cats if _clean(c)}), "rating": 0, "difficulty": "",
                "nutrition": "",
            }
    raise WebRecipeError("no recipe found on that page (it carries no schema.org Recipe data)")


def fetch_image(url: str, get=None) -> bytes | None:
    """The recipe's picture, or None (never fails the import)."""
    try:
        if get is None:
            import requests

            _public(url)
            r = requests.get(url, timeout=TIMEOUT, headers={"User-Agent": AGENT}, stream=True)
        else:
            r = get(url)
        if getattr(r, "status_code", 200) >= 400:
            return None
        body = b""
        for chunk in r.iter_content(65536) if hasattr(r, "iter_content") else [r.content]:
            body += chunk
            if len(body) > MAX_BYTES * 3:
                return None
        return body
    except Exception:
        return None
