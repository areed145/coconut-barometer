"""The week's shopping list: staples due, the week's recipes (scaled to the servings planned), extras, and pantry
items running low, merged into one line per item, sorted by store department.

Merging: lines are matched by item (lowercase, simple plurals folded: "onions" and "onion" are one). Amounts in units
that convert are added up (cups with tablespoons, pounds with ounces); others stay side by side ("1 can + 200 g").
"""
from __future__ import annotations

import datetime as dt
import re

from .ingredients import DEPARTMENTS

VOLUME = {"tsp": 1, "tbsp": 3, "fl oz": 6, "cup": 48, "pint": 96, "quart": 192, "gallon": 768, "ml": 0.2029, "l": 202.88}
WEIGHT = {"oz": 1, "lb": 16, "g": 0.035274, "kg": 35.274}
PACKAGED = {"can", "jar", "bottle", "box"}       # "1 can diced tomatoes" is on the canned aisle, not in produce
NEVER_BUY = {"water", "ice", "ice water", "hot water", "cold water", "warm water", "boiling water"}

# A first guess at an item's department, before Claude (or you) files it. First match wins, by word.
GUESS = [
    ("frozen", ("frozen",)),
    ("pantry", ("broth", "stock", "bouillon", "soup", "coconut milk", "peanut butter", "canned", "evaporated milk",
                "condensed milk", "tomato paste", "tomato sauce", "beans canned")),
    ("meat & seafood", ("beef", "chicken", "pork", "turkey", "sausage", "bacon", "steak", "ribs", "brisket", "chuck", "ground meat",
                        "lamb", "shrimp", "crawfish", "salmon", "fish", "tilapia", "cod", "crab", "thigh", "thighs", "breast", "ham",
                        "chorizo", "short rib", "tenderloin", "roast", "wings", "drumsticks", "scallops", "tuna steak")),
    ("dairy & eggs", ("milk", "butter", "cheese", "cheddar", "parmesan", "mozzarella", "cream", "yogurt", "egg", "eggs", "sour cream",
                      "half-and-half", "buttermilk", "ricotta", "feta", "cotija", "queso", "mascarpone", "ghee")),
    ("bakery", ("bread", "bun", "buns", "tortilla", "tortillas", "pita", "baguette", "rolls", "brioche", "naan", "croissant")),
    ("spices & baking", ("salt", "pepper flakes", "black pepper", "cumin", "paprika", "oregano", "cinnamon", "nutmeg", "chili powder",
                         "seasoning", "spice", "flour", "sugar", "baking soda", "baking powder", "yeast", "vanilla", "cornstarch",
                         "garlic powder", "onion powder", "thyme", "bay leaf", "bay leaves", "cardamom", "coriander", "turmeric",
                         "cayenne", "peppercorns", "cloves ground", "msg", "sesame seeds", "cocoa", "chocolate chips", "extract")),
    ("produce", ("onion", "onions", "garlic", "tomato", "tomatoes", "potato", "potatoes", "pepper", "peppers", "jalapeño", "jalapeno",
                 "poblano", "serrano", "habanero", "lettuce", "romaine", "spinach", "kale", "cabbage", "carrot", "carrots", "celery",
                 "cucumber", "zucchini", "squash", "broccoli", "cauliflower", "mushroom", "mushrooms", "avocado", "lime", "limes",
                 "lemon", "lemons", "orange", "apple", "apples", "banana", "bananas", "berries", "cilantro", "parsley", "basil",
                 "mint", "dill", "rosemary", "scallion", "scallions", "green onion", "green onions", "ginger", "shallot", "leek",
                 "corn", "beans green", "green beans", "asparagus", "sweet potato", "herbs", "chiles", "chile", "chilies")),
    ("deli", ("salami", "prosciutto", "deli", "hummus", "pepperoni")),
    ("beverages", ("wine", "beer", "juice", "soda", "coffee", "tea", "sparkling")),
    ("household", ("paper towels", "foil", "plastic wrap", "parchment", "dish soap", "detergent", "trash bags", "toilet paper")),
    ("pantry", ("oil", "vinegar", "broth", "stock", "rice", "pasta", "noodles", "beans", "can", "sauce", "ketchup", "mustard",
                "mayonnaise", "honey", "syrup", "peanut butter", "oats", "cereal", "soy sauce", "salsa", "tomato paste", "coconut milk",
                "chips", "crackers", "nuts", "almonds", "pecans", "walnuts", "lentils", "quinoa", "breadcrumbs", "panko", "olives")),
]


