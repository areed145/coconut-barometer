// The app shell: first-run setup, top bar (tabs, review count, the Status dot), and the pages: Home (#/), Photos, Weather,
// Radar, APRS and ADS-B are public; Review, Analytics, Music, Kitchen, Visitors, Grafana, Digest, Status and Settings need a login (and their tabs only show once signed in).
import { html, render, useState, useEffect, useRef, api, setCsrf, useRoute, Toasts, photosLink, loadTheme, every, StatusDot, OfflineNote, themeChoice, setThemeChoice } from "./lib.js";
import { Home } from "./home.js";

// Every page but Home (the landing page, which comes with the app) loads its code the first time it's
// opened. If that fails - usually the site was updated since this tab opened - it offers a reload.
function lazy(load, name) {
  let Page = null, waiting = null;
  return function Lazy(props) {
    const [, setReady] = useState(false);
    const [failed, setFailed] = useState(false);
    useEffect(() => {
      if (Page) return;
      waiting = waiting || load().then((m) => { Page = m[name]; });
      waiting.then(() => setReady(true), () => { waiting = null; setFailed(true); });
    }, []);
    if (failed) return html`<div class="empty">This page couldn't load. <a href="" onClick=${() => location.reload()}>Reload</a></div>`;
    return Page ? html`<${Page} ...${props} />` : html`<div class="boot">Loading…</div>`;
  };
}
const Photos = lazy(() => import("./gallery.js"), "Photos");
const Albums = lazy(() => import("./gallery.js"), "Albums");
const Trips = lazy(() => import("./gallery.js"), "Trips");
const SinglePhoto = lazy(() => import("./gallery.js"), "SinglePhoto");
const Reviewer = lazy(() => import("./review.js"), "Reviewer");
const BulkReview = lazy(() => import("./review_bulk.js"), "BulkReview");
const AppliedList = lazy(() => import("./review_bulk.js"), "AppliedList");
const Analytics = lazy(() => import("./analytics.js"), "Analytics");
const Visitors = lazy(() => import("./analytics_visitors.js"), "Visitors");
const MusicRecent = lazy(() => import("./music.js"), "Recent");
const MusicStats = lazy(() => import("./music.js"), "Stats");
const MusicArtists = lazy(() => import("./music_artists.js"), "Artists");
const MapPage = lazy(() => import("./map.js"), "MapPage");
const Gear = lazy(() => import("./gear.js"), "Gear");
const StatusPage = lazy(() => import("./status.js"), "StatusPage");
const GrafanaPage = lazy(() => import("./grafana.js"), "GrafanaPage");
const DigestPage = lazy(() => import("./digest.js"), "DigestPage");
const Weather = lazy(() => import("./weather.js"), "Weather");
const Radar = lazy(() => import("./weather.js"), "Radar");
const AlertPage = lazy(() => import("./alert_page.js"), "AlertPage");
const AlertsLog = lazy(() => import("./alerts_log.js"), "AlertsLog");
const Aprs = lazy(() => import("./aprs.js"), "Aprs");
const Igate = lazy(() => import("./igate.js"), "Igate");
const Adsb = lazy(() => import("./adsb.js"), "Adsb");
const AprsTrips = lazy(() => import("./aprs_trips.js"), "AprsTrips");
const Recipes = lazy(() => import("./kitchen.js"), "Recipes");
const RecipePage = lazy(() => import("./kitchen.js"), "RecipePage");
const RecipeEdit = lazy(() => import("./kitchen.js"), "RecipeEdit");
const KitchenImport = lazy(() => import("./kitchen.js"), "Import");
const KitchenWeek = lazy(() => import("./kitchen_week.js"), "Week");
const ShoppingList = lazy(() => import("./kitchen_week.js"), "ShoppingList");
const Pantry = lazy(() => import("./kitchen_week.js"), "Pantry");
const Admin = lazy(() => import("./admin.js"), "Admin");
const Setup = lazy(() => import("./setup.js"), "Setup");

