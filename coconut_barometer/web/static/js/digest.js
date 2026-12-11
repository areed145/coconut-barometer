// The home digest's archive (#/digest, signed in): every morning's digest from the Lake rack, to read again
// (web/digest.py). A month calendar marks the days with a digest (and how many things each asked you to look at);
// the chosen day reads beside it (#/digest/<YYYY-MM-DD>; #/digest is the newest), with its charts interactive where
// there's data for it (hover for values; the email's pictures link here with ?chart=<id>; digest_charts.js draws the
// ones without a time axis), and the picture only for an older digest saved before those had data. The cameras'
// pictures the digest placed show as a grid (#/digest/<day>?snap=<id> from the email scrolls to one). HTML and PDF
// download the day as the email, pictures included (a day saved before PDFs: Print, the browser's print dialog).
// Daily | Weekly | Weather switches to the weekly digests (Sundays; #/digest/week/<the week's Sunday>), listed by week,
// or the evening weather reports (#/digest/weather/<day>), on the same calendar as the dailies. All three share one look
// (the homelab repo's web/digest/report.py), and HTML and PDF download the full report.
// The digest comes as a tree of allowed tags from the server, never as HTML, and is drawn here with Preact.
import uPlot from "../vendor/uPlot.esm.js";
import { html, useState, useEffect, useRef, api, useThemeTick } from "./lib.js";
import { DigestSvgChart, SVG_KINDS } from "./digest_charts.js";

const TZ = "America/Chicago";                       // the house's time, wherever this is read
const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
const longDate = (d) => new Date(`${d}T12:00:00`).toLocaleDateString(undefined, { weekday: "long", month: "long", day: "numeric", year: "numeric" });
const shortDate = (d) => new Date(`${d}T12:00:00`).toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" });
const plusDays = (d, n) => { const t = new Date(`${d}T12:00:00`); t.setDate(t.getDate() + n); return t.toLocaleDateString("sv"); };
const weekSpan = (d, end) => {                         // "Nov 29 – Dec 5"
  const a = new Date(`${d}T12:00:00`), b = new Date(`${end || plusDays(d, 6)}T12:00:00`);
  const md = { month: "short", day: "numeric" };
  return `${a.toLocaleDateString(undefined, md)} – ${b.toLocaleDateString(undefined, a.getMonth() === b.getMonth() ? { day: "numeric" } : md)}`;
};
const href = (kind, d) => (kind === "weeks" ? `#/digest/week/${d}` : kind === "weather" ? `#/digest/weather/${d}` : `#/digest/${d}`);
const EMPTY = { runs: "No digests yet. The first arrives after the next morning's run.",
  weeks: "No weekly digests yet. The first arrives on Sunday morning.", weather: "No weather reports yet. The first arrives at 8 pm." };
const MISSING = { runs: "No digest that day.", weeks: "No weekly digest that week.", weather: "No weather report that day." };
const FILE = { runs: "home-digest", weeks: "weekly-home-digest", weather: "weather-report" };

export function DigestPage({ date, week, weather, chart, snap }) {
  const kind = week ? "weeks" : weather ? "weather" : "runs";
  const [list, setList] = useState(null);
  const [error, setError] = useState(null);
  useEffect(() => { setList(null); setError(null); api(`/api/digest/${kind}`).then(setList).catch((e) => setError(e.message)); }, [kind]);
  const tabs = html`<nav class="digest-kinds" aria-label="Daily or weekly digests, or the weather reports">
    <a href="#/digest" class=${kind === "runs" ? "on" : ""}>Daily</a><a href="#/digest/week" class=${kind === "weeks" ? "on" : ""}>Weekly</a>
    <a href="#/digest/weather" class=${kind === "weather" ? "on" : ""}>Weather</a>
  </nav>`;
  if (error) return html`${tabs}<div class="empty">The digests couldn't load: ${error}</div>`;
  if (!list) return html`${tabs}<div class="boot">Loading…</div>`;
  if (!list.enabled) return html`<div class="empty">The digest archive isn't set up on this server.</div>`;
  if (!list.runs.length) return html`${tabs}<div class="empty">${EMPTY[kind]}</div>`;
  const shown = date || list.runs[0].date;              // #/digest (or #/digest/week) opens the newest
  return html`${tabs}<div class="digest-wrap">
    ${kind === "weeks" ? html`<${Weeks} runs=${list.runs} selected=${shown} />` : html`<${Calendar} kind=${kind} runs=${list.runs} selected=${shown} />`}
    <div class="digest-main"><${Day} kind=${kind} date=${shown} chart=${chart} snap=${snap} /></div>
  </div>`;
}

