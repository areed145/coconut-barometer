"""The Kitchen's recipes: their text, ingredients read into quantity / unit / item, photos, and the items' departments.

A recipe imported from Paprika keeps Paprika's uid, so importing again updates it. Its `fingerprint` is of the
fields as Paprika last gave them: when a new import's differs, Paprika changed it. `edited_at` is when it was last
changed here; a recipe changed in both places isn't overwritten unless you say so.
"""
from __future__ import annotations

import hashlib
import json
import time
import uuid

from ..kitchen.ingredients import RULES_VERSION, parse_line, parse_lines
from ..kitchen.shopping import key
from .db import Database

FIELDS = ("name", "description", "ingredients", "directions", "notes", "servings", "prep_time", "cook_time", "total_time",
          "source", "source_url", "image_url", "categories", "rating", "difficulty", "nutrition")
LIST_FIELDS = ("id", "name", "categories", "rating", "total_time", "servings", "source", "has_photo", "updated_at")


def fingerprint(r: dict) -> str:
    return hashlib.sha256(json.dumps({k: r.get(k) for k in FIELDS}, sort_keys=True, default=str).encode()).hexdigest()[:24]


def _row(r) -> dict:
    d = dict(r)
    if "categories" in d:
        d["categories"] = json.loads(d["categories"] or "[]")
    if "has_photo" in d:
        d["has_photo"] = bool(d["has_photo"])
    return d


