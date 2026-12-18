# Project

Coconut Barometer is developed in the open at
[areed145/coconut-barometer](https://github.com/areed145/coconut-barometer). It runs at [kk6gpv.net](https://kk6gpv.net).

## Roadmap

Open work and the error reports the app files itself are in
[GitHub issues](https://github.com/areed145/coconut-barometer/issues).

## Changelog

Each change lands as a pull request on `main`, and the live site deploys on each commit to `main`, so the
[merged pull requests](https://github.com/areed145/coconut-barometer/pulls?q=is%3Apr+is%3Amerged) are the change
history. The package and command were renamed from `flickr_organizer` / `flickr-organizer` to `coconut_barometer` /
`coconut-barometer`; the encryption key file from before the rename is still read.

## Contributing

```bash
uv sync
uv run python -m unittest discover tests      # the whole loop against a fake Flickr, geocoder and model
pip install -r docs/requirements.txt && mkdocs build --strict
```

- Most docs pages are built from `README.md` by `hooks/readme_pages.py`, so edit the README, not the page.
  How it works, Deploying, Apple Music, Weather, Radar, APRS, ADS-B and this page are written in `docs/`.
- Use American English.
- Keep the docs in the shared order: Home, Getting started, Concepts, Guides, Reference, Operations, Project.
