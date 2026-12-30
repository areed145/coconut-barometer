# Kitchen

The Kitchen (`#/kitchen`, signed in only) keeps your recipes. It's the first part of a weekly grocery plan: the week's staples and recipes, a shopping list merged from them in H-E-B's department order, and a light pantry come next.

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

Each ingredient line is read into a quantity, unit, item and note: `1 1/2 cups all-purpose flour, sifted` is 1½ cup, *all-purpose flour*, *sifted*. Rules do this at once for every line, and get most lines right. **Read with Claude** (on the recipe list, for every recipe, or on one recipe) reads them more closely, for the plain item you'd buy and its store department, which the shopping list will merge and sort by. It needs the Anthropic key in Settings → Vision.

**Fix** beside any line corrects it by hand, including the item's department.
