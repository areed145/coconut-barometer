"""The Kitchen (signed in only): recipes, imported from Paprika or a web page, or added here; their photos; reading
their ingredients with Claude; and recipes back out as Paprika files."""
from __future__ import annotations

import os
import tempfile
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from pydantic import BaseModel, Field

from ...errors import caught
from ...kitchen import ingredients as I
from ...kitchen import paprika as P
from ...kitchen import shopping as S
from ...store import grocery as G
from ...kitchen import photos as Ph
from ...kitchen import web as W
from ...store import Store
from ..deps import runtime, session, store

router = APIRouter(prefix="/api/kitchen", tags=["kitchen"], dependencies=[Depends(session)])
MAX_IMPORT = 1024 ** 3                   # a Paprika export with every photo: 1 GB is far more than any library
IMPORT_BATCH = 20                        # recipes saved per transaction (their photos are in memory meanwhile)
PARSE_BATCH = 3                          # recipes read by Claude per request (the page asks again until none are left)


class RecipeIn(BaseModel):
    name: str | None = Field(None, max_length=300)
    description: str | None = Field(None, max_length=20000)
    ingredients: str | None = Field(None, max_length=50000)
    directions: str | None = Field(None, max_length=100000)
    notes: str | None = Field(None, max_length=50000)
    servings: str | None = Field(None, max_length=100)
    prep_time: str | None = Field(None, max_length=100)
    cook_time: str | None = Field(None, max_length=100)
    total_time: str | None = Field(None, max_length=100)
    source: str | None = Field(None, max_length=300)
    source_url: str | None = Field(None, max_length=2000)
    categories: list[str] | None = Field(None, max_length=50)
    rating: int | None = Field(None, ge=0, le=5)
    difficulty: str | None = Field(None, max_length=100)
    nutrition: str | None = Field(None, max_length=20000)


class LineIn(BaseModel):
    qty: float | None = None
    qty_max: float | None = None
    unit: str | None = Field(None, max_length=40)
    item: str = Field("", max_length=200)
    note: str = Field("", max_length=300)
    heading: bool = False
    department: str | None = Field(None, max_length=40)


class UrlIn(BaseModel):
    url: str = Field(..., max_length=2000)


def _recipe_or_404(db: Store, rid: str) -> dict:
    r = db.recipe(rid)
    if not r:
        raise HTTPException(404, "no such recipe")
    return r


@router.get("/recipes")
def recipes(q: str = Query("", max_length=200), category: str = Query("", max_length=100), rt=Depends(runtime), db=Depends(store)):
    return {"recipes": db.recipes_list(q, category), "categories": db.recipe_categories(), "total": db.recipe_count(),
            "parse_left": db.recipes_parse_left(), "can_parse": I.can_parse(rt.cfg)}


@router.get("/recipes/{rid}")
def recipe(rid: str, rt=Depends(runtime), db=Depends(store)):
    return {**_recipe_or_404(db, rid), "can_parse": I.can_parse(rt.cfg), "units": list(I.UNITS), "departments": list(I.DEPARTMENTS)}


@router.post("/recipes")
def recipe_add(body: RecipeIn, db=Depends(store)):
    try:
        return {"id": db.recipe_save(body.model_dump(exclude_none=True))}
    except ValueError as e:
        raise HTTPException(422, str(e))


@router.put("/recipes/{rid}")
def recipe_change(rid: str, body: RecipeIn, db=Depends(store)):
    _recipe_or_404(db, rid)
    try:
        db.recipe_save(body.model_dump(exclude_unset=True), rid)
    except ValueError as e:
        raise HTTPException(422, str(e))
    return db.recipe(rid)


@router.delete("/recipes/{rid}")
def recipe_remove(rid: str, db=Depends(store)):
    if not db.recipe_delete(rid):
        raise HTTPException(404, "no such recipe")
    return {"ok": True}


@router.put("/recipes/{rid}/lines/{pos}")
def line_change(rid: str, pos: int, body: LineIn, db=Depends(store)):
    if body.unit and body.unit not in I.UNITS:
        raise HTTPException(422, f"unit: one of {', '.join(I.UNITS)}")
    if body.department and body.department not in I.DEPARTMENTS:
        raise HTTPException(422, "not a department")
    try:
        db.recipe_line_set(rid, pos, body.model_dump())
    except KeyError:
        raise HTTPException(404, "no such line")
    return {"lines": db.recipe_lines(rid)}


