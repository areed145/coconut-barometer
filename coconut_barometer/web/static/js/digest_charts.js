// The digest's charts that aren't over a time or hour axis (charts.py in the homelab repo: heat, range, timeline,
// bars, scatter; and the weather report's rose, weather.py), drawn as SVG to sit beside the uPlot ones: the same theme colours, recessive grid, axis text in
// --muted, and a hover readout for every mark. Series colours come with the data (the site's chart palette).
import { html, useState, useEffect, useRef } from "./lib.js";

const TZ = "America/Chicago";
const HEAT = "#05addb";                                   // the palette's first hue: one-hue ramp, light to dark
const LABEL_W = 132, AXIS_H = 26, ROW = 24;

function useWidth() {
  const ref = useRef(null);
  const [w, setW] = useState(0);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setW(el.clientWidth));
    ro.observe(el);
    setW(el.clientWidth);
    return () => ro.disconnect();
  }, []);
  return [ref, w];
}

const fmt = (v) => v == null ? "–" : Math.abs(v) >= 100 ? Math.round(v).toLocaleString() : (+v.toFixed(1)).toLocaleString();
const clip = (s, n = 20) => s.length <= n ? s : s.slice(0, n - 1) + "…";
const hour = (t) => new Date(t * 1000).toLocaleTimeString(undefined, { timeZone: TZ, hour: "numeric", minute: "2-digit" });

function ticks(lo, hi, n = 5) {
  if (!(hi > lo)) { hi = lo + 1; }
  const raw = (hi - lo) / n, mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw);
  const a = Math.floor(lo / step + 1e-9) * step, b = Math.ceil(hi / step - 1e-9) * step, out = [];   // round out to whole steps
  for (let v = a; v <= b + 1e-9; v += step) out.push(+v.toFixed(6));
  return { lo: a, hi: b, vals: out };
}

// The frame every kind shares: a box that measures itself, an SVG, and a readout that follows the pointer.
function Frame({ height, children, legend }) {
  const [ref, w] = useWidth();
  const [tip, setTip] = useState(null);
  const show = (e, text) => {
    const r = ref.current.getBoundingClientRect();
    setTip({ x: e.clientX - r.left, y: e.clientY - r.top, text });
  };
  return html`<div class="dchart" ref=${ref} onMouseLeave=${() => setTip(null)}>
    ${w > 0 && html`<svg width=${w} height=${height} role="img">${children(w, show, () => setTip(null))}</svg>`}
    ${legend && html`<div class="dchart-legend">${legend}</div>`}
    ${tip && html`<div class="dchart-tip" style=${`left:${Math.min(tip.x + 12, w - 200)}px;top:${tip.y + 14}px`}>${tip.text}</div>`}
  </div>`;
}

const Key = ({ color, label, ring, dash }) => html`<span class="dchart-key">
  <i style=${dash ? `border-top:2px dashed ${color};height:0;width:16px;border-radius:0;background:none`
    : `background:${color}${ring ? ";box-shadow:0 0 0 1.5px var(--fg)" : ""}`}></i>${label}</span>`;

function XAxis({ x0, x1, y, vals, at, label }) {
  return html`<g class="dchart-axis">
    ${vals.map((v) => html`<line x1=${at(v)} x2=${at(v)} y1=${0} y2=${y} class="dchart-grid" />
      <text x=${at(v)} y=${y + 15} text-anchor="middle">${label(v)}</text>`)}
    <line x1=${x0} x2=${x1} y1=${y} y2=${y} class="dchart-base" />
  </g>`;
}