// Signing in: through Cloudflare Access (/auth/access, which Access guards; web/access.py) where the server has it,
// and the password form unless Access has replaced it. From the home network there's no sign-in at all: the
// session check at start-up signs you in.
function Login({ onLogin, note }) {
  const [methods, setMethods] = useState(null);
  const asked = location.hash.startsWith("#/login") ? new URLSearchParams(location.hash.split("?")[1] || "").get("next") : location.hash;
  const next = asked || "#/";                          // back to the page that asked, after Access
  const viaAccess = `/auth/access?next=${encodeURIComponent(next.startsWith("#/") ? next : "#/")}`;
  const only = !!methods && methods.access && !methods.password;   // nothing to choose: straight to Cloudflare's login
  useEffect(() => { api("/api/auth/methods").then(setMethods).catch(() => setMethods({ access: false, password: true })); }, []);
  useEffect(() => { if (only) location.assign(viaAccess); }, [only, viaAccess]);
  if (!methods || only) return html`<div class="boot">${only ? "Signing in…" : "Loading…"}</div>`;
  return html`<div class="login">
    <img class="logo hero" src="/static/img/logo-320.png" width="200" height="195" alt="" />
    <h1 class="site-name">Coconut Barometer</h1>
    ${note && html`<p class="muted">${note}</p>`}
    ${methods.access && html`<a class="button primary" href=${viaAccess}>Sign in</a>
      <p class="muted">With a one-time code by email, through Cloudflare Access.</p>`}
    ${methods.password && html`<${PasswordLogin} onLogin=${onLogin} />`}
  </div>`;
}

function PasswordLogin({ onLogin }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const submit = async (e) => {
    e.preventDefault();
    setBusy(true); setError("");
    try {
      const s = await api("/api/auth/login", { method: "POST", body: { username, password } });
      setPassword(""); onLogin(s);
    } catch (err) {
      const wait = err.headers?.get?.("Retry-After");
      setError(err.status === 429 ? `Too many failed attempts. Try again in ${Math.ceil((wait || 900) / 60)} min.`
        : err.status === 401 ? "Wrong username or password." : `Couldn't log in (${err.message}).`);
    }
    setBusy(false);
  };
  return html`<form class="login-form" onSubmit=${submit}>
    <label for="u">Username</label>
    <input id="u" autocomplete="username" value=${username} onInput=${(e) => setUsername(e.target.value)} required />
    <label for="p">Password</label>
    <input id="p" type="password" autocomplete="current-password" value=${password}
           onInput=${(e) => setPassword(e.target.value)} required />
    <button class="primary" disabled=${busy}>${busy ? "Signing in…" : "Sign in"}</button>
    ${error && html`<p class="error" role="alert">${error}</p>`}
  </form>`;
}

function usePlaces(signedIn) {                             // the owner's other apps (PLACES on the server)
  const [places, setPlaces] = useState([]);
  useEffect(() => { if (signedIn) api("/api/auth/places").then(setPlaces).catch(() => {}); else setPlaces([]); }, [signedIn]);
  return places;
}

// The menu of all the owner's sites (SWITCHER_FILE on the server), signed in only: its button goes into `slot`, left of the
// logo. True once it's there, false where there's none (then PLACES shows instead), null until that's known.
function useSwitcher(signedIn, slot) {
  const [on, setOn] = useState(null);
  useEffect(() => {
    if (!signedIn) { setOn(false); return; }
    setOn(null);
    const script = document.createElement("script");
    script.src = "/api/auth/switcher";
    script.onload = () => setOn(!!(slot.current && window.KKSwitcher?.mount(slot.current, "coconut-barometer")));
    script.onerror = () => setOn(false);
    document.head.append(script);
    return () => { script.onload = script.onerror = null; script.remove(); slot.current?.replaceChildren(); delete window.KKSwitcher; };
  }, [signedIn]);
  return on;
}

