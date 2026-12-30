// The Kitchen (signed in): recipes, imported from Paprika or a web page, or added here.
//   #/kitchen                  the recipes: search, categories, a card each
//   #/kitchen/recipe/<id>      one recipe: ingredients scaled to the servings you want, directions, notes; Cook opens
//                              big-text steps that keep the screen on; Export for Paprika saves it as a Paprika file
//   #/kitchen/recipe/<id>/edit and #/kitchen/new   the recipe's fields and photo
//   #/kitchen/import           a Paprika export (preview, then import), a recipe from a link, everything back out
// Each ingredient line is read into quantity, unit, item and note: by rules at once, then by Claude on request
// (kitchen/ingredients.py), which also files each item under its store department for the shopping list.
import { html, useState, useEffect, useRef, api, upload, toast, go, DropZone } from "./lib.js";
import { AddToWeek } from "./kitchen_week.js";

const UNIT_PLURAL = { cup: "cups", clove: "cloves", can: "cans", jar: "jars", package: "packages", bunch: "bunches", head: "heads",
  stalk: "stalks", sprig: "sprigs", slice: "slices", stick: "sticks", pinch: "pinches", dash: "dashes", piece: "pieces", bag: "bags",
  box: "boxes", bottle: "bottles", container: "containers", pint: "pints", quart: "quarts", gallon: "gallons" };
const FRACTIONS = [[0, ""], [1 / 8, "⅛"], [1 / 4, "¼"], [1 / 3, "⅓"], [3 / 8, "⅜"], [1 / 2, "½"], [5 / 8, "⅝"], [2 / 3, "⅔"],
  [3 / 4, "¾"], [7 / 8, "⅞"], [1, ""]];

// 1.5 -> "1½", 0.333 -> "⅓", 2.4 -> "2.4" (no kitchen fraction is close enough).
export function fmtQty(q) {
  if (q === null || q === undefined) return "";
  let whole = Math.floor(q + 1e-9);
  const [near, sign] = FRACTIONS.reduce((best, f) => (Math.abs(q - whole - f[0]) < Math.abs(q - whole - best[0]) ? f : best));
  if (Math.abs(q - whole - near) > 0.03) return String(Math.round(q * 100) / 100);
  if (near === 1) whole += 1;
  return whole ? `${whole}${sign}` : sign || "0";
}
const unitLabel = (unit, qty) => (!unit ? "" : qty !== null && qty > 1 && UNIT_PLURAL[unit] ? UNIT_PLURAL[unit] : unit);
// "SERVES 4", "Yields: 6 servings", "4 to 6" -> "serves 4", "6 servings", "serves 4 to 6"; "4 pizza crusts" stays.
export function servesLabel(s) {
  const t = (s || "").trim().replace(/^(servings|serves|serving|yields?|makes)\s*:?\s*/i, "");
  if (!t) return "";
  return /^[\d\s.+\-–to]+$/i.test(t) ? `serves ${t.replace(/\s*\+$/, "+")}` : t;
}
const baseServings = (s) => { const m = /\d+/.exec(s || ""); return m ? Number(m[0]) : null; };
const hostOf = (u) => { try { return new URL(u).hostname.replace(/^www\./, ""); } catch { return u; } };
const photoUrl = (id, v) => `/api/kitchen/recipes/${id}/photo${v ? `?v=${v}` : ""}`;

function Stars({ n }) {
  return n ? html`<span class="stars" aria-label=${`${n} of 5 stars`}>${"★".repeat(n)}<span class="muted">${"★".repeat(5 - n)}</span></span>` : "";
}

