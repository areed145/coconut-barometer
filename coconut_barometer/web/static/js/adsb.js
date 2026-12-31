// ADS-B: the planes the receiver hears (Settings → ADS-B), kept by the site (adsb/). Like APRS → Igate, over a window
// (24h … All, or custom dates): the map of every track (2D, or 3D at each plane's altitude: adsb_map.js) with the
// planes in the air now, how far they were heard (with the Weibull fit whose 90% distance is the effective range, as
// the igate's), altitude against distance (the lowest traces the radio horizon), the farthest planes, and planes per day.
import uPlot from "../vendor/uPlot.esm.js";
import { html, useState, useEffect, useMemo, useRef, api, ago, every, num, signedIn } from "./lib.js";
import { Table } from "./viz.js";
import { Period, dates, periodSpan, periodName, usePeriod } from "./period.js";
import { RangeChart, Plot } from "./igate.js";
import { compass } from "./units.js";
import { AdsbMap, altText, paths } from "./adsb_map.js";
import { trackTags, liveTags, airportCounts, usesAirport, airportOf, AIRPORTS } from "./adsb_transit.js";

const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
// Live: the planes in the air now, each with its current flight (the last 6 hours' tracks, refreshed every 30 s);
// the stats below cover those 6 hours.
const WINDOWS = [["live", "Live", 0.25], ["24h", "24h", 1], ["7d", "7d", 7], ["30d", "30d", 30], ["90d", "90d", 90], ["1y", "1y", 365], ["all", "All", 3650]];
const CELLS = [["0.02", "0.02°"], ["0.05", "0.05°"], ["0.1", "0.1°"], ["0.25", "0.25°"], ["0.5", "0.5°"]];
const MI = 0.621371, FT = 0.3048, KT = 0.514444;
const HOUSES = { lake: "Lake", hewie: "Hewie" };
const len = (units, km, digits) => (km == null ? "–" : units === "imperial"
  ? `${(km * MI).toFixed(digits ?? (km * MI < 10 ? 1 : 0))} mi` : `${km.toFixed(digits ?? (km < 10 ? 1 : 0))} km`);
const when = (ts) => new Date(ts * 1000).toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
const speed = (units, ms) => (ms == null ? "–" : units === "imperial" ? `${Math.round(ms / KT)} kt` : `${Math.round(ms * 3.6)} km/h`);
const rate = (units, ms) => (ms == null ? "–" : units === "imperial" ? `${Math.round(ms / FT * 60 / 50) * 50} ft/min` : `${ms.toFixed(1)} m/s`);
const bearing = (a, b) => {
  const r = Math.PI / 180, y = Math.sin((b.lon - a.lon) * r) * Math.cos(b.lat * r);
  const x = Math.cos(a.lat * r) * Math.sin(b.lat * r) - Math.sin(a.lat * r) * Math.cos(b.lat * r) * Math.cos((b.lon - a.lon) * r);
  return (Math.atan2(y, x) / r + 360) % 360;
};
const adsbx = (hex, label) => html`<a href=${`https://globe.adsbexchange.com/?icao=${encodeURIComponent(hex)}`} target="_blank" rel="noopener">${label}</a>`;
const axis = () => ({ stroke: css("--muted"), grid: { stroke: css("--line"), width: 1 }, ticks: { stroke: css("--line") } });

function spanOf(period) {
  if (!dates(period)) {
    const hours = 24 * (WINDOWS.find(([t]) => t === period) || WINDOWS[1])[2];
    return { key: period, params: { hours }, hours };
  }
  const [start, end] = periodSpan(period, WINDOWS);
  return { key: period, params: { start, end }, hours: (end - start) / 3600 };
}

const Tile = ({ label, value, note }) => html`<div class="kpi"><span>${label}</span><b>${value}</b>${note && html`<small> ${note}</small>`}</div>`;

