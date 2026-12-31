// Where the ADS-B page's flights came from and went (adsb.js): the area airports a track took off from or landed at,
// and the planes just passing through, for "Hide overflights" and the Airport filter. No imports, so tests run it in Node.
const FT = 0.3048;

// The public airports around both receivers (Lake, by Lake Conroe, and Hewie, in northwest Houston) that see enough
// traffic to matter, from OurAirports: [code, name, lat, lon, field elevation m, reach km]. Reach is how far out a
// track may end or start and still count as landing or taking off there: a receiver often loses a plane well before
// it touches down (Lake hears Bush's arrivals only down to about 6,000 ft, 12 km out), most at the big airports.
export const AIRPORTS = [
  ["IAH", "Bush Intercontinental", 29.9844, -95.3414, 30, 25],
  ["HOU", "Hobby", 29.6453, -95.2788, 14, 20],
  ["CXO", "Conroe-North Houston", 30.3518, -95.4145, 75, 12],
  ["DWH", "Hooks", 30.0618, -95.5528, 46, 10],
  ["T51", "Dan Jones", 30.0429, -95.6672, 51, 8],
  ["IWS", "West Houston", 29.8182, -95.6726, 34, 8],
  ["SGR", "Sugar Land", 29.6223, -95.6565, 25, 12],
  ["EFD", "Ellington", 29.6073, -95.1588, 10, 12],
  ["AXH", "Houston Southwest", 29.5061, -95.4769, 21, 8],
  ["LVJ", "Pearland", 29.5213, -95.2421, 13, 8],
  ["T41", "La Porte", 29.6693, -95.0642, 8, 8],
  ["TME", "Houston Executive", 29.8072, -95.8979, 51, 10],
  ["HPY", "Baytown", 29.7861, -94.9527, 10, 8],
  ["UTS", "Huntsville", 30.7469, -95.5872, 111, 10],
  ["60R", "Navasota", 30.3719, -96.1133, 69, 8],
];
// An end of a track counts at an airport when it's within reach, low enough for a plane coming down to it or just up
// from it (450 m over the field, plus 160 m for each km out: a steep 9°, since an end is where the receiver lost or
// first heard it, often above the glide path), and, unless it's on the field (within 3 km), heading in at the end of
// the track or away at its start; above pattern height (450 m), also coming down to it or climbing out, so a plane
// flying level past an airport isn't taken for one landing there.
export const ENDS = { base: 450, slope: 160, field: 3, look: 120 };   // m, m per km, km, s
// Passing through: neither end at an airport within AREA km of the receiver (Lake: Conroe, Hooks, Dan Jones and
// Huntsville, not Bush at 47 km; Hewie: Bush, Hobby and the airports around Houston), never on the ground, its
// 10th-percentile altitude 3,000 ft or more (flying low around the area is local, wherever it lands), and not
// circling below 10,000 ft (its ends at least 60% of its path's length apart). A steady climb or descent passes too:
// the old rule (mostly over 10,000 ft and within 8,000 ft of itself) kept Bush's and Hobby's climbs and descents.
// Tuned on both receivers' 24 hours to Dec 30, 2026: Lake heard 2,253 flights; the old rule hid 792, this hides 1,830
// (Bush's traffic: what's left uses Conroe, Hooks or Dan Jones, or flies low). Hewie heard 1,324: 354 hidden before,
// 486 now (Bush and Hobby are nearby there, so their flights stay).
export const TRANSIT = { area: 45, floor: 3000 * FT, high: 10000 * FT, straight: 0.6 };   // km, m, m, share

const km = (a, b) => {
  const r = Math.PI / 180, x = (b[0] - a[0]) * r * Math.cos(((a[1] + b[1]) / 2) * r), y = (b[1] - a[1]) * r;
  return 6371 * Math.hypot(x, y);
};
const at = (ap) => [ap[3], ap[2]];

// pts: [lon, lat, altitude m (null: on the ground or not reported), ts, ground (1 on the ground)], in time order.
// The airport (its code) a flight's last point landed at ("to") or its first took off from ("from"), or null.
function endAt(pts, end) {
  const n = pts.length, last = end === "to", p = pts[last ? n - 1 : 0];
  if (p[2] == null && !p[4]) return null;
  // the point a couple of minutes back into the track (or as far as it goes), to see which way the plane was going
  let i = last ? n - 1 : 0;
  while (last ? i > 0 : i < n - 1) { i += last ? -1 : 1; if (Math.abs(pts[i][3] - p[3]) >= ENDS.look) break; }
  const ref = pts[i];
  let best = null;
  for (const ap of AIRPORTS) {
    const d = km(p, at(ap));
    if (d > ap[5] || (best && d >= best[1])) continue;
    const agl = p[4] ? 0 : p[2] - ap[4];
    if (agl > ENDS.base + ENDS.slope * d) continue;
    if (!p[4] && d > ENDS.field) {
      if (ref === p || km(ref, at(ap)) - d < 0.3) continue;                       // not heading in (or out, at the start)
      if (agl > ENDS.base && !(ref[2] - p[2] >= 30)) continue;                    // up high: coming down to it, or climbing out
    }
    best = [ap[0], d];
  }
  return best && best[0];
}
export const ends = (pts) => (pts?.length ? { from: endAt(pts, "from"), to: endAt(pts, "to") } : { from: null, to: null });

