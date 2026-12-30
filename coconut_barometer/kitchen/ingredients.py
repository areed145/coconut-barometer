"""Ingredient lines, read into quantity, unit, item and note.

"1 1/2 cups all-purpose flour, sifted" -> qty 1.5, unit "cup", item "all-purpose flour", note "sifted".

parse_line() does it with rules, offline and at once, for every line at import. It gets the common shapes
right (fractions, mixed numbers, ranges, a size in brackets, "to taste"), and leaves anything else whole in
`item`. Claude reads them again on request (claude_parse) for the item's plain grocery name and its HEB
department, which the shopping list merges and sorts by.
"""
from __future__ import annotations

import json
import re

VULGAR = {"½": .5, "⅓": 1 / 3, "⅔": 2 / 3, "¼": .25, "¾": .75, "⅕": .2, "⅖": .4, "⅗": .6, "⅘": .8, "⅙": 1 / 6,
          "⅚": 5 / 6, "⅛": .125, "⅜": .375, "⅝": .625, "⅞": .875}

# Each unit's name in the list, and the ways recipes write it (lowercase, without a trailing dot).
UNITS = {
    "tsp": ("tsp", "tsps", "t", "teaspoon", "teaspoons"),
    "tbsp": ("tbsp", "tbsps", "tbs", "tbl", "tbl.", "T", "tablespoon", "tablespoons"),
    "cup": ("cup", "cups", "c"),
    "fl oz": ("fl oz", "fl. oz", "fluid ounce", "fluid ounces"),
    "pint": ("pint", "pints", "pt"),
    "quart": ("quart", "quarts", "qt"),
    "gallon": ("gallon", "gallons", "gal"),
    "ml": ("ml", "milliliter", "milliliters", "millilitre", "millilitres"),
    "l": ("l", "liter", "liters", "litre", "litres"),
    "oz": ("oz", "ounce", "ounces"),
    "lb": ("lb", "lbs", "pound", "pounds"),
    "g": ("g", "gram", "grams", "gr"),
    "kg": ("kg", "kilogram", "kilograms"),
    "clove": ("clove", "cloves"),
    "can": ("can", "cans"),
    "jar": ("jar", "jars"),
    "package": ("package", "packages", "pkg", "packet", "packets"),
    "bunch": ("bunch", "bunches"),
    "head": ("head", "heads"),
    "stalk": ("stalk", "stalks"),
    "sprig": ("sprig", "sprigs"),
    "slice": ("slice", "slices"),
    "stick": ("stick", "sticks"),
    "pinch": ("pinch", "pinches"),
    "dash": ("dash", "dashes"),
    "piece": ("piece", "pieces"),
    "bag": ("bag", "bags"),
    "pack": ("pack", "packs"),
    "rack": ("rack", "racks"),
    "ear": ("ear", "ears"),
    "box": ("box", "boxes"),
    "bottle": ("bottle", "bottles"),
    "container": ("container", "containers"),
    "dozen": ("dozen", "dozen"),
}
# Raised whenever the rules read lines better: recipes only the rules have read are read again when it changes.
RULES_VERSION = 2

# "T" is tablespoon and "t" teaspoon only when written that way; everything else matches without case.
_EXACT = {"T": "tbsp", "t": "tsp"}
_ALIASES = {a.lower(): u for u, names in UNITS.items() for a in names if a not in _EXACT}
_UNIT_RE = "|".join(sorted((re.escape(a) for a in [*_ALIASES, *_EXACT]), key=len, reverse=True))

# The departments a shopping list is sorted into (roughly how an HEB is laid out).
DEPARTMENTS = ("produce", "meat & seafood", "deli", "bakery", "dairy & eggs", "frozen", "pantry", "spices & baking",
               "beverages", "household", "other")

_NUM = r"(?:\d+\s+\d+/\d+|\d+/\d+|\d+(?:\.\d+)?|\.\d+)"
_QTY = re.compile(rf"^\s*(?P<a>{_NUM}\s*[{''.join(VULGAR)}]?|[{''.join(VULGAR)}])"
                  rf"(?:\s*(?:-|–|to|or)\s*(?P<b>{_NUM}\s*[{''.join(VULGAR)}]?|[{''.join(VULGAR)}]))?")