// The menu at the right (site-menu.js): your pages, the docs and the code, light or dark, who you are, and the version. It's drawn
// outside Preact, in `at`, and told what changed. username null: a visitor, who gets all but the pages and the version.
const NONE = [];
const CODE = "https://github.com/areed145/coconut-barometer";
const DOCS = "https://areed145.github.io/coconut-barometer/";
function SiteMenu({ username, commit, places, onLogout }) {
  const at = useRef(null), menu = useRef(null);
  const logout = useRef(onLogout); logout.current = onLogout;
  useEffect(() => {
    menu.current = window.KKSiteMenu?.mount(at.current, { name: "Coconut Barometer", docs: DOCS, repo: CODE,
      theme: { get: themeChoice, set: setThemeChoice } });
    return () => at.current?.replaceChildren();
  }, []);
  useEffect(() => {
    menu.current?.update({
      actions: username ? [{ label: "Alerts", href: "#/alerts" }, { label: "Settings", href: "#/settings" },
        ...places.map((p) => ({ label: p.name, href: p.url }))] : [],
      account: username ? { name: username, signOut: () => logout.current() }
        : { signIn: () => { location.hash = "#/login?next=" + encodeURIComponent(location.hash || "#/"); } },
      version: commit ? { commit, repo: CODE } : null });
  }, [username, commit, places]);
  return html`<div class="account" ref=${at}></div>`;
}

// Scroll a tab's own row (not the page) just enough to show it.
function keepInRow(el) {
  const row = el.parentElement;
  if (!row || row.scrollWidth <= row.clientWidth) return;
  const l = el.offsetLeft - row.offsetLeft, r = l + el.offsetWidth;
  if (l < row.scrollLeft) row.scrollLeft = l - 12;
  else if (r > row.scrollLeft + row.clientWidth) row.scrollLeft = r - row.clientWidth + 12;
}

// More: the last cell of the phone's page row, listing the pages that don't fit (hidden on a wider screen, where
// they're in the row). It reads as the page you're on when that's one of them.
function MoreTab({ items }) {
  const [open, setOpen] = useState(false);
  useEffect(() => {
    if (!open) return;
    const close = (e) => { if (!e.target.closest?.(".more-tab")) setOpen(false); };
    const esc = (e) => e.key === "Escape" && setOpen(false);
    document.addEventListener("click", close); document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("click", close); document.removeEventListener("keydown", esc); };
  }, [open]);
  useEffect(() => { const shut = () => setOpen(false); window.addEventListener("hashchange", shut); return () => window.removeEventListener("hashchange", shut); }, []);
  const here = items.find((m) => m.on);
  return html`<div class="more-tab">
    <button class=${"link" + (here || open ? " on" : "")} aria-haspopup="menu" aria-expanded=${open} onClick=${() => setOpen(!open)}>
      ${here ? here.label : "More"}<span class="caret" aria-hidden="true">▾</span></button>
    ${open && html`<div class="menu-pop" role="menu">${items.map((m) => html`<a key=${m.href} role="menuitem" href=${m.href}
      class=${m.on ? "on" : ""} aria-current=${m.on ? "page" : null}>${m.label}${m.extra}</a>`)}</div>`}
  </div>`;
}

const PHOTO_TABS = [["photostream", "Photostream"], ["albums", "Albums"], ["trips", "Trips"], ["map", "Map"], ["gear", "Gear"],
                    ["analytics", "Analytics"], ["review", "Review"]];
const PRIVATE_PHOTO_TABS = ["analytics", "review"];
const PRIVATE_TABS = ["kitchen", "visitors", "grafana", "digest", "status", "settings"];
const MUSIC_TABS = [["recent", "Recent"], ["stats", "Stats"], ["artists", "Artists"]];
const PRIVATE_MUSIC_TABS = ["artists"];      // Recent and Stats are public; the artist graph is signed in only
// Music's pages before #/music/artists joined the network and the explorer: where their links open now.
const MUSIC_MOVED = { overview: () => "stats", graph: (q) => `artists${q}`, explore: (q) => `artists${q ? q + "&" : "?"}view=whole` };
const KITCHEN_TABS = [["recipes", "Recipes"], ["week", "Week"], ["list", "List"], ["pantry", "Pantry"], ["import", "Import"]];
const APRS_TABS = [["tracking", "Tracking"], ["trips", "Trips"], ["igate", "Igate"]];
const WEATHER_TABS = [["live", "Live"], ["history", "History"], ["records", "Records"], ["qc", "QC"]];
const PRIVATE_WEATHER_TABS = ["qc"];       // the stations' checks (#105), signed in only