// home: the receiver {lat, lon}; without it any airport counts as nearby.
export function transiting(pts, home, e = ends(pts)) {
  if (!pts?.length || pts.some((p) => p[4])) return false;
  const near = (c) => c && (!home || km([home.lon, home.lat], at(AIRPORTS.find((ap) => ap[0] === c))) <= TRANSIT.area);
  if (near(e.from) || near(e.to)) return false;
  const alts = pts.map((p) => p[2]).filter((m) => m != null).sort((a, b) => a - b);
  if (!alts.length) return false;
  const p10 = alts[Math.min(alts.length - 1, Math.floor(0.1 * alts.length))];
  if (p10 < TRANSIT.floor) return false;
  if (p10 >= TRANSIT.high) return true;
  let run = 0;
  for (let i = 1; i < pts.length; i++) run += km(pts[i - 1], pts[i]);
  return run < 5 || km(pts[0], pts[pts.length - 1]) >= TRANSIT.straight * run;   // under 5 km heard: too short to judge a turn
}

// For every track (paths()): which airport it came from and went to, and whether it's passing through. `last` is each
// plane's latest track, for liveTags. The heavy part: done when the tracks change, not on every live refresh.
export function trackTags(tracks, home) {
  const out = { paths: new Set(), ends: new Map(), last: new Map() };
  for (const p of tracks || []) {
    const e = ends(p.pts);
    out.ends.set(p, e);
    if (transiting(p.pts, home, e)) out.paths.add(p);
    out.last.set(p.hex, p);                 // in time order: the last one stays
  }
  return out;
}

// Every plane in the air now, judged on its current flight (its last track, if heard within 10 minutes) up to where it
// is now, so "to" is the airport it's coming down to. tagged: trackTags'.
export function liveTags(live, tagged, home) {
  const out = { hexes: new Set(), live: new Map() };
  for (const a of live || []) {
    if (a.lat == null) continue;
    const p = tagged?.last.get(a.hex), here = [a.lon, a.lat, a.ground ? null : a.altitude, a.ts, a.ground ? 1 : 0];
    const pts = p && a.ts - p.pts[p.pts.length - 1][3] < 600 ? [...p.pts, here] : [here];
    const e = ends(pts);
    out.live.set(a.hex, e);
    if (transiting(pts, home, e)) out.hexes.add(a.hex);
  }
  return out;
}

// Both at once: {paths, ends} of the tracks and {hexes, live} of the planes in the air.
export function overflights(tracks, live, home) {
  const t = trackTags(tracks, home);
  return { ...t, ...liveTags(live, t, home) };
}

// How many tracks each airport had, arriving and departing, busiest first: [[code, name, {to, from}], …].
export function airportCounts(o) {
  const n = new Map();
  for (const e of o.ends.values()) for (const k of ["from", "to"]) if (e[k]) {
    const c = n.get(e[k]) || { to: 0, from: 0 };
    c[k]++; n.set(e[k], c);
  }
  return AIRPORTS.filter((ap) => n.has(ap[0])).map((ap) => [ap[0], ap[1], n.get(ap[0])])
    .sort((a, b) => b[2].to + b[2].from - a[2].to - a[2].from);
}
// Whether a flight's ends match the Airport filter: code, and way ("both", "to": arrivals, "from": departures).
export const usesAirport = (e, code, way = "both") => !!e && (way !== "from" && e.to === code || way !== "to" && e.from === code);

// Color by airport: each house's three busiest airports get a color of their own, the same at every window (it follows
// the airport, never its rank), the rest share one, and a flight that used none is gray. Only three: on a map every
// pair of colors sits side by side somewhere, and past three they can't all be told apart (colorblind or not).
export const AIRPORT_COLORS = { lake: ["IAH", "CXO", "DWH"], hewie: ["IAH", "HOU", "DWH"] };
const HUES = { light: [[37, 125, 224], [244, 114, 48], [0, 184, 148]], dark: [[51, 140, 237], [231, 102, 36], [0, 168, 136]] };
const OTHER = { light: [45, 45, 45], dark: [235, 235, 235] }, NONE = [150, 150, 150];
// The airport a flight is colored by: the one it landed at, else the one it took off from; with the Airport filter's
// Departures (way "from"), the one it took off from.
export const airportOf = (e, way = "both") => (!e ? null : way === "from" ? e.from : way === "to" ? e.to : e.to || e.from);
// [r, g, b] of an airport (null: none) at a house, and the key: [[label, [r, g, b]], …].
export function airportColor(code, house, dark) {
  if (!code) return NONE;
  const i = (AIRPORT_COLORS[house] || AIRPORT_COLORS.lake).indexOf(code), m = dark ? "dark" : "light";
  return i >= 0 ? HUES[m][i] : OTHER[m];
}
export const airportKey = (house, dark) => [...(AIRPORT_COLORS[house] || AIRPORT_COLORS.lake).map((c) => [c, airportColor(c, house, dark)]),
  ["Other", airportColor("other", house, dark)], ["None", NONE]];