_SIZE = re.compile(r"^\s*\(([^)]*)\)\s*")                       # "(14 oz) can", "(about 2 cups)"
_UNIT = re.compile(rf"^\s*(?P<u>{_UNIT_RE})\.?(?=\s|$|,|/)\s*(?:of\s+)?", re.IGNORECASE)
_ALT = re.compile(r"^/\s*(\d+(?:\.\d+)?\s*(?:g|kg|ml|l|oz)\b)\s*", re.IGNORECASE)   # "½ teaspoon/2g cinnamon": the metric aside
_SIZE_WORD = re.compile(r"^(?P<w>(?:extra[- ])?(?:small|medium|large|big|jumbo)(?: size| sized)?)\s+(?=\S)", re.IGNORECASE)
_LEAD = re.compile(r"^\s*(?:about|approx\.?|approximately|roughly|heaping|scant|generous|a|an)\s+", re.IGNORECASE)
_HEADING = re.compile(r"^\s*(?:for the\s+)?[^\d,]{1,40}:\s*$", re.IGNORECASE)


def number(text: str) -> float | None:
    """'1 1/2' -> 1.5, '¾' -> .75, '2½' -> 2.5, '.5' -> .5."""
    text = (text or "").strip()
    if not text:
        return None
    total = 0.0
    if text[-1] in VULGAR:
        total, text = VULGAR[text[-1]], text[:-1].strip()
        if not text:
            return total
    for part in text.split():
        if "/" in part:
            n, d = part.split("/", 1)
            if not float(d):
                return None
            total += float(n) / float(d)
        else:
            total += float(part)
    return total


def unit_of(word: str) -> str | None:
    word = (word or "").strip().rstrip(".")
    if word in _EXACT:
        return _EXACT[word]
    return _ALIASES.get(word.lower())


def is_heading(line: str) -> bool:
    """'For the sauce:', 'DRESSING', 'Topping:': a heading inside the ingredients, not one to buy."""
    s = line.strip()
    if not s:
        return False
    if _HEADING.match(s):
        return True
    letters = re.sub(r"[^A-Za-z]", "", s)
    return len(letters) >= 3 and s.upper() == s and not re.search(r"\d", s)


def _split_note(text: str) -> tuple[str, str]:
    """At the first comma outside brackets: "seasoning (Tony's, Zatarain's), to taste" -> the seasoning, "to taste"."""
    depth = 0
    for i, c in enumerate(text):
        if c == "(":
            depth += 1
        elif c == ")":
            depth = max(0, depth - 1)
        elif c == "," and not depth:
            return text[:i], text[i + 1:]
    return text, ""


def parse_line(line: str) -> dict:
    """One ingredient line: {raw, heading, qty, qty_max, unit, item, note}. Whatever can't be read stays in item."""
    raw = (line or "").strip()
    out = {"raw": raw, "heading": False, "qty": None, "qty_max": None, "unit": None, "item": "", "note": ""}
    if not raw:
        return out
    if is_heading(raw):
        out.update(heading=True, item=raw.rstrip(":").strip())
        return out
    rest = re.sub(r"^[-•*·▢□]\s*", "", raw)
    rest = _LEAD.sub("", rest, count=1)
    rest = re.sub(r"\((?:e?s)\)", "", rest)          # "Egg(s)" -> "Egg"
    m = _QTY.match(rest)
    if m:
        try:
            out["qty"] = number(m["a"])
            out["qty_max"] = number(m["b"]) if m["b"] else None
        except (ValueError, ZeroDivisionError):
            out["qty"] = out["qty_max"] = None
        if out["qty"] is not None:
            rest = rest[m.end():]
    size = _SIZE.match(rest)
    if size:                                    # "(14 oz) can of tomatoes": the size goes in the note
        rest = rest[size.end():]
    u = _UNIT.match(rest)
    if u and (out["qty"] is not None or u["u"].lower() in ("pinch", "dash")):
        unit = unit_of(u["u"])
        nxt = rest[u.end():u.end() + 1]
        # "t"/"c"/"g"/"l" alone only after a number, and never as the start of a word ("garlic", "c" in "cups" is fine)
        if unit and not (len(u["u"]) == 1 and out["qty"] is None):
            out["unit"], rest = unit, rest[u.end():]
            if nxt == "":
                rest = ""
    alt = _ALT.match(rest)
    if alt:
        rest = rest[alt.end():]
    sized = _SIZE_WORD.match(rest) if out["qty"] is not None else None
    if sized:                                   # "1 large onion": buy an onion; "large" is a note
        rest = rest[sized.end():]
    item, note = _split_note(rest)
    item = re.sub(r"\s+", " ", item).strip(" -–")
    notes = [n for n in (sized and sized["w"].lower(), size and size.group(1).strip(), alt and alt.group(1), note.strip()) if n]
    # a bracket at the end of the item is a note too: "butter (softened)"
    tail = re.search(r"\s*\(([^)]*)\)\s*$", item)
    if tail and tail.start() > 0:
        notes.append(tail.group(1).strip())
        item = item[:tail.start()].strip()
    if re.search(r"\bto taste\b", item, re.IGNORECASE) and out["qty"] is None:
        item = re.sub(r",?\s*\bto taste\b", "", item, flags=re.IGNORECASE).strip()
        notes.append("to taste")
    out["item"], out["note"] = item or raw, ", ".join(notes)
    return out


