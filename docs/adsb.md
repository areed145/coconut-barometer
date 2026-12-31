# ADS-B

The ADS-B page (`#/adsb`) is the planes the receiver hears (set in Settings → ADS-B), kept by the site. It's public. Pick a window from 24 hours to all time, or custom dates, or **Live** for only the planes in the air now.

With a second receiver, **Lake / Hewie** at the top picks whose planes to show. They're kept apart: a plane both hear counts for each, so range, coverage and the farthest planes are always one antenna's. Hewie's arrive through InfluxDB, a few seconds behind Lake's, and are kept 90 days (Settings → ADS-B). Home's ADS-B card is Lake's.

## Map

Every plane's track over the window, colored by altitude along the site's gradient, with the planes in the air now as arrows pointing where they're headed, and the receiver with its effective range. It starts flat. **3D** tilts it and lifts each track to its real altitude (times the height control); in 3D a click and drag orbits the view. Click a track or a plane to follow it.

**Hide overflights** drops planes just passing through: flights that stayed high and roughly level and flew straight. That leaves the planes climbing, descending and circling nearby.

**Color: Airport** colors each flight by the airport it landed at, or else took off from, instead of by altitude. Each house's three busiest airports get their own color (Lake: IAH, CXO and DWH; Hewie: IAH, HOU and DWH), the other airports share one, and a flight that used none is a faint gray, drawn underneath. With the Airport filter on Departures, it goes by where each flight took off. Hover a track to see its airport.

## Range and altitude

<figure markdown>
  ![The ADS-B page on a phone: planes and range totals above the How far chart with its Weibull fit](assets/screens/adsb-range.jpg){ width="380" loading=lazy }
  <figcaption>24 hours of planes, and the range fit that gives the 42 mi effective range.</figcaption>
</figure>

- **How far:** planes by distance from the receiver, with a Weibull fit whose 90% distance is the effective range, as on APRS → Igate.
- **Altitude against distance:** the lowest points trace the radio horizon.
- **The farthest planes**, and **planes per day**.
