// Shared helpers: Preact + htm, the API client, a hash router, formatting, toasts.
export { html, render, useState, useEffect, useLayoutEffect, useRef, useMemo, useCallback, useContext, createContext }
  from "../vendor/preact-htm.module.js";
import { html, useState, useEffect } from "../vendor/preact-htm.module.js";

// ---- API ----------------------------------------------------------------------
let csrf = null;
export const setCsrf = (token) => { csrf = token; };
// Signed in (a session's CSRF token is known): Photos, Weather and APRS are public; the rest needs a login.
export const signedIn = () => csrf !== null;

export class ApiError extends Error {
  constructor(status, detail, headers) { super(detail || `HTTP ${status}`); this.status = status; this.headers = headers; }
}

// Offline: no answer at all from the server (the app itself still opens, from sw.js's copy). OfflineNote shows it.
let offline = !navigator.onLine;
const setOffline = (now) => { if (now !== offline) { offline = now; window.dispatchEvent(new Event("cb:offline")); } };
window.addEventListener("online", () => setOffline(false));
window.addEventListener("offline", () => setOffline(true));
export function OfflineNote() {
  const [, tick] = useState(0);
  useEffect(() => { const f = () => tick((n) => n + 1); window.addEventListener("cb:offline", f); return () => window.removeEventListener("cb:offline", f); }, []);
  return offline && html`<div class="offline" role="status">You're offline. Pages open, but nothing new loads until you're back.</div>`;
}

export async function api(path, { method = "GET", body, params } = {}) {
  const url = new URL(path, location.origin);
  for (const [k, v] of Object.entries(params || {})) if (v !== undefined && v !== null && v !== "") url.searchParams.set(k, v);
  const headers = { Accept: "application/json" };
  if (method !== "GET") { headers["Content-Type"] = "application/json"; if (csrf) headers["X-CSRF-Token"] = csrf; }
  let r;
  try { r = await fetch(url, { method, headers, credentials: "same-origin", body: body === undefined ? undefined : JSON.stringify(body) }); }
  catch { setOffline(true); throw new ApiError(0, "You're offline."); }
  setOffline(false);
  let data = null;
  try { data = await r.json(); } catch { /* empty body */ }
  if (r.status === 401 && csrf && !path.startsWith("/api/auth/login")) window.dispatchEvent(new Event("cb:logged-out"));
  if (!r.ok) {
    const detail = Array.isArray(data?.detail) ? data.detail.map((d) => (typeof d === "string" ? d : d.msg)).join("; ") : data?.detail;
    throw new ApiError(r.status, detail, r.headers);
  }
  return data;
}

// POST, then save the response body as a file (e.g. a backup).
export async function download(path, body, filename) {
  const r = await fetch(path, { method: "POST", credentials: "same-origin", body: JSON.stringify(body),
    headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf || "" } });
  if (!r.ok) throw new ApiError(r.status, (await r.json().catch(() => ({}))).detail, r.headers);
  const a = document.createElement("a");
  a.href = URL.createObjectURL(await r.blob()); a.download = filename; a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 10000);
}

// POST a file as the raw body (e.g. a backup to restore). Header values are URI-encoded,
// since headers can't carry every character (a password might).
export async function upload(path, file, extra = {}) {
  const headers = { "Content-Type": "application/octet-stream", "X-CSRF-Token": csrf || "" };
  for (const [k, v] of Object.entries(extra)) if (v) headers[k] = encodeURIComponent(v);
  const r = await fetch(path, { method: "POST", credentials: "same-origin", body: file, headers });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new ApiError(r.status, data.detail, r.headers);
  return data;
}

// After a restore the server restarts itself: wait until it answers again, then reload.
export async function waitForRestart() {
  await new Promise((ok) => setTimeout(ok, 3000));
  for (let i = 0; i < 120; i++) {
    try { if ((await fetch("/healthz", { cache: "no-store" })).ok) break; } catch { /* still restarting */ }
    await new Promise((ok) => setTimeout(ok, 2000));
  }
  location.reload();
}

