// Planes just passing through, for the ADS-B page's "Hide overflights" (adsb.js): no imports, so tests run it in Node.
const FT = 0.3048;

// Passing through: a flight that never touched the local airspace. Every altitude it was heard at is in the flight
// levels (18,000 ft and up: Class A, the airways between cities), it held its altitude (within 3,000 ft top to
// bottom: no climb out or descent in), and it flew straight (its ends at least 90% of its path's length apart: no
// turns, holds or approaches). Anything on the ground, with no altitude, lower, climbing, descending or turning is local.
export const TRANSIT = { floor: 18000 * FT, band: 3000 * FT, straight: 0.9, vrate: 5 };   // m, m, share, m/s (about 1,000 ft/min)
const km = (a, b) => {
  const r = Math.PI / 180, x = (b[0] - a[0]) * r * Math.cos(((a[1] + b[1]) / 2) * r), y = (b[1] - a[1]) * r;
  return 6371 * Math.hypot(x, y);
};
export function transiting(pts) {     // pts: [lon, lat, altitude m (null: on the ground or unknown), ts], in time order
  if (!pts?.length) return false;
  let lo = Infinity, hi = -Infinity, run = 0;
  for (let i = 0; i < pts.length; i++) {
    const alt = pts[i][2];
    if (alt == null) return false;
    lo = Math.min(lo, alt); hi = Math.max(hi, alt);
    if (i) run += km(pts[i - 1], pts[i]);
  }
  if (lo < TRANSIT.floor || hi - lo > TRANSIT.band) return false;
  return run < 5 || km(pts[0], pts[pts.length - 1]) >= TRANSIT.straight * run;   // under 5 km heard: too short to judge a turn
}
// Which tracks (paths()) and which planes in the air now are passing through. A plane in the air is judged on its
// current flight (its last track, if heard within 10 minutes) up to where it is now, and its climb or descent now.
export function overflights(tracks, live) {
  const out = { paths: new Set(), hexes: new Set() }, last = new Map();
  for (const p of tracks || []) {
    if (transiting(p.pts)) out.paths.add(p);
    last.set(p.hex, p);                     // in time order: the last one stays
  }
  for (const a of live || []) {
    if (a.lat == null || (a.vrate != null && Math.abs(a.vrate) > TRANSIT.vrate)) continue;
    const p = last.get(a.hex), here = [a.lon, a.lat, a.ground ? null : a.altitude, a.ts];
    const pts = p && a.ts - p.pts[p.pts.length - 1][3] < 600 ? [...p.pts, here] : [here];
    if (transiting(pts)) out.hexes.add(a.hex);
  }
  return out;
}