// The weekly digests, newest first: each week, marked with how many things it asked you to look at.
function Weeks({ runs, selected }) {
  return html`<aside class="card digest-cal digest-weeks">
    <strong>Weekly digests</strong>
    <ul>${runs.map((r) => html`<li key=${r.date}><a class=${r.date === selected ? "on" : ""} href=${href("weeks", r.date)} title=${r.lede}>
      <span>${weekSpan(r.date, r.week_end)}</span>
      ${r.attention.length ? html`<i class="digest-cal-flag">${r.attention.length}</i>` : html`<i class="digest-cal-dot"></i>`}</a></li>`)}</ul>
    <p class="digest-cal-key muted"><i class="digest-cal-dot"></i> a week <i class="digest-cal-flag">2</i> things to look at</p>
  </aside>`;
}

// A month at a time: a day with a digest is a link, marked with how many things it asked you to look at.
function Calendar({ kind = "runs", runs, selected }) {
  const byDay = Object.fromEntries(runs.map((r) => [r.date, r]));
  const [month, setMonth] = useState(selected.slice(0, 7));
  useEffect(() => { setMonth(selected.slice(0, 7)); }, [selected]);
  const [y, m] = month.split("-").map(Number);
  const first = new Date(y, m - 1, 1), days = new Date(y, m, 0).getDate();
  const lead = (first.getDay() + 6) % 7;                // weeks start Monday
  const pad = (n) => String(n).padStart(2, "0");
  const shift = (k) => { const d = new Date(y, m - 1 + k, 1); setMonth(`${d.getFullYear()}-${pad(d.getMonth() + 1)}`); };
  const months = new Set(runs.map((r) => r.date.slice(0, 7)));
  const oldest = runs[runs.length - 1].date.slice(0, 7), newest = runs[0].date.slice(0, 7);
  const today = new Date().toLocaleDateString("sv");
  const cells = [...Array(lead).fill(null), ...Array.from({ length: days }, (_, i) => `${month}-${pad(i + 1)}`)];
  return html`<aside class="card digest-cal">
    <div class="digest-cal-head">
      <button aria-label="Previous month" disabled=${month <= oldest} onClick=${() => shift(-1)}>‹</button>
      <strong>${first.toLocaleDateString(undefined, { month: "long", year: "numeric" })}</strong>
      <button aria-label="Next month" disabled=${month >= newest} onClick=${() => shift(1)}>›</button>
    </div>
    <div class="digest-cal-grid">
      ${["M", "T", "W", "T", "F", "S", "S"].map((d, i) => html`<span key=${"h" + i} class="digest-cal-dow">${d}</span>`)}
      ${cells.map((d, i) => {
        if (!d) return html`<span key=${"b" + i}></span>`;
        const r = byDay[d], n = +d.slice(8);
        const cls = ["digest-cal-day", r ? "has" : "", d === selected ? "on" : "", d === today ? "today" : ""].join(" ");
        return r ? html`<a key=${d} class=${cls} href=${href(kind, d)} title=${r.lede}>
            ${n}${r.attention.length ? html`<i class="digest-cal-flag">${r.attention.length}</i>` : html`<i class="digest-cal-dot"></i>`}</a>`
          : html`<span key=${d} class=${cls}>${n}</span>`;
      })}
    </div>
    ${kind === "weather" ? html`<p class="digest-cal-key muted"><i class="digest-cal-dot"></i> a report</p>`
      : html`<p class="digest-cal-key muted"><i class="digest-cal-dot"></i> a digest <i class="digest-cal-flag">2</i> things to look at</p>`}
    ${!months.has(month) && html`<p class="muted digest-cal-key">${kind === "weather" ? "No reports this month." : "No digests this month."}</p>`}
  </aside>`;
}

