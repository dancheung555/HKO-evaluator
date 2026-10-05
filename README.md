# HKO-evaluator

Evaluate HKO weather forecasts (Task 1) and predict HKO extreme weather labels
(Task 3).

| Task | Goal |
| --- | --- |
| Task 1 | Evaluate how good HKO's forecasts are compared to actual observations |
| Task 3 | Create a model that will predict HKO extreme rain labels |

## Data overview

Everything the getters download is kept in raw (uncleaned) form, split across
top-level folders by source:

| Data | Location | Granularity | Used for |
| --- | --- | --- | --- |
| HKO station observations | `HKO_Stations_Data/<YEAR>_Stations/<CODE>.parquet` | daily per station, 2020-2025 | ground truth / labels |
| Open-Meteo hourly grid | `OM_data/OM_<year>.parquet` | hourly per grid point | features (sub-daily) |
| Open-Meteo daily grid | `OM_daily_data/OM_daily_<year>.parquet` | daily per grid point | features (daily) |
| HKO current observations | `HKO_currents/HKO_current_observations_<time>/<CODE>.parquet` | snapshot per station | "live" conditions |
| HKO current forecasts | `HKO_currents/HKO_current_forecasts_<time>/<CODE>.parquet` | hourly per station, ~9 days | scored vs observations (Task 1) |
| Nowcast (aggregated) | `HKO_nowcast_daily/YYYYMMDD.parquet` | daily per grid cell | rainfall stats |

## Which getter fetches what

Start the Open-Meteo server first: `docker compose up -d` inside `open-meteo/`.

- `data_getters/OM_data_getter.py` -> hourly Open-Meteo grid (2020, 2024-2025
  fetched) -> `OM_data/OM_<year>.parquet`
- `data_getters/OM_daily_data_getter.py` -> daily Open-Meteo grid (2020-2025)
  -> `OM_daily_data/OM_daily_<year>.parquet`
- `data_getters/HKO_stations_data.py` -> HKO station history (2020-2025) ->
  `HKO_Stations_Data/<YEAR>_Stations/<CODE>.parquet`
- `data_getters/HKO_current_observations.py` -> latest per-station
  observations -> `HKO_currents/HKO_current_observations_<time>/` (hourly via
  cron)
- `data_getters/HKO_current_forecasts.py` -> 9-day hourly forecasts ->
  `HKO_currents/HKO_current_forecasts_<time>/` (hourly via cron)
- `data_getters/HKO_nowcast_aggregate.py` -> daily nowcast statistics ->
  `HKO_nowcast_daily/YYYYMMDD.parquet` (plus a combined
  `HKO_nowcast_daily.parquet`)
- `data_getters/nowcast_api.py` -> raw nowcast snapshots for an interval ->
  returns a DataFrame (or `--out file.parquet`)

## Datasets

### 1. Open-Meteo (ERA5 reanalysis) - historical weather grid

Historical weather over Hong Kong on a **0.1-degree grid** (22.0-22.8 N x
113.7-114.7 E = 99 points) at **hourly** resolution, 2020-2025, with ~40
variables (temperature, humidity, pressure, precipitation, clouds, wind,
solar, soil):

- `OM_data/OM_<year>.parquet` - one row per (grid point, hour). Columns:
  `latitude`, `longitude`, `time`, `weather_code`, then the ~40 hourly ERA5
  variables. The finest temporal resolution in the project.
- `OM_daily_data/OM_daily_<year>.parquet` - one row per (grid point, day);
  each day's 24 hours are collapsed. Numeric variables become
  `<var>_max`, `<var>_min`, `<var>_mean`, `<var>_median`; wind directions
  become `<var>_dominant` (circular mean); `weather_code` becomes
  `weather_code_max` (the most severe hour). *Use:* the convenient feature
  table for daily models - join to station rows on `date`.

Served by the self-hosted Open-Meteo instance in `open-meteo/` (`docker
compose up -d` to start, no rate limits). Outputs stay local and regenerable;
only the fetching code and server config are in the repo. `weather_code`
values are decoded in `weather_codes.txt`.

### 2. HKO weather station data

One Parquet file per station per year (2020-2025), fetched by
`data_getters/HKO_stations_data.py` into
`HKO_Stations_Data/<YEAR>_Stations/<CODE>.parquet`: daily rows, up to 18
variable types across 61 stations. Columns are only created when the API
serves that data type, so widths vary (tide-gauge stations such as `QUB` also
carry hourly tide and high/low-tide columns):

| Column | Meaning |
| --- | --- |
| `Station_Code` | HKO station code (e.g. `HKO`) |
| `Latitude`, `Longitude` | Station coordinates, decimal degrees |
| `Date` | `YYYY-MM-DD` |
| ... | One column per data type the API returned |

*Use:* the ground truth - labels for Task 3, and the observations that Task 1
scores forecasts against.

Two real-time feeds are collected hourly by the cron in
`.github/workflows/hko_current.yml` and stored in `HKO_currents/`:

