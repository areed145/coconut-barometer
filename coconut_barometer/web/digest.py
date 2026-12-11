"""The home digest's archive (signed in only): each day's digest from the Lake rack, to read again.

The homelab repo's digest (web/digest/digest.py, on the same machine as this app on the Lake rack) archives every run
as <DIGEST_DIR>/YYYY-MM-DD/: digest.json (the digest as an HTML fragment, its lede and "Needs attention" items, its
charts' titles and, for charts over time, their data), charts/<id>.png. Set DIGEST_DIR (read-only mount) and this
serves them to the Digest page; without it the page says it isn't set up and the tab stays hidden. The weekly digest
(web/digest/weekly.py, Sundays) archives the same files under <DIGEST_DIR>/weekly/<the week's Sunday>/, and the evening
weather report (web/digest/weather.py, 8 pm) under <DIGEST_DIR>/weather/<the day>/: the same routes serve them under
/api/digest/weeks/ and /api/digest/weather/ instead of /api/digest/runs/. All three share one look (the homelab
repo's web/digest/report.py: this site's colors, DM Sans and logo).

The fragment was written by a model, so it never reaches the page as HTML: it's parsed here into a tree of allowed
tags (headings, paragraphs, lists, tables, links, emphasis), each with only the attributes it may have; everything
else is dropped, keeping its text. The page draws that tree with Preact. A <div data-chart="id"> becomes a chart
node: the interactive chart where there's data for one, else the picture. A <div data-snaps="s1 s4"> becomes a row
of the cameras' pictures the digest placed (snaps/<id>.jpg and <id>-full.jpg beside digest.json).

A day also downloads as one file, to keep or send: the full report (report.html; a day archived before the short
emails: email.html, which was the whole digest then) with its pictures inlined, or as a PDF (digest.pdf, printed from
that page). The HTML is the model's, so it's served as a download
(or, ?print=1, in a sandbox: its own origin, no scripts but the one that opens the print dialog, pictures only from
itself).
"""
from __future__ import annotations

import base64
import json
import os
import re
import secrets
from html.parser import HTMLParser

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse

from .deps import session, viewer

router = APIRouter(include_in_schema=False)

DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
CHART_ID = re.compile(r"^[A-Za-z0-9_]{1,40}$")
SNAP_ID = re.compile(r"^s\d{1,3}$")
SNAP_FILE = re.compile(r"^(s\d{1,3})(-full)?\.jpg$")
CID = re.compile(r"cid:(snap-)?([A-Za-z0-9_]{1,40})@digest")   # the email's pictures: charts/<id>.png, snaps/<id>.jpg
TAGS = {"h1", "h2", "h3", "h4", "p", "ul", "ol", "li", "strong", "b", "em", "i", "small", "code", "br", "a", "div", "span",
        "table", "thead", "tbody", "tr", "th", "td"}
VOID = {"br"}
CLASSES = {"attention", "lede", "t", "stats", "stat", "stat-k", "stat-v", "stat-n"}   # the attention box, the opening lines,
#                                                small tables, the weather report's number tiles (stats)
_cache: dict[str, tuple[float, dict]] = {}     # digest.json's path -> (mtime, it): the list reads every day's
KINDS = {"runs": "", "weeks": "weekly", "weather": "weather"}   # the URL's word -> the folder under DIGEST_DIR
TITLES = {"runs": "Home digest", "weeks": "Weekly home digest", "weather": "Weather report"}
FILES = {"runs": "home-digest", "weeks": "weekly-home-digest", "weather": "weather-report"}


def base() -> str:
    return os.environ.get("DIGEST_DIR", "").strip()


def root(kind: str = "runs") -> str:
    """The folder of one kind of digest (404 for an unknown kind)."""
    if kind not in KINDS:
        raise HTTPException(404, "not found")
    return os.path.join(base(), KINDS[kind]) if KINDS[kind] else base()


def _safe_href(href: str) -> str | None:
    h = (href or "").strip()
    if re.match(r"^https?://", h, re.I) or h.startswith("#/") or (h.startswith("/") and not h.startswith("//")):
        return h
    return None


