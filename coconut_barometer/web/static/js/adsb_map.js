// The ADS-B map: every plane's kept track over the window, colored by altitude along the site's gradient, the planes
// in the air now as arrows pointing where they're headed, and the receiver with its effective range. Flat (2D) to
// start; the 3D button tilts it and lifts each track to its real altitude (times the height control), and in 3D a
// click-and-drag orbits the view (Drag: Pan moves it instead). Click a track or a plane to follow it. liveOnly (the
// page's Live window) shows only the planes in the air now, each with the track of its current flight.
// MapLibre draws the CARTO tiles (the site's key, as the other maps) and deck.gl the tracks on top; both are big, so
// they're loaded the first time this map opens (vendor/map3d/).
import { html, useState, useEffect, useRef, useMemo, api, toast, shade, ramp, logShare, isDark, useThemeTick } from "./lib.js";
import { useFullscreen, mapboxClass } from "./wx_controls.js";
import { airportOf, airportColor, airportKey } from "./adsb_transit.js";

let loading = null;
function map3d() {
  if (!loading) loading = (async () => {
    const at = (file) => new URL(`../vendor/map3d/${file}`, import.meta.url).href;   // beside this module: same version
    const link = document.createElement("link");
    link.rel = "stylesheet"; link.href = at("maplibre-gl.css"); document.head.append(link);
    for (const src of [at("maplibre-gl-csp.js"), at("deck.gl.min.js")]) {
      await new Promise((ok, fail) => {
        const s = document.createElement("script"); s.src = src; s.onload = ok; s.onerror = fail; document.head.append(s);
      });
    }
    window.maplibregl.setWorkerUrl(at("maplibre-gl-csp-worker.js"));
    const cfg = await api("/api/map/config").catch(() => ({ carto_key: "" }));
    return { ml: window.maplibregl, deck: window.deck, cfg };
  })().catch((e) => { loading = null; throw e; });
  return loading;
}

export const TOP_M = 12500;                    // the top of the altitude colors: 41,000 ft
const FT = 0.3048;
export function altText(units, m) {
  if (m == null) return "on the ground";
  const v = units === "imperial" ? m / FT : m, step = v < 1000 ? 10 : 100;
  return `${(Math.round(v / step) * step).toLocaleString()} ${units === "imperial" ? "ft" : "m"}`;
}
const rgb = (t) => shade(t).match(/\d+/g).slice(0, 3).map(Number);
// The gradient as 65 colors, low to high, and the color of an altitude (m; null on the ground: gray).
function palette() {
  const lut = Array.from({ length: 65 }, (_, i) => rgb(i / 64));
  return (m, a = 230) => (m == null ? [150, 150, 150, a] : [...lut[Math.max(0, Math.min(64, Math.round((m / TOP_M) * 64)))], a]);
}

// The point `km` from (lat, lon) along bearing `deg` (great circle), as [lon, lat].
function ahead(lat, lon, deg, km) {
  const r = Math.PI / 180, d = km / 6371, b = deg * r, p1 = lat * r, l1 = lon * r;
  const p2 = Math.asin(Math.sin(p1) * Math.cos(d) + Math.cos(p1) * Math.sin(d) * Math.cos(b));
  const l2 = l1 + Math.atan2(Math.sin(b) * Math.sin(d) * Math.cos(p1), Math.cos(d) - Math.sin(p1) * Math.sin(p2));
  return [l2 / r, p2 / r];
}

// Tracks as paths: a plane's positions, split where it went unheard for a while (out of range, or thinned more
// than that apart), so no straight line jumps across the gap.
export function paths(data) {
  const gap = 600 * Math.max(1, data?.step || 1), out = [];
  for (const t of data?.tracks || []) {
    let cur = null, prev = null;
    for (const [ts, lat, lon, alt, ground] of t.pts) {
      if (!cur || ts - prev > gap) {
        if (cur && cur.pts.length > 1) out.push(cur);
        cur = { hex: t.hex, flight: t.flight, pts: [] };
      }
      cur.pts.push([lon, lat, ground ? null : alt, ts, ground ? 1 : 0]);
      prev = ts;
    }
    if (cur && cur.pts.length > 1) out.push(cur);
  }
  return out;
}