function Shell({ session, onLogin, onLogout }) {       // session null: a visitor, who sees the public pages
  // other apps with a tab of their own (NAV_PLACES), straight to their address; the one at Grafana's address replaces the Grafana page's tab
  const places = usePlaces(!!session);
  const sites = useRef(null);
  const showPlaces = useSwitcher(!!session, sites) === false;      // the menu of all sites has them otherwise
  const navPlaces = places.filter((p) => p.nav);
  const route = useRoute();
  const [pending, setPending] = useState(null);
  const [queued, setQueued] = useState(0);           // jobs on the background worker: running or waiting
  const [health, setHealth] = useState(null);        // each connection's state (/api/status), for Home and Status; its worst is
                                                     // the Status tab's dot, or for visitors (no Status page) a dot by the logo
  useEffect(() => every(() => api("/api/status").then((s) => setHealth(s)).catch(() => {}), 30000), [session]);
  useEffect(() => {
    if (!session) { setPending(null); return; }
    const load = () => api("/api/review/summary").then((s) => setPending(s.to_review)).catch(() => {});
    return every(load, 30000);
  }, [session]);
  useEffect(() => {
    if (!session) { setQueued(0); return; }
    const load = () => api("/api/review/jobs", { params: { since: 1e9 } }).then((j) => setQueued(j.queued)).catch(() => {});
    return every(load, 5000);
  }, [session]);
  const [digestOn, setDigestOn] = useState(false);   // the Digest tab: only where the archive is set up (web/digest.py)
  useEffect(() => {
    if (!session) { setDigestOn(false); return; }
    api("/api/digest/glance").then((g) => setDigestOn(!!g.enabled)).catch(() => {});
  }, [session]);
  const tab = route[0];
  // On narrow screens the tab rows scroll sideways: keep the selected tab in view. Each row is scrolled on its own
  // (not scrollIntoView, which also scrolls the page and could push the header's menu button out of reach).
  useEffect(() => {
    requestAnimationFrame(() => document.querySelectorAll("nav.tabs a.on, .subtabs a.on, .admin .sections button.on")
      .forEach(keepInRow));
  }, [location.hash]);
  const logout = async () => { try { await api("/api/auth/logout", { method: "POST" }); } finally { onLogout(); } };
  // Photos is a section: #/photos/<photostream|albums|map|analytics|review>. An album's photos are the
  // photostream filtered to it, so they're listed under Albums.
  const inPhotos = !["home", "weather", "radar", "aprs", "adsb", "music", "kitchen", "visitors", "grafana", "digest", "status", "settings", "login", "alerts"].includes(tab);
  const sub = tab === "photos" && route[1] || "photostream";
  const next = route.params.next || "#/";
  useEffect(() => { if (session && tab === "login") location.replace(next); }, [session, tab]);
  // Visitors was a tab of Photos → Analytics: its old links open the page.
  useEffect(() => { if (sub === "analytics" && route[2] === "visitors") location.replace("#/visitors"); }, [sub, route[2]]);
  // The radar map was Weather → Map: its old links (alerts, bookmarks) open Radar.
  useEffect(() => { if (tab === "weather" && route[1] === "map") location.replace("#/radar"); }, [tab, route[1]]);
  useEffect(() => {
    if (tab !== "music" || !MUSIC_MOVED[route[1]]) return;
    const q = new URLSearchParams(route.params).toString();
    location.replace(`#/music/${MUSIC_MOVED[route[1]](q ? "?" + q : "")}`);
  }, [tab, route[1]]);
  let page;
  if (!inPhotos) page = null;
  else if (sub === "albums") page = html`<${Albums} />`;
  else if (sub === "trips") page = html`<${Trips} />`;
  else if (sub === "analytics") page = html`<${Analytics} tab=${route[2]} />`;
  else if (sub === "review" && route[2] === "bulk") page = html`<${BulkReview} />`;
  else if (sub === "review" && route[2] === "applied") page = html`<${AppliedList} />`;
  else if (sub === "review") page = html`<${Reviewer} onCount=${setPending} targetPhotoId=${route.params.photo_id} />`;
  else if (sub === "map") page = html`<${MapPage} at=${route[2]} />`;
  else if (sub === "gear") page = html`<${Gear} />`;
  else if (sub === "photo") page = html`<${SinglePhoto} id=${route[2]} />`;
  else page = html`<${Photos} params=${route.params} />`;
  if (tab === "home") page = html`<${Home} session=${session} pending=${pending} queued=${queued} health=${health} />`;
  else if (tab === "weather") page = html`<${Weather} tab=${route[1]} params=${route.params} />`;
  else if (tab === "radar") page = html`<${Radar} />`;
  else if (tab === "aprs") page = route[1] === "igate" ? html`<${Igate} />`
    : route[1] === "trips" ? html`<${AprsTrips} call=${route[2] && decodeURIComponent(route[2])} />` : html`<${Aprs} />`;
  else if (tab === "adsb") page = html`<${Adsb} />`;
  else if (tab === "visitors") page = html`<${Visitors} />`;
  else if (tab === "grafana") page = html`<${GrafanaPage} uid=${route[1]} />`;
  else if (tab === "digest") page = route[1] === "week"     // #/digest/week[/<Sunday>]: the weekly digests
    ? html`<${DigestPage} week=${true} date=${route[2]} chart=${route.params.chart} snap=${route.params.snap} />`
    : route[1] === "weather"                                // #/digest/weather[/<day>]: the evening weather reports
    ? html`<${DigestPage} weather=${true} date=${route[2]} chart=${route.params.chart} snap=${route.params.snap} />`
    : html`<${DigestPage} date=${route[1]} chart=${route.params.chart} snap=${route.params.snap} />`;
  else if (tab === "music") page = MUSIC_MOVED[route[1]] ? null : route[1] === "stats" ? html`<${MusicStats} />`
    : route[1] === "artists" ? html`<${MusicArtists} params=${route.params} />` : html`<${MusicRecent} />`;
  else if (tab === "kitchen") page = html`<div class="kitchen">${route[1] === "recipe" && route[3] === "edit" ? html`<${RecipeEdit} id=${route[2]} />`
    : route[1] === "recipe" ? html`<${RecipePage} id=${route[2]} />` : route[1] === "new" ? html`<${RecipeEdit} />`
    : route[1] === "import" ? html`<${KitchenImport} />` : route[1] === "week" ? html`<${KitchenWeek} day=${route[2]} />`
    : route[1] === "list" ? html`<${ShoppingList} key=${route[2] || ""} day=${route[2]} />` : route[1] === "pantry" ? html`<${Pantry} />`
    : html`<${Recipes} key=${location.hash} params=${route.params} />`}</div>`;
  else if (tab === "status") page = html`<${StatusPage} health=${health} />`;
  else if (tab === "settings") page = html`<${Admin} at=${route[1]} />`;
  else if (tab === "alerts") page = !session ? html`<${Login} onLogin=${onLogin} />`
    : route[1] ? html`<${AlertPage} at=${route[1]} alertKey=${route[2]} />`   // where an alert opens (#73)
    : html`<${AlertsLog} />`;                                                  // every alert sent (#168)
  if (!session && tab === "login") page = html`<${Login} onLogin=${(s) => { onLogin(s); location.replace(next); }} />`;
  else if (!session && (PRIVATE_TABS.includes(tab) || (inPhotos && PRIVATE_PHOTO_TABS.includes(sub))
    || (tab === "weather" && PRIVATE_WEATHER_TABS.includes(route[1])) || (tab === "music" && PRIVATE_MUSIC_TABS.includes(route[1]))))
    page = html`<${Login} onLogin=${onLogin} note="Sign in to see this page." />`;
  const link = (id, label, extra) => html`<a href=${"#/" + id} class=${(id === "photos" ? inPhotos : tab === id) ? "on" : ""}>${label}${extra}</a>`;
  // The pages after the first four: in the row on a wide screen; on a phone, under More (MoreTab), so the row is four
  // pages and More, each always in view, rather than a row to swipe.
  const entry = (id, label, extra = "") => ({ href: "#/" + id, label, extra, on: tab === id });
  const more = [entry("adsb", "ADS-B"), entry("music", "Music"), session && entry("kitchen", "Kitchen"), session && entry("visitors", "Visitors"),
    session && !navPlaces.some((p) => p.grafana) && entry("grafana", "Grafana"),
    ...(showPlaces ? navPlaces : []).map((p) => ({ href: p.url, label: p.name, extra: "", on: false })),
    session && digestOn && entry("digest", "Digest"),
    session && entry("status", "Status", html`<${StatusDot} health=${health} queued=${queued} />`)].filter(Boolean);
  const subSection = sub === "photostream" && route.params.album ? "albums" : sub === "photostream" && route.params.trip ? "trips"
    : sub === "photo" ? "photostream" : sub;
  const subtabs = inPhotos ? html`
    <nav class="subtabs" aria-label="Photos">${PHOTO_TABS.filter(([t]) => session || !PRIVATE_PHOTO_TABS.includes(t)).map(([t, label]) => html`<a href=${"#/photos/" + t}
      class=${t === subSection ? "on" : ""}>${label}${t === "review" && pending ? html`<span class="badge">${pending}</span>` : ""}</a>`)}</nav>`
    : tab === "weather" ? html`
    <nav class="subtabs" aria-label="Weather">${WEATHER_TABS.filter(([t]) => session || !PRIVATE_WEATHER_TABS.includes(t)).map(([t, label]) => html`<a href=${"#/weather/" + t}
      class=${t === (route[1] || "live") ? "on" : ""}>${label}</a>`)}</nav>`
    : tab === "music" ? html`
    <nav class="subtabs" aria-label="Music">${MUSIC_TABS.filter(([t]) => session || !PRIVATE_MUSIC_TABS.includes(t)).map(([t, label]) => html`<a href=${"#/music/" + t}
      class=${t === (route[1] || "recent") ? "on" : ""}>${label}</a>`)}</nav>`
    : tab === "kitchen" ? html`
    <nav class="subtabs" aria-label="Kitchen">${KITCHEN_TABS.map(([t, label]) => html`<a href=${"#/kitchen" + (t === "recipes" ? "" : "/" + t)}
      class=${t === (["import", "week", "list", "pantry"].includes(route[1]) ? route[1] : "recipes") ? "on" : ""}>${label}</a>`)}</nav>`
    : tab === "aprs" ? html`
    <nav class="subtabs" aria-label="APRS">${APRS_TABS.map(([t, label]) => html`<a href=${"#/aprs/" + t}
      class=${t === (route[1] || "tracking") ? "on" : ""}>${label}</a>`)}</nav>` : "";
  return html`
    <header class="top">
      <div class="lead"><div class="sites" ref=${sites}></div><a class="brand" href="#/" aria-label="Coconut Barometer: Home">
        <img class="logo" src="/static/img/logo-96.png" width="46" height="45" alt="" />
        <span class="brand-name">Coconut Barometer</span>
        ${health?.local && html`<span class="localmode" title="Local mode: nothing is sent as the station (APRS-IS, CWOP, push, GitHub, Flickr, backups)">local</span>`}
        ${!session && health && (health.overall === "warn" || health.overall === "bad") && html`<i class=${"health-dot " + health.overall}
          title=${health.rows.filter((r) => r.level === health.overall).map((r) => `${r.name}: ${r.state}`).join("\n")}
          role="img" aria-label=${`Status: ${health.overall === "bad" ? "something's down" : "something needs a look"}`}></i>`}</a></div>
      <nav class="tabs" aria-label="Pages">
        ${link("photos", "Photos", pending ? html`<span class="badge">${pending}</span>` : "")}${link("weather", "Weather")}${link("radar", "Radar")}${link("aprs", "APRS")}
        ${more.map((m) => html`<a key=${m.href} href=${m.href} class=${"ovf" + (m.on ? " on" : "")}>${m.label}${m.extra}</a>`)}
        <${MoreTab} items=${more} />
      </nav>
      <${SiteMenu} username=${session?.username} commit=${session?.commit} places=${showPlaces ? places : NONE} onLogout=${logout} />
    </header>
    <${OfflineNote} />
    <main class="page">${subtabs}${page}</main>`;
}