// ---------------------------------------------------------------- heat: rows x columns, one hue
function Heat({ d }) {
  const vals = d.cells.flat().filter((v) => v != null);
  const lo = Math.min(0, ...vals), hi = Math.max(...vals, lo + 1);
  const fill = (v) => v == null ? "transparent" : `color-mix(in oklab, ${HEAT} ${Math.round(8 + 92 * (v - lo) / (hi - lo))}%, var(--surface-2))`;
  const rh = 20, h = d.rows.length * rh + AXIS_H;
  const legend = html`<span class="dchart-key">${fmt(lo)}</span>
    <span class="dchart-ramp" style=${`background:linear-gradient(90deg, ${fill(lo)}, ${fill(hi)})`}></span>
    <span class="dchart-key">${fmt(hi)} ${d.unit}</span>`;
  return html`<${Frame} height=${h} legend=${legend}>${(w, show, hide) => {
    const lw = Math.min(LABEL_W, w * 0.3), cw = (w - lw) / d.cols.length;
    return html`
      ${d.rows.map((r, i) => html`<text class="dchart-label" x=${lw - 8} y=${i * rh + rh / 2 + 4} text-anchor="end">${clip(r)}</text>
        ${d.cells[i].map((v, j) => html`<rect x=${lw + j * cw + 1} y=${i * rh + 1} width=${Math.max(1, cw - 2)} height=${rh - 2} rx="3"
          style=${`fill:${fill(v)}`} class=${v == null ? "dchart-empty" : "dchart-hit"}
          onMouseMove=${(e) => show(e, `${r} · ${d.cols[j]}: ${v == null ? "no data" : `${fmt(v)} ${d.unit}`}`)} />`)}`)}
      ${d.split != null && html`<line x1=${lw} x2=${w} y1=${d.split * rh} y2=${d.split * rh} class="dchart-split" />`}
      <g class="dchart-axis">${d.cols.map((c, j) => j % (cw < 22 ? 4 : 2) === 0 &&
        html`<text x=${lw + j * cw + cw / 2} y=${d.rows.length * rh + 16} text-anchor="middle">${c}</text>`)}</g>`;
  }}<//>`;
}

// ---------------------------------------------------------------- range: today (dot) against a usual range (bar)
// One scale for all rows; or, when the rows carry their own unit (the weather report: °F, %, mph, in), each row on its
// own scale across the same width, its value written at the end (r.text, as the report wrote it) instead of an axis.
function Range({ d, crit }) {
  const own = d.rows.some((r) => r.unit != null);
  const all = d.rows.flatMap((r) => [r.min, r.max, r.today]).filter((v) => v != null);
  const t = ticks(Math.min(...all), Math.max(...all));
  const h = d.rows.length * ROW + (own ? 4 : AXIS_H + 4);
  const legend = html`<${Key} color="color-mix(in oklab, #05addb 30%, var(--surface-2))" label="usual range, 14 days" />
    <${Key} color="var(--muted)" label="average" /><${Key} color="#05addb" label="today" /><${Key} color=${crit} label="today, unusual" />`;
  return html`<${Frame} height=${h} legend=${legend}>${(w, show) => {
    const lw = Math.min(LABEL_W, w * 0.34), rw = own ? Math.min(96, w * 0.24) : 0;
    const scale = (r) => {
      if (!own) return (v) => lw + 8 + (w - lw - 16) * (v - t.lo) / (t.hi - t.lo);
      const lo = Math.min(r.min, r.today), hi = Math.max(r.max, r.today), span = hi - lo || 1;
      return (v) => lw + 8 + (w - lw - rw - 24) * (v - lo) / span;
    };
    return html`${!own && html`<${XAxis} x0=${lw} x1=${w} y=${d.rows.length * ROW} vals=${t.vals} at=${scale()} label=${fmt} />`}
      ${d.rows.map((r, i) => {
        const x = scale(r), cy = i * ROW + ROW / 2, unit = own ? r.unit : d.unit;
        const text = `${r.label}: today ${fmt(r.today)} · usual ${fmt(r.min)}–${fmt(r.max)}, average ${fmt(r.mean)} ${unit || ""}`;
        return html`<g onMouseMove=${(e) => show(e, text)}>
          <rect x=${lw} y=${i * ROW} width=${w - lw} height=${ROW} fill="transparent" />
          <text class="dchart-label" x=${lw - 8} y=${cy + 4} text-anchor="end">${clip(r.label, 22)}</text>
          <rect x=${x(r.min) - 4} y=${cy - 4} width=${Math.max(8, x(r.max) - x(r.min) + 8)} height="8" rx="4"
            style="fill:color-mix(in oklab, #05addb 30%, var(--surface-2))" />
          ${r.mean != null && html`<line x1=${x(r.mean)} x2=${x(r.mean)} y1=${cy - 7} y2=${cy + 7} style="stroke:var(--muted)" stroke-width="1.5" />`}
          <circle cx=${x(r.today)} cy=${cy} r="5" fill=${r.flag ? crit : "#05addb"} style="stroke:var(--surface)" stroke-width="2" />
          ${own && html`<text class="dchart-label" x=${w - rw} y=${cy + 4} style=${r.flag ? `fill:${crit}` : ""}>${r.text || `${fmt(r.today)} ${r.unit}`}</text>`}
        </g>`;
      })}`;
  }}<//>`;
}