// A drop zone that's also a file picker. onFiles gets the dropped / picked files.
export function DropZone({ onFiles, accept, disabled, children }) {
  const [over, setOver] = useState(false);
  const pick = (e) => { const f = [...e.target.files]; e.target.value = ""; if (f.length) onFiles(f); };
  return html`<label class=${"dropzone" + (over ? " over" : "") + (disabled ? " disabled" : "")}
      onDragOver=${(e) => { e.preventDefault(); setOver(true); }} onDragLeave=${() => setOver(false)}
      onDrop=${(e) => { e.preventDefault(); setOver(false); if (!disabled && e.dataTransfer.files.length) onFiles([...e.dataTransfer.files]); }}>
    <input type="file" multiple accept=${accept} disabled=${disabled} onChange=${pick} />
    ${children}
  </label>`;
}

// ---- the color gradient (Settings → Display → Colors), for anything showing an amount ---
let gradient = [[0xf7, 0xd1, 0x25], [0x8a, 0xbe, 0x35], [0x1d, 0xab, 0x45]];
const rgbOf = (hex) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));
export const loadTheme = () => api("/api/theme").then((t) => {
  gradient = t.colors.map(rgbOf);
  window.dispatchEvent(new Event("cb:gradient"));     // what's drawn with it again (useThemeTick)
}).catch(() => {});
// t in 0..1 -> [r, g, b] along the stops (low, medium, high): evenly spaced, mixed between neighbors.
export const along = (stops, t) => {
  const s = Math.max(0, Math.min(1, t || 0)) * (stops.length - 1), j = Math.min(stops.length - 2, Math.floor(s));
  const [a, b] = [stops[j], stops[j + 1]];
  return a.map((x, i) => Math.round(x + (b[i] - x) * (s - j)));
};
// t in 0..1 -> "rgb(…)" along the gradient.
export const shade = (t) => `rgb(${along(gradient, t).join(",")})`;
// The whole gradient as a CSS linear-gradient, left to right, through every stop (for meters and keys).
export const ramp = () => `linear-gradient(90deg, ${gradient.map((c) => `rgb(${c.join(",")})`).join(", ")})`;
// Where v sits between lo and hi on a log scale: 0 for the smallest, 1 for the largest.
export const logShare = (v, hi, lo = 0) => {
  const a = Math.log1p(Math.max(0, lo)), b = Math.log1p(Math.max(0, hi));
  return b > a ? (Math.log1p(Math.max(0, v)) - a) / (b - a) : 1;
};

// ---- light / dark: Auto (the device's setting), or chosen in the top bar ----------------
const THEME_KEY = "cb-theme";
export const themeChoice = () => { try { return localStorage.getItem(THEME_KEY) || "auto"; } catch { return "auto"; } };
const deviceDark = matchMedia("(prefers-color-scheme: dark)");
export const isDark = () => {
  const t = document.documentElement.getAttribute("data-theme");
  return t ? t === "dark" : deviceDark.matches;
};
const themeChanged = () => {
  document.querySelectorAll('meta[name="theme-color"]').forEach((m) => {
    m.content = getComputedStyle(document.documentElement).getPropertyValue("--bg").trim();
    m.removeAttribute("media");
  });
  window.dispatchEvent(new Event("cb:theme"));
};
export function setThemeChoice(choice) {
  try { choice === "auto" ? localStorage.removeItem(THEME_KEY) : localStorage.setItem(THEME_KEY, choice); } catch { /* this session only */ }
  if (choice === "auto") document.documentElement.removeAttribute("data-theme");
  else document.documentElement.setAttribute("data-theme", choice);
  themeChanged();
}
deviceDark.addEventListener?.("change", () => { if (themeChoice() === "auto") themeChanged(); });
// Re-render when the theme changes (for things drawn from the colors at render time).
export function useThemeTick() {
  const [tick, setTick] = useState(0);
  useEffect(() => {                       // light/dark, or the color gradient (Settings → Display → Colors)
    const on = () => setTick((n) => n + 1);
    window.addEventListener("cb:theme", on);
    window.addEventListener("cb:gradient", on);
    return () => { window.removeEventListener("cb:theme", on); window.removeEventListener("cb:gradient", on); };
  }, []);
  return tick;
}