function App() {
  const [session, setSession] = useState(undefined);     // undefined = checking, null = a visitor (signed out)
  const [setup, setSetup] = useState(false);              // no login yet: first-run setup
  const signedIn = (s) => { setCsrf(s.csrf); setSetup(false); loadTheme().then(() => setSession(s)); };
  const signedOut = () => { setCsrf(null); loadTheme().then(() => setSession(null)); };
  useEffect(() => {
    api("/api/auth/session").then(signedIn).catch(() => {
      api("/api/setup").then((s) => setSetup(s.needed)).catch(() => {}).finally(signedOut);
    });
    window.addEventListener("cb:logged-out", signedOut);
    return () => window.removeEventListener("cb:logged-out", signedOut);
  }, []);
  return html`${session === undefined ? html`<div class="boot">Loading…</div>`
    : setup ? html`<${Setup} onLogin=${signedIn} />`
    : html`<${Shell} session=${session} onLogin=${signedIn} onLogout=${signedOut} />`}
    <${Toasts} />`;
}

// A share link (/p/<id>, /a/<id>) is its own page only for the link preview; the app lives at / under #/.
const shared = location.pathname.match(/^\/([pa])\/(\d+)\/?$/);
if (shared) history.replaceState(null, "", "/" + (shared[1] === "p" ? `#/photos/photo/${shared[2]}` : photosLink({ album: shared[2] })));
render(html`<${App} />`, document.getElementById("app"));

