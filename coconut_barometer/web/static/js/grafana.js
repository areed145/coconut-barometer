// Grafana inside the site (#/grafana/<dashboard uid>, signed in only): the site's top bar stays, a picker sits above,
// and the dashboard sits on the page as if it were the site's own. It's served from this site at /grafana/
// (web/grafana.py), so the frame is same-origin and signed in as you, and it wears the site's look
// (static/css/grafana-theme.css). Being same-origin, this page also reaches into the frame: it marks it as embedded
// (html.cb-embed: no Grafana controls, links row or footer, no border) and keeps the frame as tall as the dashboard,
// so the page scrolls as one, with no scrolling box inside it. Grafana's own panel links work inside the frame; the
// address here follows them (replaceState, so the frame isn't reloaded). Light/dark follows the site's.
import { html, useState, useEffect, useRef, api, isDark, useThemeTick } from "./lib.js";

const dashUid = (path) => path.match(/^\/grafana\/d\/([^/?]+)/)?.[1];

// How tall the dashboard inside the frame is: the bottom of its grid (react-grid-layout sizes it in px) or of its
// lowest panel (the embed takes Grafana's padding away). Not the page's scrollHeight, which never shrinks below the frame.
// A panel opened on its own (View, Edit) fills whatever height it's given, so it gets a screen's worth instead.
export function contentHeight(win, screen) {
  const doc = win.document;
  if (/[?&](viewPanel|editPanel)=/.test(win.location.search)) return Math.max(420, Math.round(screen * 0.8));
  const top = doc.documentElement.getBoundingClientRect().top;
  let bottom = 0;
  for (const el of doc.querySelectorAll('.react-grid-layout, section[class*="-panel-container"], [data-testid*="dashboard-row"]')) {
    if (el.classList.contains("react-grid-layout") && !/px$/.test(el.style.height)) continue;   // the 100%-high outer one
    bottom = Math.max(bottom, el.getBoundingClientRect().bottom - top);
  }
  return bottom ? Math.ceil(bottom + 2) : 0;
}

export function GrafanaPage({ uid }) {
  useThemeTick();
  const theme = isDark() ? "dark" : "light";
  const [list, setList] = useState(null);
  const [shown, setShown] = useState(uid);          // what the frame shows now, after its own navigation too
  const [load, setLoad] = useState(uid);            // what the frame was last told to open
  const frame = useRef(null);
  const stop = useRef(null);                        // undoes the watch on the frame's last page
  useEffect(() => { api("/api/grafana/glance").then(setList).catch(() => setList({ enabled: false })); }, []);
  useEffect(() => { if (uid) { setShown(uid); setLoad(uid); } }, [uid]);
  useEffect(() => { setLoad((was) => shown || was); }, [theme]);   // a theme change reopens what's showing
  useEffect(() => () => stop.current?.(), []);
  if (!list) return html`<div class="boot">Loading…</div>`;
  if (!list.enabled) return html`<div class="empty">Grafana isn't set up on this server.</div>`;
  if (!list.up) return html`<div class="empty">Grafana isn't answering right now.</div>`;
  const items = list.items || [];
  const open = items.find((d) => d.uid === load) || items.find((d) => d.uid === "home") || items[0];
  if (!open) return html`<div class="empty">Grafana has no dashboards yet.</div>`;
  const current = shown || open.uid;
  const src = `/grafana/d/${encodeURIComponent(load || open.uid)}?kiosk&theme=${theme}`;
  const onLoad = () => {
    stop.current?.();
    const el = frame.current;
    let win;
    try { win = el.contentWindow; win.document.documentElement.classList.add("cb-embed"); } catch { return; }
    let queued = 0;
    // Grafana is a single-page app: moving to another dashboard inside the frame fires no load, so each look at
    // its size also checks which dashboard it's on.
    const fit = () => {
      queued = 0;
      let h;
      try {
        const now = dashUid(win.location.pathname);
        if (now) {
          setShown((was) => { if (now !== was) history.replaceState(null, "", `#/grafana/${now}`); return now; });
        }
        h = contentHeight(win, window.innerHeight);
      } catch { return; }
      // Sized, the frame has nothing to scroll (cb-fit). Unsized (Grafana's layout changed under it), it keeps the
      // CSS height and scrolls inside, as before.
      try { win.document.documentElement.classList.toggle("cb-fit", !!h); } catch {}
      if (h && Math.abs(el.offsetHeight - h) > 1) el.style.height = `${h}px`;
    };
    const soon = () => { if (!queued) queued = requestAnimationFrame(fit); };
    // Panels load, resize and fold after the page has: their grid's inline height changes with them.
    const watch = new MutationObserver(soon);
    watch.observe(win.document.body, { subtree: true, childList: true, attributes: true, attributeFilter: ["style", "class"] });
    win.addEventListener("resize", soon);
    stop.current = () => { watch.disconnect(); cancelAnimationFrame(queued); try { win.removeEventListener("resize", soon); } catch {} };
    fit();
  };
  const folders = [...new Set(items.map((d) => d.folder))];
  return html`<div class="grafana-page">
    <div class="grafana-bar">
      <select aria-label="Dashboard" value=${current} onChange=${(e) => { location.hash = `#/grafana/${e.target.value}`; }}>
        ${!items.some((d) => d.uid === current) && html`<option value=${current}>${current}</option>`}
        ${folders.map((f) => html`<optgroup key=${f} label=${f || "Dashboards"}>
          ${items.filter((d) => d.folder === f).map((d) => html`<option key=${d.uid} value=${d.uid}>${d.title}</option>`)}</optgroup>`)}
      </select>
      <a class="muted" href=${`/grafana/d/${encodeURIComponent(current)}`} target="_blank" rel="noopener">Open in Grafana ↗</a>
    </div>
    <iframe ref=${frame} key=${src} class="grafana-frame" src=${src} title="Grafana dashboard" onLoad=${onLoad}></iframe>
  </div>`;
}
