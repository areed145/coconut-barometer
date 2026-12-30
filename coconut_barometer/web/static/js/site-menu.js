// The menu button at the right of every site's header: this site's own actions, its docs and GitHub, light or dark, who is
// signed in, and the version that's running. KKSiteMenu.mount(header, {...}) puts it last in the header; update({...}) on what
// it returns changes parts of it. Nothing here is private, so Coconut Barometer and Conn carry a copy each: change it in
// homelab switcher/site-menu.js, then copy it there. Like the menu of all sites, it's a popover in a shadow root, so
// the site's styles and Content-Security-Policy (no inline styles) don't touch it.
//
//   name      the site's name, over its actions
//   actions   [{ label, href, newTab } or { label, run }]
//   docs, repo   addresses; a row each
//   theme     { get, set }: "auto", "light" or "dark". Left out: this file's own (localStorage "theme", data-theme on <html>),
//             with `themed` called after a change. false: a site with only one look
//   fixed     "dark" or "light", for that site: the menu's own look
//   account   { name, signOut } or { signIn }: each an address or a function. "access": ask Cloudflare Access who it is
//   version   { commit, at, repo, title, stale }: at in seconds; stale: a newer one is installed, so offer a reload
//   note      a line of small text
(function () {
  "use strict";
  const CSS = `
:host { --bg: #ffffff; --fg: #1c1917; --muted: #6f6a65; --line: #e4e1dc; --accent: #0063dc; --soft: #e6effc;
  --shadow: 0 6px 20px rgba(0,0,0,.18); display: block; flex: none; font: 500 15px/1.3 "DM Sans", "KK DM Sans", system-ui, -apple-system, "Segoe UI", sans-serif; }
:host([data-theme="dark"]) { --bg: #181b1f; --fg: #f3f1ee; --muted: #9fa1ab; --line: #2c2f35; --accent: #36e8ff;
  --soft: #163237; --shadow: 0 6px 20px rgba(0,0,0,.55); }
* { box-sizing: border-box; }
[hidden] { display: none !important; }
button { font: inherit; color: inherit; cursor: pointer; }
.open { position: relative; width: 36px; height: 36px; display: grid; place-items: center; padding: 0; border: 1px solid var(--line);
  border-radius: 6px; background: var(--bg); color: var(--muted); }
.open:hover, .open[aria-expanded="true"] { border-color: var(--accent); color: var(--accent); }
.open[aria-expanded="true"] { background: var(--soft); }
.open.new::after { content: ""; position: absolute; top: -4px; right: -4px; width: 10px; height: 10px; border-radius: 50%; background: var(--accent); }
:is(a, button):focus-visible { outline: 2px solid var(--accent); outline-offset: 1px; }
svg { width: 18px; height: 18px; flex: none; fill: none; stroke: currentColor; stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; }
svg.solid { fill: currentColor; stroke: none; }
.menu { position: fixed; inset: auto; margin: 0; padding: 8px; width: 272px; max-width: calc(100vw - 24px); overflow: auto; color: var(--fg);
  background: var(--bg); border: 1px solid var(--line); border-radius: 10px; box-shadow: var(--shadow); }
section:not([hidden]) ~ section { margin-top: 6px; padding-top: 6px; border-top: 1px solid var(--line); }
h2 { margin: 0; padding: 6px 10px 4px; font-size: 12px; font-weight: 600; letter-spacing: .05em; text-transform: uppercase; color: var(--muted); }
.row { display: flex; align-items: center; gap: 10px; width: 100%; min-height: 36px; padding: 5px 10px; border: 0; border-radius: 6px;
  background: none; color: var(--fg); text-align: left; text-decoration: none; }
:is(a, button).row:hover { background: var(--soft); color: var(--accent); }
.row svg { color: var(--muted); }
.row small { margin-left: auto; font-size: 12px; color: var(--muted); }
.row .who { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.out { margin-left: auto; flex: none; padding: 4px 0; border: 0; background: none; color: var(--accent); font-size: 13px; text-decoration: none; }
.out:hover { text-decoration: underline; }
.themes { margin-left: auto; display: flex; border: 1px solid var(--line); border-radius: 7px; overflow: hidden; }
.themes button { padding: 5px 9px; border: 0; background: none; color: var(--muted); font-size: 13px; }
.themes button:focus-visible { outline-offset: -2px; }
.themes button[aria-pressed="true"] { background: var(--soft); color: var(--accent); }
.small { margin: 0; padding: 4px 10px; font-size: 12px; font-weight: 400; color: var(--muted); }
.small a { color: inherit; }
@media (max-width: 760px) { .row { min-height: 42px; } .themes button { padding: 8px 10px; } }`;
  const NS = "http://www.w3.org/2000/svg";
  const DOCS = "M12 6c-2-1.5-5-2-8-2v14c3 0 6 .5 8 2 2-1.5 5-2 8-2V4c-3 0-6 .5-8 2zM12 6v14";
  const GITHUB = "M8 0C3.58 0 0 3.58 0 8c0 3.54 2.29 6.53 5.47 7.59.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49-2.69-.94-.09-.23-.48-.94-.82-1.13-.28-.15-.68-.52-.01-.53.63-.01 1.08.58 1.23.82.72 1.21 1.87.87 2.33.66.07-.52.28-.87.51-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82a7.6 7.6 0 0 1 4 0c1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 .21.15.46.55.38A8 8 0 0 0 16 8c0-4.42-3.58-8-8-8z";

  function el(tag, attrs, ...kids) {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (typeof v === "function") e.addEventListener(k, v);
      else if (v !== null && v !== undefined && v !== false) e.setAttribute(k, v === true ? "" : v);
    }
    e.append(...kids.filter((k) => k !== null && k !== undefined && k !== false));
    return e;
  }
  function icon(path, box, solid) {
    const svg = document.createElementNS(NS, "svg"), p = document.createElementNS(NS, "path");
    svg.setAttribute("viewBox", `0 0 ${box} ${box}`); svg.setAttribute("aria-hidden", "true");
    if (solid) svg.setAttribute("class", "solid");
    p.setAttribute("d", path); svg.append(p);
    return svg;
  }

  // the look: the one the site asks for, or its own choice (data-theme on <html>), or the system's
  function followTheme(host, fixed) {
    const dark = matchMedia("(prefers-color-scheme: dark)"), root = document.documentElement;
    const set = () => { host.dataset.theme = fixed || root.dataset.theme || (dark.matches ? "dark" : "light"); };
    set();
    if (fixed) return;
    dark.addEventListener("change", set);
    new MutationObserver(set).observe(root, { attributes: true, attributeFilter: ["data-theme"] });
  }
  const ownTheme = (after) => ({
    get: () => document.documentElement.dataset.theme || "auto",
    set: (t) => {
      try { if (t === "auto") localStorage.removeItem("theme"); else localStorage.setItem("theme", t); } catch (e) { /* this page only */ }
      if (t === "auto") delete document.documentElement.dataset.theme; else document.documentElement.dataset.theme = t;
      if (after) after(t);
    },
  });

  function mount(header, options) {
    if (!header || header.querySelector("kk-site-menu") || !("popover" in HTMLElement.prototype)) return null;
    const o = { ...options };
    const host = el("kk-site-menu"), root = host.attachShadow({ mode: "open" });
    const sheet = new CSSStyleSheet();
    sheet.replaceSync(CSS);
    root.adoptedStyleSheets = [sheet];
    followTheme(host, o.fixed);
    const theme = o.theme === false ? null : o.theme || ownTheme(o.themed);

    const button = el("button", { type: "button", class: "open", "aria-label": "Menu", title: "Menu", "aria-expanded": "false" },
      icon("M4 7h16M4 12h16M4 17h16", 24));
    const parts = { actions: el("section"), links: el("section"), theme: el("section"), account: el("section"), about: el("section") };
    const menu = el("div", { class: "menu", popover: "auto", role: "group", "aria-label": (o.name || "Site") + " menu" }, ...Object.values(parts));
    button.popoverTargetElement = menu;
    const shut = (run) => () => { menu.hidePopover(); if (run) run(); };
    const go = (to, attrs, ...kids) => typeof to === "function" ? el("button", { type: "button", ...attrs, click: shut(to) }, ...kids)
      : el("a", { href: to, ...attrs, click: shut() }, ...kids);
    const out = (href, ic, label) => href && el("a", { class: "row", href, target: "_blank", rel: "noopener", click: shut() }, ic, label, el("small", { "aria-hidden": "true" }, "↗"));
    const fill = (part, ...kids) => { const k = kids.filter(Boolean); parts[part].replaceChildren(...k); parts[part].hidden = !k.length; };

    const draw = {
      actions: () => fill("actions", ...((o.actions || []).length ? [o.name && el("h2", {}, o.name),
        ...o.actions.map((a) => go(a.run || a.href, { class: "row", target: a.newTab ? "_blank" : null, rel: a.newTab ? "noopener" : null }, a.label))] : [])),
      links: () => fill("links", out(o.docs, icon(DOCS, 24), "Docs"), out(o.repo, icon(GITHUB, 16, true), "GitHub")),
      theme: () => fill("theme", theme && el("div", { class: "row" }, "Theme", el("div", { class: "themes", role: "group", "aria-label": "Theme" },
        ...["auto", "light", "dark"].map((t) => el("button", { type: "button", "data-t": t, "aria-pressed": String(theme.get() === t),
          click: () => { theme.set(t); pressed(); } }, t[0].toUpperCase() + t.slice(1)))))),
      account: () => {
        const a = o.account;
        fill("account", a && a !== "access" && (a.signIn ? go(a.signIn, { class: "row" }, "Sign in")
          : el("div", { class: "row" }, el("span", { class: "who", title: a.title || a.name }, "Signed in as " + a.name), a.signOut && go(a.signOut, { class: "out" }, "Sign out"))));
      },
      about: () => {
        const v = o.version, at = v && v.at && new Date(v.at * 1000);
        const when = at ? " · " + at.toLocaleDateString([], { month: "short", day: "numeric" }) + ", " + at.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }) : "";
        const commit = v && v.commit ? String(v.commit).slice(0, 7) : "";
        fill("about", v && v.stale && el("button", { type: "button", class: "row", click: () => location.reload() }, "New version: reload"),
          commit && el("p", { class: "small", title: v.title }, "Version ", v.repo ? el("a", { href: `${v.repo}/commit/${v.commit}`, target: "_blank", rel: "noopener" }, commit) : commit, when),
          o.note && el("p", { class: "small" }, o.note));
        button.classList.toggle("new", !!(v && v.stale));
        button.title = v && v.stale ? "Menu: a new version is ready" : "Menu";
      },
    };
    const PART = { name: "actions", actions: "actions", docs: "links", repo: "links", account: "account", version: "about", note: "about" };
    function pressed() { for (const b of parts.theme.querySelectorAll("[data-t]")) b.setAttribute("aria-pressed", String(b.dataset.t === theme.get())); }
    // Only the parts that changed are drawn again, so a clock ticking doesn't take the focus from a row above it.
    function update(more) {
      const changed = new Set();
      for (const [k, v] of Object.entries(more)) if (PART[k] && (typeof v === "object" || o[k] !== v)) changed.add(PART[k]);
      Object.assign(o, more);
      changed.forEach((p) => draw[p]());
    }

    const place = () => {
      const b = button.getBoundingClientRect(), top = Math.max(b.bottom + 8, 8);
      menu.style.top = top + "px";
      menu.style.left = Math.max(12, Math.min(b.right - menu.offsetWidth, innerWidth - menu.offsetWidth - 12)) + "px";
      menu.style.maxHeight = innerHeight - top - 12 + "px";
    };
    menu.addEventListener("beforetoggle", (e) => { if (e.newState === "open" && theme) pressed(); });
    menu.addEventListener("toggle", (e) => {
      const open = e.newState === "open";
      button.setAttribute("aria-expanded", String(open));
      if (open) { place(); addEventListener("resize", place); } else removeEventListener("resize", place);
    });

    Object.values(draw).forEach((d) => d());
    root.append(button, menu);
    header.append(host);
    // Who Cloudflare Access let in. At home there's no Access in front, so there's nothing to show.
    if (o.account === "access") {
      fetch("/cdn-cgi/access/get-identity").then((r) => r.ok ? r.json() : null)
        .then((me) => { if (me && me.email) update({ account: { name: me.email.split("@")[0], title: me.email, signOut: "/cdn-cgi/access/logout" } }); }).catch(() => {});
    }
    return { host, update, close: () => menu.hidePopover() };
  }
  window.KKSiteMenu = { mount };
})();
