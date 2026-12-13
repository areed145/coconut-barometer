Third-party files, stored here so the frontend needs no build step or CDN at runtime.

| File | Source | SHA-256 | Licence |
|---|---|---|---|
| preact-htm.module.js | htm@3.1.1 `preact/standalone.module.js` (Preact + hooks + htm) | 72284e8e9079c87817145df1110f74e8a2aa040b2fc384922e18dfcb46fc1fd7 | Apache-2.0 (htm), MIT (Preact) |
| uPlot.esm.js | uplot@1.6.31 `dist/uPlot.esm.js` | 4e3fcbd80c804f295d7a732872d322600e81b324d6512ecbdd7f436986692160 | MIT |
| leaflet.js | leaflet@1.9.4 `dist/leaflet.js` | db49d009c841f5ca34a888c96511ae936fd9f5533e90d8b2c4d57596f4e5641a | BSD-2-Clause |
| leaflet.css | leaflet@1.9.4 `dist/leaflet.css` | a7837102824184820dfa198d1ebcd109ff6d0ff9a2672a074b9a1b4d147d04c6 | BSD-2-Clause |
| leaflet.markercluster.js | leaflet.markercluster@1.5.3 `dist/leaflet.markercluster.js` | 1e4e1d22972a3926f48598e0caf14e3fe7049835d428a344fed4f9e3665b3508 | MIT |
| MarkerCluster.css | leaflet.markercluster@1.5.3 `dist/MarkerCluster.css` | 614dea0a98ff3f4ead74f04918f6b1d1b9ba435c25b5fc23b21a394d1e3e4d87 | MIT |
| uPlot.min.css | uplot@1.6.31 `dist/uPlot.min.css` | df630c6a8d6f8eeaff264b50f73ce5b114f646ffd9a0bb74f049b0a00135fa04 | MIT |
| map3d/maplibre-gl-csp.js | maplibre-gl@5.24.1 `dist/maplibre-gl-csp.js` | 2835432eb59578c24e9bc7fbcef6f6f03f2af3f60951b940db875125ff617ddb | BSD-3-Clause |
| map3d/maplibre-gl-csp-worker.js | maplibre-gl@5.24.1 `dist/maplibre-gl-csp-worker.js` | 58534d0ebbe8535cd22d19eb3739788898667390ab9b22b87edfe55b9c85d0a5 | BSD-3-Clause |
| map3d/maplibre-gl.css | maplibre-gl@5.24.1 `dist/maplibre-gl.css` | ab1e70d59ec40465bae7e7030da2f3ccf28133fd502e62bd598eefbadfd7a732 | BSD-3-Clause |
| map3d/deck.gl.min.js | deck.gl@9.4.2 `dist.min.js` | 976eff45d3ff8416003626ace677239e8998243e900a14f8faee64a5c43eb951 | MIT |

Downloaded from cdn.jsdelivr.net/npm (map3d/ from registry.npmjs.org). map3d/ is the ADS-B map's 2D/3D view (MapLibre with
deck.gl on top): about 3.5 MB, so it's fetched only when that map opens, not kept ahead for offline use (assets.files). To update, replace the file and its hash here.

Map tiles come from CARTO (basemaps.cartocdn.com/rastertiles, OpenStreetMap data), with the free key from carto.com/basemaps/apikey (Settings → Connections → Maps): 5 million tiles a month, attribution required.