// ---------------------------------------------------------------- rose: where the wind blew from, by speed
// The windrose plugin's look (grafana/plugins/kk6gpv-windrose-panel in the homelab repo): 16 petals, each stacked by
// speed bucket in the site gradient, calm as a disc in the middle, rings in % of the time.
function Rose({ d }) {
  const totals = d.petals.map((p) => p.reduce((a, b) => a + (b || 0), 0));
  const max = Math.max(...totals, 1);
  const step = [1, 2, 2.5, 5, 10, 20, 25, 50].find((s) => max / s <= 4);
  const rings = Array.from({ length: Math.floor(max / step) }, (_, k) => (k + 1) * step);
  const shares = d.buckets.map((_, b) => d.petals.reduce((a, p) => a + (p[b] || 0), 0));
  const legend = html`${d.buckets.map((b, i) => html`<${Key} color=${b.color} label=${`${b.label} · ${Math.round(shares[i])}%`} />`)}
    <${Key} color="var(--muted)" label=${`calm · ${Math.round(d.calm)}%`} />`;
  const size = 300;
  return html`<${Frame} height=${size} legend=${legend}>${(w, show, hide) => {
    const cx = w / 2, cy = size / 2, R = size / 2 - 22, r0 = R * 0.12, k = (R - r0) / (max * 1.04);
    const pt = (r, a) => [cx + r * Math.sin(a), cy - r * Math.cos(a)];
    const wedge = (a, r1, r2) => {
      const h = Math.PI / 16 * 0.86, [x1, y1] = pt(r1, a - h), [x2, y2] = pt(r2, a - h), [x3, y3] = pt(r2, a + h), [x4, y4] = pt(r1, a + h);
      return `M${x1},${y1}L${x2},${y2}A${r2},${r2} 0 0 1 ${x3},${y3}L${x4},${y4}A${r1},${r1} 0 0 0 ${x1},${y1}z`;
    };
    return html`<g>
      ${rings.map((v) => html`<circle cx=${cx} cy=${cy} r=${r0 + v * k} fill="none" class="dchart-grid" />
        <text class="dchart-note" x=${cx + 3} y=${cy - r0 - v * k - 3}>${v}%</text>`)}
      ${["N", "E", "S", "W"].map((l, i) => { const [x, y] = pt(R + 12, i * Math.PI / 2);
        return html`<text class="dchart-label" x=${x} y=${y + 4} text-anchor="middle">${l}</text>`; })}
      ${d.petals.map((p, i) => {
        const a = i * Math.PI / 8;
        let r = r0;
        return p.map((v, b) => {
          if (!v) return null;
          const r1 = r, r2 = r + v * k;
          r = r2;
          return html`<path d=${wedge(a, r1, r2)} fill=${d.buckets[b].color} style="stroke:var(--surface)" stroke-width="0.8"
            class="dchart-hit" onMouseMove=${(e) => show(e, `From ${d.dirs[i]}: ${d.buckets[b].label}, ${fmt(v)}% of the time (${fmt(totals[i])}% in all)`)}
            onMouseLeave=${hide} />`;
        });
      })}
      <circle cx=${cx} cy=${cy} r=${r0} style="fill:var(--surface-2)" />
    </g>`;
  }}<//>`;
}

