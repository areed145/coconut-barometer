"""Paprika's recipe files, read and written.

In Paprika, File → Export → "Paprika Recipe Format" gives a .paprikarecipes file: a zip with one
.paprikarecipe per recipe, each gzipped JSON. One recipe exported (or shared) alone is a single .paprikarecipe.
The JSON's fields, as Paprika 3 writes them: uid, name, ingredients and directions (text, a line each), notes,
description, servings, prep_time, cook_time, total_time, source, source_url, image_url, photo_data (the photo,
base64 JPEG), categories (names), rating (0-5), difficulty, nutritional_info, created ("YYYY-MM-DD HH:MM:SS"), hash.

read() takes either file and gives plain dicts; recipe_file() and recipes_file() write them back, so a recipe kept
here can be opened in Paprika (or sent to someone who uses it).
"""
from __future__ import annotations

import base64
import binascii
import gzip
import hashlib
import io
import json
import time
import zipfile
from typing import Iterator

MAX_RECIPE_BYTES = 30 * 2**20        # one recipe, unzipped (a photo is most of it)


class PaprikaError(ValueError):
    pass


def _text(v) -> str:
    return "" if v is None else str(v).replace("\r\n", "\n").strip()


def recipe_from_json(d: dict) -> dict:
    """Paprika's JSON as this app's recipe fields (+ photo: JPEG bytes or None)."""
    if not isinstance(d, dict) or not _text(d.get("name")):
        raise PaprikaError("not a Paprika recipe (no name)")
    photo = None
    if d.get("photo_data"):
        try:
            photo = base64.b64decode(d["photo_data"], validate=False)
        except (binascii.Error, ValueError):
            photo = None
    try:
        rating = max(0, min(5, int(d.get("rating") or 0)))
    except (TypeError, ValueError):
        rating = 0
    cats = d.get("categories") or []
    return {
        "paprika_uid": _text(d.get("uid")) or None,
        "paprika_hash": _text(d.get("hash")) or None,
        "name": _text(d.get("name"))[:300],
        "description": _text(d.get("description")),
        "ingredients": _text(d.get("ingredients")),
        "directions": _text(d.get("directions")),
        "notes": _text(d.get("notes")),
        "servings": _text(d.get("servings"))[:100],
        "prep_time": _text(d.get("prep_time"))[:100],
        "cook_time": _text(d.get("cook_time"))[:100],
        "total_time": _text(d.get("total_time"))[:100],
        "source": _text(d.get("source"))[:300],
        "source_url": _text(d.get("source_url"))[:2000],
        "image_url": _text(d.get("image_url"))[:2000],
        "categories": sorted({_text(c)[:100] for c in cats if _text(c)}) if isinstance(cats, list) else [],
        "rating": rating,
        "difficulty": _text(d.get("difficulty"))[:100],
        "nutrition": _text(d.get("nutritional_info")),
        "created": _text(d.get("created")) or None,
        "photo": photo,
    }


def _one(blob: bytes) -> dict:
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(blob)) as g:
            data = g.read(MAX_RECIPE_BYTES + 1)
    except (OSError, EOFError):
        data = blob                     # some tools write it without the gzip
    if len(data) > MAX_RECIPE_BYTES:
        raise PaprikaError("a recipe in the file is too large")
    try:
        return recipe_from_json(json.loads(data.decode("utf-8-sig")))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise PaprikaError(f"not a Paprika recipe ({e.__class__.__name__})") from None


def read(path_or_file) -> Iterator[dict]:
    """Each recipe in a .paprikarecipes (zip) or .paprikarecipe (one, gzipped JSON) file. A recipe that can't be read
    comes as {"error": ..., "file": ...} so the rest still import."""
    f = open(path_or_file, "rb") if isinstance(path_or_file, (str, bytes)) or hasattr(path_or_file, "__fspath__") else path_or_file
    try:
        head = f.read(4)
        f.seek(0)
        if head[:2] == b"PK":
            try:
                z = zipfile.ZipFile(f)
            except zipfile.BadZipFile:
                raise PaprikaError("the file isn't a Paprika export (a damaged zip)") from None
            with z:
                names = [i for i in z.infolist() if not i.is_dir() and not i.filename.startswith("__MACOSX")]
                if not names:
                    raise PaprikaError("the export has no recipes in it")
                for info in names:
                    if info.file_size > MAX_RECIPE_BYTES * 4:
                        yield {"error": "too large", "file": info.filename}
                        continue
                    try:
                        yield _one(z.read(info))
                    except PaprikaError as e:
                        yield {"error": str(e), "file": info.filename}
        elif head[:2] == b"\x1f\x8b" or head[:1] in (b"{", b"\xef"):
            yield _one(f.read(MAX_RECIPE_BYTES * 4))
        else:
            raise PaprikaError("that isn't a Paprika file: export with File → Export → Paprika Recipe Format")
    finally:
        if f is not path_or_file:
            f.close()


def to_json(r: dict, photo: bytes | None = None) -> dict:
    """This app's recipe as Paprika's JSON."""
    d = {
        "uid": r.get("paprika_uid") or r["id"].upper(),
        "name": r["name"], "description": r.get("description") or "", "ingredients": r.get("ingredients") or "",
        "directions": r.get("directions") or "", "notes": r.get("notes") or "", "servings": r.get("servings") or "",
        "prep_time": r.get("prep_time") or "", "cook_time": r.get("cook_time") or "", "total_time": r.get("total_time") or "",
        "source": r.get("source") or "", "source_url": r.get("source_url") or "", "image_url": r.get("image_url") or "",
        "categories": list(r.get("categories") or []), "rating": int(r.get("rating") or 0),
        "difficulty": r.get("difficulty") or "", "nutritional_info": r.get("nutrition") or "",
        "created": r.get("created") or time.strftime("%Y-%m-%d %H:%M:%S"),
        "photo_data": base64.b64encode(photo).decode() if photo else None,
        "photo": f"{r['id']}.jpg" if photo else None,
        "photo_hash": hashlib.sha256(photo).hexdigest().upper() if photo else None,
        "photo_large": None, "photos": [],
    }
    d["hash"] = hashlib.sha256(json.dumps({k: v for k, v in d.items() if k != "photo_data"}, sort_keys=True).encode()).hexdigest().upper()
    return d


def recipe_file(r: dict, photo: bytes | None = None) -> bytes:
    """One recipe as a .paprikarecipe: Paprika opens it and adds the recipe."""
    return gzip.compress(json.dumps(to_json(r, photo), ensure_ascii=False).encode(), mtime=0)


def safe_name(name: str) -> str:
    keep = "".join(c if c.isalnum() or c in " -_'&()" else " " for c in name).strip()
    return " ".join(keep.split())[:80] or "Recipe"


def recipes_file(recipes: list[tuple[dict, bytes | None]]) -> bytes:
    """Several recipes as a .paprikarecipes."""
    buf, seen = io.BytesIO(), set()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
        for r, photo in recipes:
            name = safe_name(r["name"])
            n, base = 1, name
            while name.lower() in seen:
                n += 1
                name = f"{base} ({n})"
            seen.add(name.lower())
            z.writestr(f"{name}.paprikarecipe", recipe_file(r, photo))
    return buf.getvalue()
