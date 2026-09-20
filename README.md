# HKO-evaluator
Evaluate HKO weather forecasts (Task 1) and predict HKO extreme weather labels (Task 3)

## Data sources

- **HKO Open Data** - see lecture notes below; fetched by `data_getters/HKO_data_getter.py`.
- **Open-Meteo (ERA5 reanalysis)** - fetched by `data_getters/OM_data_getter.py`
  from a self-hosted Open-Meteo server (unlimited API calls). Start it with
  `docker compose up -d` inside `open-meteo/`; see `open-meteo/README.md`.
  Output is one CSV per year: `raw_data/OM_2024.csv`, `raw_data/OM_2025.csv`, ...

## Data layout

### `raw_data/`

Everything the getters download, kept in its raw (uncleaned) form. There are
three families of CSV plus one leftover HTML page.

**1. `raw_data/<YEAR>_Stations/<CODE>.csv` - HKO station observations**

One CSV per weather station per year (`2020_Stations/` ... `2025_Stations/`),
written by `data_getters/HKO_data_getter.py`. Each file holds **daily** rows for
one station, so `HKO.csv` is the Hong Kong Observatory Headquarters, `HKA.csv`
is the airport, `QUB.csv` is Quarry Bay, and so on (codes and names are listed in
`HKO_standard_codes.tsv`).

The first three columns are always the station identity, then one row per day:

| Column | Meaning |
| --- | --- |
| `Station_Code` | HKO station code (e.g. `HKO`) |
| `Latitude`, `Longitude` | Station coordinates in decimal degrees |
| `Date` | `YYYY-MM-DD` |
| ... | One column per data type the API returned for that station |

The remaining columns are **not fixed** - the getter only creates a column when
the API actually returns data for that station, so different stations have
different widths. Common ones are `Max_Temp_C`, `Min_Temp_C`, `Mean_Temp_C`
(daily max/min/mean temperature, present for most stations). Tide-gauge stations
(e.g. `QUB`) instead carry `Tide_Height_m_H01` ... `Tide_Height_m_H24` (hourly
heights) and `High_Low_Tide_1_Time` / `High_Low_Tide_1_Height_m` ... pairs (the
day's high/low tide events). A few stations return nothing and end up as
header-only files.

*How to use it:* these are the **ground-truth observations**. They are the
natural target/label source for Task 3 (extreme-weather labels) and the
reference to score forecasts against in Task 1. Join to the Open-Meteo grid on
`Date` (and the nearest grid point to the station's lat/lon).

**2. `raw_data/OM_<YEAR>.csv` - Open-Meteo hourly grid data**

Written by `data_getters/OM_data_getter.py` (currently 2024, 2025). One row per
**(grid point, hour)** over a 0.1-degree grid covering Hong Kong
(22.0-22.8 N, 113.7-114.7 E = 99 points). Columns are `latitude`, `longitude`,
`time`, then ~40 hourly ERA5 variables: temperature, apparent temperature, dew
point, wet-bulb, humidity, pressure, precipitation/rain/showers, cloud cover
(low/mid/high), wind speed/direction/gusts, solar radiation, sunshine duration,
`weather_code`, boundary-layer height, and soil temperature/moisture at several
depths. This is the highest-resolution (hourly) form of the reanalysis data.

**3. `raw_data/OM_daily_<YEAR>.csv` - Open-Meteo daily grid data**

Written by `data_getters/OM_daily_data_getter.py` (currently 2020-2023). Same
grid, but each day's 24 hourly values are collapsed into **one row per (grid
point, day)**: every numeric variable becomes `<var>_max`, `<var>_min`,
`<var>_mean`, `<var>_median`; wind directions become `<var>_dominant` (circular
mean, since averaging degrees is meaningless); `weather_code` becomes
`weather_code_max` (the day's most severe condition). Columns are `latitude`,
`longitude`, `date`, then the expanded variables.

*How to use it:* the Open-Meteo files are the **predictor/feature** side. The
daily files are the convenient form for day-level modelling (join to HKO station
rows on `date`); the hourly files give finer detail when you need sub-daily
signals such as overnight heat or rainfall timing. `weather_code` values are
decoded in `weather_codes.txt`.

**4. `raw_data/_downloadpage.html`**

A saved copy of HKO's "Daily Data Download" web page, kept for reference on the
available stations/data types. It is not read by any script.

### `open-meteo/`

This folder is **not data** - it is the self-hosted Open-Meteo server used to
fetch the `OM_*` files without hitting the public API's rate limit. It contains
only `docker-compose.yaml` (runs the official `ghcr.io/open-meteo/open-meteo`
image) and `README.md` (setup, health checks, troubleshooting).

The ERA5 data itself is **not stored in this repo**: the container downloads it
on demand into the Docker named volume `open-meteo_open-meteo-data`, which
survives restarts and reboots. The getters talk to it at
`http://localhost:8080/v1/archive` and write the results into `raw_data/`. See
`open-meteo/README.md` for how to start, verify, and reset the server.


Provided by class lecture:
HKO Open Data: https://www.hko.gov.hk/en/abouthko/opendata_intro.htm
Temperature/Heat related:
Heat Index/10min, Wet Bulb Globe Temp/10min Sea Temperature, Dew Point Temperature, daily min/mean/max temp, UV index, solar radiation, bright sunshine (hrs), grass temperature
Rainfall/water related:
Evapotranspiration, cloud amount/day, daily total evaporation, rainfall/hour/station, 
Miscellaneous:
Lightning count, Hours of Reduced Visibility, Cyclone track data (position+intensity), mean pressure/day, sunrise/sunset time, tidal heights, wind direction/speed
