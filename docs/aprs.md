# APRS

The APRS section (`#/aprs`) follows callsigns heard live from APRS-IS, splits their travel into trips, and maps what your igate passes on. It's public. Tracking is receive-only; the one thing the site sends is weather reports (see [Weather](weather.md#weather-reports-cwop)).

## Tracking

The callsigns in Settings → APRS on a map: each one's track over the chosen window and its newest position, and a card per callsign with what it last sent. Positions come in live from APRS-IS, so nothing older than when the app started listening is known.

## Trips

A tracked callsign's positions split into trips at its stops. Pick a trip for its track on a map, its speed and altitude, and a replay: the marker moves along the track as the slider or play button goes through the trip's time. Positions between beacons are drawn as straight lines.

## Igate

The packets APRS-IS credits your igate with gating (the igate is set in Settings → APRS).

<figure markdown>
  ![The APRS Igate tab on a phone: packet, station and range totals above the count-by-distance chart with its Weibull fit](assets/screens/aprs-igate.jpg){ width="380" loading=lazy }
  <figcaption>Igate: 30 days of gated packets, and the range fit that gives the 57 mi effective range.</figcaption>
</figure>

- **Map:** packets counted on a grid, colored on a log scale, with the igate and its effective range. It can show the digipeaters the packets came through instead.
- **Range:** packets by distance from the igate, with a Weibull fit whose 90% distance is the effective range. Distance uses direct packets by default, since a digipeated one says where the sender was, not how far the igate hears.
- **By direction:** the same fit for each sector of bearing, as an outline on the map and a polar chart.
- **Over time:** the long-distance log, and range over time beside the station's weather.
- **Who it heard:** stations per day, new and regular, and what kind each one is, from its symbol.
