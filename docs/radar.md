# Radar

The Radar page (`#/radar`) is a live weather map over the stations. It's public. Radar, storm tracks and satellite share one timeline over the last hour or so. The timeline opens on now, and the radar's earlier frames load only when you play or scrub it.

<figure markdown>
  ![The Radar page on a phone: radar, lightning and warnings over the Southeast](assets/screens/radar.jpg){ width="380" loading=lazy }
  <figcaption>Radar, lightning and NWS warnings over the Southeast, on a phone.</figcaption>
</figure>

## Layers

Open **Layers** to choose what's drawn. Each layer is fetched only while it's shown.

| Layer | Source | What it shows |
| --- | --- | --- |
| Radar | NOAA MRMS | Reflectivity as smooth shapes for each dBZ level. Colors are in Settings → Display → Radar colors. About 2 km detail zoomed in, 8 km for the whole US. |
| Storm tracks | NWS radars | The storm cells the radars are tracking, and where each is heading. |
| Watches and warnings | NWS | Alerts in effect now, filled in the NWS hazard map's colors. Warnings are drawn on top of the watches they sit in, and advisories only when asked. |
| Lightning | GOES-East lightning mapper | Flashes in the 15 minutes up to the time shown, as dots colored by age (white when new, through yellow and orange to red). The stations' own strikes are rings at the distance each measured, since a Tempest can't tell direction. |
| Fronts | WPC surface analysis | Cold, warm, stationary and occluded fronts and troughs, with the usual symbols on the side each front is moving toward, plus highs and lows. |
| Temperature, dew point, humidity, wind | NOAA RTMA, every 15 minutes | Smooth color fields 2 m up, and wind arrows 10 m up that grow longer and warmer-colored with speed. |
| Rain total | NOAA MRMS, hourly | Rain over the last 1 to 72 hours. |
| Satellite | GOES-East | Imagery on the shared timeline, with coastlines, lakes and borders drawn over it so they show on cloud and ground alike. |

## Timeline

The bar at the bottom plays or scrubs through the last hour or so. Radar, storm tracks and satellite follow it. Warnings, fronts, the surface analysis and rain totals always show the latest.