// ---------------------------------------------------------------- timeline: spells over the last 24 hours
function Timeline({ d }) {
  const kinds = [...new Map(d.spans.map((s) => [s.kind, s.color])).entries()];
  const h = d.rows.length * ROW + AXIS_H;
  const six = 6 * 3600, first = Math.ceil(d.start / 3600) * 3600;
  const marks = [];
  for (let t = first; t <= d.end; t += 3600) {
    if (+new Date(t * 1000).toLocaleString("en-US", { timeZone: TZ, hour: "numeric", hour12: false }) % 6 === 0) marks.push(t);
  }
  const legend = kinds.length > 1 ? kinds.map(([k, c]) => html`<${Key} color=${c} label=${k} />`) : null;
  return html`<${Frame} height=${h} legend=${legend}>${(w, show) => {
    const lw = Math.min(LABEL_W + 30, w * 0.38), x = (t) => lw + (w - lw - 4) * (t - d.start) / (d.end - d.start), base = d.rows.length * ROW;
    return html`<${XAxis} x0=${lw} x1=${w} y=${base} vals=${marks} at=${x}
        label=${(t) => new Date(t * 1000).toLocaleTimeString("en-US", { timeZone: TZ, hour: "numeric" }).toLowerCase()} />
      ${d.rows.map((r, i) => html`<text class="dchart-label" x=${lw - 8} y=${i * ROW + ROW / 2 + 4} text-anchor="end">${clip(r, 26)}</text>`)}
      ${d.spans.map((s) => {
        const i = d.rows.indexOf(s.row), mins = Math.round((s.e - s.s) / 60);
        const long = mins >= 90 ? `${(mins / 60).toFixed(mins >= 600 ? 0 : 1)} h` : `${mins} min`;
        return html`<rect x=${x(s.s)} y=${i * ROW + 5} width=${Math.max(3, x(s.e) - x(s.s))} height=${ROW - 10} rx="4" fill=${s.color}
          class="dchart-hit" onMouseMove=${(e) => show(e, `${s.row}: ${s.kind}, ${hour(s.s)} – ${hour(s.e)} (${long})`)} />`;
      })}`;
  }}<//>`;
}

// ---------------------------------------------------------------- bars: one value a row, its note beside it
function Bars({ d }) {
  const t = ticks(0, Math.max(...d.rows.map((r) => r.value)));
  const h = d.rows.length * ROW + AXIS_H + 4;
  return html`<${Frame} height=${h} legend=${html`<span class="dchart-key">${d.unit}</span>`}>${(w, show) => {
    const lw = Math.min(LABEL_W, w * 0.34), room = (w - lw) * 0.72, x = (v) => lw + room * v / t.hi, base = d.rows.length * ROW;
    return html`<${XAxis} x0=${lw} x1=${lw + room} y=${base} vals=${t.vals} at=${x} label=${fmt} />
      ${d.rows.map((r, i) => html`<g onMouseMove=${(e) => show(e, `${r.label}: ${r.note}`)}>
        <rect x=${lw} y=${i * ROW} width=${w - lw} height=${ROW} fill="transparent" />
        <text class="dchart-label" x=${lw - 8} y=${i * ROW + ROW / 2 + 4} text-anchor="end">${clip(r.label, 22)}</text>
        <path d=${bar(lw, i * ROW + 6, Math.max(4, x(r.value) - lw), ROW - 12)} fill=${r.color} />
        <text class="dchart-note" x=${x(r.value) + 6} y=${i * ROW + ROW / 2 + 4}>${r.note}</text>
      </g>`)}`;
  }}<//>`;
}
// square at the baseline, 4 px round at the data end
const bar = (x, y, w, h, r = 4) => `M${x},${y}h${w - r}a${r},${r} 0 0 1 ${r},${r}v${h - 2 * r}a${r},${r} 0 0 1 -${r},${r}h-${w - r}z`;