// ---- router: #/photos/photostream?tag=ramen&year=2019, #/photos/review, ... ------------------------------
// route is the path split on "/", with route.params the query after "?".
export function useRoute() {
  const read = () => {
    const [path, qs] = location.hash.replace(/^#\/?/, "").split("?");
    const parts = (path || "home").split("/");
    parts.params = Object.fromEntries(new URLSearchParams(qs || ""));
    return parts;
  };
  const [route, setRoute] = useState(read);
  useEffect(() => {
    const on = () => setRoute(read());
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  return route;
}
// Polling: fn() now and every `ms` while the page can be seen, and at once when it's shown again. A hidden
// tab (in the background, or a phone's screen off) makes no requests. Returns the cleanup, for useEffect.
export function every(fn, ms) {
  const tick = () => document.visibilityState !== "hidden" && fn();
  const shown = () => document.visibilityState === "visible" && fn();
  tick();
  const t = setInterval(tick, ms);
  document.addEventListener("visibilitychange", shown);
  return () => { clearInterval(t); document.removeEventListener("visibilitychange", shown); };
}
export const go = (path) => { location.hash = "#/" + path; };

// The Photos page filtered: photosLink({tag: "ramen"}) -> "#/photos/photostream?tag=ramen". Empty values drop out.
// "On this day": today's month and day ("MM-DD") by the viewer's own calendar, and how it reads ("Oct 23").
export const today = () => new Date().toLocaleDateString("sv").slice(5);
export const dayLabel = (on) => new Date(`2000-${on}T12:00:00`).toLocaleDateString(undefined, { month: "short", day: "numeric" });
export const photosLink = (params = {}) => {
  const qs = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== "" && v != null)).toString();
  return "#/photos/photostream" + (qs ? "?" + qs : "");
};

// Share a page by its share link (/p/<id>, /a/<id>: the server gives those link previews): the device's
// share sheet where there is one, otherwise the link is copied.
export async function share(path, title) {
  const url = location.origin + path;
  try {
    if (navigator.share) await navigator.share({ title, url });
    else { await navigator.clipboard.writeText(url); toast("Link copied"); }
  } catch (e) { if (e.name !== "AbortError") toast("Couldn't share: " + e.message); }
}

// ---- formatting --------------------------------------------------------------------
const nf = new Intl.NumberFormat();
export const num = (n) => (n === null || n === undefined ? "–" : nf.format(n));
export const day = (ts) => (ts ? new Date(ts * 1000).toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" }) : "");
export function ago(ts) {
  if (!ts) return "never";
  const s = Math.round(Date.now() / 1000 - ts);
  if (s < 60) return "just now";
  const m = Math.round(s / 60); if (m < 60) return `${m} min ago`;
  const h = Math.round(m / 60); if (h < 36) return `${h} h ago`;
  return `${Math.round(h / 24)} days ago`;
}
export function until(ts) {
  if (!ts) return "";
  const m = Math.round((ts - Date.now() / 1000) / 60);
  return m <= 0 ? "now" : m < 60 ? `in ${m} min` : `in ${Math.round(m / 60)} h`;
}
export const plain = (htmlText) => {   // Flickr descriptions/comments may contain HTML: show text only
  const d = new DOMParser().parseFromString(htmlText || "", "text/html");
  return d.body.textContent || "";
};
// Best available size from a photo's sizes map, by preference.
export const pick = (sizes, prefs) => prefs.map((k) => sizes?.[k]).find(Boolean) || "";
// For <img onError>: Flickr only has the larger sizes if the original is big enough,
// so when one fails, step down to the next size in the same preference list.
export const fallback = (sizes, prefs) => (e) => {
  const urls = prefs.map((k) => sizes?.[k]).filter(Boolean);
  const next = urls[urls.indexOf(e.target.currentSrc || e.target.src) + 1];
  if (next) { e.target.removeAttribute("srcset"); e.target.src = next; }
};

// ---- health: /api/status, read once by the shell for Home, the Status page and the top bar ------
const HEALTH = { ok: "All systems normal", warn: "Something needs a look", bad: "Something's down", off: "Nothing set up yet" };
const WORST = { bad: 0, warn: 1, ok: 2, off: 3 };
// A row per connection (visitors get the public ones, without errors). All green folds to one line; anything
// else opens, worst first. fix: link each problem to where it's fixed, except the page it's on (here).
export function HealthPanel({ health, fix, here }) {
  const [open, setOpen] = useState(false);
  if (!health || !health.rows.length) return null;
  const rows = [...health.rows].sort((a, b) => WORST[a.level] - WORST[b.level]);
  const shown = open || health.overall === "warn" || health.overall === "bad";
  return html`<section class="health" aria-label="Status">
    <button class="health-head link" aria-expanded=${shown} onClick=${() => setOpen(!shown)}>
      <i class=${"health-dot " + health.overall} aria-hidden="true"></i><b>${HEALTH[health.overall]}</b>
      <span class="muted">${shown ? "hide" : `${rows.filter((r) => r.level !== "off").length} connections`}</span></button>
    ${shown && html`<ul class="health-rows">${rows.map((r) => html`<li key=${r.id} class=${"health-row " + r.level}>
      <i class=${"health-dot " + r.level} aria-label=${r.level}></i><b>${r.name}</b>
      <span>${r.state}${r.detail ? html` · <span class="problem">${r.detail}</span>` : ""}</span>
      ${fix && r.href && r.href !== here && r.level !== "ok" && html`<a href=${r.href}>Fix</a>`}</li>`)}</ul>`}
  </section>`;
}

// The Status tab's dot: the worst connection's health, pulsing while the worker has jobs running or waiting.
export function StatusDot({ health, queued }) {
  const jobs = queued ? `${queued} job${queued === 1 ? "" : "s"} running or waiting` : "nothing queued";
  const said = health ? `${HEALTH[health.overall]} · ${jobs}` : jobs;
  return html`<i class=${"health-dot " + (health?.overall || "") + (queued ? " busy" : "")} role="img" title=${said} aria-label=${said}></i>`;
}

// A technical word with its plain meaning on hover and to screen readers: the detail kept, the meaning a hover away.
export const Term = ({ tip, children }) => html`<abbr class="term" title=${tip}>${children}</abbr>`;
export const TIPS = {
  dew: "Dew point: the temperature at which dew would form. Below about 55 °F (13 °C) the air feels dry; above 65 °F (18 °C), muggy.",
  pressure: "Air pressure, corrected to sea level (inHg: inches of mercury; hPa: hectopascals). Around 29.9 inHg / 1013 hPa is typical; a steady fall often means a storm is coming.",
  igate: "Igate: a receiver that hears APRS radio packets over the air and passes them on to the internet (APRS-IS).",
  aprsis: "APRS-IS: the internet network that collects APRS radio packets from receivers around the world.",
  rtma: "RTMA: NOAA's Real-Time Mesoscale Analysis, an hourly map of surface weather across the US.",
  cwop: "CWOP: the Citizen Weather Observer Program, which shares amateur stations' readings with NOAA.",
};
// How the dew point feels (its value in °C), in a word.
export const dewFeel = (c) => c == null ? "" : c < 10 ? "dry" : c < 13 ? "comfortable" : c < 16 ? "a bit humid" : c < 18 ? "humid"
  : c < 21 ? "muggy" : "oppressive";

// ---- toasts ----------------------------------------------------------------------------
let pushToast = () => {};
export const toast = (msg) => pushToast(msg);
export function Toasts() {
  const [msg, setMsg] = useState(null);
  useEffect(() => {
    let t;
    pushToast = (m) => { setMsg(m); clearTimeout(t); t = setTimeout(() => setMsg(null), 3200); };
    return () => clearTimeout(t);
  }, []);
  return msg ? html`<div class="toast" role="status">${msg}</div>` : null;
}
