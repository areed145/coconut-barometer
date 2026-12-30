// The home page (#/): a large link per public section, each with a glance at what's there now (the newest
// photo, each station's weather, the radar, when each tracked callsign was last heard, the planes in the air, the latest music; signed in, visitors too); signed in, the private pages
// in a row below. Each glance loads on its own, and a card whose glance can't load keeps its description.
import { html, useState, useEffect, api, num, ago, pick, every, shade, useThemeTick, isDark, today, dayLabel, photosLink, HealthPanel,
  StatusDot } from "./lib.js";
import { show, compass } from "./units.js";

function useGlance(path, ms) {
  const [d, setD] = useState(null);
  useEffect(() => {
    let live = true;
    const load = () => api(path).then((x) => live && setD(x)).catch(() => {});
    const stop = ms ? every(load, ms) : (load(), () => {});
    return () => { live = false; stop(); };
  }, [path]);
  return d;
}

// Hourly temperatures over the day before a station's newest reading, so one that has stopped reporting
// shows its last day (beside how long ago that was). Fetched again once per hour of new data.
function useDay(st) {
  const ts = st?.obs?.ts, dev = st?.device_id, hour = ts ? Math.floor(ts / 3600) : null;
  const [pts, setPts] = useState(null);
  useEffect(() => {
    if (!hour) return;
    let live = true;
    api(`/api/wx/days?device=${dev}&start=${ts - 86400}&end=${ts}`).then((d) => live && setPts(
      d.days.flatMap((x) => x.hours.map((v, h) => [x.t + h * 3600, v])).filter(([t, v]) => v != null && t > ts - 90000 && t <= ts)))
      .catch(() => {});
    return () => { live = false; };
  }, [dev, hour]);
  return pts;
}

// That day as a soft area along the bottom of the card, colored cold to warm along the
// Settings → Display → Colors gradient (each point by its own temperature).
function DayCurve({ pts }) {
  useThemeTick();
  if (!pts || pts.length < 2) return null;
  const vs = pts.map(([, v]) => v), lo = Math.min(...vs), hi = Math.max(...vs), t0 = pts[0][0], t1 = pts[pts.length - 1][0];
  const share = (v) => (hi > lo ? (v - lo) / (hi - lo) : 0.5);
  const at = ([t, v]) => [((t - t0) / (t1 - t0)) * 100, 38 - share(v) * 28];
  const line = pts.map((p, i) => `${i ? "L" : "M"}${at(p).map((n) => n.toFixed(1)).join(",")}`).join("");
  return html`<svg class="homebg curve" viewBox="0 0 100 40" preserveAspectRatio="none" aria-hidden="true">
    <defs><linearGradient id="home-day" x1="0" x2="1" y1="0" y2="0">
      ${pts.map((p, i) => html`<stop key=${i} offset=${(at(p)[0] / 100).toFixed(3)} stop-color=${shade(share(p[1]))} />`)}
    </linearGradient></defs>
    <path class="fill" d=${`${line}L100,40L0,40Z`} fill="url(#home-day)" />
    <path class="edge" d=${line} stroke="url(#home-day)" vector-effect="non-scaling-stroke" />
  </svg>`;
}

// Signal rings from the corner, like the radio waves in the logo: no map, so no position on the front page.
const Rings = () => html`<svg class="homebg rings" viewBox="0 0 200 200" aria-hidden="true">
  ${[40, 80, 120, 160].map((r) => html`<circle key=${r} cx="200" cy="200" r=${r} />`)}<circle class="dot" cx="200" cy="200" r="10" />
</svg>`;

// image: a photo behind the card's text; media: a picture below it, shown whole (the radar, whose time and credits
// are at its edges).
// pic: light text over a picture of its own (in bg).
function Section({ href, title, line, image, media, srcset, alt = "", bg, pic, style, children }) {
  return html`<a class=${"homecard" + (image || pic ? " pic" : media ? " wide" : "")} href=${href} style=${style}>
    ${image && html`<img src=${image} alt="" decoding="async" />`}${bg}
    <h2>${title}</h2>
    <div class="glance">${children}</div>
    <small>${line}</small>
    ${media && html`<img class="media" src=${media} srcset=${srcset} alt=${alt} width="640" height="360" decoding="async" />`}</a>`;
}

