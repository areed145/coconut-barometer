// Grafana inside the site (#/grafana/<dashboard uid>, signed in only): the site's top bar stays, a picker sits above,
// and the dashboard fills the rest in kiosk mode (no Grafana menus). It's served from this site at /grafana/
// (web/grafana.py), so the frame is same-origin and signed in as you, and it wears the site's look
// (static/css/grafana-theme.css). Grafana's own link bar works inside the frame; the address here follows it
// (replaceState, so the frame isn't reloaded). Light/dark follows the site's.
import { html, useState, useEffect, useRef, api, isDark, useThemeTick } from "./lib.js";

const dashUid = (path) => path.match(/^\/grafana\/d\/([^/?]+)/)?.[1];

export function GrafanaPage({ uid }) {
  useThemeTick();
  const theme = isDark() ? "dark" : "light";
  const [list, setList] = useState(null);
  const [shown, setShown] = useState(uid);          // what the frame shows now, after its own navigation too
  const [load, setLoad] = useState(uid);            // what the frame was last told to open
  const frame = useRef(null);
  useEffect(() => { api("/api/grafana/glance").then(setList).catch(() => setList({ enabled: false })); }, []);
  useEffect(() => { if (uid) { setShown(uid); setLoad(uid); } }, [uid]);
  useEffect(() => { setLoad((was) => shown || was); }, [theme]);   // a theme change reopens what's showing
  if (!list) return html`<div class="boot">Loading…</div>`;
  if (!list.enabled) return html`<div class="empty">Grafana isn't set up on this server.</div>`;
  if (!list.up) return html`<div class="empty">Grafana isn't answering right now.</div>`;
  const items = list.items || [];
  const open = items.find((d) => d.uid === load) || items.find((d) => d.uid === "home") || items[0];
  if (!open) return html`<div class="empty">Grafana has no dashboards yet.</div>`;
  const current = shown || open.uid;
  const src = `/grafana/d/${encodeURIComponent(load || open.uid)}?kiosk&theme=${theme}`;
  const onLoad = () => {
    let path;
    try { path = frame.current.contentWindow.location.pathname; } catch { return; }
    const now = dashUid(path);
    if (now && now !== shown) {
      setShown(now);
      history.replaceState(null, "", `#/grafana/${now}`);
    }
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