def week_of(day: dt.date) -> dt.date:
    """The Sunday that starts day's week."""
    return day - dt.timedelta(days=(day.weekday() + 1) % 7)


def key(item: str) -> str:
    """The item as matched: lowercase, single spaces, simple plurals folded."""
    k = re.sub(r"\s+", " ", (item or "").strip().lower())
    words = k.split(" ")
    w = words[-1] if words else ""
    if len(w) > 3 and not w.endswith(("ss", "us", "is")):
        if w.endswith("ies"):
            w = w[:-3] + "y"
        elif w.endswith(("oes", "ches", "shes", "xes")):
            w = w[:-2]
        elif w.endswith("s"):
            w = w[:-1]
    return " ".join([*words[:-1], w]) if words else k


def guess_department(item: str) -> str:
    text = " " + re.sub(r"[^\w\s&'-]", " ", (item or "").lower()) + " "
    for dept, words in GUESS:
        if any(f" {w} " in text for w in words):
            return dept
    return "other"


def _fmt(q: float) -> str:
    for whole in (round(q),):
        if abs(q - whole) < .02:
            return str(int(whole))
    for den in (2, 3, 4, 8):
        num = round(q * den)
        if abs(q - num / den) < .02:
            w, r = divmod(num, den)
            from math import gcd
            g = gcd(r, den)
            frac = f"{r // g}/{den // g}"
            return f"{w} {frac}" if w else frac
    return f"{q:.2f}".rstrip("0").rstrip(".")


def _nice(n: float) -> bool:
    """A cup amount worth writing in cups: whole, or a half, third or quarter."""
    return any(abs(n * d - round(n * d)) < .02 for d in (1, 2, 3, 4)) or n >= 4


def amount_text(amounts: dict) -> str:
    """{('volume', None): 60, ('count', None): 2, ('unit', 'can'): 1} -> '1 1/4 cups + 2 whole + 1 can'."""
    parts = []
    for (kind, unit), q in amounts.items():
        if not q:
            continue
        if kind == "volume":
            if q >= 768 * .99:
                n, name = q / 768, "gallon"
            elif q >= 48 or (q >= 12 and _nice(q / 48)):
                n, name = q / 48, "cup"
            elif q >= 3:
                n, name = q / 3, "tbsp"
            else:
                n, name = q, "tsp"
            parts.append(f"{_fmt(n)} {name + 's' if name in ('gallon', 'cup') and n > 1.01 else name}")
        elif kind == "weight":
            parts.append(f"{_fmt(q / 16)} lb" if q >= 16 else f"{_fmt(q)} oz")
        elif kind == "count":
            # "1 cup + 1/4" reads oddly; a bare count beside a measure is a whole one.
            parts.append(_fmt(q) + (" whole" if len(amounts) > 1 else ""))
        else:
            parts.append(f"{_fmt(q)} {unit}{'s' if q > 1 and not unit.endswith('s') and unit not in ('bunch', 'box', 'dozen') else ('es' if q > 1 and unit in ('bunch', 'box') else '')}")
    return " + ".join(parts)


