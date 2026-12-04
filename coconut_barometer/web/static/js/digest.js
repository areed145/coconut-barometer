// The home digest's archive (#/digest, signed in): every morning's digest from the Lake rack, to read again
// (web/digest.py). #/digest lists the days; #/digest/<YYYY-MM-DD> is one, with its charts interactive where there's
// data for it (hover for values; the email's pictures link here with ?chart=<id>), and the picture otherwise.
// The digest comes as a tree of allowed tags from the server, never as HTML, and is drawn here with Preact.
import uPlot from "../vendor/uPlot.esm.js";
import { html, useState, useEffect, useRef, api, useThemeTick } from "./lib.js";

const TZ = "America/Chicago";                       // the house's time, wherever this is read
const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
const longDate = (d) => new Date(`${d}T12:00:00`).toLocaleDateString(undefined, { weekday: "long", month: "long", day: "numeric", year: "numeric" });
const shortDate = (d) => new Date(`${d}T12:00:00`).toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" });

export function DigestPage({ date, chart }) {
  return date ? html`<${Day} date=${date} chart=${chart} />` : html`<${Days} />`;
}

function Days() {
  const [list, setList] = useState(null);
  const [error, setError] = useState(null);
  useEffect(() => { api("/api/digest/runs").then(setList).catch((e) => setError(e.message)); }, []);
  if (error) return html`<div class="empty">The digests couldn't load: ${error}</div>`;
  if (!list) return html`<div class="boot">Loading…</div>`;
  if (!list.enabled) return html`<div class="empty">The digest archive isn't set up on this server.</div>`;
  if (!list.runs.length) return html`<div class="empty">No digests yet. The first arrives after the next morning's run.</div>`;
  return html`<div class="digest-list">
    ${list.runs.map((r) => html`<a key=${r.date} class="card digest-day" href=${`#/digest/${r.date}`}>
      <div class="digest-day-head"><strong>${shortDate(r.date)}</strong>
        ${r.attention.length ? html`<span class="digest-count">${r.attention.length} to look at</span>` : html`<span class="muted">nothing to look at</span>`}</div>
      <p>${r.lede}</p>
      ${r.attention.length > 0 && html`<ul class="digest-attn">${r.attention.slice(0, 3).map((a, i) => html`<li key=${i}>${a}</li>`)}</ul>`}
    </a>`)}
  </div>`;
}

function Day({ date, chart }) {
  const [d, setD] = useState(null);
  const [error, setError] = useState(null);
  useEffect(() => { setD(null); setError(null); api(`/api/digest/runs/${date}`).then(setD).catch((e) => setError(e.status === 404 ? "No digest that day." : e.message)); }, [date]);
  useEffect(() => {                                   // opened from a chart in the email: go to it
    if (!d || !chart) return;
    const t = setTimeout(() => document.getElementById(`chart-${chart}`)?.scrollIntoView({ behavior: "smooth", block: "start" }), 150);
    return () => clearTimeout(t);
  }, [d, chart]);
  const nav = html`<nav class="digest-nav">
    <a href="#/digest">← Every digest</a>
    <span>${d?.older && html`<a href=${`#/digest/${d.older}`}>‹ ${shortDate(d.older)}</a>`}
      ${d?.newer && html`<a href=${`#/digest/${d.newer}`}>${shortDate(d.newer)} ›</a>`}</span>
  </nav>`;
  if (error) return html`${nav}<div class="empty">${error}</div>`;
  if (!d) return html`${nav}<div class="boot">Loading…</div>`;
  return html`${nav}<article class="digest">
    <p class="muted digest-when">${longDate(d.date)}${d.window ? ` · ${d.window}` : ""}</p>
    ${d.nodes.map((n, i) => html`<${Node} key=${i} n=${n} charts=${d.charts} />`)}
  </article>`;
}

// One node of the digest: text, a chart, or an allowed tag with its allowed attributes (web/digest.py).
function Node({ n, charts }) {
  if (typeof n === "string") return n;
  if (n.chart) return charts[n.chart] ? html`<${DigestChart} id=${n.chart} c=${charts[n.chart]} />` : null;
  const kids = (n.children || []).map((k, i) => html`<${Node} key=${i} n=${k} charts=${charts} />`);
  const a = n.attrs || {};
  const external = n.tag === "a" && /^https?:/i.test(a.href || "") && !a.href.startsWith(location.origin + "/#");
  return html`<${n.tag} class=${a.class} href=${a.href} target=${external ? "_blank" : undefined}
    rel=${external ? "noopener" : undefined}>${kids}<//>`;
}

function DigestChart({ id, c }) {
  return html`<figure class="digest-chart" id=${`chart-${id}`}>
    ${c.data ? html`<figcaption>${c.title}</figcaption><${Interactive} spec=${c.data} />`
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