function PhotosCard() {
  const d = useGlance("/api/photos?limit=1");
  const p = d?.photos[0];
  return html`<${Section} href="#/photos" title="Photos" image=${p && pick(p.sizes, ["c", "z", "w"])}
    line="The photostream, albums and the map">
    ${d && html`<div class="glance-row"><b>${num(d.total)}</b><span>photos</span></div>
      ${p?.title && html`<span>Newest: ${p.title}</span>`}`}<//>`;
}

function WeatherCard() {
  const d = useGlance("/api/wx/live", 60000);
  const shown = (d?.stations || []).filter((s) => s.obs);
  const day = useDay(shown[0]);
  return html`<${Section} href="#/weather" title="Weather" line="Live readings, history and records"
    bg=${html`<${DayCurve} pts=${day} />`}>
    ${shown.map((s) => html`<div class="glance-row" key=${s.device_id}>
      <b>${show(d.units, "temp", s.obs.temp, 0)}</b>
      <span>${s.obs.wind_avg > 0 ? `wind ${show(d.units, "speed", s.obs.wind_avg, 0)} ${compass(s.obs.wind_dir)}`.trim() : "calm"}</span>
      <span class="muted">${s.name} · ${ago(s.obs.ts)}</span></div>`)}<//>`;
}

// The newest radar around the stations, drawn on the server (weather/snapshot.py) in the page's light or dark; public,
// as the Radar page is. Each frame has its own address (?t=), so the browser fetches each frame's picture once.
const clock = (ts) => new Date(ts * 1000).toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });
function RadarCard() {
  useThemeTick();
  const d = useGlance("/api/wx/radar/glance", 120000);
  if (!d?.stations.length) return null;
  const src = (scale) => `/api/wx/radar/snapshot.png?theme=${isDark() ? "dark" : "light"}&scale=${scale}&t=${d.t || 0}`;
  const n = d.nearest, around = d.stations.join(", ");
  return html`<${Section} href="#/radar" title="Radar" media=${src(1)} srcset=${`${src(1)} 1x, ${src(2)} 2x`}
    alt=${d.fresh ? `Radar at ${clock(d.t)} around ${around}` : `Radar unavailable around ${around}`}
    line="The latest radar and storm cells around the stations">
    <div class="glance-row"><b>${d.fresh ? `radar ${clock(d.t)}` : "radar unavailable"}</b></div>
    ${d.fresh && n && html`<div class="glance-row"><span>${n.km < 3 ? `raining at ${n.station}`
      : `rain ${show(d.units, "dist", n.km, 0)} ${compass(n.toward)}`}</span></div>`}
    <div class="glance-row"><span>${d.storms ? `${d.storms} storm${d.storms === 1 ? "" : "s"} within ${show(d.units, "dist", d.storm_km, 0)}`
      : "no storms nearby"}</span></div><//>`;
}

function AprsCard() {
  const d = useGlance("/api/aprs/stations", 60000);
  return html`<${Section} href="#/aprs" title="APRS" line="Where tracked radios were last heard, and how far the station's receiver reaches" bg=${html`<${Rings} />`}>
    ${(d?.callsigns || []).map((c) => html`<div class="glance-row" key=${c.callsign}>
      <b>${c.callsign}</b><span class="muted">${c.last ? `heard ${ago(c.last.ts)}` : "not heard yet"}</span></div>`)}<//>`;
}

// A radar scope from the corner: each plane in the air now as an arrow, at its bearing and distance from the
// receiver (to 300 km), colored by altitude along the site gradient. Bearings and distances only: no map, no place.
const SCOPE_KM = 300;
function Scope({ blips }) {
  useThemeTick();
  return html`<svg class="homebg scope" viewBox="-100 -100 200 200" aria-hidden="true">
    ${[33, 66, 100].map((r) => html`<circle key=${r} r=${r} />`)}<line x1="-100" x2="100" /><line y1="-100" y2="100" />
    ${(blips || []).filter((b) => b[1] <= SCOPE_KM).map(([deg, km, trk, alt], i) => {
      const a = (deg * Math.PI) / 180, d = (km / SCOPE_KM) * 100;
      return html`<path key=${i} class="blip" d="M0,-6L4.5,5L0,2.5L-4.5,5Z" fill=${alt == null ? "var(--muted)" : shade(alt / 12500)}
        transform=${`translate(${(Math.sin(a) * d).toFixed(1)},${(-Math.cos(a) * d).toFixed(1)}) rotate(${Math.round(trk || 0)})`} />`;
    })}<circle class="dot" r="3" />
  </svg>`;
}