class _Tree(HTMLParser):
    """HTML fragment -> nodes: a string, or {"tag", "attrs", "children"}, or {"chart": id}, or {"snaps": [ids]}."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = {"tag": "div", "attrs": {}, "children": []}
        self.stack = [self.root]
        self.skip = 0                 # inside <script>/<style>/...: their text goes too

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("script", "style", "iframe", "object", "embed", "template", "svg", "math", "noscript"):
            self.skip += 1
            return
        if self.skip:
            return
        if tag == "div" and a.get("data-snaps"):
            ids = [i for i in a["data-snaps"].split() if SNAP_ID.match(i)][:8]
            if ids:
                self.stack[-1]["children"].append({"snaps": ids})
            return
        if tag == "div" and a.get("data-chart"):
            if CHART_ID.match(a["data-chart"]):
                self.stack[-1]["children"].append({"chart": a["data-chart"]})
            return
        if tag not in TAGS:
            return
        keep = {}
        if tag == "a":
            href = _safe_href(a.get("href", ""))
            if href:
                keep["href"] = href
        cls = " ".join(c for c in (a.get("class") or "").split() if c in CLASSES)
        if cls:
            keep["class"] = cls
        node = {"tag": tag, "attrs": keep, "children": []}
        self.stack[-1]["children"].append(node)
        if tag not in VOID:
            self.stack.append(node)

    def handle_endtag(self, tag):
        if tag in ("script", "style", "iframe", "object", "embed", "template", "svg", "math", "noscript"):
            self.skip = max(0, self.skip - 1)
            return
        if self.skip or tag not in TAGS or tag in VOID:
            return
        for i in range(len(self.stack) - 1, 0, -1):     # close it, and anything left open inside it
            if self.stack[i]["tag"] == tag:
                del self.stack[i:]
                return

    def handle_data(self, data):
        if not self.skip and data:
            self.stack[-1]["children"].append(data)


def to_nodes(fragment: str) -> list:
    p = _Tree()
    p.feed(fragment or "")
    p.close()
    return p.root["children"]


def _load(day: str, kind: str = "runs") -> dict | None:
    if not base() or not DATE.match(day):
        return None
    path = os.path.join(root(kind), day, "digest.json")
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return None
    hit = _cache.get(path)
    if hit and hit[0] == mtime:
        return hit[1]
    try:
        with open(path) as f:
            rec = json.load(f)
    except (OSError, ValueError):
        return None
    _cache[path] = (mtime, rec)
    return rec


def _days(kind: str = "runs") -> list[str]:
    try:
        return sorted((d for d in os.listdir(root(kind)) if DATE.match(d)), reverse=True)
    except OSError:
        return []


@router.get("/api/digest/glance")
def glance(sess=Depends(viewer)):
    """Whether the archive is set up here (for the tab), and the newest day."""
    if not sess or not base():
        return {"enabled": False}
    days = _days()
    return {"enabled": True, "latest": days[0] if days else None, "count": len(days), "weeks": len(_days("weeks")),
            "weather": len(_days("weather"))}


@router.get("/api/digest/{kind}")
def runs(kind: str, sess=Depends(session)):
    """Every archived day (runs) or week (weeks, by its Sunday), newest first: its lede and what it asked to look at."""
    root(kind)
    if not base():
        return {"enabled": False, "runs": []}
    out = []
    for day in _days(kind):
        rec = _load(day, kind)
        if rec:
            out.append({"date": day, "lede": rec.get("lede", ""), "attention": rec.get("attention", []),
                        "charts": len(rec.get("charts") or {}), **({"week_end": str(rec.get("week_end", ""))} if kind == "weeks" else {})})
    return {"enabled": True, "runs": out}


@router.get("/api/digest/{kind}/{day}")
def run(kind: str, day: str, sess=Depends(session)):
    rec = _load(day, kind)
    if not rec:
        raise HTTPException(404, {"runs": "no digest that day", "weeks": "no weekly digest that week"}.get(kind, "no weather report that day"))
    days = _days(kind)
    i = days.index(day) if day in days else -1
    charts = {}
    for cid, c in (rec.get("charts") or {}).items():
        if CHART_ID.match(cid):
            charts[cid] = {"title": c.get("title", ""), "data": c.get("data"),
                           "png": f"/api/digest/{kind}/{day}/charts/{cid}.png"}
    snaps = {}
    for sid, s in (rec.get("snaps") or {}).items():
        if SNAP_ID.match(sid):
            snaps[sid] = {"label": str(s.get("label", "")), "kind": str(s.get("kind", "")), "time": str(s.get("time", "")),
                          "thumb": f"/api/digest/{kind}/{day}/snaps/{sid}.jpg", "full": f"/api/digest/{kind}/{day}/snaps/{sid}-full.jpg"}
    return {"date": day, "kind": kind, "week_end": rec.get("week_end") if kind == "weeks" else None,
            "generated": rec.get("generated"), "window": rec.get("window"), "lede": rec.get("lede", ""),
            "attention": rec.get("attention", []), "nodes": to_nodes(rec.get("body", "")), "charts": charts, "snaps": snaps,
            "title": TITLES[kind],
            "pdf": os.path.isfile(os.path.join(root(kind), day, "digest.pdf")),
            "newer": days[i - 1] if i > 0 else None, "older": days[i + 1] if 0 <= i < len(days) - 1 else None}


@router.get("/api/digest/{kind}/{day}/charts/{name}")
def chart_png(kind: str, day: str, name: str, sess=Depends(session)):
    cid = name[:-4] if name.endswith(".png") else ""
    if not base() or not DATE.match(day) or not CHART_ID.match(cid):
        raise HTTPException(404, "not found")
    path = os.path.join(root(kind), day, "charts", f"{cid}.png")
    if not os.path.isfile(path):
        raise HTTPException(404, "not found")
    # An archived day's picture never changes once written (a rerun the same day rewrites it: an hour is short enough)
    return FileResponse(path, media_type="image/png", headers={"Cache-Control": "private, max-age=3600"})


@router.get("/api/digest/{kind}/{day}/snaps/{name}")
def snap_jpg(kind: str, day: str, name: str, sess=Depends(session)):
    """A camera picture the digest placed (signed in only, like the rest of the archive)."""
    if not base() or not DATE.match(day) or not SNAP_FILE.match(name):
        raise HTTPException(404, "not found")
    path = os.path.join(root(kind), day, "snaps", name)
    if not os.path.isfile(path):
        raise HTTPException(404, "not found")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})


def _inline(day: str, page: str, kind: str = "runs") -> str:
    """The email's cid: pictures as data: URLs, from the day's own folder; an unknown one is left out."""
    def one(m):
        snap, name = m.group(1), m.group(2)
        path = os.path.join(root(kind), day, "snaps", f"{name}.jpg") if snap else os.path.join(root(kind), day, "charts", f"{name}.png")
        try:
            with open(path, "rb") as f:
                data = base64.b64encode(f.read()).decode()
        except OSError:
            return ""
        return f"data:image/{'jpeg' if snap else 'png'};base64,{data}"
    return CID.sub(one, page)


@router.get("/api/digest/{kind}/{day}/download.html")
def download(kind: str, day: str, for_print: int = Query(0, alias="print"), sess=Depends(session)):
    """The day's report as one HTML file (the full page, pictures included): a download, or a print view for a PDF."""
    if not base() or not DATE.match(day):
        raise HTTPException(404, "not found")
    name = f"{FILES[kind]}-{day}"
    page = None
    for file in ("report.html", "email.html"):      # the full page; before it, the email was the whole digest
        try:
            with open(os.path.join(root(kind), day, file)) as f:
                page = _inline(day, f.read(), kind)
            break
        except OSError:
            continue
    if page is None:
        raise HTTPException(404, "no digest that day")
    nonce = secrets.token_urlsafe(16)
    csp = (f"sandbox allow-modals allow-scripts; default-src 'none'; img-src data:; font-src data:; style-src 'unsafe-inline'; "
           f"script-src 'nonce-{nonce}'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
    headers = {"Content-Security-Policy": csp, "Cache-Control": "private, no-store"}
    if for_print:
        js = f'<script nonce="{nonce}">addEventListener("load", () => setTimeout(() => print(), 300))</script>'
        page = page.replace("</body>", js + "</body>") if "</body>" in page else page + js
        title = f"<title>{TITLES[kind]} {day}</title>"
        page = page.replace("<head>", "<head>" + title, 1) if "<head>" in page and "<title>" not in page else page
    else:
        headers["Content-Disposition"] = f'attachment; filename="{name}.html"'
    return HTMLResponse(page, headers=headers)


@router.get("/api/digest/{kind}/{day}/download.pdf")
def download_pdf(kind: str, day: str, sess=Depends(session)):
    """The day's report as a PDF (printed from the full page when it was archived), downloaded."""
    if not base() or not DATE.match(day):
        raise HTTPException(404, "not found")
    path = os.path.join(root(kind), day, "digest.pdf")
    if not os.path.isfile(path):
        raise HTTPException(404, "no PDF that day")
    return FileResponse(path, media_type="application/pdf", filename=f"{FILES[kind]}-{day}.pdf",
                        headers={"Cache-Control": "private, no-store"})
