// Planes just passing through, for the ADS-B page's "Hide overflights" (adsb.js): no imports, so tests run it in Node.
const FT = 0.3048;

// Passing through: a flight that stayed high and roughly level over the area. Judged on most of its points, so one
// bad altitude or a short climb doesn't keep it: its 10th-percentile altitude is 10,000 ft or more, its altitudes
// from the 10th to the 90th percentile span 8,000 ft or less (a cruise, or a long step down towards Houston, not a
// climb out from the ground), and it flew straight (its ends at least 80% of its path's length apart: no circling or
// holds). A flight seen on the ground is local; a point with no altitude reported is left out.
// Tuned on the receiver's 24 hours to Dec 13, 2026: of 745 flights this hides 539 (the first rule, every point above
// 18,000 ft and within 3,000 ft, hid 238); most of the rest are below 10,000 ft near Lake Conroe.
export const TRANSIT = { floor: 10000 * FT, band: 8000 * FT, straight: 0.8 };   // m, m, share
const km = (a, b) => {
  const r = Math.PI / 180, x = (b[0] - a[0]) * r * Math.cos(((a[1] + b[1]) / 2) * r), y = (b[1] - a[1]) * r;
  return 6371 * Math.hypot(x, y);
};
// pts: [lon, lat, altitude m (null: on the ground or not reported), ts, ground (1 on the ground)], in time order
export function transiting(pts) {
  if (!pts?.length || pts.some((p) => p[4])) return false;
  const alts = pts.map((p) => p[2]).filter((m) => m != null).sort((a, b) => a - b);
  if (!alts.length) return false;
  const q = (x) => alts[Math.min(alts.length - 1, Math.floor(x * alts.length))];
  if (q(0.1) < TRANSIT.floor || q(0.9) - q(0.1) > TRANSIT.band) return false;
  let run = 0;
  for (let i = 1; i < pts.length; i++) run += km(pts[i - 1], pts[i]);
  return run < 5 || km(pts[0], pts[pts.length - 1]) >= TRANSIT.straight * run;   // under 5 km heard: too short to judge a turn
}
// Which tracks (paths()) and which planes in the air now are passing through. A plane in the air is judged on its
// current flight (its last track, if heard within 10 minutes) up to where it is now.
export function overflights(tracks, live) {
  const out = { paths: new Set(), hexes: new Set() }, last = new Map();
  for (const p of tracks || []) {
    if (transiting(p.pts)) out.paths.add(p);
    last.set(p.hex, p);                     // in time order: the last one stays
  }
  for (const a of live || []) {
    if (a.lat == null) continue;
    const p = last.get(a.hex), here = [a.lon, a.lat, a.ground ? null : a.altitude, a.ts, a.ground ? 1 : 0];
    const pts = p && a.ts - p.pts[p.pts.length - 1][3] < 600 ? [...p.pts, here] : [here];
    if (transiting(pts)) out.hexes.add(a.hex);
  }
  return out;
}