// Altitude against distance: per distance bin, the lowest, middle and highest altitude heard, and the radio horizon
// for an antenna 10 m up (4/3 earth): planes below it are hidden by the curve of the earth.
function Heights({ h, units }) {
  const k = units === "imperial" ? MI : 1, a = units === "imperial" ? 1 / FT : 1, dl = units === "imperial" ? "mi" : "km", al = units === "imperial" ? "ft" : "m";
  const make = () => {
    const xs = h.rows.map((r) => r[0] * k);
    const horizon = h.rows.map((r) => { const s = r[0] / 4.12 - Math.sqrt(10); return s > 0 ? s * s * a : 0; });
    const line = (label, v, extra = {}) => ({ label, stroke: css(v), width: 2, points: { show: false }, value: (u, y) => (y == null ? "–" : `${num(Math.round(y))} ${al}`), ...extra });
    return [{
      legend: { live: true }, scales: { x: { time: false } },
      axes: [{ ...axis(), label: `Distance from the receiver (${dl})`, labelSize: 18, labelFont: "11px sans-serif" },
        { ...axis(), size: 60, values: (u, vals) => vals.map((v) => (v >= 1000 ? `${(v / 1000).toFixed(0)}k` : v)) }],
      series: [{ label: "Distance", value: (u, v) => (v == null ? "–" : `${v.toFixed(0)} ${dl}`) },
        line("Highest", "--chart-1"), line("Middle", "--chart-2"), line("Lowest", "--chart-3"),
        line("Radio horizon", "--muted", { dash: [5, 5], width: 1.5 })],
    }, [xs, h.rows.map((r) => r[4] * a), h.rows.map((r) => r[3] * a), h.rows.map((r) => r[2] * a), horizon]];
  };
  return html`<${Plot} make=${make} deps=${[h, units]} height=${260} />`;
}

// Planes and positions per day.
function Days({ days }) {
  const make = () => {
    const xs = days.map(([d]) => new Date(`${d}T12:00:00`).getTime() / 1000);
    return [{
      legend: { live: true }, scales: { x: { time: true }, y: { range: (u, mn, mx) => [0, Math.max(1, mx) * 1.08] } },
      axes: [axis(), { ...axis(), size: 52 }],
      series: [{}, { label: "Planes", stroke: css("--chart-1"), fill: css("--chart-1") + "aa", width: 1, points: { show: false },
        paths: uPlot.paths.bars({ size: [0.8, 40], gap: 1 }) }],
    }, [xs, days.map((d) => d[1])]];
  };
  return html`<${Plot} make=${make} deps=${[days]} height=${180} />`;
}

// The plane picked on the map or in the log: where it is (if in the air now), and its altitude over the window,
// so a climb or descent reads at a glance.
function Picked({ hex, house, span, live, units, onClose }) {
  const [t, setT] = useState(null);
  useEffect(() => {
    let alive = true;
    setT(null);
    const load = () => api("/api/adsb/track", { params: { hex, house, ...span.params } }).then((x) => alive && setT(x)).catch(() => {});
    const stop = every(load, 30000);
    return () => { alive = false; stop(); };
  }, [hex, house, span.key]);
  const now = live.find((a) => a.hex === hex);
  const pts = t?.points || [], last = now || pts[pts.length - 1];
  const flight = now?.flight || pts.findLast?.((p) => p.flight)?.flight;
  const vr = last?.vrate, trend = vr == null ? "" : vr > 1.5 ? "Climbing" : vr < -1.5 ? "Descending" : "Level";
  const a = units === "imperial" ? 1 / FT : 1;
  const make = () => [{
    legend: { live: true }, scales: { x: { time: true } },
    axes: [axis(), { ...axis(), size: 60, values: (u, vals) => vals.map((v) => (v >= 1000 ? `${(v / 1000).toFixed(0)}k` : v)) }],
    series: [{}, { label: `Altitude (${units === "imperial" ? "ft" : "m"})`, stroke: css("--chart-1"), width: 2, points: { show: false }, spanGaps: false,
      value: (u, v) => (v == null ? "–" : num(Math.round(v))) }],
  }, [pts.map((p) => p.ts), pts.map((p) => (p.altitude == null ? null : p.altitude * a))]];
  return html`<div class="card adsbpicked">
    <div class="toolbar"><h2>${flight || hex.toUpperCase()}</h2><span class="muted">${adsbx(hex, hex.toUpperCase())}</span>
      <button class="link" onClick=${onClose}>Close</button></div>
    ${last && html`<div class="kpis">
      <${Tile} label="Altitude" value=${altText(units, last.altitude)} note=${trend && `${trend}${vr != null ? ` · ${rate(units, vr)}` : ""}`} />
      <${Tile} label="Speed" value=${speed(units, last.speed)} note=${last.track != null ? `heading ${compass(last.track)} · ${Math.round(last.track)}°` : ""} />
      <${Tile} label=${now ? "Heard" : "Last kept"} value=${now ? "now" : ago(last.ts)} note=${now?.squawk ? `squawk ${now.squawk}` : ""} />
    </div>`}
    ${pts.length > 1 ? html`<${Plot} make=${make} deps=${[t, units]} height=${200} />`
      : html`<p class="muted small">${t ? "Not enough kept positions in this window to draw its climb and descent." : "Loading…"}</p>`}
  </div>`;
}