// Reading every recipe's ingredients with Claude, a few at a time, until none are left.
function ParseAll({ left, onDone }) {
  const [busy, setBusy] = useState(false);
  const [n, setN] = useState(left);
  const stop = useRef(false);
  useEffect(() => setN(left), [left]);
  useEffect(() => () => { stop.current = true; }, []);
  const run = async () => {
    setBusy(true); stop.current = false;
    try {
      let rest = n;
      while (rest > 0 && !stop.current) { rest = (await api("/api/kitchen/parse", { method: "POST" })).left; setN(rest); }
      if (!rest) toast("Every recipe's ingredients are read.");
    } catch (e) { toast("Stopped: " + e.message); }
    setBusy(false); onDone?.();
  };
  if (!n) return null;
  return html`<div class="card kparse">
    <span>${n} ${n === 1 ? "recipe's" : "recipes'"} ingredients were read by rules only. Claude reads them more closely (the plain item
      to buy, and its store department), which the shopping list will use.</span>
    ${busy ? html`<button onClick=${() => { stop.current = true; }}><span class="spin">◌</span> Reading… ${n} left · Stop</button>`
      : html`<button class="primary" onClick=${run}>Read with Claude</button>`}
  </div>`;
}

export function Recipes({ params }) {
  const [q, setQ] = useState(params.q || "");
  const [category, setCategory] = useState(params.category || "");
  const [data, setData] = useState(null);
  const load = () => api("/api/kitchen/recipes", { params: { q, category } }).then(setData).catch((e) => toast("Couldn't load the recipes: " + e.message));
  useEffect(() => { const t = setTimeout(load, q ? 200 : 0); return () => clearTimeout(t); }, [q, category]);
  if (!data) return html`<div class="boot">Loading…</div>`;
  if (!data.total) return html`<div class="empty">
    <p>No recipes yet.</p>
    <p><a class="button primary" href="#/kitchen/import">Import from Paprika</a> or <a href="#/kitchen/new">add one</a>.</p></div>`;
  return html`
    <div class="toolbar">
      <input type="search" placeholder="Search names, ingredients, categories" value=${q} aria-label="Search recipes"
        class="ksearch" onInput=${(e) => setQ(e.target.value)} />
      <span class="spacer"></span>
      <a class="button" href="#/kitchen/new">Add a recipe</a>
    </div>
    ${data.categories.length > 0 && html`<div class="seg kcats">
      <button class=${"preset" + (!category ? " on" : "")} onClick=${() => setCategory("")}>All <span class="n">${data.total}</span></button>
      ${data.categories.map((c) => html`<button key=${c.name} class=${"preset" + (category === c.name ? " on" : "")}
        onClick=${() => setCategory(category === c.name ? "" : c.name)}>${c.name} <span class="n">${c.count}</span></button>`)}</div>`}
    ${data.can_parse && html`<${ParseAll} left=${data.parse_left} onDone=${load} />`}
    ${!data.recipes.length ? html`<p class="muted">No recipes match.</p>` : html`<div class="krecipes">
      ${data.recipes.map((r) => html`<a key=${r.id} class="krecipe" href=${"#/kitchen/recipe/" + r.id}>
        ${r.has_photo ? html`<img src=${photoUrl(r.id, r.updated_at)} alt="" loading="lazy" />` : html`<div class="kphoto-none" aria-hidden="true">🍲</div>`}
        <span class="kname">${r.name}</span>
        <span class="kmeta muted">${[r.total_time, servesLabel(r.servings)].filter(Boolean).join(" · ")} <${Stars} n=${r.rating} /></span>
      </a>`)}</div>`}`;
}

// A line's amount (scaled) and what it is.
function LineText({ line, factor }) {
  const qty = line.qty === null ? null : line.qty * factor;
  const top = line.qty_max === null ? null : line.qty_max * factor;
  const amount = qty === null ? "" : top !== null ? `${fmtQty(qty)}–${fmtQty(top)}` : fmtQty(qty);
  return html`<span class="kamount">${amount} ${unitLabel(line.unit, top ?? qty)}</span>
    <span class="kitem">${line.item}${line.note && html`<span class="muted">, ${line.note}</span>`}</span>`;
}

function Line({ line, factor, onEdit }) {
  if (line.heading) return html`<li class="kheading">${line.item}</li>`;
  return html`<li class="kline"><${LineText} line=${line} factor=${factor} />
    ${onEdit && html`<button class="link small kfix" title=${`Read from: ${line.raw}`} onClick=${onEdit}>Fix</button>`}
  </li>`;
}