- **Current observations** (`rhrread`): latest temperature / humidity /
  rainfall / wind per station, one row per station, written to
  `HKO_currents/HKO_current_observations_<time>/<CODE>.parquet`. Each run
  writes a fresh timestamped folder, so re-running appends history instead of
  overwriting. *Use:* the closest thing to "live" HKO data, e.g. checking the
  conditions behind a Task 3 label.

  | Column | Meaning |
  | --- | --- |
  | `Code`, `Latitude (N)`, `Longitude (E)` | Station identity (from `HKO_standard_codes.csv`) |
  | `Temperature (C)`, `Humidity (%)` | Latest readings |
  | `Rainfall (mm)` | Rainfall amount (HKO's `max` field); blank if none reported |
  | `Wind Direction`, `Wind Speed (km/h)`, `Wind Gust (km/h)` | Blank when the feed omits wind |
  | `Recorded At` | Feed timestamp, ISO 8601 (`+08:00`) |

- **Current forecasts** (OCF, 9-day hourly): one row per forecast hour (~230
  rows = about nine days) per station, written to
  `HKO_currents/HKO_current_forecasts_<time>/<CODE>.parquet`. These HKO/OCF
  forecasts are what Task 1 scores against the observations.

  | Column | Meaning |
  | --- | --- |
  | `Code`, `Latitude (N)`, `Longitude (E)` | Station identity (from `HKO_standard_codes.csv`) |
  | `Forecast Hour` | Valid time, `YYYYMMDDHH` stamp |
  | `Temperature (C)`, `Relative Humidity (%)` | Forecast values |
  | `Wind Direction (deg)`, `Wind Speed (km/h)` | Forecast wind |
  | `Weather Code` | HKO icon code; blank when absent |
  | `Model Time` | Model run the rows came from |
  | `Last Modified` | When HKO regenerated the file |

  *Use:* parse `Forecast Hour` with `pd.to_datetime(..., format="%Y%m%d%H")`
  and join against observations to measure forecast error (Task 1).

Stations reporting nothing (observations) or without an OCF forecast
(forecasts) are skipped.

### 3. HK Gov Gridded Rainfall Nowcast

Short-range rainfall forecast: **half-hourly accumulated rainfall for the next
2 hours**, updated every ~6 minutes while rain is active. DATA.GOV.HK's
Historical Archive keeps every version.

- **Aggregated daily data** - `HKO_nowcast_daily/YYYYMMDD.parquet`: one row
  per (day, grid cell) on the native 121 x 121 grid (~0.018 degrees, about 2
  km), with `Date` (Hong Kong time), `N`, `Avg`, `Median`, `Max` and `Min
  Rainfall (mm)`. Built by `data_getters/HKO_nowcast_aggregate.py`, which also
  rebuilds the combined `HKO_nowcast_daily.parquet`.
- **High-resolution data** (raw snapshots for any interval):

  ```python
  from data_getters.nowcast_api import fetch_nowcast
  df = fetch_nowcast("20240420-1400", "20240420-1500")
  ```

  or from the shell:

  ```bash
  python data_getters/nowcast_api.py --start 20240420-1400 --end 20240420-1500 --out rain.parquet
  ```

## What is and isn't in the repo

**Tracked in the repo:** `HKO_Stations_Data/`, `HKO_currents/`,
`HKO_nowcast_daily/` - everything in the overview table except the Open-Meteo
grids.

**Not on GitHub** (large and regenerable - the repo stores the fetching code
instead of the bytes):

- `OM_data/` and `OM_daily_data/` - the Open-Meteo grids. You re-fetch them
  from the self-hosted server in minutes.
- Raw nowcast snapshots - ~150k files (~5 GB) of ~6-minute snapshots, kept in
  the `hko-nowcast` Docker volume (or `raw_data/HKO_nowcast/` with
  `--local`). Pull only the interval you need with `fetch_nowcast()`.
- `HKO_nowcast_daily.parquet` - the combined nowcast file, rebuilt by
  `data_getters/HKO_nowcast_aggregate.py` from `HKO_nowcast_daily/` on every
  run.
- The Open-Meteo server cache (Docker volume `open-meteo_open-meteo-data`) -
  raw ERA5 source files the server downloads on demand (~10+ GB). It lives on
  whichever machine runs the server.

## open-meteo/ - the self-hosted server

Not data, but the self-hosted Open-Meteo server used to fetch the `OM_*` files
without hitting the public API's rate limit. It contains only
`docker-compose.yaml` (runs the official `ghcr.io/open-meteo/open-meteo`
image) and `README.md`. The getters talk to
`http://localhost:8080/v1/archive` and write the results into `OM_data/` and
`OM_daily_data/`. See `open-meteo/README.md` for how to start, verify, and
reset the server.

## HKO Open Data reference

From the class lecture - further HKO datasets available at
<https://www.hko.gov.hk/en/abouthko/opendata_intro.htm>:

- **Temperature / heat**: heat index (10-min), wet bulb globe temp (10-min),
  sea temperature, dew point temperature, daily min/mean/max temp, UV index,
  solar radiation, bright sunshine (hrs), grass temperature
- **Rainfall / water**: evapotranspiration, cloud amount/day, daily total
  evaporation, rainfall/hour/station
- **Miscellaneous**: lightning count, hours of reduced visibility, cyclone
  track data (position + intensity), mean pressure/day, sunrise/sunset time,
  tidal heights, wind direction/speed
