// The Kitchen's week (signed in): what to cook and buy, and what's in the house.
//   #/kitchen/week[/<day>]   the week's recipes (servings, day, cooked), the staples (and how often), and extras
//   #/kitchen/list[/<day>]   the shopping list: everything above merged by item, in H-E-B department order, to tick off in
//                            the store (it keeps working offline, and catches up when back); items you probably have set apart
//   #/kitchen/pantry         what's kept on hand: have, low or out (low and out go on the list; ticking one off marks it had)
// A week is named by its Sunday. Items are matched by name (plurals folded): one department, pantry status and H-E-B link each.
import { html, useState, useEffect, useRef, api, toast, go } from "./lib.js";
import { fmtQty, servesLabel } from "./kitchen.js";

const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
export function weekOf(day) {                                 // the Sunday starting day's week, as YYYY-MM-DD
  const d = day ? new Date(`${day}T12:00:00`) : new Date();
  d.setDate(d.getDate() - d.getDay());
  return iso(d);
}
const shift = (week, weeks) => { const d = new Date(`${week}T12:00:00`); d.setDate(d.getDate() + 7 * weeks); return iso(d); };
const weekLabel = (week) => {
  const label = new Date(`${week}T12:00:00`).toLocaleDateString(undefined, { month: "short", day: "numeric" });
  const now = weekOf();
  return week === now ? `This week · ${label}` : week === shift(now, 1) ? `Next week · ${label}` : week === shift(now, -1) ? `Last week · ${label}` : `Week of ${label}`;
};
const DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const EVERY = [[1, "every week"], [2, "every other week"], [4, "every 4 weeks"]];
const baseServings = (s) => { const m = /\d+/.exec(s || ""); return m ? Number(m[0]) : null; };