function Day({ kind = "runs", date, chart, snap }) {
  const [d, setD] = useState(null);
  const [error, setError] = useState(null);
  const weekly = kind === "weeks";
  useEffect(() => {
    setD(null); setError(null);
    api(`/api/digest/${kind}/${date}`).then(setD).catch((e) => setError(e.status === 404 ? MISSING[kind] : e.message));
  }, [kind, date]);
  useEffect(() => {                                   // opened from a chart or picture in the email: go to it
    if (!d || !(chart || snap)) return;
    const id = chart ? `chart-${chart}` : `snap-${snap}`;
    const t = setTimeout(() => document.getElementById(id)?.scrollIntoView({ behavior: "smooth", block: "center" }), 150);
    return () => clearTimeout(t);
  }, [d, chart, snap]);
  const nav = html`<nav class="digest-nav">
    ${d?.older ? html`<a href=${href(kind, d.older)}>‹ ${weekly ? weekSpan(d.older) : shortDate(d.older)}</a>` : html`<span></span>`}
    ${d?.newer && html`<a href=${href(kind, d.newer)}>${weekly ? weekSpan(d.newer) : shortDate(d.newer)} ›</a>`}
  </nav>`;
  if (error) return html`${nav}<div class="empty">${error}</div>`;
  if (!d) return html`${nav}<div class="boot">Loading…</div>`;
  const file = FILE[kind];
  return html`${nav}<article class="digest">
    <p class="muted digest-when"><span>${weekly ? `Week of ${longDate(d.date)}` : kind === "weather" ? (d.window || longDate(d.date))
        : longDate(d.date)}${d.window && kind !== "weather" ? ` · ${d.window}` : ""}</span>
      <span class="digest-dl">
        <a href=${`/api/digest/${kind}/${d.date}/download.html`} download=${`${file}-${d.date}.html`} title="Download the full report as one HTML file (pictures included)">HTML</a>
        ${d.pdf ? html`<a href=${`/api/digest/${kind}/${d.date}/download.pdf`} download=${`${file}-${d.date}.pdf`} title="Download as a PDF">PDF</a>`
          : html`<a href=${`/api/digest/${kind}/${d.date}/download.html?print=1`} target="_blank" rel="noopener" title="No PDF saved that day: opens the print dialog (Save as PDF)">Print</a>`}
      </span></p>
    ${d.nodes.map((n, i) => html`<${Node} key=${i} n=${n} charts=${d.charts} snaps=${d.snaps || {}} />`)}
  </article>`;
}

// One node of the digest: text, a chart, or an allowed tag with its allowed attributes (web/digest.py).
function Node({ n, charts, snaps }) {
  if (typeof n === "string") return n;
  if (n.chart) return charts[n.chart] ? html`<${DigestChart} id=${n.chart} c=${charts[n.chart]} />` : null;
  if (n.snaps) return html`<${DigestSnaps} ids=${n.snaps.filter((i) => snaps[i])} snaps=${snaps} />`;
  const kids = (n.children || []).map((k, i) => html`<${Node} key=${i} n=${k} charts=${charts} snaps=${snaps} />`);
  const a = n.attrs || {};
  const external = n.tag === "a" && /^https?:/i.test(a.href || "") && !a.href.startsWith(location.origin + "/#");
  return html`<${n.tag} class=${a.class} href=${a.href} target=${external ? "_blank" : undefined}
    rel=${external ? "noopener" : undefined}>${kids}<//>`;
}