class KitchenStore(Database):
    # ---- recipes ------------------------------------------------------------------------------
    def recipes_list(self, q: str = "", category: str = "", limit: int = 1000) -> list[dict]:
        """Recipes by name. q: words found in the name, ingredients or categories (all of them); category: exactly."""
        where, args = [], []
        for word in (q or "").split()[:8]:
            where.append("(name ILIKE ? OR ingredients ILIKE ? OR categories ILIKE ? OR source ILIKE ?)")
            args += [f"%{word}%"] * 4
        if category:
            where.append("list_contains(CAST(json_extract_string(categories, '$[*]') AS TEXT[]), ?)")
            args.append(category)
        rows = self.db.execute(
            f"SELECT {', '.join(LIST_FIELDS)} FROM recipes {'WHERE ' + ' AND '.join(where) if where else ''} "
            "ORDER BY lower(name) LIMIT ?", (*args, max(1, min(5000, limit)))).fetchall()
        return [_row(r) for r in rows]

    def recipe_categories(self) -> list[dict]:
        rows = self.db.execute(
            "SELECT c AS name, COUNT(*) AS count FROM (SELECT unnest(CAST(json_extract_string(categories, '$[*]') AS TEXT[])) AS c "
            "FROM recipes) GROUP BY c ORDER BY lower(c)").fetchall()
        return [dict(r) for r in rows]

    def recipe(self, rid: str) -> dict | None:
        r = self.db.execute("SELECT * FROM recipes WHERE id=?", (rid,)).fetchone()
        if not r:
            return None
        out = _row(r)
        out["lines"] = self.recipe_lines(rid)
        return out

    def recipe_lines(self, rid: str) -> list[dict]:
        rows = self.db.execute("SELECT pos, raw, heading, qty, qty_max, unit, item, note FROM recipe_ingredients "
                               "WHERE recipe_id=? ORDER BY pos", (rid,)).fetchall()
        depts = dict(self.db.execute("SELECT name, department FROM kitchen_items WHERE department IS NOT NULL").fetchall())
        return [{**dict(r), "heading": bool(r["heading"]), "department": depts.get(key(r["item"] or ""))} for r in rows]

    def recipe_count(self) -> int:
        return self.db.execute("SELECT COUNT(*) FROM recipes").fetchone()[0]

    def _write_lines(self, rid: str, lines: list[dict]) -> None:
        self.db.execute("DELETE FROM recipe_ingredients WHERE recipe_id=?", (rid,))
        self.db.executemany(
            "INSERT INTO recipe_ingredients (recipe_id, pos, raw, heading, qty, qty_max, unit, item, note) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [(rid, i, ln["raw"], bool(ln["heading"]), ln["qty"], ln["qty_max"], ln["unit"], ln["item"], ln["note"])
             for i, ln in enumerate(lines)])

    def _write_photo(self, rid: str, photo: bytes | None) -> None:
        self.db.execute("DELETE FROM recipe_photos WHERE recipe_id=?", (rid,))
        if photo:
            self.db.execute("INSERT INTO recipe_photos (recipe_id, data) VALUES (?, ?)", (rid, photo))
        self.db.execute("UPDATE recipes SET has_photo=? WHERE id=?", (bool(photo), rid))

    def recipe_save(self, fields: dict, rid: str | None = None, photo: bytes | None | bool = False,
                    now: int | None = None) -> str:
        """Add a recipe (rid None) or change one, from the fields given. photo: bytes to set it, None to remove it,
        False to leave it. The ingredients are read again (by the rules) when their text changed."""
        now = int(now or time.time())
        vals = {k: fields[k] for k in FIELDS if k in fields}
        if "categories" in vals:
            vals["categories"] = json.dumps(sorted({str(c).strip() for c in vals["categories"] or [] if str(c).strip()}))
        with self.db:
            if rid is None:
                rid = uuid.uuid4().hex
                if not (vals.get("name") or "").strip():
                    raise ValueError("a recipe needs a name")
                cols = ["id", *vals, "created", "updated_at", "edited_at", "has_photo", "parsed_by"]
                self.db.execute(f"INSERT INTO recipes ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                                (rid, *vals.values(), time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now)), now, now, False, "rules"))
                self._write_lines(rid, parse_lines(vals.get("ingredients") or ""))
            else:
                old = self.db.execute("SELECT ingredients FROM recipes WHERE id=?", (rid,)).fetchone()
                if not old:
                    raise KeyError(rid)
                if "name" in vals and not (vals["name"] or "").strip():
                    raise ValueError("a recipe needs a name")
                if vals:
                    self.db.execute(f"UPDATE recipes SET {', '.join(f'{k}=?' for k in vals)}, updated_at=?, edited_at=? WHERE id=?",
                                    (*vals.values(), now, now, rid))
                if "ingredients" in vals and vals["ingredients"] != old["ingredients"]:
                    self._write_lines(rid, parse_lines(vals["ingredients"] or ""))
                    self.db.execute("UPDATE recipes SET parsed_by='rules' WHERE id=?", (rid,))
            if photo is not False:
                self._write_photo(rid, photo)
        return rid

    def recipe_delete(self, rid: str) -> bool:
        with self.db:
            n = self.db.execute("SELECT COUNT(*) FROM recipes WHERE id=?", (rid,)).fetchone()[0]
            for t, col in (("recipe_ingredients", "recipe_id"), ("recipe_photos", "recipe_id"), ("recipes", "id")):
                self.db.execute(f"DELETE FROM {t} WHERE {col}=?", (rid,))
        return bool(n)

    def recipe_photo(self, rid: str) -> bytes | None:
        r = self.db.execute("SELECT data FROM recipe_photos WHERE recipe_id=?", (rid,)).fetchone()
        return bytes(r["data"]) if r else None

    def recipe_line_set(self, rid: str, pos: int, line: dict) -> None:
        """One ingredient line corrected by hand (quantity, unit, item, note, department)."""
        with self.db:
            n = self.db.execute("SELECT COUNT(*) FROM recipe_ingredients WHERE recipe_id=? AND pos=?", (rid, pos)).fetchone()[0]
            if not n:
                raise KeyError(pos)
            self.db.execute("UPDATE recipe_ingredients SET qty=?, qty_max=?, unit=?, item=?, note=?, heading=? WHERE recipe_id=? AND pos=?",
                            (line.get("qty"), line.get("qty_max"), line.get("unit") or None, (line.get("item") or "").strip(),
                             (line.get("note") or "").strip(), bool(line.get("heading")), rid, pos))
            if line.get("department") and (line.get("item") or "").strip():
                self.item_department_set(line["item"], line["department"])

    # ---- the Paprika import -------------------------------------------------------------------
    def import_plan(self, recipes: list[dict]) -> list[dict]:
        """What importing these would do, one entry per recipe: new | updated (changed in Paprika) | same |
        conflict (changed in Paprika and here) | error."""
        have = {r["paprika_uid"]: dict(r) for r in self.db.execute(
            "SELECT id, paprika_uid, fingerprint, imported_at, edited_at FROM recipes WHERE paprika_uid IS NOT NULL").fetchall()}
        out, seen = [], set()
        for r in recipes:
            if "error" in r:
                out.append({"status": "error", "name": r.get("file") or "?", "error": r["error"]})
                continue
            uid = r.get("paprika_uid")
            if uid and uid in seen:
                out.append({"status": "same", "uid": uid, "name": r["name"], "note": "twice in the file"})
                continue
            seen.add(uid)
            old = have.get(uid) if uid else None
            entry = {"uid": uid, "name": r["name"], "categories": r.get("categories") or [], "photo": bool(r.get("photo"))}
            if not old:
                entry["status"] = "new"
            elif old["fingerprint"] == fingerprint(r):
                entry.update(status="same", id=old["id"])
            elif (old["edited_at"] or 0) > (old["imported_at"] or 0):
                entry.update(status="conflict", id=old["id"])
            else:
                entry.update(status="updated", id=old["id"])
            out.append(entry)
        return out

    def import_recipes(self, recipes: list[dict], overwrite: bool = False, now: int | None = None) -> dict:
        """Import (Paprika's recipes, as paprika.read gives them; photos already made small). New ones are added,
        ones changed in Paprika updated; a conflict only with overwrite. Returns the counts."""
        now = int(now or time.time())
        plan = self.import_plan(recipes)
        counts = {"new": 0, "updated": 0, "same": 0, "conflict": 0, "error": 0, "skipped": 0}
        for r, p in zip(recipes, plan):
            status = p["status"]
            if status == "conflict" and overwrite:
                status = "updated"
            elif status == "conflict":
                counts["skipped"] += 1
                continue
            counts[status] += 1
            if status not in ("new", "updated"):
                continue
            vals = {k: r.get(k) for k in FIELDS}
            vals["categories"] = json.dumps(sorted(set(vals["categories"] or [])))
            vals["rating"] = int(vals["rating"] or 0)
            with self.db:
                if status == "new":
                    rid = uuid.uuid4().hex
                    cols = ["id", *vals, "created", "paprika_uid", "paprika_hash", "fingerprint", "imported_at", "updated_at",
                            "edited_at", "has_photo", "parsed_by"]
                    self.db.execute(f"INSERT INTO recipes ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                                    (rid, *vals.values(), r.get("created") or time.strftime("%Y-%m-%d %H:%M:%S"), r.get("paprika_uid"),
                                     r.get("paprika_hash"), fingerprint(r), now, now, None, False, "rules"))
                else:
                    rid = p["id"]
                    self.db.execute(f"UPDATE recipes SET {', '.join(f'{k}=?' for k in vals)}, paprika_hash=?, fingerprint=?, "
                                    "imported_at=?, updated_at=?, edited_at=NULL, parsed_by='rules' WHERE id=?",
                                    (*vals.values(), r.get("paprika_hash"), fingerprint(r), now, now, rid))
                self._write_lines(rid, parse_lines(r.get("ingredients") or ""))
                if r.get("photo") or status == "updated":
                    self._write_photo(rid, r.get("photo"))
        return counts

    def recipes_reread(self) -> int:
        """When the rules have improved, read again the recipes only the rules have read. A line whose item
        isn't in its own text was fixed by hand, and is kept. Returns how many recipes changed."""
        if str(self.get_meta("ingredient_rules", "")) == str(RULES_VERSION):
            return 0
        rows = self.db.execute("SELECT i.recipe_id, i.pos, i.raw, i.heading, i.qty, i.qty_max, i.unit, i.item, i.note "
                               "FROM recipe_ingredients i JOIN recipes r ON r.id = i.recipe_id "
                               "WHERE r.parsed_by IS DISTINCT FROM 'claude' ORDER BY i.recipe_id, i.pos").fetchall()
        by: dict[str, list[dict]] = {}
        for r in rows:
            by.setdefault(r["recipe_id"], []).append(dict(r))
        changed = 0
        with self.db:
            for rid, lines in by.items():
                new = []
                for ln in lines:
                    item = (ln["item"] or "").strip().lower()
                    if item and item not in ln["raw"].lower():
                        new.append(ln)                          # fixed by hand
                    else:
                        new.append(parse_line(ln["raw"]))
                same = all((a["qty"], a["qty_max"], a["unit"], a["item"], a["note"], bool(a["heading"])) ==
                           (b["qty"], b["qty_max"], b["unit"], b["item"], b["note"], bool(b["heading"])) for a, b in zip(lines, new))
                if not same:
                    self._write_lines(rid, new)
                    changed += 1
            self.set_meta("ingredient_rules", RULES_VERSION)
        return changed

    # ---- reading the ingredients with Claude ----------------------------------------------------
    def recipes_to_parse(self, limit: int = 5) -> list[dict]:
        """Recipes whose ingredients only the rules have read, and how many are left."""
        rows = self.db.execute("SELECT id, name FROM recipes WHERE parsed_by IS DISTINCT FROM 'claude' "
                               "AND trim(coalesce(ingredients, '')) <> '' ORDER BY lower(name) LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]

    def recipes_parse_left(self) -> int:
        return self.db.execute("SELECT COUNT(*) FROM recipes WHERE parsed_by IS DISTINCT FROM 'claude' "
                               "AND trim(coalesce(ingredients, '')) <> ''").fetchone()[0]

    def recipe_parsed(self, rid: str, lines: list[dict], by: str = "claude") -> None:
        """A recipe's lines as Claude read them, and each item's department (kept for every recipe that uses it)."""
        with self.db:
            self._write_lines(rid, lines)
            self.db.execute("UPDATE recipes SET parsed_by=? WHERE id=?", (by, rid))
            for ln in lines:
                if ln.get("department") and not ln.get("heading") and ln.get("item"):
                    self.item_department_set(ln["item"], ln["department"], only_new=True)

    # ---- items ----------------------------------------------------------------------------------
    def item_department_set(self, item: str, department: str, only_new: bool = False) -> None:
        name = key(item)
        if not name:
            return
        with self.db:
            have = self.db.execute("SELECT department FROM kitchen_items WHERE name=?", (name,)).fetchone()
            if have and have["department"] and only_new:
                return
            if have:
                self.db.execute("UPDATE kitchen_items SET department=?, updated_at=? WHERE name=?", (department, int(time.time()), name))
            else:
                self.db.execute("INSERT INTO kitchen_items (name, display, department, updated_at) VALUES (?, ?, ?, ?)",
                                (name, item.strip(), department, int(time.time())))