function WeekNav({ week, page }) {
  return html`<div class="kweeknav">
    <a class="button" href=${`#/kitchen/${page}/${shift(week, -1)}`} aria-label="Previous week">‹</a>
    <b>${weekLabel(week)}</b>
    <a class="button" href=${`#/kitchen/${page}/${shift(week, 1)}`} aria-label="Next week">›</a>
    ${week !== weekOf() && html`<a class="small" href=${`#/kitchen/${page}`}>This week</a>`}
  </div>`;
}

// Typing an item: the items seen before (recipes, staples, the pantry), as suggestions.
let names = null;
function useNames() {
  const [, set] = useState(0);
  useEffect(() => { if (!names) api("/api/kitchen/item-names").then((n) => { names = n; set(1); }).catch(() => {}); }, []);
  return names || [];
}
function ItemNames() {
  const list = useNames();
  return html`<datalist id="kitems">${list.map((n) => html`<option value=${n} />`)}</datalist>`;
}

// "milk, 2 lb ground beef, eggs": added to the week's extras, each read like a recipe line.
function QuickAdd({ week, onAdded, placeholder = "Add items: milk, 2 lb ground beef, eggs" }) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const add = async (e) => {
    e.preventDefault();
    if (!text.trim()) return;
    setBusy(true);
    try { const r = await api(`/api/kitchen/week/${week}/extras`, { method: "POST", body: { text } }); setText(""); toast(`Added ${r.added.join(", ")}.`); onAdded?.(r); }
    catch (err) { toast("Couldn't add: " + err.message); }
    setBusy(false);
  };
  return html`<form class="kquick" onSubmit=${add}>
    <input list="kitems" placeholder=${placeholder} value=${text} onInput=${(e) => setText(e.target.value)} aria-label="Items to add" />
    <button class="primary" disabled=${busy || !text.trim()}>Add</button><${ItemNames} /></form>`;
}

function RecipePicker({ week, planned, lastPlanned, onAdd }) {
  const [q, setQ] = useState("");
  const [found, setFound] = useState([]);
  useEffect(() => {
    if (!q.trim()) { setFound([]); return; }
    const t = setTimeout(() => api("/api/kitchen/recipes", { params: { q } }).then((r) => setFound(r.recipes.slice(0, 12))).catch(() => {}), 200);
    return () => clearTimeout(t);
  }, [q]);
  return html`<div class="kpicker">
    <input type="search" placeholder="Add a recipe: search by name or ingredient" value=${q} onInput=${(e) => setQ(e.target.value)} aria-label="Find a recipe" />
    ${found.length > 0 && html`<ul class="kpicked">${found.map((r) => html`<li key=${r.id}>
      <span><b>${r.name}</b> <span class="muted small">${[servesLabel(r.servings), lastPlanned[r.id] && `last planned ${new Date(`${lastPlanned[r.id]}T12:00:00`)
        .toLocaleDateString(undefined, { month: "short", day: "numeric" })}`].filter(Boolean).join(" · ")}</span></span>
      ${planned.has(r.id) ? html`<span class="muted small">Planned</span>`
        : html`<button onClick=${() => { onAdd(r); setQ(""); }}>Add</button>`}</li>`)}</ul>`}
  </div>`;
}

export function Week({ day }) {
  const week = weekOf(day);
  const [d, setD] = useState(null);
  const load = () => api("/api/kitchen/week", { params: { week } }).then(setD).catch((e) => toast("Couldn't load the week: " + e.message));
  useEffect(() => { setD(null); load(); }, [week]);
  if (!d) return html`<div class="boot">Loading…</div>`;
  const call = async (path, method, body) => {
    try { const r = await api(path, { method, body }); if (r?.recipes) setD({ ...d, recipes: r.recipes }); else load(); }
    catch (e) { toast("Couldn't save: " + e.message); }
  };
  const planned = new Set(d.recipes.map((r) => r.recipe_id));
  const due = d.staples.filter((s) => s.due).length;
  return html`
    <${WeekNav} week=${week} page="week" />
    <div class="kweek">
      <section class="card">
        <div class="khead2"><h2>Cooking</h2><a class="small" href=${`#/kitchen/list/${week}`}>Shopping list →</a></div>
        ${!d.recipes.length && html`<p class="muted small">No recipes planned yet.</p>`}
        <ul class="kplanned">${d.recipes.map((r) => {
          const base = baseServings(r.recipe_servings);
          const n = r.servings || base;
          const path = `/api/kitchen/week/${week}/recipes/${r.recipe_id}`;
          return html`<li key=${r.recipe_id} class=${r.cooked ? "cooked" : ""}>
            ${r.has_photo ? html`<img src=${`/api/kitchen/recipes/${r.recipe_id}/photo?v=${r.updated_at}`} alt="" loading="lazy" />` : html`<span class="kthumb-none">🍲</span>`}
            <div class="kplanned-main">
              <a href=${"#/kitchen/recipe/" + r.recipe_id}><b>${r.name}</b></a>
              <div class="kplanned-ctl">
                ${n ? html`<span class="kmini"><button aria-label="Fewer servings" disabled=${n <= 1} onClick=${() => call(path, "PUT", { servings: n - 1 })}>−</button>
                  ${n} servings<button aria-label="More servings" onClick=${() => call(path, "PUT", { servings: n + 1 })}>+</button></span>` : ""}
                <select aria-label="Day" value=${r.day || ""} onChange=${(e) => call(path, "PUT", { day: e.target.value || null })}>
                  <option value="">Any day</option>${DAYS.map((x) => html`<option value=${x}>${x}</option>`)}</select>
                <label class="check"><input type="checkbox" checked=${r.cooked} onChange=${(e) => call(path, "PUT", { cooked: e.target.checked })} /> Cooked</label>
                <button class="link danger small" onClick=${() => call(path, "DELETE")}>Remove</button>
              </div>
            </div></li>`;
        })}</ul>
        <${RecipePicker} week=${week} planned=${planned} lastPlanned=${d.last_planned}
          onAdd=${(r) => call(`/api/kitchen/week/${week}/recipes`, "POST", { recipe_id: r.id, servings: baseServings(r.servings) })} />
      </section>
      <section class="card">
        <h2>Staples <span class="muted">· ${due} on this week's list</span></h2>
        <ul class="kstaples">${d.staples.map((s) => html`<${Staple} key=${s.id} s=${s} week=${week} onChange=${load} />`)}</ul>
        <${StapleAdd} week=${week} onAdded=${load} />
      </section>
      <section class="card">
        <h2>Also this week</h2>
        <ul class="kextras">${d.extras.map((x) => html`<li key=${x.id}><span>${x.qty !== null ? fmtQty(x.qty) + " " : ""}${x.unit ? x.unit + " " : ""}${x.item}${
          x.note && html`<span class="muted">, ${x.note}</span>`}</span>
          ${x.added_by && html`<span class="muted small">${x.added_by}</span>`}
          <button class="link danger small" onClick=${() => call(`/api/kitchen/extras/${x.id}`, "DELETE")}>Remove</button></li>`)}</ul>
        <${QuickAdd} week=${week} onAdded=${load} />
      </section>
    </div>`;
}

function Staple({ s, week, onChange }) {
  const save = (body) => api(`/api/kitchen/staples/${s.id}`, { method: "PUT", body }).then(onChange).catch((e) => toast("Couldn't save: " + e.message));
  return html`<li class=${s.due ? "" : "notdue"}>
    <span class="kstaple-name">${s.qty !== null ? fmtQty(s.qty) + " " : ""}${s.unit ? s.unit + " " : ""}<b>${s.item}</b></span>
    <select aria-label="How often" value=${s.every_weeks} onChange=${(e) => save({ every_weeks: Number(e.target.value), week })}>
      ${EVERY.map(([n, l]) => html`<option value=${n}>${l}</option>`)}</select>
    <span class="small ${s.due ? "" : "muted"}">${s.due ? "this week" : "not this week"}</span>
    <button class="link danger small" onClick=${() => api(`/api/kitchen/staples/${s.id}`, { method: "DELETE" }).then(onChange)}>Remove</button>
  </li>`;
}

function StapleAdd({ week, onAdded }) {
  const [text, setText] = useState("");
  const [every, setEvery] = useState(1);
  const add = async (e) => {
    e.preventDefault();
    try { await api("/api/kitchen/staples", { method: "POST", body: { text, every_weeks: every, week } }); setText(""); onAdded(); }
    catch (err) { toast("Couldn't add: " + err.message); }
  };
  return html`<form class="kquick" onSubmit=${add}>
    <input list="kitems" placeholder="A staple: 1 gallon milk" value=${text} onInput=${(e) => setText(e.target.value)} aria-label="Staple" />
    <select aria-label="How often" value=${every} onChange=${(e) => setEvery(Number(e.target.value))}>${EVERY.map(([n, l]) => html`<option value=${n}>${l}</option>`)}</select>
    <button disabled=${!text.trim()}>Add</button><${ItemNames} /></form>`;
}

// ---- the shopping list ---------------------------------------------------------------------------
// Kept in this browser too, so it opens and ticks off with no signal in the store; ticks made offline are sent when back.
const cacheKey = (week) => `kitchen-list:${week}`;
const PENDING = "kitchen-pending";
const pending = () => { try { return JSON.parse(localStorage.getItem(PENDING) || "[]"); } catch { return []; } };
async function flush() {
  const left = [];
  for (const t of pending()) {
    try { await api(`/api/kitchen/list/${t.week}`, { method: "PUT", body: t.body }); } catch (e) { if (e.status === 0) left.push(t); }
  }
  localStorage.setItem(PENDING, JSON.stringify(left));
  return left.length;
}

const sourceText = (sources) => sources.map((s) => s.label).join(", ");
const PANTRY = [["", "Not kept"], ["have", "Have"], ["low", "Low"], ["out", "Out"]];

function LineMore({ line, departments, onSaved, onHide }) {
  const [heb, setHeb] = useState(line.heb_url || "");
  const save = (body) => api("/api/kitchen/items", { method: "PUT", body: { item: line.key, ...body } }).then(onSaved)
    .catch((e) => toast("Couldn't save: " + e.message));
  return html`<div class="kline-more">
    <label>Department <select value=${line.department} onChange=${(e) => save({ department: e.target.value })}>
      ${departments.map((x) => html`<option value=${x}>${x}</option>`)}</select></label>
    <label>Pantry <select value=${line.pantry || ""} onChange=${(e) => save({ pantry: e.target.value || null, ...(e.target.value ? {} : {}) })}>
      ${PANTRY.map(([v, l]) => html`<option value=${v}>${l}</option>`)}</select></label>
    <form class="kheb" onSubmit=${(e) => { e.preventDefault(); save({ heb_url: heb.trim() || null }); }}>
      <input type="url" placeholder="H-E-B product link (heb.com)" value=${heb} onInput=${(e) => setHeb(e.target.value)} aria-label="H-E-B product link" />
      <button>Save link</button></form>
    <div class="small muted">For: ${sourceText(line.sources)}${line.notes.length ? ` · ${line.notes.join("; ")}` : ""}</div>
    <button class="link small" onClick=${onHide}>Not needed this week</button>
  </div>`;
}

export function ShoppingList({ day }) {
  const week = weekOf(day);
  const [l, setL] = useState(() => { try { return JSON.parse(localStorage.getItem(cacheKey(week))); } catch { return null; } });
  const [stale, setStale] = useState(false);
  const [open, setOpen] = useState(null);
  const [hideDone, setHideDone] = useState(false);
  const keep = (x) => { setL(x); try { localStorage.setItem(cacheKey(week), JSON.stringify(x)); } catch { /* full */ } };
  const load = async () => {
    await flush();
    try { keep(await api("/api/kitchen/list", { params: { week } })); setStale(false); }
    catch (e) { setStale(true); if (e.status !== 0) toast("Couldn't load the list: " + e.message); }
  };
  useEffect(() => { load(); const on = () => load(); window.addEventListener("online", on); return () => window.removeEventListener("online", on); }, [week]);
  if (!l) return html`<${WeekNav} week=${week} page="list" /><div class="boot">Loading…</div>`;
  const tick = async (line, body) => {
    const apply = (lines) => lines.map((x) => (x.key === line.key ? { ...x, ...body } : x));
    keep({ ...l, departments: l.departments.map((d) => ({ ...d, lines: apply(d.lines) })),
      counts: { ...l.counts, checked: l.counts.checked + (body.checked === undefined ? 0 : body.checked ? 1 : -1) } });
    try { await api(`/api/kitchen/list/${week}`, { method: "PUT", body: { key: line.key, ...body } }); if (body.hidden !== undefined) load(); }
    catch (e) {
      if (e.status === 0) { localStorage.setItem(PENDING, JSON.stringify([...pending(), { week, body: { key: line.key, ...body } }])); setStale(true); }
      else toast("Couldn't save: " + e.message);
    }
  };
  const copy = async () => {
    try { await navigator.clipboard.writeText(l.text); toast("Copied. Paste it into H-E-B's list or a message."); }
    catch { toast("Couldn't copy here."); }
  };
  const total = l.counts.lines;
  return html`
    <${WeekNav} week=${week} page="list" />
    ${stale && html`<p class="kstale small">Offline: showing the list as last loaded. Ticks are kept and sent when you're back.</p>`}
    <div class="toolbar klist-bar">
      <span><b>${l.counts.checked}</b> of ${total} in the cart</span>
      <span class="spacer"></span>
      <button class=${hideDone ? "on" : ""} aria-pressed=${hideDone} onClick=${() => setHideDone(!hideDone)}>Hide ticked</button>
      <button onClick=${copy}>Copy list</button>
      ${l.counts.checked > 0 && html`<button onClick=${() => api(`/api/kitchen/list/${week}/uncheck`, { method: "POST" }).then(load)}>Untick all</button>`}
    </div>
    <${QuickAdd} week=${week} onAdded=${load} placeholder="Add to the list: milk, 2 lb ground beef, eggs" />
    ${!total && !l.have.length ? html`<div class="empty">Nothing on the list yet. <a href=${`#/kitchen/week/${week}`}>Plan the week</a>: recipes and staples
      go on the list by themselves.</div>` : ""}
    ${l.departments.map((d) => {
      const lines = hideDone ? d.lines.filter((x) => !x.checked) : d.lines;
      return lines.length > 0 && html`<section class="kdept" key=${d.name}>
        <h2>${d.name}</h2>
        <ul>${lines.map((line) => html`<li key=${line.key} class=${"kshop" + (line.checked ? " done" : "")}>
          <label class="kshop-tick"><input type="checkbox" checked=${line.checked} onChange=${(e) => tick(line, { checked: e.target.checked })} />
            <span class="kshop-what"><span class="kshop-item">${line.item}</span>${line.amount && html` <span class="kshop-amt">${line.amount}</span>`}
              <span class="kshop-src">${sourceText(line.sources)}</span></span></label>
          ${line.heb_url && html`<a class="button kheb-go" href=${line.heb_url} target="_blank" rel="noopener noreferrer">H-E-B</a>`}
          <button class="link kmore" aria-expanded=${open === line.key} aria-label=${"More for " + line.item}
            onClick=${() => setOpen(open === line.key ? null : line.key)}>⋯</button>
          ${open === line.key && html`<${LineMore} line=${line} departments=${l.departments_all} onSaved=${load}
            onHide=${() => { setOpen(null); tick(line, { hidden: true }); }} />`}
        </li>`)}</ul></section>`;
    })}
    ${l.have.length > 0 && html`<details class="kdept khave"><summary>Probably have (${l.have.length})</summary>
      <p class="small muted">Marked "have" in the pantry. Need one after all?</p>
      <ul>${l.have.map((x) => html`<li key=${x.key} class="kshop"><span class="kshop-what"><span class="kshop-item">${x.item}</span>
        ${x.amount && html` <span class="kshop-amt">${x.amount}</span>`} <span class="kshop-src">${sourceText(x.sources)}</span></span>
        <button onClick=${() => api("/api/kitchen/items", { method: "PUT", body: { item: x.key, pantry: "low" } }).then(load)}>Need it</button></li>`)}</ul></details>`}
    ${l.hidden.length > 0 && html`<details class="kdept khave"><summary>Not needed this week (${l.hidden.length})</summary>
      <ul>${l.hidden.map((x) => html`<li key=${x.key} class="kshop"><span class="kshop-item">${x.item}</span>
        <button onClick=${() => tick(x, { hidden: false })}>Put back</button></li>`)}</ul></details>`}
    <${PhoneShortcuts} />`;
}

// ---- phone shortcuts ------------------------------------------------------------------------------
function PhoneShortcuts() {
  const [token, setToken] = useState(undefined);
  useEffect(() => { api("/api/kitchen/shortcut").then((r) => setToken(r.token)).catch(() => {}); }, []);
  if (token === undefined) return null;
  const base = `${location.origin}/api/kitchen-shortcut/${token}`;
  const set = (method) => api("/api/kitchen/shortcut", { method }).then((r) => setToken(r.token)).catch((e) => toast(e.message));
  const copy = (t) => navigator.clipboard.writeText(t).then(() => toast("Copied.")).catch(() => toast("Couldn't copy here."));
  return html`<details class="card kphone"><summary><b>Phone shortcuts</b> <span class="muted small">· add by voice, and send the list to the H-E-B app</span></summary>
    ${!token ? html`<p class="small">A private address lets an iPhone Shortcut add to this week's list ("Hey Siri, add to groceries") and read it,
      without signing in. Anyone with the address can do both, so keep it to your household's phones.</p>
      <button class="primary" onClick=${() => set("POST")}>Turn on</button>` : html`
      <p class="small"><b>Add to the list</b> (POST the words, e.g. "milk, eggs and 2 lb ground beef"):</p>
      <div class="kcode"><code>${base}/add</code><button onClick=${() => copy(`${base}/add`)}>Copy</button></div>
      <p class="small"><b>This week's list</b>, one item per line, for a Shortcut to hand to the H-E-B app:</p>
      <div class="kcode"><code>${base}/list.txt</code><button onClick=${() => copy(`${base}/list.txt`)}>Copy</button></div>
      <ol class="small kshortcut-steps">
        <li><b>Add by voice:</b> in Shortcuts, make "Add to groceries": <i>Dictate Text</i> → <i>Get Contents of URL</i> (the add address,
          method POST, request body File: the dictated text). Say "Hey Siri, add to groceries".</li>
        <li><b>To H-E-B:</b> make "Send list to H-E-B": <i>Get Contents of URL</i> (the list address) → <i>Split Text</i> by new lines →
          <i>Repeat with Each</i> → the My H-E-B app's <i>Add to List</i> action (turn on Siri for My H-E-B in iPhone Settings if it isn't
          offered). Then open the app, pick products, and add the list to your cart.</li>
        <li>Cloudflare Access sits in front of the site away from home: give <code>/api/kitchen-shortcut/</code> a Bypass policy in Access
          so a Shortcut can reach it (the secret in the address is its lock).</li>
      </ol>
      <p class="actions"><button onClick=${() => set("POST")}>New address</button><button class="link danger" onClick=${() => set("DELETE")}>Turn off</button>
        <span class="small muted">A new address stops the old one working.</span></p>`}
  </details>`;
}

// ---- pantry ---------------------------------------------------------------------------------------
const PLACES = { pantry: "Pantry", fridge: "Fridge", freezer: "Freezer", other: "Elsewhere" };

export function Pantry() {
  const [p, setP] = useState(null);
  const [text, setText] = useState("");
  const [place, setPlace] = useState("pantry");
  const load = () => api("/api/kitchen/pantry").then(setP).catch((e) => toast("Couldn't load the pantry: " + e.message));
  useEffect(() => { load(); }, []);
  if (!p) return html`<div class="boot">Loading…</div>`;
  const save = (item, body) => api("/api/kitchen/items", { method: "PUT", body: { item, ...body } }).then(load).catch((e) => toast("Couldn't save: " + e.message));
  const add = (e) => { e.preventDefault(); const t = text.trim(); if (!t) return; setText(""); save(t, { pantry: "have", location: place }); };
  const groups = Object.keys(PLACES).map((k) => [k, p.items.filter((x) => (x.location || "other") === k)]).filter(([, xs]) => xs.length);
  const low = p.items.filter((x) => x.pantry !== "have").length;
  return html`
    <p class="intro">What you keep on hand. Mark something <b>low</b> or <b>out</b> and it goes on this week's list; tick it off in the store
      and it's <b>have</b> again. Items on the list that you <b>have</b> are set apart as "probably have".</p>
    ${p.items.length > 0 && html`<p class="small"><b>${low}</b> low or out · <a href="#/kitchen/list">Shopping list →</a></p>`}
    <form class="kquick" onSubmit=${add}>
      <input list="kitems" placeholder="Keep track of: olive oil" value=${text} onInput=${(e) => setText(e.target.value)} aria-label="Item to keep track of" />
      <select aria-label="Where" value=${place} onChange=${(e) => setPlace(e.target.value)}>${Object.entries(PLACES).map(([k, v]) => html`<option value=${k}>${v}</option>`)}</select>
      <button class="primary" disabled=${!text.trim()}>Add</button><${ItemNames} /></form>
    ${!p.items.length && html`<p class="muted">Nothing tracked yet. Add the things you keep stocked: oils, spices, rice, coffee, freezer meat.</p>`}
    <div class="cols">${groups.map(([k, xs]) => html`<section class="card" key=${k}><h2>${PLACES[k]}</h2>
      <ul class="kpantry">${xs.map((x) => html`<li key=${x.key} class=${"p-" + x.pantry}>
        <span class="kpantry-name">${x.name}</span>
        <span class="seg">${["have", "low", "out"].map((s) => html`<button class=${"preset" + (x.pantry === s ? " on" : "")}
          aria-pressed=${x.pantry === s} onClick=${() => save(x.key, { pantry: s })}>${s}</button>`)}</span>
        <select aria-label="Where" value=${x.location || "other"} onChange=${(e) => save(x.key, { location: e.target.value })}>
          ${Object.entries(PLACES).map(([kk, v]) => html`<option value=${kk}>${v}</option>`)}</select>
        <button class="link small" title="Stop keeping track" aria-label=${"Stop tracking " + x.name} onClick=${() => save(x.key, { pantry: null })}>✕</button>
      </li>`)}</ul></section>`)}</div>`;
}

// On a recipe's page: plan it this week.
export function AddToWeek({ recipe, servings }) {
  const [done, setDone] = useState(false);
  const add = async () => {
    try { await api(`/api/kitchen/week/${weekOf()}/recipes`, { method: "POST", body: { recipe_id: recipe.id, servings } }); setDone(true); toast("Added to this week."); }
    catch (e) { toast("Couldn't add it: " + e.message); }
  };
  return done ? html`<a class="button" href="#/kitchen/week">This week →</a>` : html`<button onClick=${add}>Add to this week</button>`;
}