export function Adsb() {
  const [period, setPeriod] = usePeriod("adsb", { presets: WINDOWS, fallback: "24h" });
  const span = useMemo(() => spanOf(period), [period]);
  const [count, setCount] = useState("aircraft");
  const [cell, setCell] = useState("0.1");
  const [view, setView] = useState("tracks");
  const [d, setD] = useState(null);
  const [err, setErr] = useState("");
  const [tracks, setTracks] = useState(null);
  const [live, setLive] = useState(null);
  const [sel, setSel] = useState(null);
  // Whose receiver: the houses' stay apart, since range and coverage only mean something from one antenna. The
  // switcher shows once the server has a second one; nothing of the last house stays up while the next one loads.
  const [house, setHouse] = useState(() => { try { return HOUSES[localStorage.getItem("adsb:house")] ? localStorage.getItem("adsb:house") : "lake"; } catch { return "lake"; } });
  const pickHouse = (h) => {
    if (h === house) return;
    setHouse(h); setSel(null); setD(null); setTracks(null); setLive(null);
    try { localStorage.setItem("adsb:house", h); } catch { /* this visit only */ }
  };
  const houses = useRef(["lake"]);
  if (live?.houses) houses.current = live.houses;
  useEffect(() => { if (live?.houses && !live.houses.includes(house)) pickHouse("lake"); }, [live]);
  const [hide, setHide] = useState(() => { try { return localStorage.getItem("adsb:hide-through") === "1"; } catch { return false; } });
  const hideThrough = (on) => { setHide(on); try { localStorage.setItem("adsb:hide-through", on ? "1" : "0"); } catch { /* this visit only */ } };
  // Each flight's airports and the planes just passing through (adsb_transit.js), for the map's filters: passing
  // through is judged from the receiver, since an airport nearby makes its flights local.
  const homeAt = d?.home || live?.receiver;
  // The tracks are tagged when they change (every minute or so); the live refresh (every 5 s) tags only the planes in the air.
  const tagged = useMemo(() => trackTags(tracks, homeAt), [tracks, homeAt?.lat, homeAt?.lon]);
  const flying = useMemo(() => liveTags(live?.aircraft, tagged, homeAt), [tagged, live]);
  const through = { ...tagged, ...flying };
  const counts = useMemo(() => airportCounts(tagged), [tagged]);
  // Airport: only the flights that took off from or landed at one (each house keeps its own pick), and which way
  const [airport, setAirport] = useState(() => { try { return localStorage.getItem(`adsb:airport:${house}`) || ""; } catch { return ""; } });
  useEffect(() => { try { setAirport(localStorage.getItem(`adsb:airport:${house}`) || ""); } catch { setAirport(""); } }, [house]);
  const pickAirport = (c) => { setAirport(c); try { localStorage.setItem(`adsb:airport:${house}`, c); } catch { /* this visit only */ } };
  const [way, setWay] = useState(() => { try { return localStorage.getItem("adsb:airport-way") || "both"; } catch { return "both"; } });
  const pickWay = (w) => { setWay(w); try { localStorage.setItem("adsb:airport-way", w); } catch { /* this visit only */ } };
  // Color the map by altitude, or by the airport each flight used (gray: none)
  const [colorBy, setColorBy] = useState(() => { try { return localStorage.getItem("adsb:color") === "airport" ? "airport" : "altitude"; } catch { return "altitude"; } });
  const pickColor = (c) => { setColorBy(c); try { localStorage.setItem("adsb:color", c); } catch { /* this visit only */ } };
  const byAirport = useMemo(() => (colorBy === "airport" ? { house, ends: tagged.ends, live: flying.live, way: airport ? way : "both" } : null),
    [colorBy, house, tagged, flying, airport, way]);
  useEffect(() => {
    let alive = true;
    const load = () => api("/api/adsb/live", { params: { house } }).then((x) => alive && setLive(x)).catch(() => {});
    const stop = every(load, 5000);
    return () => { alive = false; stop(); };
  }, [house]);
  useEffect(() => {
    let alive = true;
    const load = () => api("/api/adsb/history", { params: { ...span.params, count, cell, house } })
      .then((x) => { if (alive) { setD(x); setErr(""); } }).catch((e) => alive && setErr(e.message));
    const stop = every(load, 60000);
    return () => { alive = false; stop(); };
  }, [span.key, count, cell, house]);
  useEffect(() => {
    let alive = true;
    const load = () => api("/api/adsb/tracks", { params: { ...span.params, house } }).then((x) => alive && setTracks(paths(x))).catch(() => {});
    const stop = every(load, period === "live" ? 30000 : span.hours <= 48 ? 60000 : 300000);
    return () => { alive = false; stop(); };
  }, [span.key, house]);

  const switcher = houses.current.length > 1 && html`<span class="seg" role="group" aria-label="House">${houses.current.map((h) => html`<button key=${h}
    class=${h === house ? "primary" : ""} aria-pressed=${h === house} onClick=${() => pickHouse(h)}>${HOUSES[h] || h}</button>`)}</span>`;
  // The map and the planes in the air show as soon as they're in; the window's stats (the slowest to work out) fill in after.
  if (!d && !live) return html`${switcher && html`<div class="toolbar">${switcher}</div>`}${err ? html`<p class="problem">${err}</p>` : html`<div class="boot">Loading…</div>`}`;
  const t = d?.totals, dist = d?.distance, fit = dist?.fit, home = d?.home || live?.receiver, units = d?.units || live?.units;
  const win = dates(period) ? periodName(period, WINDOWS) : period === "live" ? "6h" : (WINDOWS.find(([w]) => w === period) || WINDOWS[1])[1];
  const feed = live?.feed, air = live?.aircraft || [];
  const quiet = d && !t.positions && !live?.kept?.positions;
  const cols = [
    { key: "flight", label: "Flight", fmt: (f, r) => adsbx(r.hex, f || r.hex.toUpperCase()) },
    { key: "km", label: "Distance", num: true, fmt: (km) => len(units, km) },
    { key: "bearing", label: "Direction", num: true, fmt: (b) => `${compass(b)} · ${Math.round(b) % 360}°` },
    { key: "altitude", label: "Altitude", num: true, fmt: (m) => altText(units, m) },
    { key: "ts", label: "Heard", num: true, fmt: (ts) => when(ts) },
  ];
  const onMap = view !== "cells" || period === "live";
  const shownTracks = !tracks ? tracks : airport ? tracks.filter((p) => usesAirport(through.ends.get(p), airport, way))
    : hide ? tracks.filter((p) => !through.paths.has(p)) : tracks;
  const shownLive = airport ? air.filter((a) => usesAirport(through.live.get(a.hex), airport, way))
    : hide ? air.filter((a) => !through.hexes.has(a.hex)) : air;
  const listed = airport && !counts.some(([c]) => c === airport)
    ? [...counts, [airport, AIRPORTS.find((ap) => ap[0] === airport)?.[1] || airport, { to: 0, from: 0 }]] : counts;
  const far = (d?.farthest || []).map((r) => ({ ...r, bearing: home ? bearing(home, r) : null }));
  return html`
    <div class="toolbar">
      ${switcher}
      <${Period} value=${period} onChange=${setPeriod} presets=${WINDOWS} label="Window" />
      ${period !== "live" && html`<label class="muted small">Map
        <select aria-label="Map" value=${view} onChange=${(e) => setView(e.target.value)}>
          <option value="tracks">Tracks</option><option value="cells">Coverage grid</option>
        </select></label>`}
      ${view === "cells" && period !== "live" && html`<label class="muted small">Grid
        <select aria-label="Grid cell" value=${cell} onChange=${(e) => setCell(e.target.value)}>
          ${CELLS.map(([v, label]) => html`<option key=${v} value=${v}>${label}</option>`)}
        </select></label>`}
      ${onMap && listed.length > 0 && html`<label class="muted small" title="Only the flights that took off from or landed at this airport. A track counts when it starts or ends near the field, low and heading away or in: the receiver often loses a plane before it touches down.">Airport
        <select aria-label="Airport" value=${airport} onChange=${(e) => pickAirport(e.target.value)}>
          <option value="">All</option>
          ${listed.map(([c, name, n]) => html`<option key=${c} value=${c}>${c} · ${name} (${num(n.to)} in, ${num(n.from)} out)</option>`)}
        </select></label>`}
      ${onMap && airport && html`<span class="seg" role="group" aria-label="Arrivals or departures">${[["both", "Both"], ["to", "Arrivals"], ["from", "Departures"]].map(([w, label]) => html`<button
        key=${w} class=${way === w ? "primary" : ""} aria-pressed=${way === w} onClick=${() => pickWay(w)}>${label}</button>`)}</span>`}
      ${onMap && !airport && html`<label class="muted small" title="Flights that didn't take off or land at an airport near the receiver, stayed above 3,000 ft and didn't circle: airliners crossing, climbing or coming down to airports farther off">
        <input type="checkbox" checked=${hide} onChange=${(e) => hideThrough(e.target.checked)} /> Hide overflights
        ${hide && html` (${num(period === "live" ? through.hexes.size : through.paths.size)} hidden)`}</label>`}
      ${onMap && airport && html`<span class="muted small">${num(period === "live" ? shownLive.length : shownTracks?.length || 0)} shown</span>`}
      ${onMap && html`<label class="muted small" title="Color each flight by its altitude, or by the airport it landed at or took off from (gray: none)">Color
        <select aria-label="Color by" value=${colorBy} onChange=${(e) => pickColor(e.target.value)}>
          <option value="altitude">Altitude</option><option value="airport">Airport</option>
        </select></label>`}
    </div>
    ${err && html`<p class="problem">${err}</p>`}
    <div class="kpis">
      <${Tile} label="In the air now" value=${num(air.filter((a) => a.lat != null).length)} note=${feed?.state === "reading" ? `${num(air.length)} heard` : feed?.state || "…"} />
      <${Tile} label="Planes" value=${t ? num(t.aircraft) : "…"} note=${`in ${win}`} />
      <${Tile} label="Positions kept" value=${t ? num(t.positions) : "…"} note=${t?.max_altitude != null ? `highest ${altText(units, t.max_altitude)}` : ""} />
      <${Tile} label="Effective range" value=${fit ? len(units, fit.effective_km) : d ? "–" : "…"}
        note=${fit ? `90% of the fit · half within ${len(units, fit.r50_km)}` : d ? "needs more planes" : ""} />
      <${Tile} label="Farthest" value=${d ? len(units, dist?.max_km) : "…"} note=${dist?.p90_km != null ? `90% within ${len(units, dist.p90_km)}` : ""} />
    </div>
    ${quiet && html`<p class="muted">Nothing kept yet.${signedIn() ? html` Set the receiver's feed under <a href="#/settings/adsb">Settings → ADS-B</a>.` : ""}</p>`}
    <${AdsbMap} key=${house} tracks=${shownTracks} live=${shownLive} home=${home} fit=${fit} cells=${d?.cells} view=${view} units=${units}
      sel=${sel} onSel=${setSel} liveOnly=${period === "live"}
      airports=${byAirport} />
    ${sel && html`<${Picked} hex=${sel} house=${house} span=${span} live=${air} units=${units} onClose=${() => setSel(null)} />`}
    ${dist && html`<div class="card">
      <h2>How far</h2>
      <div class="toolbar"><span class="seg" aria-label="Count">${[["aircraft", "Planes (at their farthest)"], ["positions", "Positions"]].map(([v, label]) => html`<button
        key=${v} class=${count === v ? "primary" : ""} onClick=${() => setCount(v)}>${label}</button>`)}</span></div>
      <p class="muted small">${num(dist.n)} ${count === "aircraft" ? "planes" : "positions"}, ${len(d.units, dist.bin_km, 1)} bins
        ${dist.beyond ? ` · ${num(dist.beyond)} farther than the last bin (the farthest 1%) aren't drawn but count in the fit` : ""}</p>
      ${dist.n ? html`<${RangeChart} dist=${dist} units=${d.units} count=${count} from="the receiver" />` : html`<p class="muted">Nothing in ${win}.</p>`}
      ${fit && html`<p class="muted small">Weibull fit to the cumulative share: shape ${fit.k}, scale ${len(d.units, fit.scale_km)},
        R² ${fit.r2}. Effective range is the distance it puts 90% within; 95% within ${len(d.units, fit.r95_km)}.</p>`}
    </div>`}
    ${d?.heights?.rows?.length > 1 && html`<div class="card">
      <h2>Altitude against distance</h2>
      <p class="muted small">The lowest plane heard at each distance follows the radio horizon (dashed: an antenna 10 m up):
        nearer the ground than that, the curve of the earth hides it.</p>
      <${Heights} h=${d.heights} units=${d.units} />
    </div>`}
    <div class="card">
      <h2>Long-distance log</h2>
      ${far.length ? html`<${Table} rows=${far} cols=${cols} initial="km" onPick=${(r) => setSel(r.hex)} />` : html`<p class="muted">${d ? `Nothing in ${win}.` : "Loading…"}</p>`}
      <p class="muted small">Each plane at its farthest position in ${win}. Click one to see it on the map. Positions past 700 km are
        bad decodes and left out.</p>
    </div>
    ${d?.days?.length > 1 && html`<div class="card"><h2>Planes per day</h2><${Days} days=${d.days} /></div>`}
    <p class="muted small">${live?.kept?.first_ts ? `Kept since ${when(live.kept.first_ts)}.` : ""}
      ${feed?.state && feed.state !== "reading" ? ` Feed: ${feed.state}${feed.error ? ` (${feed.error})` : ""}.` : ""}</p>`;
}