# ---- photos -----------------------------------------------------------------------------------
@router.get("/recipes/{rid}/photo")
def photo(rid: str, db=Depends(store)):
    data = db.recipe_photo(rid)
    if not data:
        raise HTTPException(404, "no photo")
    return Response(data, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})


@router.post("/recipes/{rid}/photo")
async def photo_set(rid: str, request: Request, db=Depends(store)):
    _recipe_or_404(db, rid)
    body = b""
    async for chunk in request.stream():
        body += chunk
        if len(body) > Ph.MAX_UPLOAD:
            raise HTTPException(413, "that picture is too large")
    data = await run_in_threadpool(Ph.normalize, body)
    if not data:
        raise HTTPException(422, "that isn't a picture (JPEG, PNG, HEIC or WebP)")
    db.recipe_save({}, rid, photo=data)
    return {"ok": True}


@router.delete("/recipes/{rid}/photo")
def photo_remove(rid: str, db=Depends(store)):
    _recipe_or_404(db, rid)
    db.recipe_save({}, rid, photo=None)
    return {"ok": True}


# ---- Paprika ----------------------------------------------------------------------------------
def _attachment(data: bytes, name: str, kind: str) -> Response:
    return Response(data, media_type="application/octet-stream", headers={
        "Content-Disposition": f"attachment; filename=\"{P.safe_name(name).encode('ascii', 'replace').decode()}.{kind}\"; "
                               f"filename*=UTF-8''{quote(P.safe_name(name))}.{kind}"})


@router.get("/recipes/{rid}/paprika")
def paprika_one(rid: str, db=Depends(store)):
    r = _recipe_or_404(db, rid)
    return _attachment(P.recipe_file(r, db.recipe_photo(rid)), r["name"], "paprikarecipe")


@router.get("/export")
def paprika_all(category: str = Query("", max_length=100), db=Depends(store)):
    """Every recipe (or one category's) as one .paprikarecipes."""
    rows = db.recipes_list("", category, limit=5000)
    if not rows:
        raise HTTPException(404, "no recipes to export")
    data = P.recipes_file([(db.recipe(r["id"]), db.recipe_photo(r["id"])) for r in rows])
    return _attachment(data, f"Recipes{' - ' + category if category else ''}", "paprikarecipes")


async def _received(request: Request) -> str:
    fd, tmp = tempfile.mkstemp(prefix="paprika-", suffix=".part")
    size = 0
    try:
        with open(fd, "wb") as f:
            async for chunk in request.stream():
                size += len(chunk)
                if size > MAX_IMPORT:
                    raise HTTPException(413, "that file is too large")
                f.write(chunk)
    except BaseException:
        os.remove(tmp)
        raise
    if not size:
        os.remove(tmp)
        raise HTTPException(400, "no file received")
    return tmp


def _preview(db: Store, path: str) -> dict:
    found = [{**r, "photo": bool(r.get("photo"))} if "error" not in r else r for r in P.read(path)]
    plan = db.import_plan(found)
    counts = {s: sum(1 for p in plan if p["status"] == s) for s in ("new", "updated", "same", "conflict", "error")}
    return {"recipes": plan, "counts": counts}


def _apply(db: Store, path: str, overwrite: bool) -> dict:
    total: dict[str, int] = {}
    batch: list[dict] = []

    def flush():
        for r in batch:
            if r.get("photo"):
                r["photo"] = Ph.normalize(r["photo"])
        for k, v in db.import_recipes(batch, overwrite=overwrite).items():
            total[k] = total.get(k, 0) + v
        batch.clear()
    for r in P.read(path):
        batch.append(r)
        if len(batch) >= IMPORT_BATCH:
            flush()
    flush()
    return {"counts": total, "parse_left": db.recipes_parse_left()}


@router.post("/import")
async def paprika_import(request: Request, apply: bool = False, overwrite: bool = False, db=Depends(store)):
    """A Paprika export (.paprikarecipes, or one .paprikarecipe) as the raw body. Without apply: what importing it would
    do, recipe by recipe. With apply: done (a recipe changed both here and in Paprika is replaced only with overwrite)."""
    tmp = await _received(request)
    try:
        return await run_in_threadpool(_apply if apply else _preview, db, tmp, *((overwrite,) if apply else ()))
    except P.PaprikaError as e:
        raise HTTPException(422, str(e))
    finally:
        os.remove(tmp)


