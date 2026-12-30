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
