# Kitchen

The Kitchen (`#/kitchen`, signed in only) keeps your recipes and plans each week's groceries: the recipes you'll cook and the staples you always buy, merged into one shopping list in H-E-B's department order, with a light pantry so you don't buy what's already in the house.

## Importing from Paprika

In Paprika, select the recipes (or all of them), then **File → Export…** and **Paprika Recipe Format**. That makes a `.paprikarecipes` file. Drop it on **Kitchen → Import**.

Before anything is saved, the page lists what the import would do, recipe by recipe:

- **New**: not here yet.
- **Changed in Paprika**: imported before, and changed in Paprika since. Importing updates it.
- **Already here**: nothing has changed in Paprika.
- **Changed here and in Paprika**: you edited it here and it also changed in Paprika. It's left as you edited it unless you tick **Replace … with Paprika's version too**.

Recipes are matched by Paprika's own id, so you can keep editing in Paprika and import again whenever you like. Photos come along, made no larger than 1600 px.

## Back to Paprika

Every recipe's page has **Export for Paprika**: a `.paprikarecipe` file that Paprika opens and adds, so you can send a recipe to someone who uses Paprika. **Import → Export all for Paprika** gives every recipe as one `.paprikarecipes`.

## From a link

Paste a recipe page's address on **Import**. Most recipe sites carry the recipe as schema.org data for search engines, and that's what's read: name, ingredients, steps, times, servings and the picture. Only public addresses are fetched.

## Recipes

Search finds words in names, ingredients, categories and sources. The category buttons come from Paprika's categories (or the ones you type when editing).

A recipe's page scales the ingredients to the servings you want (or ½×, 2×, 3× when the recipe gives no number). **Cook** opens the steps and ingredients in big type, keeps the screen on, and lets you tap each one as you go.

## Ingredients

Each ingredient line is read into a quantity, unit, item and note: `1 1/2 cups all-purpose flour, sifted` is 1½ cup, *all-purpose flour*, *sifted*. Rules do this at once for every line, and get most lines right. **Read with Claude** (on the recipe list, for every recipe, or on one recipe) reads them more closely, for the plain item you'd buy and its store department, which the shopping list merges and sorts by. It needs the Anthropic key in Settings → Vision.

**Fix** beside any line corrects it by hand, including the item's department.

When a new version reads lines better, recipes that only the rules have read are read again by themselves on the next start; lines fixed by hand are kept.

## The week

**Week** (`#/kitchen/week`) is one Sunday-to-Saturday week; the arrows move between weeks. It has three parts:

- **Cooking**: the recipes for the week. Add them here by name or ingredient (recipes not cooked lately come first), or with **Add to this week** on a recipe, which keeps the servings you scaled it to. Each can have a day and be ticked off once cooked.
- **Staples**: what you buy most weeks, such as `1 gallon whole milk`. Each is bought every week, every other week, every 3 weeks or every 4 weeks, counted from the week you added it.
- **Also this week**: anything else, typed as a list (`paper towels, limes; 2 lb ground beef`).

## The shopping list

**List** (`#/kitchen/list`) merges the week into one list. The same item from several recipes and staples is added up (`garlic 4 cloves + 1 tsp`), volumes and weights are converted (two `1/2 cup`s are 1 cup), and each line says which recipes want it. Items are grouped by department, in roughly the order you walk an H-E-B; Claude's reading of the recipes sets the department, a guess fills in the rest, and **⋯** on a line changes it for good.

- **Tick** an item as it goes in the cart. Ticks are kept, so two people can shop from one list, and they work with no signal in the store: the list is saved on the phone and ticks made offline are sent when it reconnects.
- **⋯** also sets an item's H-E-B product link (any heb.com address), whether you keep it in the pantry, and **Not needed this week**, which moves it to the bottom.
- Things the pantry says you **have** go under **Probably have**, unticked and out of the way. Things marked **low** or **out** are added to the list even if no recipe wants them.
- **Copy list** copies the list as text, by department, for a note, a message, or H-E-B's own list.
- Anyone who can sign in to the site can add to the list at the top.

## Pantry

**Pantry** (`#/kitchen/pantry`) is a short list of what you keep in the house, by where it lives (pantry, fridge, freezer, spices, other). Mark each **have**, **low** or **out**. Ticking a kept item on the shopping list sets it back to have. It isn't a full inventory: keep the things you'd otherwise forget to check.

## Phone shortcuts and H-E-B

H-E-B has no public way to fill a cart, so the list goes there from your phone. **Phone shortcuts** at the bottom of the list makes a private link (made again, the old one stops working) for two iPhone Shortcuts:

- **Add to the grocery list**: *Dictate Text*, then *Get Contents of URL* posting the text to `https://<site>/api/kitchen-shortcut/<token>/add`. "Hey Siri, add to the grocery list… eggs and coffee" adds both to this week.
- **Send to H-E-B**: *Get Contents of URL* on `https://<site>/api/kitchen-shortcut/<token>/list.txt` (the unticked items, one per line), *Split Text* by new lines, and *Repeat with Each* running the My H-E-B app's **Add to List** action.

These two addresses don't sign in, so the token is their only lock. If the site is behind Cloudflare Access, add a bypass rule for the path `/api/kitchen-shortcut/*`.
