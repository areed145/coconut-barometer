"""The Kitchen's week: staples, the week's recipes and extras, the shopping list's ticks, and the pantry.

Weeks are named by the Sunday they start on (YYYY-MM-DD). Items (kitchen_items) are keyed by shopping.key(): lowercase,
simple plurals folded, so "Onions" in one recipe and "onion" in another are one item, with one department, one pantry
status and one H-E-B link.
"""
from __future__ import annotations

import time
import uuid

from ..kitchen.shopping import key
from .db import Database

PANTRY = ("have", "low", "out")
LOCATIONS = ("pantry", "fridge", "freezer", "other")


class GroceryStore(Database):
    # ---- items ----------------------------------------------------------------------------------
    def items_by_key(self, keys=None) -> dict[str, dict]:
        rows = self.db.execute("SELECT name, display, department, pantry, location, heb_url FROM kitchen_items").fetchall()
        out = {r["name"]: {**dict(r), "name": r["display"] or r["name"]} for r in rows}
        return out if keys is None else {k: out[k] for k in keys if k in out}

    def item_set(self, item: str, **fields) -> str:
        """Change what's known of an item (department, pantry, location, heb_url, display), adding it if new.
        A field given as None is cleared; one not given is left."""
        k = key(item)
        if not k:
            raise ValueError("an item needs a name")
        allowed = {f: v for f, v in fields.items() if f in ("department", "pantry", "location", "heb_url", "display")}
        now = int(time.time())
        with self.db:
            have = self.db.execute("SELECT 1 FROM kitchen_items WHERE name=?", (k,)).fetchone()
            if not have:
                self.db.execute("INSERT INTO kitchen_items (name, display, updated_at) VALUES (?, ?, ?)", (k, item.strip(), now))
            if allowed:
                self.db.execute(f"UPDATE kitchen_items SET {', '.join(f'{f}=?' for f in allowed)}, updated_at=? WHERE name=?",
                                (*allowed.values(), now, k))
        return k

    def item_names(self, limit: int = 2000) -> list[str]:
        """Every item seen (recipes, staples, extras, pantry), for suggestions while typing."""
        rows = self.db.execute(
            "SELECT DISTINCT lower(trim(item)) AS i FROM recipe_ingredients WHERE NOT heading AND trim(coalesce(item, '')) <> '' "
            "UNION SELECT lower(item) FROM staples UNION SELECT lower(item) FROM list_extras "
            "UNION SELECT coalesce(lower(display), name) FROM kitchen_items ORDER BY 1 LIMIT ?", (limit,)).fetchall()
        return [r[0] for r in rows if r[0] and len(r[0]) <= 60]

    # ---- staples --------------------------------------------------------------------------------
    def staples(self) -> list[dict]:
        rows = self.db.execute("SELECT id, item, qty, unit, note, every_weeks, created_week FROM staples ORDER BY lower(item)").fetchall()
        return [dict(r) for r in rows]

    def staple_add(self, item: str, qty, unit, note: str, every_weeks: int, week: str) -> str:
        sid = uuid.uuid4().hex
        with self.db:
            self.db.execute("INSERT INTO staples (id, item, qty, unit, note, every_weeks, created_week, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                            (sid, item.strip(), qty, unit or None, (note or "").strip(), int(every_weeks or 1), week, int(time.time())))
        return sid

    def staple_update(self, sid: str, **fields) -> None:
        allowed = {f: v for f, v in fields.items() if f in ("item", "qty", "unit", "note", "every_weeks", "created_week")}
        if not self.db.execute("SELECT 1 FROM staples WHERE id=?", (sid,)).fetchone():
            raise KeyError(sid)
        if allowed:
            with self.db:
                self.db.execute(f"UPDATE staples SET {', '.join(f'{f}=?' for f in allowed)} WHERE id=?", (*allowed.values(), sid))

    def staple_delete(self, sid: str) -> None:
        with self.db:
            self.db.execute("DELETE FROM staples WHERE id=?", (sid,))

    # ---- the week's recipes -----------------------------------------------------------------------
    def week_recipes(self, week: str) -> list[dict]:
        rows = self.db.execute(
            "SELECT w.recipe_id, w.servings, w.day, w.cooked, w.added_by, r.name, r.servings AS recipe_servings, r.has_photo, "
            "r.updated_at FROM week_recipes w JOIN recipes r ON r.id = w.recipe_id WHERE w.week=? ORDER BY w.added_at", (week,)).fetchall()
        return [{**dict(r), "cooked": bool(r["cooked"]), "has_photo": bool(r["has_photo"])} for r in rows]

    def week_recipe_add(self, week: str, rid: str, servings: float | None, by: str = "") -> None:
        if not self.db.execute("SELECT 1 FROM recipes WHERE id=?", (rid,)).fetchone():
            raise KeyError(rid)
        with self.db:
            if self.db.execute("SELECT 1 FROM week_recipes WHERE week=? AND recipe_id=?", (week, rid)).fetchone():
                return
            self.db.execute("INSERT INTO week_recipes (week, recipe_id, servings, day, cooked, added_by, added_at) VALUES (?, ?, ?, NULL, FALSE, ?, ?)",
                            (week, rid, servings, by, int(time.time())))

    def week_recipe_update(self, week: str, rid: str, **fields) -> None:
        allowed = {f: v for f, v in fields.items() if f in ("servings", "day", "cooked")}
        if not self.db.execute("SELECT 1 FROM week_recipes WHERE week=? AND recipe_id=?", (week, rid)).fetchone():
            raise KeyError(rid)
        if allowed:
            with self.db:
                self.db.execute(f"UPDATE week_recipes SET {', '.join(f'{f}=?' for f in allowed)} WHERE week=? AND recipe_id=?",
                                (*allowed.values(), week, rid))

    def week_recipe_remove(self, week: str, rid: str) -> None:
        with self.db:
            self.db.execute("DELETE FROM week_recipes WHERE week=? AND recipe_id=?", (week, rid))

    def recipe_history(self, rid: str) -> list[str]:
        """The weeks a recipe was planned, newest first."""
        return [r[0] for r in self.db.execute("SELECT week FROM week_recipes WHERE recipe_id=? ORDER BY week DESC", (rid,)).fetchall()]

    def recipes_last_planned(self) -> dict[str, str]:
        return {r[0]: r[1] for r in self.db.execute("SELECT recipe_id, max(week) FROM week_recipes GROUP BY recipe_id").fetchall()}

    # ---- extras ---------------------------------------------------------------------------------
    def extras(self, week: str) -> list[dict]:
        rows = self.db.execute("SELECT id, item, qty, unit, note, added_by, added_at FROM list_extras WHERE week=? ORDER BY added_at",
                               (week,)).fetchall()
        return [dict(r) for r in rows]

    def extra_add(self, week: str, item: str, qty=None, unit=None, note: str = "", by: str = "") -> str:
        eid = uuid.uuid4().hex
        with self.db:
            self.db.execute("INSERT INTO list_extras (id, week, item, qty, unit, note, added_by, added_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                            (eid, week, item.strip()[:200], qty, unit or None, (note or "").strip()[:300], by, int(time.time())))
        return eid

    def extra_delete(self, eid: str) -> None:
        with self.db:
            self.db.execute("DELETE FROM list_extras WHERE id=?", (eid,))

    # ---- the list's ticks -----------------------------------------------------------------------
    def list_state(self, week: str) -> dict[str, dict]:
        rows = self.db.execute("SELECT key, checked, hidden FROM list_state WHERE week=?", (week,)).fetchall()
        return {r["key"]: {"checked": bool(r["checked"]), "hidden": bool(r["hidden"])} for r in rows}

    def list_state_set(self, week: str, k: str, checked: bool | None = None, hidden: bool | None = None, by: str = "") -> None:
        """Tick (or hide) a line. Ticking an item kept in the pantry marks it as had."""
        with self.db:
            old = self.db.execute("SELECT checked, hidden FROM list_state WHERE week=? AND key=?", (week, k)).fetchone()
            c = bool(old["checked"]) if old and checked is None else bool(checked)
            h = bool(old["hidden"]) if old and hidden is None else bool(hidden)
            self.db.execute("DELETE FROM list_state WHERE week=? AND key=?", (week, k))
            self.db.execute("INSERT INTO list_state (week, key, checked, hidden, \"at\", \"by\") VALUES (?, ?, ?, ?, ?, ?)",
                            (week, k, c, h, int(time.time()), by))
            if checked:
                self.db.execute("UPDATE kitchen_items SET pantry='have', updated_at=? WHERE name=? AND pantry IS NOT NULL",
                                (int(time.time()), k))

    def list_clear_checked(self, week: str) -> None:
        with self.db:
            self.db.execute("UPDATE list_state SET checked=FALSE WHERE week=?", (week,))

    # ---- pantry ---------------------------------------------------------------------------------
    def pantry(self) -> list[dict]:
        rows = self.db.execute("SELECT name, display, department, pantry, location, heb_url, updated_at FROM kitchen_items "
                               "WHERE pantry IS NOT NULL ORDER BY coalesce(location, 'other'), lower(coalesce(display, name))").fetchall()
        return [{**dict(r), "key": r["name"], "name": r["display"] or r["name"]} for r in rows]

    # ---- what goes on the list --------------------------------------------------------------------
    def shopping_entries(self, week: str, staple_due) -> list[dict]:
        """Every line wanted this week, before merging: staples due, the week's recipes scaled, extras, pantry low or out."""
        entries = []
        for s in self.staples():
            if staple_due(s["created_week"], s["every_weeks"], week):
                entries.append({"item": s["item"], "qty": s["qty"], "unit": s["unit"], "note": s["note"], "source": "staple",
                                "source_id": s["id"], "label": "staple"})
        for wr in self.week_recipes(week):
            base = _number(wr["recipe_servings"])
            factor = (wr["servings"] / base) if (wr["servings"] and base) else 1
            for ln in self.recipe_lines(wr["recipe_id"]):
                if ln["heading"] or not (ln["item"] or "").strip():
                    continue
                entries.append({"item": ln["item"], "qty": None if ln["qty"] is None else ln["qty"] * factor, "unit": ln["unit"],
                                "note": ln["note"], "source": "recipe", "source_id": wr["recipe_id"], "label": wr["name"]})
        for e in self.extras(week):
            entries.append({"item": e["item"], "qty": e["qty"], "unit": e["unit"], "note": e["note"], "source": "extra",
                            "source_id": e["id"], "label": "added" + (f" by {e['added_by']}" if e["added_by"] else "")})
        for p in self.pantry():
            if p["pantry"] in ("low", "out"):
                entries.append({"item": p["name"], "qty": None, "unit": None, "note": "", "source": "pantry", "source_id": p["key"],
                                "label": f"pantry: {p['pantry']}"})
        return entries


def _number(text) -> float | None:
    import re

    m = re.search(r"\d+(?:\.\d+)?", str(text or ""))
    return float(m.group()) if m else None