function AdsbCard() {
  const d = useGlance("/api/adsb/glance", 15000);
  if (d && d.state === "off" && !d.planes_24h) return null;          // no receiver set up
  const u = d?.units, ft = (m) => (u === "imperial" ? `${num(Math.round(m / 0.3048 / 100) * 100)} ft` : `${num(Math.round(m / 10) * 10)} m`);
  const f = d?.farthest_24h;
  return html`<${Section} href="#/adsb" title="ADS-B" line="The planes overhead, in 2D and 3D, and how far the receiver hears"
    bg=${html`<${Scope} blips=${d?.blips} />`}>
    ${d && html`<div class="glance-row"><b>${num(d.airborne)}</b><span>in the air now${d.highest != null ? ` · highest ${ft(d.highest)}` : ""}</span></div>
      <div class="glance-row"><span>${num(d.planes_24h)} planes in 24 hours</span></div>
      ${f && html`<div class="glance-row"><span class="muted">farthest ${show(u, "dist", f.km, 0)}${f.flight ? ` · ${f.flight}` : ""}</span></div>`}`}<//>`;
}

// The last tracks played, one at a time: each album cover fades into the next. Public; the covers are only these
// (music.py), and with reduced motion they change without the fade.
const SLIDE_MS = 6000;
function MusicCard() {
  const d = useGlance("/api/music/glance", 120000);
  const tracks = d?.tracks || [], n = tracks.length;
  const [i, setI] = useState(0);
  useEffect(() => { setI(0); if (n < 2) return; const id = setInterval(() => setI((x) => (x + 1) % n), SLIDE_MS); return () => clearInterval(id); }, [n, tracks[0]?.played_at]);
  if (!n) return null;
  const t = tracks[i % n];
  return html`<${Section} href="#/music" title="Music" pic style=${t.bg ? `background:#${t.bg}` : ""}
    line="What's been playing lately" bg=${html`<div class="homebg slides" aria-hidden="true">${tracks.map((x, k) => x.art && html`<img key=${x.art}
      class=${k === i % n ? "on" : ""} src=${`/api/music/art/${encodeURIComponent(x.art)}?s=640`} alt="" decoding="async" />`)}</div>`}>
    <div class="glance-row"><b>${t.name}</b></div>
    <div class="glance-row"><span>${[t.artist, t.album].filter(Boolean).join(" · ")}</span></div>
    <div class="glance-row"><span class="muted">played ${ago(t.played_at)}</span>
      ${n > 1 && html`<span class="slide-dots">${tracks.map((x, k) => html`<i key=${k} class=${k === i % n ? "on" : ""}></i>`)}</span>`}</div><//>`;
}

// Visitors per day for the last two weeks, as faint bars along the bottom of the card.
function DayBars({ days }) {
  if (!days?.some(Boolean)) return null;
  const hi = Math.max(...days), w = 100 / days.length;
  return html`<svg class="homebg bars" viewBox="0 0 100 40" preserveAspectRatio="none" aria-hidden="true">
    ${days.map((n, i) => html`<rect key=${i} x=${(i * w + w * 0.15).toFixed(2)} width=${(w * 0.7).toFixed(2)}
      y=${(40 - (n / hi) * 36).toFixed(2)} height=${((n / hi) * 36).toFixed(2)} class=${i === days.length - 1 ? "now" : ""} />`)}
  </svg>`;
}

// This site's visitors today (signed in only, as the page is); your own devices aren't among them.
function VisitorsCard() {
  const d = useGlance("/api/visitors/glance", 60000);
  return html`<${Section} href="#/visitors" title="Visitors" bg=${html`<${DayBars} days=${d?.days} />`}
    line=${d && !d.enabled ? "Not being counted: turn it on in Settings → Visitors" : "Who's opened this site, and from where"}>
    ${d && html`<div class="glance-row"><b>${num(d.visitors)}</b><span>visitor${d.visitors === 1 ? "" : "s"} today</span>
        <span class="muted">${num(d.views)} page view${d.views === 1 ? "" : "s"}</span></div>
      ${d.now > 0 && html`<div class="glance-row"><span>${num(d.now)} here now</span></div>`}
      ${d.city && html`<div class="glance-row"><span class="muted">Most from ${d.city}</span></div>`}`}<//>`;
}