// One ingredient line read differently: its quantity, unit, item, note, and the item's department.
function LineEditor({ recipe, line, onSaved, onCancel }) {
  const [v, setV] = useState({ qty: line.qty ?? "", qty_max: line.qty_max ?? "", unit: line.unit || "", item: line.item, note: line.note,
    heading: line.heading, department: line.department || "" });
  const set = (k) => (e) => setV({ ...v, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value });
  const save = async (e) => {
    e.preventDefault();
    const num = (x) => (x === "" ? null : Number(x));
    try {
      const out = await api(`/api/kitchen/recipes/${recipe.id}/lines/${line.pos}`, { method: "PUT",
        body: { ...v, qty: num(v.qty), qty_max: num(v.qty_max), unit: v.unit || null, department: v.department || null } });
      onSaved(out.lines);
    } catch (err) { toast("Couldn't save: " + err.message); }
  };
  return html`<li class="kline-edit"><form onSubmit=${save}>
    <div class="muted small">“${line.raw}”</div>
    <div class="kline-fields">
      <input aria-label="Quantity" inputmode="decimal" placeholder="Qty" value=${v.qty} onInput=${set("qty")} />
      <input aria-label="Up to" inputmode="decimal" placeholder="to" value=${v.qty_max} onInput=${set("qty_max")} />
      <select aria-label="Unit" value=${v.unit} onChange=${set("unit")}><option value="">(count)</option>
        ${recipe.units.map((u) => html`<option value=${u}>${u}</option>`)}</select>
      <input aria-label="Item" placeholder="Item to buy" value=${v.item} onInput=${set("item")} required />
      <input aria-label="Note" placeholder="Note (prep, size)" value=${v.note} onInput=${set("note")} />
      <select aria-label="Department" value=${v.department} onChange=${set("department")}><option value="">Department…</option>
        ${recipe.departments.map((d) => html`<option value=${d}>${d}</option>`)}</select>
    </div>
    <div class="actions"><label class="check"><input type="checkbox" checked=${v.heading} onChange=${set("heading")} /> A heading, not something to buy</label>
      <span class="spacer"></span><button type="button" onClick=${onCancel}>Cancel</button><button class="primary">Save</button></div>
  </form></li>`;
}

const steps = (text) => (text || "").split("\n").map((s) => s.trim()).filter(Boolean);
const isStepHeading = (s) => /:$/.test(s) && s.length < 60;
const isTip = (s) => /^[*•]/.test(s);                 // "*Prep your vegetables first…": a tip, not a numbered step
const tipText = (s) => s.replace(/^[*•]\s*/, "");

// Cooking: the steps in big type, tap one to mark it done, and the screen kept on while it's open.
function Cook({ recipe, factor, onClose }) {
  const [done, setDone] = useState({});
  const [had, setHad] = useState({});
  useEffect(() => {
    let lock = null;
    const ask = () => navigator.wakeLock?.request("screen").then((l) => { lock = l; }).catch(() => {});
    ask();
    const back = () => document.visibilityState === "visible" && ask();
    const esc = (e) => e.key === "Escape" && onClose();
    document.addEventListener("visibilitychange", back); document.addEventListener("keydown", esc);
    document.body.classList.add("noscroll");
    return () => { lock?.release(); document.removeEventListener("visibilitychange", back); document.removeEventListener("keydown", esc);
      document.body.classList.remove("noscroll"); };
  }, []);
  let n = 0;
  return html`<div class="kcook" role="dialog" aria-label=${"Cooking " + recipe.name}>
    <div class="kcook-head"><h1>${recipe.name}</h1><button onClick=${onClose}>Done cooking</button></div>
    <div class="kcook-body">
      <section><h2>Ingredients</h2><ul class="kcook-ings">${recipe.lines.map((l) => l.heading ? html`<li class="kheading">${l.item}</li>`
        : html`<li key=${l.pos} class=${"kline" + (had[l.pos] ? " done" : "")} onClick=${() => setHad({ ...had, [l.pos]: !had[l.pos] })}>
          <${LineText} line=${l} factor=${factor} /></li>`)}</ul></section>
      <section><h2>Steps</h2><ol class="kcook-steps">${steps(recipe.directions).map((s, i) => isStepHeading(s)
        ? html`<li key=${i} class="kheading">${s.replace(/:$/, "")}</li>`
        : isTip(s) ? html`<li key=${i} class="ktip">${tipText(s)}</li>`
        : html`<li key=${i} class=${done[i] ? "done" : ""} onClick=${() => setDone({ ...done, [i]: !done[i] })}>
          <span class="kstepn">${++n}</span><span>${s}</span></li>`)}</ol></section>
    </div>
  </div>`;
}

