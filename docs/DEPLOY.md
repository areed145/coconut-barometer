# Deploying

The app is one Docker image (`Dockerfile`) with everything that must survive a redeploy in one data directory: the
database, the Flickr login, the rate-limit file, `secret.key` and the backups. It runs at the Lake house since Nov 30,
2026: Docker on a Proxmox container, reached through a Cloudflare Tunnel, rebuilt when `main` moves (the homelab repo's
`web/compose.yaml` and `docs/web-apps.md` are the working example). Render is no longer used; see the end.

DuckDB lets one process use a database at a time, so run command-line commands (`sync`, `backup`, ...) only while the web
app is stopped; the app makes its own backups on the schedule in Settings.

## What it needs

- **1 CPU and 2 GB of memory.** Planning the whole library peaks around 400 MB; 512 MB is too tight.
- **A persistent data directory** (`DATA_DIR`, e.g. a volume at `/var/data`): ~140 MB of database plus compressed backups.
- **HTTPS in front** (a tunnel or a reverse proxy). The app sets Secure cookies and HSTS and refuses to listen beyond
  localhost without them.
- One instance only: the database is a single file.

## Run it

```yaml
# docker-compose.yml (the Lake setup, trimmed)
services:
  coconut-barometer:
    build: https://github.com/<you>/coconut-barometer.git#main
    restart: unless-stopped
    ports: ["10000:10000"]
    volumes: ["./data:/var/data"]
    environment:
      RENDER: "1"                    # server mode: listen on 0.0.0.0:$PORT, secure cookies (the name is historical)
      PORT: "10000"
      DATA_DIR: /var/data
      ALLOWED_HOSTS: example.net,www.example.net
      TRUSTED_PROXIES: 172.16.0.0/12 # whoever sends X-Forwarded-For: the tunnel's or proxy's address, never "*"
  cloudflared:                       # or any reverse proxy with HTTPS
    image: cloudflare/cloudflared
    command: tunnel --no-autoupdate run --token ${TUNNEL_TOKEN}
```

`/healthz` answers when it's up. To update, rebuild from `main` and restart; database changes upgrade themselves on start.

### Environment variables

| Variable | What |
| --- | --- |
| `RENDER=1`, `PORT`, `DATA_DIR` | Server mode on 0.0.0.0:`PORT`, secure cookies; where the data lives |
| `ALLOWED_HOSTS` | Host names it answers to (comma-separated); add the server's own address for checks from home |
| `TRUSTED_PROXIES` | Addresses or networks allowed to set X-Forwarded-For (the tunnel's or proxy's). Without it server mode trusts any, which lets a visitor fake their address: set it |
| `COCONUT_LOCAL=0` / `1` | Force live or local mode (local sends nothing as the station; see the README) |
| `ACCESS_TEAM_DOMAIN`, `ACCESS_AUD` | Sign in through Cloudflare Access (below). Off when unset |
| `PASSWORD_LOGIN=1` | Keep the password form while Access is on |
| `SITE_USER` | Who Access and the home network sign in as (default: the only login) |
| `TRUSTED_NETWORKS` | Networks signed in without a password, e.g. `192.168.4.0/22,100.64.0.0/10` (LAN, tailnet). Never applies to a request that came through Cloudflare |
| `GRAFANA_PUBLIC_URL`, `GRAFANA_URL` | Grafana's own address (the Grafana tab, Home card and `/grafana/…` redirects go there), and where the server reads its list of dashboards (no credentials sent). The pages call it by its name in `PLACES` (at Lake, Trends), or Grafana |
| `PLACES`, `NAV_PLACES` | Your other apps: `Name=https://…` pairs for the menu, and which of those names get a top-bar tab (signed in) |
| `SWITCHER_FILE` | The menu of all your sites: a script (made elsewhere, at Lake by the homelab repo) that the site sends only when signed in. It shows in place of `PLACES` and `NAV_PLACES` |
| `ADSB_FEED_URL` | The ADS-B receiver's `aircraft.json` (Settings → ADS-B) |
| `ADSB_HEWIE_INFLUX_URL`, `ADSB_HEWIE_INFLUX_TOKEN` | A second receiver, at Hewie, read from InfluxDB (`adsb/influx.py`): its address and a token that reads the bucket. Optional `ADSB_HEWIE_INFLUX_BUCKET` (`adsb_hewie`) and `ADSB_HEWIE_INFLUX_ORG` (`home`). Off when unset |
| `DIGEST_DIR` | The home digest's archive (`runs/`, read-only) for the Digest tab |