// The cameras' pictures beside the paragraph about them: tap for the full size.
function DigestSnaps({ ids, snaps }) {
  if (!ids.length) return null;
  return html`<div class="digest-snaps">${ids.map((i) => html`<figure key=${i} id=${`snap-${i}`}>
    <a href=${snaps[i].full} target="_blank" rel="noopener"><img src=${snaps[i].thumb} alt=${snaps[i].label} loading="lazy" /></a>
    <figcaption>${snaps[i].label}</figcaption></figure>`)}</div>`;
}

function DigestChart({ id, c }) {
  return html`<figure class="digest-chart" id=${`chart-${id}`}>
    ${c.data ? html`<figcaption>${c.title}</figcaption>${SVG_KINDS.includes(c.data.x)
        ? html`<${DigestSvgChart} spec=${c.data} />` : html`<${Interactive} spec=${c.data} />`}`
      : html`<a href=${c.png} target="_blank" rel="noopener"><img src=${c.png} alt=${c.title} loading="lazy" /></a>`}
  </figure>`;
}

// A chart from the digest's data (charts.py's spec): one or more panels over the same x (time, or labelled hours),
// hover synced between them.
function Interactive({ spec }) {
  const box = useRef(null);
  const theme = useThemeTick();
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const cat = spec.x === "cat";
    const xs = cat ? spec.xs.map((_, i) => i) : spec.xs;
    const axis = { stroke: css("--muted"), grid: { stroke: css("--line"), width: 1 }, ticks: { stroke: css("--line") } };
    const sync = uPlot.sync(`digest-${Math.random()}`);
    const plots = [];
    spec.panels.forEach((p, k) => {
      const last = k === spec.panels.length - 1;       // the time axis and its legend entry: on the bottom panel only
      const holder = document.createElement("div");
      if (!last) holder.className = "digest-upper";
      el.appendChild(holder);
      const band = p.band || [];
      const opts = {
        width: el.clientWidth, height: spec.panels.length > 1 ? (k === 0 ? 170 : last ? 150 : 110) : 240,
        tzDate: (ts) => uPlot.tzDate(new Date(ts * 1000), TZ),
        cursor: { sync: { key: sync.key }, points: { size: 6 } },
        legend: { live: true },
        scales: { x: { time: !cat } },
        axes: [!last ? { ...axis, size: 8, values: (u, vals) => vals.map(() => "") }
               : cat ? { ...axis, values: (u, vals) => vals.map((v) => spec.xs[v] ?? "") } : axis,
               { ...axis, size: 52, label: p.unit, labelSize: 18 }],
        series: [{ label: cat ? "hour" : "time", value: cat ? (u, v) => spec.xs[v] ?? "" : undefined },
          ...p.series.map((s, i) => {
            const inBand = band.includes(i);
            return {
              label: s.label, stroke: inBand ? "transparent" : s.color, width: s.kind === "bar" ? 0 : s.kind === "dash" ? 1.5 : 2,
              dash: s.kind === "dash" ? [5, 4] : undefined, points: { show: false },
              fill: s.kind === "bar" ? s.color : s.kind === "area" ? s.color + "33" : undefined,
              paths: s.kind === "bar" ? uPlot.paths.bars({ size: [0.7, 28] }) : s.kind === "step" ? uPlot.paths.stepped({ align: 1 }) : undefined,
              show: true, spanGaps: s.kind !== "bar",
            };
          })],
        bands: band.length === 2 ? [{ series: [band[1] + 1, band[0] + 1], fill: "rgba(5,173,219,.16)" }] : undefined,
      };
      const plot = new uPlot(opts, [xs, ...p.series.map((s) => s.values)], holder);
      sync.sub(plot);
      plots.push(plot);
    });
    const ro = new ResizeObserver(() => plots.forEach((pl) => pl.setSize({ width: el.clientWidth, height: pl.height })));
    ro.observe(el);
    return () => { ro.disconnect(); plots.forEach((pl) => pl.destroy()); el.replaceChildren(); };
  }, [spec, theme]);
  return html`<div class="digest-plot" ref=${box}></div>`;
}
