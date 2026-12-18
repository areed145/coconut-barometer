# How it works

Coconut Barometer is one Python app (`coconut_barometer`) with a FastAPI backend, a no-build JavaScript frontend and
one DuckDB file. It organizes a Flickr library, and shows a weather station, APRS, ADS-B and music beside it.

## Proposals, review, apply

Nothing changes on Flickr until you approve it. Every photo goes through the same loop:

1. **Sync** caches the photo list and album membership locally.
2. **Process** reads each photo's EXIF, asks the vision model about it (once, cached), and plans its changes from
   your rules: a title, a description, tags and albums.
3. **Review** shows each photo with its proposals. You keep, edit or drop each one.
4. **Apply** hands the kept changes to a background worker that makes the Flickr calls in order, under the shared
   rate limit, while you carry on.

Applied, rejected and edited changes are never proposed again; failed ones are. See
[Reviewing photos](review.md) for the whole workflow.

## Where proposals come from

- **Geotags:** country, US state and city albums, matched offline by distance.
- **A vision model:** subject albums, descriptive tags, a title and a description. Claude is the default; OpenAI or
  a local Ollama model also work.
- **Your conventions:** standard tags for dates, places and camera names, plus camera albums.

## Settings

Settings live in the database and are edited on the web app's Settings page; every change is validated like
`check` and applied without a restart. Layers, lowest to highest: built-in defaults, the Settings page, then
environment variables for the few settings that protect the server itself. API keys are stored encrypted, with the
key kept outside the database and its backups. The keys are listed in [Tuning](tuning.md) and
[Deploying](DEPLOY.md#environment-variables).

## Public and signed in

Photos, Weather, APRS and Music are public: visitors see public photos only, and the API answers them read-only.
Everything else, and every change, needs a session. See [Web app](web-app.md).

## Local mode and server mode

On your own machine, `serve` reads everything but sends nothing as the station: no APRS-IS or CWOP reports, no
Flickr changes applied, no push notifications and no backups. Each is logged instead. A server is live. This lets
you run the site against a copy of the live database safely. See [Web app](web-app.md).

## One database

Everything lives in one DuckDB file. DuckDB lets one process use it at a time, so stop `serve` before running a
command such as `sync` or `backup` against the same file. See [Commands](commands.md).