API keys and the encryption key can't be set from the environment: they live in Settings and in the data directory.

## First-run setup

With no login yet, the app opens on a setup page. Its log prints `finish setup with this code: XXXX-XXXX-XXXX`
(`docker compose logs coconut-barometer`); the page asks for it, so a stranger who finds the address first can't claim
the server.

- **Restore a backup:** drag a `coconut_barometer_….db.gz` and its `secret.key` onto the page. The backup is checked as a
  valid library database and the key against its encrypted API keys; the app restarts into it.
- **Or create a login:** a username and a password of 12+ characters.

Then **Settings → Connections**: set keys if you started fresh, and **Connect Flickr** (its login is a file in the data
directory, not in backups; Flickr's callback is `https://<your host>/api/flickr/callback`).

## Signing in

- **Password** (default): one owner login, argon2id, throttled.
- **Cloudflare Access** (`ACCESS_TEAM_DOMAIN`, `ACCESS_AUD`): an Access application guards only `/auth/access` on your
  host names. Access asks who you are (an email code, say) and sends the request on with a signed token; the app checks
  its signature against the team's keys, its audience and expiry, and starts its ordinary session. Everything else is
  unchanged: public pages stay public, private APIs still need the session, so no API route has to be listed in
  Access. "Sign in" goes straight to Access when it's the only way in; the password form is off unless
  `PASSWORD_LOGIN=1`.
- **Home network** (`TRUSTED_NETWORKS`): a browser on those networks is signed in without asking, with a session found
  on the server (no cookie needed, so plain http at home works). Requests carrying Cloudflare's headers never count,
  and `TRUSTED_PROXIES` keeps a visitor from claiming a home address through X-Forwarded-For.

## Backups

- Automatic every `backup.every_hours` (24), keeping `backup.keep` (7), compressed, in the data directory's `backups/`.
  **Settings → Backups** lists them, makes one now, and downloads one (asks for your password: it's the whole database).
- Keep a copy elsewhere (at Lake: the nightly Proxmox backup of the container, copied on to Backblaze B2).
- API keys stay encrypted in backups; the key isn't in them. Keep `secret.key` somewhere safe and separate (a password
  manager): without it, a restored database's API keys can't be read.
- To restore: **Settings → Backups → Restore a backup**. The app restarts into it.

## Security checklist

- [ ] Repository private; no database, backups or keys in it (`.gitignore` and `.dockerignore` keep them out).
- [ ] `TRUSTED_PROXIES` set to the tunnel's or proxy's address, not left open.
- [ ] `ALLOWED_HOSTS` lists only your names (and the server's own address if you check it from home).
- [ ] With Access: the application covers `/auth/access` on every host name, with a policy for just you.
- [ ] `TRUSTED_NETWORKS` is only networks you control.
- [ ] A copy of `secret.key` somewhere safe, not next to the backups.
- [ ] Settings → Account: check signed-in sessions now and then.

What the app does for you: HSTS and Secure, HttpOnly, SameSite=Strict cookies, argon2id passwords, throttled logins, a
CSRF token on every change, a strict Content-Security-Policy, only your host names accepted, API keys encrypted at rest
and never sent to the browser, your password required again for keys and backups, query strings kept out of the access
log, and the app running as an unprivileged user.

## Render (no longer used)

`render.yaml` is still here: a Render Blueprint (paid instance with a disk at `/var/data`, `/healthz` checks,
auto-deploy on commit) that ran the site until Nov 30, 2026. Render sets `RENDER`, `PORT` and
`RENDER_EXTERNAL_HOSTNAME` itself; everything above applies, except that its proxy is Render's (`TRUSTED_PROXIES`
unset trusts it).
