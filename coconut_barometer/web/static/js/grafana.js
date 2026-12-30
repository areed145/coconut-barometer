// Grafana (#/grafana, signed in only): its dashboards, by folder, each opening in Grafana at its own address
// (GRAFANA_PUBLIC_URL, behind Cloudflare Access; web/grafana.py). Grafana isn't shown inside the site any more:
// at its own address it has its whole screen and live updates.
import { html, useState, useEffect, api } from "./lib.js";

export function GrafanaPage() {
  const [list, setList] = useState(null);
  useEffect(() => { api("/api/grafana/glance").then(setList).catch(() => setList({ enabled: false })); }, []);
  if (!list) return html`<div class="boot">Loading…</div>`;
  if (!list.enabled) return html`<div class="empty">Grafana isn't linked from this server.</div>`;
  const open = (uid) => `${list.url}/d/${encodeURIComponent(uid)}`;
  const items = list.items || [];
  const folders = [...new Set(items.map((d) => d.folder))];
  return html`<div class="grafana-page">
    <p><a class="primary-link" href=${list.url} target="_blank" rel="noopener">Open ${list.name} ↗</a>
      <span class="muted"> · ${new URL(list.url).host}, signed in through Cloudflare Access</span></p>
    ${list.up === false && html`<p class="muted">Its list of dashboards couldn't be read just now.</p>`}
    ${folders.map((f) => html`<section key=${f} class="grafana-folder">
      <h3>${f || "Dashboards"}</h3>
      <ul>${items.filter((d) => d.folder === f).map((d) => html`<li key=${d.uid}>
        <a href=${open(d.uid)} target="_blank" rel="noopener">${d.title}</a></li>`)}</ul>
    </section>`)}
  </div>`;
}