// Grafana's dashboards for both houses (signed in only): opens Grafana at its own address (GRAFANA_PUBLIC_URL,
// behind Cloudflare Access). Hidden unless the server links it.
function GrafanaCard() {
  const d = useGlance("/api/grafana/glance", 300000);
  if (!d?.enabled) return null;
  return html`<${Section} href=${d.url} title=${`${d.name} ↗`} line="Home, weather, network and homelab dashboards">
    ${d.up ? html`<div class="glance-row"><b>${num(d.dashboards)}</b><span>dashboards</span></div>`
      : d.up === false ? html`<div class="glance-row"><span class="muted">${d.name} isn't answering</span></div>` : null}<//>`;
}

// fuzer (signed in only): its logo, linking to it. It has its own sign-in, so this is just the way there.
// Hidden unless the server has FUZER_URL (web/fuzer.py). The logo is fuzer's own mark and wordmark (fuzer repo,
// ui/src/brand.tsx), colored by --fz-* in app.css so it follows the light and dark themes as it does in fuzer.
const FZ_WORD = "M41.928 22V9.16Q41.928 7.768 42.528 6.7Q43.128 5.632 44.232 5.008Q45.336 4.384 46.824 4.384Q47.952 4.384 48.768 4.768Q49.584 5.152 50.232 5.824L48.24 7.84Q47.976 7.576 47.664 7.432Q47.352 7.288 46.872 7.288Q46.008 7.288 45.54 7.756Q45.072 8.224 45.072 9.088V22ZM39.24 13.168V10.408H48.504V13.168Z M55.192 22.24Q53.656 22.24 52.468 21.592Q51.28 20.944 50.608 19.792Q49.936 18.64 49.936 17.128V10.408H53.104V17.056Q53.104 17.776 53.344 18.292Q53.584 18.808 54.064 19.072Q54.544 19.336 55.192 19.336Q56.176 19.336 56.728 18.736Q57.28 18.136 57.28 17.056V10.408H60.424V17.128Q60.424 18.664 59.764 19.816Q59.104 20.968 57.916 21.604Q56.728 22.24 55.192 22.24Z M61.904 20.2 68.048 12.208H71.84L65.696 20.2ZM61.904 22V20.2L64.4 19.264H71.696V22ZM62.336 13.144V10.408H71.84V12.208L69.32 13.144Z M79.248 22.24Q77.424 22.24 76.008 21.46Q74.592 20.68 73.764 19.312Q72.936 17.944 72.936 16.192Q72.936 14.464 73.74 13.108Q74.544 11.752 75.936 10.948Q77.328 10.144 79.032 10.144Q80.712 10.144 81.996 10.9Q83.28 11.656 84.012 12.964Q84.744 14.272 84.744 15.928Q84.744 16.24 84.708 16.564Q84.672 16.888 84.576 17.296L74.832 17.32V14.968L83.112 14.944L81.84 15.928Q81.792 14.896 81.468 14.2Q81.144 13.504 80.532 13.132Q79.92 12.76 79.032 12.76Q78.096 12.76 77.4 13.18Q76.704 13.6 76.332 14.356Q75.96 15.112 75.96 16.144Q75.96 17.2 76.356 17.98Q76.752 18.76 77.496 19.18Q78.24 19.6 79.224 19.6Q80.112 19.6 80.832 19.3Q81.552 19 82.08 18.4L83.928 20.248Q83.088 21.232 81.876 21.736Q80.664 22.24 79.248 22.24Z M86.488 22V10.408H89.632V22ZM89.632 15.592 88.408 14.776Q88.624 12.64 89.656 11.404Q90.688 10.168 92.632 10.168Q93.472 10.168 94.144 10.444Q94.816 10.72 95.368 11.344L93.4 13.6Q93.136 13.312 92.764 13.168Q92.392 13.024 91.912 13.024Q90.904 13.024 90.268 13.66Q89.632 14.296 89.632 15.592Z";
const FuzerLogo = () => html`<svg class="fuzer-logo" viewBox="0 0 96.51 32" role="img" aria-label="fuzer">
  <mask id="fz-home-gap" maskUnits="userSpaceOnUse" x="0" y="0" width="32" height="32">
    <rect width="32" height="32" fill="#fff" /><circle cx="16" cy="16" r="6" fill="#000" /></mask>
  <g class="fz-ink" fill="none" stroke-width="2.6" stroke-linejoin="round" stroke-linecap="round" mask="url(#fz-home-gap)">
    <path d="M16 3.5 26.83 9.75v12.5L16 28.5 5.17 22.25V9.75Z" /><path d="M16 3.5V16m10.83 6.25L16 16M5.17 22.25 16 16" /></g>
  <circle class="fz-hub" cx="16" cy="16" r="4.4" /><path class="fz-word" d=${FZ_WORD} /></svg>`;