def _add(amounts: dict, qty: float | None, unit: str | None) -> None:
    if qty is None:
        return
    if unit in VOLUME:
        k, q = ("volume", None), qty * VOLUME[unit]
    elif unit in WEIGHT:
        k, q = ("weight", None), qty * WEIGHT[unit]
    elif not unit:
        k, q = ("count", None), qty
    else:
        k, q = ("unit", unit), qty
    amounts[k] = amounts.get(k, 0) + q


def build(entries: list[dict], items: dict[str, dict], state: dict[str, dict]) -> dict:
    """The list from its entries: each {item, qty, unit, note, source, source_id}. items: what's known of each item by
    key (department, pantry, heb_url, name). state: each line's ticks by key (checked, hidden).
    Returns {departments: [{name, lines: [...]}], have: [...], hidden: [...], counts}."""
    lines: dict[str, dict] = {}
    for e in entries:
        name = (e.get("item") or "").strip()
        k = key(name)
        if not k or k in NEVER_BUY:
            continue
        line = lines.setdefault(k, {"key": k, "item": name, "amounts": {}, "sources": [], "notes": [], "loose": False, "packaged": False})
        line["packaged"] |= e.get("unit") in PACKAGED
        _add(line["amounts"], e.get("qty"), e.get("unit"))
        if e.get("qty") is None:
            line["loose"] = True              # "salt, to taste": some, however much
        src = {"kind": e["source"], "id": e.get("source_id"), "label": e.get("label") or e["source"]}
        if src not in line["sources"]:
            line["sources"].append(src)
        if e.get("note") and e["note"] not in line["notes"]:
            line["notes"].append(e["note"])
    depts: dict[str, list] = {}
    have, hidden, checked = [], [], 0
    for k, line in lines.items():
        info = items.get(k) or {}
        st = state.get(k) or {}
        out = {"key": k, "item": info.get("name") or line["item"], "amount": amount_text(line["amounts"]),
               "sources": line["sources"], "notes": line["notes"][:3],
               "department": info.get("department") or ("pantry" if line["packaged"] and guess_department(line["item"]) == "produce"
                                                        else guess_department(line["item"])),
               "department_known": bool(info.get("department")), "pantry": info.get("pantry"),
               "heb_url": info.get("heb_url"), "checked": bool(st.get("checked")), "hidden": bool(st.get("hidden"))}
        only_pantry = all(s["kind"] == "pantry" for s in line["sources"])
        if out["hidden"]:
            hidden.append(out)
        elif out["pantry"] == "have" and not only_pantry and not out["checked"]:
            have.append(out)
        else:
            depts.setdefault(out["department"], []).append(out)
            checked += out["checked"]
    order = {d: i for i, d in enumerate(DEPARTMENTS)}
    departments = [{"name": d, "lines": sorted(ls, key=lambda x: x["item"].lower())}
                   for d, ls in sorted(depts.items(), key=lambda kv: order.get(kv[0], 99))]
    total = sum(len(d["lines"]) for d in departments)
    return {"departments": departments, "have": sorted(have, key=lambda x: x["item"].lower()),
            "hidden": sorted(hidden, key=lambda x: x["item"].lower()), "counts": {"lines": total, "checked": checked}}


def staple_due(created_week: str, every_weeks: int, week: str) -> bool:
    """Every week, every other week from the week it was added, or every four."""
    every = max(1, int(every_weeks or 1))
    if every == 1:
        return True
    start, this = dt.date.fromisoformat(created_week), dt.date.fromisoformat(week)
    weeks = (this - start).days // 7
    return weeks >= 0 and weeks % every == 0


def as_text(lst: dict) -> str:
    """The list as plain text by department, for pasting into H-E-B's list or a message."""
    out = []
    for d in lst["departments"]:
        todo = [ln for ln in d["lines"] if not ln["checked"]]
        if not todo:
            continue
        out.append(d["name"].upper())
        out += [f"- {ln['item']}{' (' + ln['amount'] + ')' if ln['amount'] else ''}" for ln in todo]
        out.append("")
    return "\n".join(out).strip() + "\n"
