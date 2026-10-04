# HKO-evaluator
Evaluate HKO weather forecasts (Task 1) and predict HKO extreme weather labels (Task 3)

## Tasks covered

| Task | Goal |
| --- | --- |
| Task 1 | - Evaluate how good HKO's forecasts are compared to actual observations |
| Task 3 | - Create a model that will predict HKO extreme rain labels |

## Data sources

- **HKO Open Data** - see lecture notes below; fetched by `data_getters/HKO_station_data.py`.
- **HKO Open Data (real-time)** - `data_getters/HKO_current_observations.py`
  (current `rhrread` conditions) and `data_getters/HKO_current_forecasts.py`
  (9-day hourly OCF forecast); one Parquet file per station under
  `raw_data/HKO_current_observations_<time>/` and
  `raw_data/HKO_current_forecasts_<time>/`. Fetched on a schedule by
  `.github/workflows/hko_current.yml`.
- **Open-Meteo (ERA5 reanalysis)** - fetched by `data_getters/OM_data_getter.py`
  (hourly) and `data_getters/OM_daily_data_getter.py` (daily aggregates) from a
  self-hosted Open-Meteo server (unlimited API calls). Start it with
  `docker compose up -d` inside `open-meteo/`; see `open-meteo/README.md`.
  Output is one Parquet file per year: `raw_data/OM_2024.parquet`,
  `raw_data/OM_daily_2024.parquet`, ...
- **HKO Gridded Rainfall Nowcast** - historical snapshots fetched by
  `data_getters/HKO_nowcast_forecasts.py` into the Docker volume
  `hko-nowcast_nowcast-data`; see `hko-nowcast/README.md`.

## Data layout

### `raw_data/`

Everything the getters download, kept in its raw (uncleaned) form. There are
three families of historical Parquet files and two families of real-time
snapshots.

**1. `raw_data/<YEAR>_Stations/<CODE>.parquet` - HKO station observations**

One Parquet file per weather station per year (`2020_Stations/` ... `2025_Stations/`),
written by `data_getters/HKO_station_data.py`. Each file holds **daily** rows for
one station, so `HKO.parquet` is the Hong Kong Observatory Headquarters, `HKA.parquet`
is the airport, `QUB.parquet` is Quarry Bay, and so on (codes and names are listed in
`HKO_standard_codes.csv`).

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

**2. `raw_data/OM_<YEAR>.parquet` - Open-Meteo hourly grid data**

Written by `data_getters/OM_data_getter.py` (currently 2024, 2025). One row per
**(grid point, hour)** over a 0.1-degree grid covering Hong Kong
(22.0-22.8 N, 113.7-114.7 E = 99 points). Columns are `latitude`, `longitude`,
`time`, then ~40 hourly ERA5 variables: temperature, apparent temperature, dew
point, wet-bulb, humidity, pressure, precipitation/rain/showers, cloud cover
(low/mid/high), wind speed/direction/gusts, solar radiation, sunshine duration,
`weather_code`, boundary-layer height, and soil temperature/moisture at several
depths. This is the highest-resolution (hourly) form of the reanalysis data.

**3. `raw_data/OM_daily_<YEAR>.parquet` - Open-Meteo daily grid data**

Written by `data_getters/OM_daily_data_getter.py`; files for 2020-2025 are
present. Same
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

**4. `raw_data/HKO_current_observations_<time>/<CODE>.parquet` - real-time station snapshot**

One Parquet file per station, written by `data_getters/HKO_current_observations.py` from
HKO's `rhrread` feed. The endpoint returns a single JSON payload covering every
station at once, so the script matches HKO's place names against the
`Station Name` column in `HKO_standard_codes.csv` and splits the result out. Each run writes a fresh timestamped
folder (`raw_data/HKO_current_observations_<time>/`), so re-running appends
history instead of overwriting.

| Column | Meaning |
| --- | --- |
| `Code`, `Latitude (N)`, `Longitude (E)` | Station identity (from `HKO_standard_codes.csv`) |
| `Temperature (C)` | Latest temperature reading |
| `Humidity (%)` | Latest relative humidity |
| `Rainfall (mm)` | Rainfall amount for the station (HKO's `max` field); blank when it reports none |
| `Wind Direction`, `Wind Speed (km/h)`, `Wind Gust (km/h)` | Blank when the feed omits wind for that station |
| `Recorded At` | Feed timestamp, ISO 8601 with the Hong Kong offset (`+08:00`) |

*How to use it:* the closest thing to "live" HKO data - useful for checking the
conditions behind a Task 3 label, or as a sanity check against today's forecast.
Because each file is overwritten on every run, archive the Parquet files (or append them
to your own table) if you want an actual time series. Stations with no
observation at all are skipped, so not every code in the CSV has a file.

**5. `raw_data/HKO_current_forecasts_<time>/<CODE>.parquet` - current 9-day hourly forecast**

Written by `data_getters/HKO_current_forecasts.py`, again one Parquet file per station.
These are the HKO/OCF forecasts that **Task 1 scores**, so they are the input to
the evaluation rather than a feature. Only stations that actually publish an OCF
forecast get a file; the rest 404 and are skipped.

One row per **forecast hour** (~230 rows, covering about nine days):

| Column | Meaning |
| --- | --- |
| `Code`, `Latitude (N)`, `Longitude (E)` | Station identity (from `HKO_standard_codes.csv`) |
| `Forecast Hour` | Forecast valid time as a `YYYYMMDDHH` stamp |
| `Temperature (C)` | Forecast temperature |
| `Relative Humidity (%)` | Forecast relative humidity |
| `Wind Direction (deg)` | Forecast wind direction in degrees |
| `Wind Speed (km/h)` | Forecast wind speed |
| `Weather Code` | HKO icon code; blank for hours with no code |
| `Model Time` | The model run the rows came from |
| `Last Modified` | When HKO last regenerated the file |

*How to use it:* parse `Forecast Hour` with
`pd.to_datetime(..., format="%Y%m%d%H")` and join it against the observed
history to measure forecast error - that comparison is Task 1. Each run writes a
fresh timestamped folder (`raw_data/HKO_current_forecasts_<time>/`), so the
history accumulates across runs. The trailing row is often partial (a weather
code and nothing else) and is kept with blanks rather than dropped.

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