@router.post("/import-url")
def import_url(body: UrlIn, db=Depends(store)):
    """A recipe from a web page's schema.org data, added as a new recipe."""
    try:
        r = W.recipe_from_html(W.fetch(body.url), body.url)
    except W.WebRecipeError as e:
        raise HTTPException(422, str(e))
    except Exception as e:
        caught(e, "recipe from a link")
        raise HTTPException(502, "couldn't read that page")
    photo = Ph.normalize(W.fetch_image(r["image_url"])) if r.get("image_url") else None
    return {"id": db.recipe_save(r, photo=photo or False)}


# ---- reading ingredients with Claude ------------------------------------------------------------
def _parse(rt, db: Store, rid: str) -> None:
    lines = [ln for ln in (db.recipe(rid)["ingredients"] or "").splitlines() if ln.strip()]
    db.recipe_parsed(rid, I.claude_parse(rt.cfg, lines))


@router.post("/parse")
def parse_next(rt=Depends(runtime), db=Depends(store)):
    """The next few recipes' ingredients read by Claude. The page calls it until left is 0."""
    if not I.can_parse(rt.cfg):
        raise HTTPException(409, "needs the Anthropic key in Settings → Vision (provider claude)")
    done = []
    for r in db.recipes_to_parse(PARSE_BATCH):
        try:
            _parse(rt, db, r["id"])
        except I.ParseError as e:
            raise HTTPException(502, str(e))
        except Exception as e:
            caught(e, "reading ingredients")
            raise HTTPException(502, f"Claude couldn't read {r['name']}'s ingredients")
        done.append(r["name"])
    return {"done": done, "left": db.recipes_parse_left()}


@router.post("/recipes/{rid}/parse")
def parse_one(rid: str, rt=Depends(runtime), db=Depends(store)):
    _recipe_or_404(db, rid)
    if not I.can_parse(rt.cfg):
        raise HTTPException(409, "needs the Anthropic key in Settings → Vision (provider claude)")
    try:
        _parse(rt, db, rid)
    except Exception as e:
        caught(e, "reading ingredients")
        raise HTTPException(502, "Claude couldn't read the ingredients")
    return {"lines": db.recipe_lines(rid)}


# ---- the week, the list, the pantry ----------------------------------------------------------------
WEEK = r"^\d{4}-\d{2}-\d{2}$"


def _week(week: str) -> str:
    import datetime as dt

    try:
        return S.week_of(dt.date.fromisoformat(week)).isoformat()
    except ValueError:
        raise HTTPException(422, "week: a date, YYYY-MM-DD")


def _who(sess: dict) -> str:
    return (sess or {}).get("username") or ""


class StapleIn(BaseModel):
    text: str | None = Field(None, max_length=300)          # "1 gallon milk", read like a recipe line
    item: str | None = Field(None, min_length=1, max_length=200)
    qty: float | None = Field(None, ge=0, le=10000)
    unit: str | None = Field(None, max_length=40)
    note: str | None = Field(None, max_length=300)
    every_weeks: int | None = Field(None, ge=1, le=8)
    week: str | None = Field(None, pattern=WEEK)


class WeekRecipeIn(BaseModel):
    recipe_id: str | None = Field(None, max_length=64)
    servings: float | None = Field(None, gt=0, le=500)
    day: str | None = Field(None, max_length=10)
    cooked: bool | None = None


class TextIn(BaseModel):
    text: str = Field(..., min_length=1, max_length=5000)


class TickIn(BaseModel):
    key: str = Field(..., min_length=1, max_length=200)
    checked: bool | None = None
    hidden: bool | None = None


class ItemIn(BaseModel):
    item: str = Field(..., min_length=1, max_length=200)
    department: str | None = Field(None, max_length=40)
    pantry: str | None = Field(None, max_length=10)
    location: str | None = Field(None, max_length=20)
    heb_url: str | None = Field(None, max_length=2000)


def _unit_ok(unit):
    if unit and unit not in I.UNITS:
        raise HTTPException(422, f"unit: one of {', '.join(I.UNITS)}")


