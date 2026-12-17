# Weather

The Weather section (`#/weather`) is the WeatherFlow Tempest stations: what they read now, their history and their records. It's public, except QC. Set the WeatherFlow token in Settings → Connections. Everything is stored metric; Settings → Display → Units changes only how it's shown.

## Live

Each station now, with the last three hours as sparklines. Each reading links to its chart in History.

## History

Charts of temperature, pressure, wind, rain and lightning, and sun and sky, by day and as a calendar. Pick 24 hours up to a year, or a custom range.

## Records

Each station's records, all time and by month: hottest, coldest, top gust, wettest day and hour, highest UV, pressure extremes and nearest lightning. Each one opens that day in History. The page also has today's sunrise, sunset and daylight, and this date in earlier years.

## QC (signed in)

Checks each station against independent data, hourly: temperature, wind and pressure against NOAA's RTMA analysis at the station; lightning against GOES-East's; whether fronts crossing the station brought the wind shift, pressure and temperature change they should; and the station's own readings (ranges, jumps, stuck sensors, reporting, solar on clear days, battery). Thresholds are in Settings → Weather → Station QC.

## Weather reports (CWOP)

Give a station a callsign-SSID and your APRS-IS passcode in Settings → APRS, and every 10 minutes it sends its readings to the Citizen Weather Observer Program over APRS-IS. They show on aprs.fi, and NOAA uses them. Nothing is sent until a station has a callsign, and never a reading over 15 minutes old.

The live weather map is its own page: see [Radar](radar.md).