// An arrow pointing up (north), white so deck.gl can tint it (mask).
let arrow = null;
function arrowIcon() {
  if (arrow) return arrow;
  const c = document.createElement("canvas"), g = c.getContext("2d");
  c.width = c.height = 64;
  g.beginPath(); g.moveTo(32, 3); g.lineTo(56, 60); g.lineTo(32, 46); g.lineTo(8, 60); g.closePath();
  g.fillStyle = "#fff"; g.fill();
  return (arrow = c);
}

const tiles = (cfg) => {
  const key = cfg.carto_key ? `?key=${encodeURIComponent(cfg.carto_key)}` : "", r = devicePixelRatio > 1 ? "@2x" : "";
  return [`https://basemaps.cartocdn.com/rastertiles/${isDark() ? "dark" : "light"}_all/{z}/{x}/{y}${r}.png${key}`];
};

const stored = (k, fallback) => { try { return localStorage.getItem(k) ?? fallback; } catch { return fallback; } };
const keep = (k, v) => { try { localStorage.setItem(k, String(v)); } catch { /* this visit only */ } };

// airports: color by airport instead of altitude, {house, ends: track -> {from, to}, live: hex -> {from, to}, way}
// (adsb_transit.js), or null.
export function AdsbMap({ tracks, live, home, fit, cells, view, units, sel, onSel, liveOnly = false, airports = null }) {
  const wrap = useRef(null), box = useRef(null), lib = useRef(null), map = useRef(null), overlay = useRef(null);
  const [ready, setReady] = useState(false);
  const [is3d, set3d] = useState(stored("adsb:3d", "0") === "1");
  const [orbit, setOrbit] = useState(stored("adsb:drag", "orbit") === "orbit");
  // Live: each plane in the air now with its current flight (its last stretch of track, unbroken to now), joined to
  // where it is this second. A plane just heard has no track yet: only its arrow.
  const shown = useMemo(() => {
    if (!liveOnly) return tracks;
    const now = new Map((live || []).filter((a) => a.lat != null).map((a) => [a.hex, a])), last = new Map();
    for (const p of tracks || []) if (now.has(p.hex)) last.set(p.hex, p);     // in time order: the last one stays
    const out = [];
    for (const [hex, a] of now) {
      const p = last.get(hex);
      if (p && a.ts - p.pts[p.pts.length - 1][3] < 600) out.push({ ...p, now: true, pts: [...p.pts, [a.lon, a.lat, a.ground ? null : a.altitude, a.ts, a.ground ? 1 : 0]] });
    }
    return out;
  }, [liveOnly, tracks, live]);
  const [exag, setExag] = useState(Number(stored("adsb:exag", "3")) || 3);
  const resizer = useRef({ invalidateSize: () => map.current?.resize() });
  const fullscreen = useFullscreen(wrap, resizer);
  const theme = useThemeTick();
  const mode = useRef({ is3d, orbit }), dragged = useRef(0), fitted = useRef(false), chose = useRef(onSel);
  mode.current = { is3d, orbit };
  chose.current = onSel;

  useEffect(() => {
    let alive = true;
    map3d().then((x) => {
      if (!alive || !box.current) return;
      lib.current = x;
      const { ml, deck, cfg } = x;
      const m = new ml.Map({
        container: box.current, center: home ? [home.lon, home.lat] : [-96, 39], zoom: home ? 7 : 4, maxPitch: 85,
        attributionControl: { compact: true }, dragRotate: false, pitchWithRotate: false, touchPitch: false,
        style: { version: 8, sources: { carto: { type: "raster", tiles: tiles(cfg), tileSize: 256, maxzoom: 20,
          attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors &copy; <a href="https://carto.com/attributions">CARTO</a>' } },
        layers: [{ id: "carto", type: "raster", source: "carto" }] },
      });
      m.touchZoomRotate.disableRotation();
      m.addControl(new ml.NavigationControl({ visualizePitch: true }), "top-right");
      overlay.current = new (deck.MapLibreOverlay || deck.MapboxOverlay)({ interleaved: false, layers: [],     // its own canvas: interleaved, MapLibre's near and far planes clip tracks miles up
        getTooltip: ({ object }) => object?.tip ? { text: object.tip, className: "adsbtip" } : null });
      m.addControl(overlay.current);
      // A click on nothing (deck.gl's own click handler, added first, marks a click on a track or plane).
      m.on("click", () => { if (Date.now() - dragged.current > 250 && !m._adsbPicked) chose.current(null); m._adsbPicked = false; });
      // Orbit: in 3D, a left-button (or one-finger) drag turns and tilts the view instead of moving it.
      const el = m.getCanvasContainer();
      let drag = null;
      const down = (e) => {
        if (!mode.current.is3d || !mode.current.orbit || (e.pointerType === "mouse" && e.button !== 0) || !e.isPrimary) return;
        drag = { x: e.clientX, y: e.clientY, b: m.getBearing(), p: m.getPitch(), moved: false, id: e.pointerId };
      };
      const move = (e) => {
        if (!drag || e.pointerId !== drag.id) return;
        const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
        if (Math.abs(dx) + Math.abs(dy) > 3) drag.moved = true;
        m.jumpTo({ bearing: drag.b - dx * 0.35, pitch: Math.max(0, Math.min(85, drag.p - dy * 0.3)) });
      };
      const up = () => { if (drag?.moved) dragged.current = Date.now(); drag = null; };
      el.addEventListener("pointerdown", down);
      window.addEventListener("pointermove", move);
      window.addEventListener("pointerup", up);
      window.addEventListener("pointercancel", up);
      m.on("remove", () => {
        window.removeEventListener("pointermove", move); window.removeEventListener("pointerup", up); window.removeEventListener("pointercancel", up);
      });
      map.current = m;
      m.on("load", () => alive && setReady(true));
    }).catch(() => toast("Couldn't load the map."));
    return () => { alive = false; map.current?.remove(); map.current = null; };
  }, []);

  // Light or dark tiles with the theme.
  useEffect(() => { if (ready) map.current.getSource("carto")?.setTiles(tiles(lib.current.cfg)); }, [ready, theme]);

  // 2D or 3D, and what a drag does.
  useEffect(() => {
    const m = map.current;
    if (!ready || !m) return;
    keep("adsb:3d", is3d ? 1 : 0);
    keep("adsb:drag", orbit ? "orbit" : "pan");
    const panning = !is3d || !orbit;
    panning ? m.dragPan.enable() : m.dragPan.disable();
    if (is3d) {
      m.dragRotate.enable(); m.touchPitch.enable(); m.touchZoomRotate.enableRotation();
      if (m.getPitch() < 5) m.easeTo({ pitch: 60, bearing: m.getBearing() || -20, duration: 900 });
    } else {
      m.dragRotate.disable(); m.touchPitch.disable(); m.touchZoomRotate.disableRotation();
      m.easeTo({ pitch: 0, bearing: 0, duration: 700 });
    }
  }, [ready, is3d, orbit]);

  // Fit to the tracks once, when the first ones arrive.
  useEffect(() => {
    const m = map.current;
    if (!ready || fitted.current || !tracks?.length) return;
    let w = 180, s = 90, e = -180, n = -90;
    for (const p of tracks) for (const [lon, lat] of p.pts) { w = Math.min(w, lon); e = Math.max(e, lon); s = Math.min(s, lat); n = Math.max(n, lat); }
    if (home) { w = Math.min(w, home.lon); e = Math.max(e, home.lon); s = Math.min(s, home.lat); n = Math.max(n, home.lat); }
    m.fitBounds([[w, s], [e, n]], { padding: 30, maxZoom: 10, duration: 0 });
    fitted.current = true;
  }, [ready, tracks]);

  // A plane picked (on the map or in the log): bring its track into view, keeping the tilt and turn.
  useEffect(() => {
    const m = map.current;
    if (!ready || !sel) return;
    const pts = (tracks || []).filter((p) => p.hex === sel).flatMap((p) => p.pts);
    const now = (live || []).find((a) => a.hex === sel && a.lat != null);
    if (now) pts.push([now.lon, now.lat]);
    if (!pts.length) return;
    const lons = pts.map((p) => p[0]), lats = pts.map((p) => p[1]);
    m.fitBounds([[Math.min(...lons), Math.min(...lats)], [Math.max(...lons), Math.max(...lats)]],
      { padding: 60, maxZoom: 10, bearing: m.getBearing(), pitch: m.getPitch(), duration: 800 });
    wrap.current?.scrollIntoView?.({ behavior: "smooth", block: "nearest" });
  }, [ready, sel]);

  // The layers: drawn again when anything they show changes.
  useEffect(() => {
    if (!ready || !overlay.current) return;
    const { deck } = lib.current, alt = palette(), z = (m) => (is3d && m != null ? m * exag : 0), dark = isDark();
    // By airport: one color for a whole flight (its ends: the live plane's current flight in the Live window).
    const code = (p) => airportOf(p.now ? airports.live.get(p.hex) : airports.ends.get(p), airports.way);
    const tint = (c, a) => [...airportColor(c, airports.house, dark), c ? a : Math.round(a * 0.45)];   // none: gray, and fainter
    const trackColor = airports ? (d, a) => tint(d.code, a) : (d, a) => d.pts.map(([, , m]) => alt(m, a));
    const color = airports ? (m, a, hex) => tint(airportOf(airports.live.get(hex), airports.way), a) : (m, a) => alt(m, a);
    const pick = (hex) => { if (map.current) map.current._adsbPicked = true; chose.current(hex); };
    const name = (p) => (p.flight ? `${p.flight} · ${p.hex.toUpperCase()}` : p.hex.toUpperCase());
    const layers = [];
    if (fit && home) {
      const ring = Array.from({ length: 121 }, (_, i) => ahead(home.lat, home.lon, i * 3, fit.effective_km));
      layers.push(new deck.PathLayer({ id: "range", data: [{ path: ring }], getPath: (d) => d.path, getColor: [200, 200, 200, 160],
        getWidth: 1.5, widthUnits: "pixels", pickable: false }));
    }
    if (view === "cells" && !liveOnly && cells?.rows?.length) {
      const { dlat, dlon, rows } = cells, top = rows.reduce((m, r) => Math.max(m, r[2]), 1);
      layers.push(new deck.SolidPolygonLayer({
        id: "cells", data: rows.map(([lat, lon, n, planes, low, high]) => ({
          polygon: [[lon, lat], [lon + dlon, lat], [lon + dlon, lat + dlat], [lon, lat + dlat]], n, high, share: logShare(n, top, 1),
          tip: `${n.toLocaleString()} position${n === 1 ? "" : "s"} · ${planes.toLocaleString()} plane${planes === 1 ? "" : "s"}\n`
            + `lowest ${altText(units, low)} · highest ${altText(units, high)}` })),
        getPolygon: (d) => d.polygon, getFillColor: (d) => [...rgb(d.share), 150], extruded: is3d, getElevation: (d) => (d.high || 0) * exag,
        pickable: true, updateTriggers: { getElevation: [exag], getFillColor: [theme] }, material: false }));
    } else if (shown?.length) {
      const base = (id, data, width, alpha) => new deck.PathLayer({
        id, data, getPath: (d) => d.pts.map(([lon, lat, alt]) => [lon, lat, z(alt)]), getColor: (d) => trackColor(d, alpha),
        getWidth: width, widthUnits: "pixels", widthMinPixels: 1, jointRounded: true, capRounded: true, pickable: true,
        onClick: ({ object }) => object && pick(object.hex), updateTriggers: { getPath: [is3d, exag], getColor: [theme, airports] },
      });
      const all = shown.map((p) => {
        const c = airports && code(p);
        return { ...p, code: c, tip: `${name(p)}\n${new Date(p.pts[0][3] * 1000).toLocaleString()}${airports ? `\n${c || "no airport"}` : ""}` };
      });
      if (airports) all.sort((a, b) => (a.code ? 1 : 0) - (b.code ? 1 : 0));        // the gray ones underneath
      layers.push(base("tracks", all, 2, sel ? 70 : 200));
      if (sel) layers.push(base("chosen", all.filter((p) => p.hex === sel), 4, 255));
      if (is3d) {       // a faint shadow of the chosen track on the ground, to read the height against
        const shadow = all.filter((p) => p.hex === sel);
        layers.push(new deck.PathLayer({ id: "shadow", data: shadow, getPath: (d) => d.pts.map(([lon, lat]) => [lon, lat, 0]),
          getColor: [128, 128, 128, 120], getWidth: 3, widthUnits: "pixels", pickable: false }));
      }
    }
    const air = (live || []).filter((a) => a.lat != null);
    if (is3d && air.length) {
      layers.push(new deck.LineLayer({ id: "stalks", data: air.filter((a) => a.altitude != null),
        getSourcePosition: (a) => [a.lon, a.lat, 0], getTargetPosition: (a) => [a.lon, a.lat, z(a.altitude)],
        getColor: (a) => color(a.altitude, 110, a.hex), getWidth: 1, pickable: false, updateTriggers: { getTargetPosition: [exag], getColor: [theme, airports] } }));
    }
    layers.push(new deck.IconLayer({
      id: "planes", data: air.map((a) => ({ ...a, tip: `${name(a)}\n${altText(units, a.altitude)}${a.speed != null ? ` · ${Math.round(a.speed / 0.514444)} kt` : ""}` })),
      iconAtlas: arrowIcon(), iconMapping: { arrow: { x: 0, y: 0, width: 64, height: 64, mask: true } }, getIcon: () => "arrow",
      getPosition: (a) => [a.lon, a.lat, z(a.altitude)], getAngle: (a) => -(a.track || 0), billboard: false,
      getSize: (a) => (a.hex === sel ? 30 : 22), sizeUnits: "pixels", getColor: (a) => color(a.altitude, 255, a.hex), pickable: true,
      onClick: ({ object }) => object && pick(object.hex),
      updateTriggers: { getPosition: [is3d, exag], getSize: [sel], getColor: [theme, airports] } }));
    if (home) {
      layers.push(new deck.ScatterplotLayer({ id: "home", data: [{ ...home, tip: "The receiver" }], getPosition: (d) => [d.lon, d.lat, 0],
        getRadius: 6, radiusUnits: "pixels", getFillColor: [255, 255, 255, 255], getLineColor: [20, 20, 20, 255], lineWidthMinPixels: 2,
        stroked: true, pickable: true }));
    }
    overlay.current.setProps({ layers });
  }, [ready, shown, live, home, fit, cells, view, units, sel, is3d, exag, theme, liveOnly, airports]);

  const seg = (on, label, click, title) => html`<button class=${on ? "primary" : ""} aria-pressed=${on} title=${title || ""} onClick=${click}>${label}</button>`;
  return html`<div ref=${wrap} class=${mapboxClass(fullscreen, "adsbmapbox")}>
    <div class="mapwrap adsbmap" ref=${box}></div>
    <div class="adsbtools">
      <span class="seg" aria-label="View">${seg(!is3d, "2D", () => set3d(false))}${seg(is3d, "3D", () => set3d(true), "Tilt the map and lift each track to its altitude")}</span>
      ${is3d && html`<span class="seg" aria-label="Drag">${seg(orbit, "Orbit", () => setOrbit(true), "Click and drag to turn and tilt the view")}${seg(!orbit, "Pan", () => setOrbit(false), "Click and drag to move the map; right-drag turns it")}</span>
        <label class="small">Height ×${exag}<input type="range" min="1" max="10" step="1" value=${exag} aria-label="Height exaggeration"
          onInput=${(e) => { const v = Number(e.target.value); setExag(v); keep("adsb:exag", v); }} /></label>`}
      <button onClick=${fullscreen.toggle} title=${fullscreen.full ? "Leave full screen" : "Full screen"} aria-label=${fullscreen.full ? "Leave full screen" : "Full screen"}>${fullscreen.full ? "✕" : "⛶"}</button>
    </div>
    ${airports && !(view === "cells" && !liveOnly)
      ? html`<div class="adsbkey">${airportKey(airports.house, isDark()).map(([label, c]) => html`<span key=${label} class="adsbswatch">
          <i style=${`background:rgb(${c.join(",")})`}></i>${label}</span>`)}</div>`
      : html`<div class="adsbkey"><span>${units === "imperial" ? "0 ft" : "0 m"}</span><span class="ramp" style=${`background:${ramp()}`}></span>
      <span>${units === "imperial" ? "41,000 ft" : "12,500 m"}</span></div>`}
  </div>`;
}