@router.get("/week")
def week(week: str = Query(..., pattern=WEEK), db=Depends(store)):
    w = _week(week)
    staples = [{**s, "due": S.staple_due(s["created_week"], s["every_weeks"], w)} for s in db.staples()]
    return {"week": w, "recipes": db.week_recipes(w), "staples": staples, "extras": db.extras(w),
            "units": list(I.UNITS), "last_planned": db.recipes_last_planned()}


@router.post("/week/{week}/recipes")
def week_recipe_add(week: str, body: WeekRecipeIn, sess=Depends(session), db=Depends(store)):
    try:
        db.week_recipe_add(_week(week), body.recipe_id or "", body.servings, _who(sess))
    except KeyError:
        raise HTTPException(404, "no such recipe")
    return {"recipes": db.week_recipes(_week(week))}


@router.put("/week/{week}/recipes/{rid}")
def week_recipe_change(week: str, rid: str, body: WeekRecipeIn, db=Depends(store)):
    try:
        db.week_recipe_update(_week(week), rid, **body.model_dump(exclude_unset=True, exclude={"recipe_id"}))
    except KeyError:
        raise HTTPException(404, "that recipe isn't planned this week")
    return {"recipes": db.week_recipes(_week(week))}


@router.delete("/week/{week}/recipes/{rid}")
def week_recipe_remove(week: str, rid: str, db=Depends(store)):
    db.week_recipe_remove(_week(week), rid)
    return {"recipes": db.week_recipes(_week(week))}


@router.post("/staples")
def staple_add(body: StapleIn, db=Depends(store)):
    if body.text and not body.item:
        ln = I.parse_line(body.text)
        body.item, body.qty, body.unit = ln["item"], ln["qty"], ln["unit"]
        body.note = body.note or ln["note"]
    if not body.item:
        raise HTTPException(422, "a staple needs an item")
    _unit_ok(body.unit)
    import datetime as dt

    sid = db.staple_add(body.item, body.qty, body.unit, body.note or "", body.every_weeks or 1,
                        _week(body.week or dt.date.today().isoformat()))
    return {"id": sid}


@router.put("/staples/{sid}")
def staple_change(sid: str, body: StapleIn, db=Depends(store)):
    _unit_ok(body.unit)
    fields = body.model_dump(exclude_unset=True)
    if "week" in fields:                       # "every other week, starting this week"
        fields["created_week"] = _week(fields.pop("week"))
    try:
        db.staple_update(sid, **fields)
    except KeyError:
        raise HTTPException(404, "no such staple")
    return {"ok": True}


@router.delete("/staples/{sid}")
def staple_remove(sid: str, db=Depends(store)):
    db.staple_delete(sid)
    return {"ok": True}


def add_text(db: Store, week: str, text: str, by: str) -> list[str]:
    """Items typed or said: one per line or comma ("milk, 2 lb ground beef, eggs"), each read like a recipe line."""
    import re

    added = []
    for part in re.split(r"[\n;]|,(?![^(]*\))", text)[:50]:
        part = re.sub(r"^\s*(and|&)\s+", "", part.strip(), flags=re.IGNORECASE)
        if not part:
            continue
        ln = I.parse_line(part)
        if ln["heading"] or not ln["item"]:
            ln = {**ln, "heading": False, "item": part}
        db.extra_add(week, ln["item"], ln["qty"], ln["unit"], ln["note"], by)
        added.append(ln["item"])
    return added


@router.post("/week/{week}/extras")
def extras_add(week: str, body: TextIn, sess=Depends(session), db=Depends(store)):
    added = add_text(db, _week(week), body.text, _who(sess))
    if not added:
        raise HTTPException(422, "nothing to add")
    return {"added": added, "extras": db.extras(_week(week))}


@router.delete("/extras/{eid}")
def extras_remove(eid: str, db=Depends(store)):
    db.extra_delete(eid)
    return {"ok": True}


def shopping_list(db: Store, week: str) -> dict:
    entries = db.shopping_entries(week, S.staple_due)
    out = S.build(entries, db.items_by_key(), db.list_state(week))
    return {**out, "week": week, "text": S.as_text(out), "departments_all": list(I.DEPARTMENTS)}


@router.get("/list")
def list_(week: str = Query(..., pattern=WEEK), db=Depends(store)):
    return shopping_list(db, _week(week))


@router.put("/list/{week}")
def list_tick(week: str, body: TickIn, sess=Depends(session), db=Depends(store)):
    db.list_state_set(_week(week), body.key, body.checked, body.hidden, _who(sess))
    return {"ok": True}