function FuzerCard() {
  const d = useGlance("/api/fuzer/glance", 300000);
  if (!d?.enabled) return null;
  return html`<${Section} href=${d.url} title=${html`<${FuzerLogo} />`} line="Opens fuzer in this tab; it has its own Microsoft sign-in">
    <div class="glance-row">${d.up ? html`<span>Up</span><span class="muted">${d.url.replace(/^https?:\/\//, "")}</span>`
      : html`<span class="muted">fuzer isn't answering</span>`}</div><//>`;
}

// Highlights: running totals and streaks that mean something from the first week of history, each linking to
// where it comes from. "Record" only once there's more than a year to compare with (the server decides).
function Hl({ href, label, value, note, record }) {
  return html`<a class="wxtile hl" href=${href}><span>${label}${record ? html` <i class="hl-record">record</i>` : ""}</span>
    <b>${value}</b><small>${note || " "}</small></a>`;
}

function Highlights() {
  const d = useGlance("/api/highlights", 300000);
  if (!d) return null;
  const { units: u, weather: w, igate: g, photos: p } = d;
  const rainDigits = u === "imperial" ? 2 : 1;
  const tz = { timeZone: w?.timezone || undefined };
  const date = (ts) => new Date(ts * 1000).toLocaleDateString(undefined, { ...tz, month: "short", day: "numeric" });
  const isoDate = (iso) => date(new Date(iso + "T12:00:00Z").getTime() / 1000);
  const monthName = (ts) => new Date(ts * 1000).toLocaleDateString(undefined, { ...tz, month: "long" });
  const tiles = [];
  if (w) {
    const r = w.rain, m = w.month, y = w.year, since = w.since > y.start ? ` (since ${date(w.since)})` : "";
    tiles.push(r.today >= 0.254 ? html`<${Hl} key="rain" href="#/weather/history?range=24h&chart=rain" label="Rain today"
        value=${show(u, "rain", r.today, rainDigits)} note=${w.name} />`
      : html`<${Hl} key="rain" href="#/weather/history?range=30d&chart=rain" label="Since it rained"
        value=${r.last_day ? (r.days_since === 1 ? "1 day" : `${r.days_since} days`) : "no rain yet"}
        note=${r.last_day ? `${isoDate(r.last_day)} · ${show(u, "rain", r.last_amount, rainDigits)}` : `since ${date(w.since)}`} />`);
    tiles.push(html`<${Hl} key="month" href="#/weather/records" label=${`${monthName(m.start)} so far`}
      value=${`${show(u, "rain", m.rain, rainDigits)} rain`} record=${w.record.length > 0}
      note=${[m.high && `high ${show(u, "temp", m.high.v, 0)} ${date(m.high.ts)}`, m.low && `low ${show(u, "temp", m.low.v, 0)} ${date(m.low.ts)}`].filter(Boolean).join(" · ")} />`);
    const warm = (() => { const mo = new Date(w.as_of * 1000).toLocaleDateString("en-US", { ...tz, month: "numeric" }); return mo >= 4 && mo <= 10; })();
    const year = new Date(w.as_of * 1000).toLocaleDateString("en-US", { ...tz, year: "numeric" });
    tiles.push(warm ? html`<${Hl} key="season" href="#/weather/records" label=${`Days ${u === "imperial" ? "≥ 100 °F" : "≥ 37.8 °C"} in ${year}`}
        value=${num(y.hot_days)} note=${`highs that hot${since}`} />`
      : html`<${Hl} key="season" href="#/weather/records" label=${`Freezing nights in ${year}`}
        value=${num(y.freezing_nights)} note=${`lows of ${u === "imperial" ? "32 °F" : "0 °C"} or below${since}`} />`);
    const l = w.lightning;
    tiles.push(html`<${Hl} key="strike" href="#/weather/history?range=30d&chart=lightning"
      label=${`Lightning within ${u === "imperial" ? "10 mi" : "16 km"}`} value=${l.last_near ? date(l.last_near.ts) : "none yet"}
      note=${`${num(m.strikes)} strike${m.strikes === 1 ? "" : "s"} in ${monthName(m.start)}`} />`);
  }
  if (g?.farthest) tiles.push(html`<${Hl} key="igate" href="#/aprs/igate" label="Farthest radio heard this month"
    value=${show(u, "dist", g.farthest.km, 0)} note=${`${g.farthest.callsign} · ${date(g.farthest.ts)}`} />`);
  if (p) {
    tiles.push(html`<${Hl} key="taken" href=${photosLink({ year: p.year, sort: "taken" })} label=${`Photos taken in ${p.year}`}
      value=${num(p.taken)} note="see them, newest first" />`);
    if (p.top_upload) tiles.push(html`<${Hl} key="top" href=${`#/photos/photo/${p.top_upload.id}`} label="Top upload this month"
      value=${`${num(p.top_upload.views)} views`} note=${p.top_upload.title || "Untitled"} />`);
  }
  if (!tiles.length) return null;
  const stale = w && Date.now() / 1000 - w.as_of > 3 * 3600;
  return html`<section class="highlights" aria-label="Highlights">
    <h2 class="section">Highlights${stale ? html` <span class="muted">weather as of ${date(w.as_of)}</span>` : ""}</h2>
    <div class="hltiles">${tiles}</div></section>`;
}

// Photos taken on today's date in earlier years (not this year's: those are just "recent").
function OnThisDay() {
  const on = today(), year = new Date().getFullYear();
  const d = useGlance(`/api/photos?on=${on}&sort=taken&limit=40`);
  const past = (d?.photos || []).filter((p) => +p.date_taken.slice(0, 4) < year).slice(0, 8);
  if (!past.length) return null;
  const years = (p) => { const n = year - +p.date_taken.slice(0, 4); return n === 1 ? "1 year ago" : `${n} years ago`; };
  return html`<section class="onthisday" aria-label="On this day">
    <h2 class="section">On this day <span class="muted">${dayLabel(on)}</span>
      <a href=${photosLink({ on, sort: "taken" })}>See all</a></h2>
    <div class="otd-strip">${past.map((p) => html`<a key=${p.id} href=${`#/photos/photo/${p.id}`} title=${p.title || "Untitled"}>
      <img src=${pick(p.sizes, ["q", "n", "m"])} alt=${p.title || ""} loading="lazy" decoding="async" /><span>${years(p)}</span></a>`)}</div>
  </section>`;
}

export function Home({ session, pending, queued, health }) {
  return html`<div class="home">
    <header class="home-head">
      <img class="logo hero" src="/static/img/logo-320.png" width="200" height="195" alt="" />
      <h1 class="site-name">Coconut Barometer</h1>
      <p class="muted">Photos, live weather, APRS radio, the planes overhead and music, in one place.</p>
    </header>
    <${HealthPanel} health=${health} fix=${session} />
    <nav class="homecards" aria-label="Sections">
      <${PhotosCard} /><${WeatherCard} /><${RadarCard} /><${AprsCard} /><${AdsbCard} /><${MusicCard} />${session && html`<${VisitorsCard} />`}${session && html`<${GrafanaCard} />`}${session && html`<${FuzerCard} />`}
    </nav>
    <${Highlights} />
    <${OnThisDay} />
    ${session && html`<nav class="homelinks" aria-label="Signed in">
      <a href="#/photos/review">Review${pending ? html`<span class="badge">${pending}</span>` : ""}</a>
      <a href="#/photos/analytics">Analytics</a>
      <a href="#/visitors">Visitors</a>
      <a href="#/status">Status<${StatusDot} health=${health} queued=${queued} /></a>
      <a href="#/settings">Settings</a></nav>`}
  </div>`;
}