// ---------------------------------------------------------------- scatter: days against the weather, the fit dashed
function Scatter({ d }) {
  const pts = d.series.flatMap((s) => [...s.points, ...(s.mark ? [s.mark] : []), ...(s.fit || [])]);
  const tx = ticks(Math.min(0, ...pts.map((p) => p[0])), Math.max(...pts.map((p) => p[0])));
  const ty = ticks(0, Math.max(...pts.map((p) => p[1])), 4);
  const h = 250, top = 6, base = h - AXIS_H - 14;
  const legend = d.series.flatMap((s) => [html`<${Key} color=${s.color} label=${`${s.label}, earlier days`} />`,
    s.mark && html`<${Key} color=${s.color} ring label=${`${s.label}, yesterday`} />`,
    s.fit && html`<${Key} color=${s.color} dash label="what the weather predicts" />`]);
  return html`<${Frame} height=${h} legend=${legend}>${(w, show) => {
    const lw = 44, x = (v) => lw + (w - lw - 8) * (v - tx.lo) / (tx.hi - tx.lo), y = (v) => base - (base - top) * (v - ty.lo) / (ty.hi - ty.lo);
    const tip = (s, p, when) => `${s.label}, ${when}: ${fmt(p[1])} h at ${fmt(p[0])} degree days`;
    return html`<${XAxis} x0=${lw} x1=${w} y=${base} vals=${tx.vals} at=${x} label=${fmt} />
      <g class="dchart-axis">${ty.vals.map((v) => html`<line x1=${lw} x2=${w} y1=${y(v)} y2=${y(v)} class="dchart-grid" />
        <text x=${lw - 6} y=${y(v) + 4} text-anchor="end">${fmt(v)}</text>`)}
        <text x=${(lw + w) / 2} y=${h - 4} text-anchor="middle">${d.xunit}</text>
        <text transform=${`translate(11 ${(top + base) / 2}) rotate(-90)`} text-anchor="middle">${d.unit}</text></g>
      ${d.series.map((s) => html`<g>
        ${s.fit && html`<line x1=${x(s.fit[0][0])} y1=${y(s.fit[0][1])} x2=${x(s.fit[1][0])} y2=${y(s.fit[1][1])}
          stroke=${s.color} stroke-width="2" stroke-dasharray="5 4" />`}
        ${s.points.map((p) => html`<circle cx=${x(p[0])} cy=${y(p[1])} r="4" fill=${s.color} fill-opacity=".6"
          style="stroke:var(--surface)" stroke-width="1" class="dchart-hit" onMouseMove=${(e) => show(e, tip(s, p, "a day"))} />`)}
        ${s.mark && html`<circle cx=${x(s.mark[0])} cy=${y(s.mark[1])} r="6.5" fill=${s.color} style="stroke:var(--fg)" stroke-width="2"
          class="dchart-hit" onMouseMove=${(e) => show(e, tip(s, s.mark, "yesterday"))} />`}
      </g>`)}`;
  }}<//>`;
}

export function DigestSvgChart({ spec }) {
  const crit = "#e43979";
  switch (spec.x) {
    case "heat": return html`<${Heat} d=${spec} />`;
    case "range": return html`<${Range} d=${spec} crit=${crit} />`;
    case "timeline": return html`<${Timeline} d=${spec} />`;
    case "bars": return html`<${Bars} d=${spec} />`;
    case "scatter": return html`<${Scatter} d=${spec} />`;
    case "rose": return html`<${Rose} d=${spec} />`;
    default: return null;
  }
}
export const SVG_KINDS = ["heat", "range", "timeline", "bars", "scatter", "rose"];