@router.post("/list/{week}/uncheck")
def list_uncheck(week: str, db=Depends(store)):
    db.list_clear_checked(_week(week))
    return {"ok": True}


@router.put("/items")
def item_change(body: ItemIn, db=Depends(store)):
    fields = body.model_dump(exclude_unset=True, exclude={"item"})
    if fields.get("department") and fields["department"] not in I.DEPARTMENTS:
        raise HTTPException(422, "not a department")
    if fields.get("pantry") and fields["pantry"] not in G.PANTRY:
        raise HTTPException(422, "pantry: have, low or out")
    if fields.get("location") and fields["location"] not in G.LOCATIONS:
        raise HTTPException(422, f"location: one of {', '.join(G.LOCATIONS)}")
    if fields.get("heb_url"):
        from urllib.parse import urlparse

        u = urlparse(fields["heb_url"].strip())
        if u.scheme != "https" or not (u.hostname or "").endswith("heb.com"):
            raise HTTPException(422, "paste the product's link from heb.com (https://www.heb.com/product-detail/…)")
        fields["heb_url"] = fields["heb_url"].strip()
    for k in ("department", "pantry", "location", "heb_url"):
        if k in fields and not fields[k]:
            fields[k] = None
    db.item_set(body.item, **fields)
    return {"ok": True}


@router.get("/pantry")
def pantry(db=Depends(store)):
    return {"items": db.pantry(), "locations": list(G.LOCATIONS), "departments": list(I.DEPARTMENTS)}


@router.get("/item-names")
def item_names(db=Depends(store)):
    return db.item_names()


# ---- phone shortcuts: this week's list as text, and adding to it, by a secret address -------------------
TOKEN_KEY = "kitchen_shortcut_token"


@router.get("/shortcut")
def shortcut(db=Depends(store)):
    return {"token": db.get_meta(TOKEN_KEY) or None}


@router.post("/shortcut")
def shortcut_new(db=Depends(store)):
    import secrets

    token = secrets.token_urlsafe(24)
    db.set_meta(TOKEN_KEY, token)
    return {"token": token}


@router.delete("/shortcut")
def shortcut_off(db=Depends(store)):
    with db.db:
        db.db.execute("DELETE FROM meta WHERE key=?", (TOKEN_KEY,))
    return {"token": None}


shortcut_router = APIRouter(prefix="/api/kitchen-shortcut", tags=["kitchen"])


def _by_token(db: Store, token: str) -> None:
    import hmac

    have = db.get_meta(TOKEN_KEY)
    if not have or not hmac.compare_digest(have.encode(), token.encode()):
        raise HTTPException(404, "not found")


def _this_week(db: Store) -> str:
    import datetime as dt
    from zoneinfo import ZoneInfo

    zone = next((s["timezone"] for s in db.wx_stations() if s.get("timezone")), None)
    try:
        today = dt.datetime.now(ZoneInfo(zone)).date() if zone else dt.date.today()
    except Exception:
        today = dt.date.today()
    return S.week_of(today).isoformat()


@shortcut_router.get("/{token}/list.txt")
def shortcut_list(token: str, db=Depends(store)):
    """This week's list, a line per item still to buy (what a Shortcut adds to the H-E-B app one by one)."""
    _by_token(db, token)
    lst = shopping_list(db, _this_week(db))
    lines = [ln["item"] for d in lst["departments"] for ln in d["lines"] if not ln["checked"]]
    return Response("\n".join(lines) + ("\n" if lines else ""), media_type="text/plain; charset=utf-8")


@shortcut_router.post("/{token}/add")
async def shortcut_add(token: str, request: Request, db=Depends(store)):
    """Add to this week's list: the body is the text ("milk, eggs and 2 lb ground beef"), or JSON {"text": ...}."""
    _by_token(db, token)
    raw = (await request.body())[:5000].decode("utf-8", "replace")
    text = raw
    if raw.lstrip().startswith("{"):
        import json

        try:
            text = str(json.loads(raw).get("text") or "")
        except (ValueError, AttributeError):
            text = ""
    text = text.replace(" and ", ", ")
    added = add_text(db, _this_week(db), text, "shortcut")
    if not added:
        raise HTTPException(422, "nothing to add")
    return {"added": added}
