"""The Kitchen: Paprika files in and out, ingredient lines read, re-imports, and the API."""
import base64
import gzip
import io
import json
import os
import tempfile
import unittest
import zipfile
from types import SimpleNamespace

from fastapi.testclient import TestClient
from PIL import Image

from fakes import FakeFlickr, FakeVision, CFG
from coconut_barometer.config import from_dict
from coconut_barometer.kitchen import ingredients as I
from coconut_barometer.kitchen import paprika as P
from coconut_barometer.kitchen import web as W
from coconut_barometer.store import Store
from coconut_barometer.web.app import create_app
from coconut_barometer.web.security import hash_password

PASSWORD = "correct horse battery"


def jpeg(w=40, h=30) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (w, h), (200, 80, 40)).save(out, "JPEG")
    return out.getvalue()


def paprika_json(uid="A1", name="Chili", ingredients="2 lb ground beef\n1 (14 oz) can kidney beans, drained", photo=None, **kw):
    return {"uid": uid, "name": name, "ingredients": ingredients, "directions": "Brown.\nSimmer.", "notes": "", "servings": "6",
            "prep_time": "10 min", "cook_time": "1 hr", "total_time": "", "source": "Mom", "source_url": "", "image_url": "",
            "categories": ["Dinner", "Beef"], "rating": 4, "difficulty": "", "nutritional_info": "", "description": "",
            "created": "2022-01-02 03:04:05", "hash": "H" + uid, "photo_data": base64.b64encode(photo).decode() if photo else None, **kw}


def export(*recipes) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for r in recipes:
            z.writestr(f"{r['name']}.paprikarecipe", gzip.compress(json.dumps(r).encode()))
    return buf.getvalue()


class IngredientsTest(unittest.TestCase):
    def test_common_lines(self):
        cases = {
            "1 1/2 cups all-purpose flour, sifted": (1.5, None, "cup", "all-purpose flour", "sifted"),
            "2-3 cloves garlic, minced": (2, 3, "clove", "garlic", "minced"),
            "1 (14 oz) can diced tomatoes": (1, None, "can", "diced tomatoes", "14 oz"),
            "½ tsp kosher salt": (.5, None, "tsp", "kosher salt", ""),
            "2½ lbs chicken thighs": (2.5, None, "lb", "chicken thighs", ""),
            "1 T butter (softened)": (1, None, "tbsp", "butter", "softened"),
            "1 t vanilla": (1, None, "tsp", "vanilla", ""),
            "3 large eggs": (3, None, None, "eggs", "large"),
            "1 medium onion, diced": (1, None, None, "onion", "medium, diced"),
            "4 Egg(s), large, about 225 g": (4, None, None, "Egg", "large, about 225 g"),
            "½ teaspoon/2g ground cinnamon": (.5, None, "tsp", "ground cinnamon", "2g"),
            "2 Rack baby back pork ribs": (2, None, "rack", "baby back pork ribs", ""),
            "6 ears corn, shucked": (6, None, "ear", "corn", "shucked"),
            "garlic powder": (None, None, None, "garlic powder", ""),
            "Salt and pepper to taste": (None, None, None, "Salt and pepper", "to taste"),
            "about 2 c. milk": (2, None, "cup", "milk", ""),
            "1 Tablespoon Cajun seasoning (Tony Chachere's, Zatarain's)": (1, None, "tbsp", "Cajun seasoning", "Tony Chachere's, Zatarain's"),
            "4 Tablespoons unsalted butter (1/2 stick) ": (4, None, "tbsp", "unsalted butter", "1/2 stick"),
        }
        for line, (qty, qmax, unit, item, note) in cases.items():
            p = I.parse_line(line)
            self.assertEqual((p["qty"], p["qty_max"], p["unit"], p["item"], p["note"]), (qty, qmax, unit, item, note), line)
            self.assertFalse(p["heading"], line)

    def test_headings(self):
        for line in ("For the sauce:", "DRESSING", "Topping:"):
            self.assertTrue(I.parse_line(line)["heading"], line)
        self.assertFalse(I.parse_line("2 CUPS RICE")["heading"])

    def test_claude_reading_keeps_the_rules_where_it_says_nothing(self):
        said = {"lines": [{"n": 1, "qty": 2, "unit": "cloves", "item": "garlic", "note": "minced", "department": "produce"},
                          {"n": 9, "item": "nonsense"}]}
        resp = SimpleNamespace(stop_reason="tool_use", content=[SimpleNamespace(type="tool_use", input=said)])
        cfg = {"vision": {"provider": "claude", "api_key": "k", "model": "m"}}
        out = I.claude_parse(cfg, ["2 garlic cloves, minced", "1 cup rice"], create=lambda **kw: resp)
        self.assertEqual((out[0]["unit"], out[0]["item"], out[0]["department"]), ("clove", "garlic", "produce"))
        self.assertEqual((out[1]["qty"], out[1]["unit"], out[1]["item"], out[1]["department"]), (1, "cup", "rice", None))