export function RecipePage({ id }) {
  const [r, setR] = useState(null);
  const [want, setWant] = useState(null);           // servings wanted, or a multiplier when the recipe gives no number
  const [editing, setEditing] = useState(null);
  const [cooking, setCooking] = useState(false);
  const [reading, setReading] = useState(false);
  useEffect(() => { setR(null); api(`/api/kitchen/recipes/${id}`).then((x) => { setR(x); setWant(baseServings(x.servings) || 1); })
    .catch((e) => setR({ error: e.status === 404 ? "There's no such recipe." : e.message })); }, [id]);
  if (!r) return html`<div class="boot">Loading…</div>`;
  if (r.error) return html`<div class="empty">${r.error} <a href="#/kitchen">All recipes</a></div>`;
  const base = baseServings(r.servings);
  const factor = base ? want / base : want;
  const remove = async () => {
    if (!confirm(`Delete “${r.name}”? This can't be undone.`)) return;
    try { await api(`/api/kitchen/recipes/${id}`, { method: "DELETE" }); toast("Deleted."); go("kitchen"); }
    catch (e) { toast("Couldn't delete: " + e.message); }
  };
  const readAgain = async () => {
    setReading(true);
    try { const out = await api(`/api/kitchen/recipes/${id}/parse`, { method: "POST" }); setR({ ...r, lines: out.lines, parsed_by: "claude" }); }
    catch (e) { toast("Couldn't read them: " + e.message); }
    setReading(false);
  };
  const meta = [r.prep_time && ["Prep", r.prep_time], r.cook_time && ["Cook", r.cook_time], r.total_time && ["Total", r.total_time],
    r.difficulty && ["Difficulty", r.difficulty]].filter(Boolean);
  let n = 0;
  return html`
    <p class="small"><a href="#/kitchen">← All recipes</a></p>
    <div class="krecipe-page">
      <div class="khead">
        ${r.has_photo && html`<img class="kphoto" src=${photoUrl(r.id, r.updated_at)} alt="" />`}
        <div>
          <h1 class="title">${r.name}</h1>
          ${r.description && html`<p class="intro">${r.description}</p>`}
          <div class="kmeta">${meta.map(([k, v]) => html`<span><span class="muted">${k}</span> ${v}</span>`)}<${Stars} n=${r.rating} /></div>
          ${(r.source || r.source_url) && html`<p class="small muted">From ${/^https?:\/\//i.test(r.source_url || "")
            ? html`<a href=${r.source_url} target="_blank" rel="noopener noreferrer">${r.source || hostOf(r.source_url)}</a>` : r.source}</p>`}
          ${r.categories.length > 0 && html`<div class="chips">${r.categories.map((c) => html`<a class="chip" href=${"#/kitchen?category=" + encodeURIComponent(c)}>${c}</a>`)}</div>`}
          <div class="actions kactions">
            <button class="primary" onClick=${() => setCooking(true)}>Cook</button>
            <${AddToWeek} recipe=${r} servings=${base ? want : null} />
            <a class="button" href=${`#/kitchen/recipe/${id}/edit`}>Edit</a>
            <a class="button" href=${`/api/kitchen/recipes/${id}/paprika`} download>Export for Paprika</a>
            <button class="link danger" onClick=${remove}>Delete</button>
          </div>
        </div>
      </div>
      <div class="kbody">
        <section class="card">
          <h2>Ingredients</h2>
          <div class="kscale">${base ? html`
            <button aria-label="Fewer servings" disabled=${want <= 1} onClick=${() => setWant(Math.max(1, want - 1))}>−</button>
            <span><b>${want}</b> ${want === 1 ? "serving" : "servings"}${want !== base && html` <span class="muted">(recipe: ${base})</span>`}</span>
            <button aria-label="More servings" onClick=${() => setWant(want + 1)}>+</button>`
            : html`${[0.5, 1, 2, 3].map((m) => html`<button class=${"preset" + (want === m ? " on" : "")} onClick=${() => setWant(m)}>${m === 0.5 ? "½" : m}×</button>`)}`}
          </div>
          <ul class="klines">${r.lines.map((l) => editing === l.pos
            ? html`<${LineEditor} key=${l.pos} recipe=${r} line=${l} onCancel=${() => setEditing(null)}
                onSaved=${(lines) => { setR({ ...r, lines }); setEditing(null); }} />`
            : html`<${Line} key=${l.pos} line=${l} factor=${factor} onEdit=${() => setEditing(l.pos)} />`)}</ul>
          ${r.can_parse && r.lines.length > 0 && html`<p class="small muted">${r.parsed_by === "claude" ? "Read by Claude." : "Read by rules."}
            <button class="link small" disabled=${reading} onClick=${readAgain}>${reading ? "Reading…" : r.parsed_by === "claude" ? "Read again" : "Read with Claude"}</button></p>`}
        </section>
        <section class="card kdirections">
          <h2>Directions</h2>
          ${steps(r.directions).length ? html`<ol class="ksteps">${steps(r.directions).map((s, i) => isStepHeading(s)
            ? html`<li key=${i} class="kheading">${s.replace(/:$/, "")}</li>`
            : isTip(s) ? html`<li key=${i} class="ktip">${tipText(s)}</li>`
            : html`<li key=${i}><span class="kstepn">${++n}</span><span>${s}</span></li>`)}</ol>` : html`<p class="muted">No directions.</p>`}
          ${r.notes && html`<h3>Notes</h3><p class="kpre">${r.notes}</p>`}
          ${r.nutrition && html`<h3>Nutrition</h3><p class="kpre small">${r.nutrition}</p>`}
        </section>
      </div>
    </div>
    ${cooking && html`<${Cook} recipe=${r} factor=${factor} onClose=${() => setCooking(false)} />`}`;
}

const EMPTY = { name: "", description: "", ingredients: "", directions: "", notes: "", servings: "", prep_time: "", cook_time: "",
  total_time: "", source: "", source_url: "", categories: [], rating: 0, difficulty: "", nutrition: "" };

export function RecipeEdit({ id }) {
  const [v, setV] = useState(id ? null : EMPTY);
  const [cats, setCats] = useState("");
  const [photo, setPhoto] = useState(null);         // a File to upload, or "remove"
  const [hasPhoto, setHasPhoto] = useState(false);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (!id) return;
    api(`/api/kitchen/recipes/${id}`).then((r) => { setV(Object.fromEntries(Object.keys(EMPTY).map((k) => [k, r[k] ?? EMPTY[k]])));
      setCats(r.categories.join(", ")); setHasPhoto(r.has_photo); }).catch((e) => toast("Couldn't load it: " + e.message));
  }, [id]);
  if (!v) return html`<div class="boot">Loading…</div>`;
  const set = (k) => (e) => setV({ ...v, [k]: e.target.value });
  const save = async (e) => {
    e.preventDefault(); setBusy(true);
    try {
      const body = { ...v, rating: Number(v.rating) || 0, categories: cats.split(",").map((c) => c.trim()).filter(Boolean) };
      const rid = id ? (await api(`/api/kitchen/recipes/${id}`, { method: "PUT", body }), id)
        : (await api("/api/kitchen/recipes", { method: "POST", body })).id;
      if (photo === "remove") await api(`/api/kitchen/recipes/${rid}/photo`, { method: "DELETE" });
      else if (photo) await upload(`/api/kitchen/recipes/${rid}/photo`, photo);
      go(`kitchen/recipe/${rid}`);
    } catch (err) { toast("Couldn't save: " + err.message); }
    setBusy(false);
  };
  const field = (k, label, props = {}) => html`<div class="field"><label for=${"k-" + k}>${label}</label>
    <input id=${"k-" + k} value=${v[k]} onInput=${set(k)} ...${props} /></div>`;
  const area = (k, label, rows, hint) => html`<div class="field"><label for=${"k-" + k}>${label}${hint && html` <span class="small">· ${hint}</span>`}</label>
    <textarea id=${"k-" + k} rows=${rows} value=${v[k]} onInput=${set(k)}></textarea></div>`;
  return html`
    <p class="small"><a href=${id ? `#/kitchen/recipe/${id}` : "#/kitchen"}>← ${id ? "Back to the recipe" : "All recipes"}</a></p>
    <h1 class="title">${id ? "Edit recipe" : "Add a recipe"}</h1>
    <form class="kedit" onSubmit=${save}>
      ${field("name", "Name", { required: true, maxlength: 300 })}
      ${area("description", "Description", 2)}
      <div class="kedit-row">
        ${field("servings", "Servings")}${field("prep_time", "Prep time")}${field("cook_time", "Cook time")}${field("total_time", "Total time")}
      </div>
      ${area("ingredients", "Ingredients", 10, "one per line; a line ending in a colon is a heading")}
      ${area("directions", "Directions", 10, "one step per line")}
      ${area("notes", "Notes", 3)}
      <div class="kedit-row">
        <div class="field"><label for="k-cats">Categories <span class="small">· separated by commas</span></label>
          <input id="k-cats" value=${cats} onInput=${(e) => setCats(e.target.value)} /></div>
        <div class="field"><label for="k-rating">Rating</label>
          <select id="k-rating" value=${v.rating} onChange=${set("rating")}>${[0, 1, 2, 3, 4, 5].map((n) => html`<option value=${n}>${n ? "★".repeat(n) : "None"}</option>`)}</select></div>
      </div>
      <div class="kedit-row">${field("source", "Source")}${field("source_url", "Source link", { type: "url" })}</div>
      ${area("nutrition", "Nutrition", 2)}
      <div class="field"><label>Photo</label>
        ${photo && photo !== "remove" ? html`<p>${photo.name} <button type="button" class="link" onClick=${() => setPhoto(null)}>Undo</button></p>`
          : html`<${DropZone} accept="image/*" onFiles=${(f) => setPhoto(f[0])}>${hasPhoto && photo !== "remove" ? "Drop a new photo, or click to choose one"
            : "Drop a photo here, or click to choose one"}</${DropZone}>`}
        ${hasPhoto && !photo && html`<button type="button" class="link danger" onClick=${() => setPhoto("remove")}>Remove the photo</button>`}
        ${photo === "remove" && html`<p class="muted small">The photo will be removed. <button type="button" class="link" onClick=${() => setPhoto(null)}>Keep it</button></p>`}
      </div>
      <div class="actions"><button class="primary" disabled=${busy}>${busy ? "Saving…" : "Save"}</button>
        <a class="button" href=${id ? `#/kitchen/recipe/${id}` : "#/kitchen"}>Cancel</a></div>
    </form>`;
}

const STATUS = { new: "New", updated: "Changed in Paprika", same: "Already here", conflict: "Changed here and in Paprika", error: "Couldn't read" };

export function Import() {
  const [file, setFile] = useState(null);
  const [plan, setPlan] = useState(null);
  const [overwrite, setOverwrite] = useState(false);
  const [busy, setBusy] = useState("");
  const [result, setResult] = useState(null);
  const [url, setUrl] = useState("");
  const [show, setShow] = useState("new");
  const preview = async (files) => {
    const f = files[0]; setFile(f); setPlan(null); setResult(null); setBusy("Reading the file…");
    try { const p = await upload("/api/kitchen/import", f); setPlan(p); setShow(p.counts.new ? "new" : p.counts.updated ? "updated" : "all"); }
    catch (e) { toast("Couldn't read it: " + e.message); setFile(null); }
    setBusy("");
  };
  const apply = async () => {
    setBusy("Importing… (photos take a moment)");
    try { setResult(await upload(`/api/kitchen/import?apply=true&overwrite=${overwrite}`, file)); setPlan(null); setFile(null); }
    catch (e) { toast("The import stopped: " + e.message); }
    setBusy("");
  };
  const fromLink = async (e) => {
    e.preventDefault(); setBusy("Reading the page…");
    try { const { id } = await api("/api/kitchen/import-url", { method: "POST", body: { url } }); go(`kitchen/recipe/${id}`); }
    catch (err) { toast("Couldn't import it: " + err.message); }
    setBusy("");
  };
  const c = plan?.counts;
  const todo = c ? c.new + c.updated + (overwrite ? c.conflict : 0) : 0;
  const shown = plan ? plan.recipes.filter((r) => show === "all" || r.status === show) : [];
  return html`
    <h1 class="title">Import recipes</h1>
    <div class="cols">
      <section class="card">
        <h2>From Paprika</h2>
        <p class="small">In Paprika, choose the recipes (or all of them), then <b>File → Export…</b> and <b>Paprika Recipe Format</b>. Drop
          the <code>.paprikarecipes</code> file here. Importing it again later updates the recipes you've changed in Paprika.</p>
        ${!plan && !busy && html`<${DropZone} accept=".paprikarecipes,.paprikarecipe" onFiles=${preview}>Drop the Paprika export here, or click to choose it</${DropZone}>`}
        ${busy && html`<p><span class="spin">◌</span> ${busy}</p>`}
        ${plan && !busy && html`
          <p><b>${file.name}</b>: ${plan.recipes.length} recipes.</p>
          <div class="seg">${["new", "updated", "conflict", "same", "error"].filter((s) => c[s]).map((s) => html`
            <button class=${"preset" + (show === s ? " on" : "")} onClick=${() => setShow(s)}>${STATUS[s]} <span class="n">${c[s]}</span></button>`)}
            <button class=${"preset" + (show === "all" ? " on" : "")} onClick=${() => setShow("all")}>All</button></div>
          <ul class="kplan">${shown.slice(0, 300).map((r, i) => html`<li key=${i}>${r.name}${r.error ? html` <span class="muted small">(${r.error})</span>` : ""}
            ${r.categories?.length ? html` <span class="muted small">${r.categories.join(", ")}</span>` : ""}</li>`)}
            ${shown.length > 300 && html`<li class="muted">and ${shown.length - 300} more</li>`}</ul>
          ${c.conflict > 0 && html`<label class="check"><input type="checkbox" checked=${overwrite} onChange=${(e) => setOverwrite(e.target.checked)} />
            Replace the ${c.conflict} changed here with Paprika's version too</label>`}
          <div class="actions"><button class="primary" disabled=${!todo} onClick=${apply}>${todo ? `Import ${todo} ${todo === 1 ? "recipe" : "recipes"}` : "Nothing new to import"}</button>
            <button onClick=${() => { setPlan(null); setFile(null); }}>Cancel</button></div>`}
        ${result && html`<p>Done: ${result.counts.new || 0} added, ${result.counts.updated || 0} updated${result.counts.skipped ? `, ${result.counts.skipped} left as you changed them` : ""}${
          result.counts.error ? `, ${result.counts.error} couldn't be read` : ""}. <a href="#/kitchen">See the recipes</a></p>`}
      </section>
      <section class="card">
        <h2>From a link</h2>
        <p class="small">Most recipe sites carry the recipe in a form this can read. Paste the page's address.</p>
        <form class="locsearch" onSubmit=${fromLink}>
          <input type="url" required placeholder="https://…" value=${url} onInput=${(e) => setUrl(e.target.value)} aria-label="Recipe page address" />
          <button class="primary" disabled=${!!busy}>Import</button></form>
        <h2 class="kgap">Back to Paprika</h2>
        <p class="small">Every recipe as one Paprika file, to open in Paprika or send to someone who uses it. Each recipe's page
          has <b>Export for Paprika</b> for just that one.</p>
        <a class="button" href="/api/kitchen/export" download>Export all for Paprika</a>
      </section>
    </div>`;
}