// Counting visitors (#83): each page shown, once; filters and other ?params on the same page aren't another view
// (an album's photos are). The referrer and utm_ tags go with the first. The server leaves out the owner (by
// cookie) and bots, and keeps no IP or cookie of a visitor's: visitors.py.
const firstView = { r: document.referrer, u: Object.fromEntries(["source", "medium", "campaign"]
  .map((k) => [k, new URLSearchParams(location.search).get("utm_" + k)]).filter(([, v]) => v)) };
let lastView = null;
function countView() {
  const [path, qs] = (location.hash || "#/").split("?");
  const album = new URLSearchParams(qs || "").get("album");
  const p = album ? `${path}?album=${album}` : path;
  if (p === lastView) return;
  const body = JSON.stringify({ p, w: innerWidth, ...(lastView === null ? firstView : {}) });
  lastView = p;
  try {
    if (!navigator.sendBeacon?.("/api/seen", new Blob([body], { type: "text/plain" })))
      fetch("/api/seen", { method: "POST", body, keepalive: true, credentials: "same-origin" }).catch(() => {});
  } catch { /* never in the way of the page */ }
}
countView();
window.addEventListener("hashchange", countView);

// The service worker (sw.js): the app kept for offline use, alerts as notifications, and installing (Add to Home Screen).
if ("serviceWorker" in navigator) {
  navigator.serviceWorker.register("/sw.js").catch(() => {});
  navigator.serviceWorker.addEventListener("message", (e) => { if (e.data?.open) location.href = e.data.open; });
}