class PaprikaTest(unittest.TestCase):
    def test_reads_an_export_and_writes_it_back(self):
        pic = jpeg()
        recipes = list(P.read(io.BytesIO(export(paprika_json(photo=pic), paprika_json("B2", "Salad")))))
        self.assertEqual([r["name"] for r in recipes], ["Chili", "Salad"])
        self.assertEqual(recipes[0]["photo"], pic)
        self.assertEqual(recipes[0]["categories"], ["Beef", "Dinner"])
        one = P.recipe_file({**recipes[0], "id": "x"}, pic)
        again = next(P.read(io.BytesIO(one)))
        self.assertEqual((again["name"], again["paprika_uid"], again["ingredients"], again["photo"]),
                         ("Chili", "A1", recipes[0]["ingredients"], pic))
        many = P.recipes_file([({**r, "id": r["paprika_uid"]}, None) for r in recipes])
        self.assertEqual([r["name"] for r in P.read(io.BytesIO(many))], ["Chili", "Salad"])

    def test_a_bad_recipe_doesnt_stop_the_rest(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("bad.paprikarecipe", b"\x1f\x8bnot gzip")
            z.writestr("good.paprikarecipe", gzip.compress(json.dumps(paprika_json()).encode()))
        out = list(P.read(io.BytesIO(buf.getvalue())))
        self.assertIn("error", out[0])
        self.assertEqual(out[1]["name"], "Chili")

    def test_not_a_paprika_file(self):
        with self.assertRaises(P.PaprikaError):
            list(P.read(io.BytesIO(b"hello")))


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.db = Store(os.path.join(tempfile.mkdtemp(), "db.duckdb"))

    def test_import_again_updates_and_keeps_edits_unless_told(self):
        first = [P.recipe_from_json(paprika_json()), P.recipe_from_json(paprika_json("B2", "Salad", "1 head lettuce"))]
        self.assertEqual(self.db.import_recipes(first, now=100)["new"], 2)
        chili = next(r for r in self.db.recipes_list() if r["name"] == "Chili")
        lines = self.db.recipe(chili["id"])["lines"]
        self.assertEqual((lines[0]["qty"], lines[0]["unit"], lines[0]["item"]), (2, "lb", "ground beef"))

        changed = [P.recipe_from_json(paprika_json(ingredients="3 lb ground beef")), first[1]]
        self.assertEqual([p["status"] for p in self.db.import_plan(changed)], ["updated", "same"])
        self.db.import_recipes(changed, now=200)
        self.assertEqual(self.db.recipe(chili["id"])["lines"][0]["qty"], 3)

        self.db.recipe_save({"notes": "less salt"}, chili["id"], now=300)            # edited here...
        again = [P.recipe_from_json(paprika_json(ingredients="4 lb ground beef"))]  # ...and in Paprika
        self.assertEqual(self.db.import_plan(again)[0]["status"], "conflict")
        self.assertEqual(self.db.import_recipes(again, now=400)["skipped"], 1)
        self.assertEqual(self.db.recipe(chili["id"])["notes"], "less salt")
        self.db.import_recipes(again, overwrite=True, now=500)
        self.assertEqual(self.db.recipe(chili["id"])["lines"][0]["qty"], 4)

    def test_search_and_categories(self):
        self.db.import_recipes([P.recipe_from_json(paprika_json()), P.recipe_from_json(paprika_json("B2", "Salad", "1 head lettuce", categories=["Sides"]))])
        self.assertEqual([r["name"] for r in self.db.recipes_list("lettuce")], ["Salad"])
        self.assertEqual([r["name"] for r in self.db.recipes_list(category="Beef")], ["Chili"])
        self.assertEqual({c["name"]: c["count"] for c in self.db.recipe_categories()}, {"Beef": 1, "Dinner": 1, "Sides": 1})

    def test_claude_reading_saves_departments(self):
        rid = self.db.recipe_save({"name": "Toast", "ingredients": "2 slices bread"})
        self.assertEqual(self.db.recipes_parse_left(), 1)
        self.db.recipe_parsed(rid, [{**I.parse_line("2 slices bread"), "item": "bread", "department": "bakery"}])
        self.assertEqual(self.db.recipes_parse_left(), 0)
        self.assertEqual(self.db.recipe(rid)["lines"][0]["department"], "bakery")


class WebRecipeTest(unittest.TestCase):
    def test_schema_org_recipe(self):
        page = """<html><script type="application/ld+json">{"@context":"https://schema.org","@graph":[{"@type":"WebPage"},
        {"@type":"Recipe","name":"Queso","recipeIngredient":["1 lb Velveeta","1 can Rotel"],"recipeYield":["8","8 servings"],
        "totalTime":"PT1H15M","recipeInstructions":[{"@type":"HowToStep","text":"Melt."},{"@type":"HowToStep","text":"Stir &amp; serve."}],
        "image":["/q.jpg"],"author":{"@type":"Person","name":"Ana"},"recipeCategory":"Dip"}]}</script></html>"""
        r = W.recipe_from_html(page, "https://example.com/queso")
        self.assertEqual((r["name"], r["servings"], r["total_time"], r["source"]), ("Queso", "8", "1 hr 15 min", "Ana"))
        self.assertEqual(r["ingredients"], "1 lb Velveeta\n1 can Rotel")
        self.assertEqual(r["directions"], "Melt.\nStir & serve.")
        self.assertEqual(r["image_url"], "https://example.com/q.jpg")

    def test_private_addresses_arent_fetched(self):
        for url in ("http://127.0.0.1/x", "http://localhost/x", "file:///etc/passwd"):
            with self.assertRaises(W.WebRecipeError):
                W.fetch(url)


class ApiTest(unittest.TestCase):
    def setUp(self):
        path = os.path.join(tempfile.mkdtemp(), "db.duckdb")
        store = Store(path)
        store.set_password_hash("owner", hash_password(PASSWORD))
        store.close()
        cfg = from_dict({**CFG, "database": path, "web": {"allowed_hosts": ["testserver"]}})
        app = create_app(cfg, FakeFlickr(), provider_factory=lambda: FakeVision("m1"), scheduler=False, background=False)
        self.c = TestClient(app, base_url="https://testserver")

    def login(self):
        return {"X-CSRF-Token": self.c.post("/api/auth/login", json={"username": "owner", "password": PASSWORD}).json()["csrf"]}

    def test_signed_in_only(self):
        self.assertEqual(self.c.get("/api/kitchen/recipes").status_code, 401)

    def test_import_preview_then_apply_then_export(self):
        h = self.login()
        data = export(paprika_json(photo=jpeg(3000, 2000)), paprika_json("B2", "Salad", "1 head lettuce"))
        plan = self.c.post("/api/kitchen/import", content=data, headers=h).json()
        self.assertEqual(plan["counts"]["new"], 2)
        self.assertEqual(self.c.get("/api/kitchen/recipes", headers=h).json()["total"], 0)       # a preview saves nothing
        done = self.c.post("/api/kitchen/import?apply=true", content=data, headers=h).json()
        self.assertEqual(done["counts"]["new"], 2)
        listing = self.c.get("/api/kitchen/recipes").json()
        chili = next(r for r in listing["recipes"] if r["name"] == "Chili")
        self.assertTrue(chili["has_photo"])
        pic = self.c.get(f"/api/kitchen/recipes/{chili['id']}/photo")
        self.assertEqual(max(Image.open(io.BytesIO(pic.content)).size), 1600)                    # made a sensible size
        again = self.c.post("/api/kitchen/import", content=data, headers=h).json()
        self.assertEqual(again["counts"]["same"], 2)
        out = self.c.get(f"/api/kitchen/recipes/{chili['id']}/paprika")
        self.assertIn("Chili.paprikarecipe", out.headers["content-disposition"])
        self.assertEqual(next(P.read(io.BytesIO(out.content)))["name"], "Chili")
        whole = self.c.get("/api/kitchen/export")
        self.assertEqual(len(list(P.read(io.BytesIO(whole.content)))), 2)
        self.assertEqual(self.c.post("/api/kitchen/import", content=b"nope", headers=h).status_code, 422)

    def test_add_edit_fix_a_line_and_delete(self):
        h = self.login()
        rid = self.c.post("/api/kitchen/recipes", json={"name": "Toast", "ingredients": "2 slices bread\n1 tbsp butter"}, headers=h).json()["id"]
        r = self.c.put(f"/api/kitchen/recipes/{rid}", json={"ingredients": "3 slices bread"}, headers=h).json()
        self.assertEqual([ln["qty"] for ln in r["lines"]], [3])
        lines = self.c.put(f"/api/kitchen/recipes/{rid}/lines/0", json={"qty": 3, "unit": "slice", "item": "sourdough bread",
                                                                      "department": "bakery"}, headers=h).json()["lines"]
        self.assertEqual((lines[0]["item"], lines[0]["department"]), ("sourdough bread", "bakery"))
        self.assertEqual(self.c.put(f"/api/kitchen/recipes/{rid}", json={"name": ""}, headers=h).status_code, 422)
        self.assertEqual(self.c.post(f"/api/kitchen/parse", headers=h).status_code, 409)          # no Claude key in the tests
        self.assertEqual(self.c.delete(f"/api/kitchen/recipes/{rid}", headers=h).status_code, 200)
        self.assertEqual(self.c.get(f"/api/kitchen/recipes/{rid}").status_code, 404)


if __name__ == "__main__":
    unittest.main()