def parse_lines(text: str) -> list[dict]:
    """A recipe's ingredients, one per non-empty line."""
    return [parse_line(line) for line in (text or "").splitlines() if line.strip()]


# ---- Claude ----------------------------------------------------------------------------------

PROMPT = """You read recipe ingredient lines for a grocery list. For each line, give:
- qty: the amount as a number (1 1/2 -> 1.5), or null; qty_max: the top of a range ("2-3") or null
- unit: one of {units}, or null when it's a count ("3 eggs") or there's none
- item: the plain thing you'd buy at the store, singular and lowercase, without prep words
  ("2 cloves garlic, minced" -> "garlic"; "1 (14 oz) can diced tomatoes" -> "diced tomatoes"; "kosher salt" -> "kosher salt")
- note: the rest (prep, size, "to taste", "divided"), or ""
- department: where it is in an H-E-B grocery store, one of {departments}
- heading: true only for a section heading such as "For the sauce:", which isn't something to buy
Answer with the tool, one entry per line, in the same order.

Lines:
{lines}"""

TOOL = {
    "name": "ingredients",
    "description": "The ingredient lines, read.",
    "input_schema": {"type": "object", "required": ["lines"], "properties": {"lines": {"type": "array", "items": {
        "type": "object", "required": ["n", "item"],
        "properties": {"n": {"type": "integer", "description": "the line's number"},
                       "qty": {"type": ["number", "null"]}, "qty_max": {"type": ["number", "null"]},
                       "unit": {"type": ["string", "null"]}, "item": {"type": "string"}, "note": {"type": "string"},
                       "department": {"type": "string"}, "heading": {"type": "boolean"}}}}}},
}


class ParseError(RuntimeError):
    pass


def can_parse(cfg: dict) -> bool:
    v = cfg.get("vision") or {}
    return v.get("provider") in ("claude", "anthropic") and bool(v.get("api_key"))


def _client(cfg: dict):
    import anthropic

    v = cfg["vision"]
    return anthropic.Anthropic(api_key=v["api_key"], max_retries=2, **({"base_url": v["base_url"]} if v.get("base_url") else {}))


def claude_parse(cfg: dict, lines: list[str], create=None) -> list[dict]:
    """Lines read by Claude: one dict per line, as parse_line's, plus department. create: messages.create, or a
    stand-in for tests. A line Claude skipped keeps the rules' reading."""
    if not lines:
        return []
    if create is None:
        if not can_parse(cfg):
            raise ParseError("needs the Anthropic key in Settings → Vision (provider claude)")
        create = _client(cfg).messages.create
    from .. import activity

    prompt = PROMPT.format(units=", ".join(UNITS), departments=", ".join(DEPARTMENTS),
                           lines="\n".join(f"{i}. {json.dumps(line, ensure_ascii=False)}" for i, line in enumerate(lines, 1)))
    with activity.log.call("vision", "ingredients", f"{len(lines)} lines") as call:
        resp = create(model=cfg["vision"]["model"], max_tokens=200 + 120 * len(lines), tools=[TOOL],
                      tool_choice={"type": "tool", "name": "ingredients"}, messages=[{"role": "user", "content": prompt}])
        call["status"] = resp.stop_reason
    use = next((b for b in resp.content if getattr(b, "type", "") == "tool_use"), None)
    if use is None:
        raise ParseError("Claude didn't read the ingredients")
    by_n = {}
    for e in (dict(use.input).get("lines") or []):
        try:
            by_n[int(e.get("n"))] = e
        except (TypeError, ValueError):
            continue
    out = []
    for i, line in enumerate(lines, 1):
        base = parse_line(line)
        e = by_n.get(i)
        if e is None:
            out.append({**base, "department": None})
            continue
        unit = e.get("unit")
        unit = unit if unit in UNITS else unit_of(unit or "")
        dept = (e.get("department") or "").strip().lower()
        out.append({**base, "heading": bool(e.get("heading")), "qty": _num(e.get("qty")), "qty_max": _num(e.get("qty_max")),
                    "unit": unit, "item": (e.get("item") or base["item"]).strip()[:200],
                    "note": (e.get("note") or "").strip()[:300], "department": dept if dept in DEPARTMENTS else None})
    return out


def _num(v):
    try:
        return None if v is None else float(v)
    except (TypeError, ValueError):
        return None
