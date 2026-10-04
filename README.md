# HKO-evaluator
Evaluate HKO weather forecasts (Task 1) and predict HKO extreme weather labels (Task 3)

## Tasks covered

| Task | Goal |
| --- | --- |
| Task 1 | - Evaluate how good HKO's forecasts are compared to actual observations |
| Task 3 | - Create a model that will predict HKO extreme rain labels |

## Data not in the repo

These files are deliberately **not on GitHub** - they are large and
regenerable, so the repo stores the fetching code instead of the bytes:

- `raw_data/OM_<year>.parquet` (e.g. `OM_2025.parquet`) - Open-Meteo hourly
  grid data. You re-fetch it from the self-hosted server in minutes, and
  committing it would bloat git history every time it is rebuilt.
- `raw_data/OM_daily_<year>.parquet` - Open-Meteo daily grid data. Same
  reason.
- Raw nowcast snapshots (the `hko-nowcast` Docker volume /
  `raw_data/HKO_nowcast/`) - ~150k files (~5 GB) of ~6-minute snapshots.
  Never stored wholesale; pull only the interval you need with
  `fetch_nowcast()`, or use the tracked `raw_data/HKO_nowcast_daily.parquet`
  aggregates instead.
- The Open-Meteo server cache (Docker volume `open-meteo_open-meteo-data`) -
  raw ERA5 source files the server downloads on demand (~10+ GB). It lives on
  whichever machine runs the server; GitHub never sees it.

Everything else under `raw_data/` (station history, cron snapshots, nowcast
aggregates) **is** tracked in the repo.

## Which getter fetches what

Start the Open-Meteo server first: `docker compose up -d` inside `open-meteo/`.

- `data_getters/OM_data_getter.py` -> hourly Open-Meteo grid (2024-2025) ->
  `raw_data/OM_<year>.parquet`
- `data_getters/OM_daily_data_getter.py` -> daily Open-Meteo grid (2020-2025)
  -> `raw_data/OM_daily_<year>.parquet`
- `data_getters/HKO_station_data.py` -> HKO station history (2020-2025) ->
  `raw_data/<YEAR>_Stations/<CODE>.parquet` (already in the repo)
- `data_getters/HKO_current_observations.py` -> latest per-station
  observations -> `raw_data/HKO_current_observations_<time>/` (runs hourly
  via cron)
- `data_getters/HKO_current_forecasts.py` -> 9-day hourly forecasts ->
  `raw_data/HKO_current_forecasts_<time>/` (runs hourly via cron)
- `data_getters/HKO_nowcast_aggregate.py` -> daily nowcast statistics ->
  `raw_data/HKO_nowcast_daily.parquet` (plus per-day files)
- `data_getters/nowcast_api.py` -> raw nowcast snapshots for an interval ->
  returns a DataFrame (or `--out file.parquet`)

## Datasets

### 1. Open-Meteo (ERA5 reanalysis) - historical weather grid

Historical weather archive over Hong Kong with **0.1° geographical resolution**
(22.0-22.8 N x 113.7-114.7 E = 99 grid points) and **hourly temporal
resolution**, 2020-2025, with ~40 variables (temperature, humidity, pressure,
precipitation, clouds, wind, solar and soil). Two outputs:

- `raw_data/OM_<year>.parquet` - hourly rows (2024-2025 fetched), via
  `data_getters/OM_data_getter.py`
- `raw_data/OM_daily_<year>.parquet` - daily aggregate, one row per (grid
  point, day) with max/min/mean/median per variable (2020-2025 fetched), via
  `data_getters/OM_daily_data_getter.py`

Served by the self-hosted Open-Meteo instance in `open-meteo/` (`docker
compose up -d` to start, no rate limits). Outputs stay local and regenerable;
only the fetching code and server config are in the repo.

### 2. HKO weather station data

Stores up to **18 variable types** across **61 weather stations** for years
**2020 to 2025** - one Parquet file per station per year
(`raw_data/<YEAR>_Stations/<CODE>.parquet`), fetched by
`data_getters/HKO_station_data.py`. Each file holds daily rows; columns are
only created when the API serves data for that station (temperature, humidity,
rainfall, wind, cloud, solar, plus tidal heights for tide-gauge stations).

Plus two real-time feeds, collected hourly by the cron in
`.github/workflows/hko_current.yml`:

- **Current observations** (`rhrread`): latest temperature / humidity /
  rainfall / wind per station.
- **Current forecasts** (OCF, 9-day hourly): one row per station per forecast
  hour.

### 3. HK Gov Gridded Rainfall Nowcast

Short-range rainfall forecast over Hong Kong: **half-hourly accumulated
rainfall for the next 2 hours**, updated every ~6 minutes while rain is
active. DATA.GOV.HK's Historical Archive keeps every version.

- **Aggregated daily data**: `raw_data/HKO_nowcast_daily.parquet` - one row
  per (day, grid cell) on the native **121 x 121 grid (~0.018°, about 2 km)**,
  with `N`, `Avg`, `Median`, `Max` and `Min Rainfall (mm)`. Built by
  `data_getters/HKO_nowcast_aggregate.py`.
- **High-resolution data** (raw snapshots for any interval):

  ```python
  from data_getters.nowcast_api import fetch_nowcast
  df = fetch_nowcast("20240420-1400", "20240420-1500")
  ```

  or from the shell:

  ```bash
  python data_getters/nowcast_api.py --start 20240420-1400 --end 20240420-1500 --out rain.parquet
  ```

## Data layout

### `raw_data/`

Everything the getters download is stored under `raw_data/`, kept in raw
(uncleaned) form. At a glance:

| Data | File(s) | Granularity | Used for |
| --- | --- | --- | --- |
| HKO station observations | `raw_data/<YEAR>_Stations/<CODE>.parquet` | daily per station, 2020-2025 | ground truth / labels |
| Open-Meteo hourly grid | `raw_data/OM_<year>.parquet` | hourly per grid point | features (sub-daily) |
| Open-Meteo daily grid | `raw_data/OM_daily_<year>.parquet` | daily per grid point | features (daily) |
| HKO current observations | `raw_data/HKO_current_observations_<time>/<CODE>.parquet` | snapshot per station | "live" conditions |
| HKO current forecasts | `raw_data/HKO_current_forecasts_<time>/<CODE>.parquet` | hourly per station, ~9 days | scored vs observations (Task 1) |
| Nowcast (aggregated) | `raw_data/HKO_nowcast_daily.parquet` | daily per grid cell | rainfall stats |

Details for each file are below.

**1. `raw_data/<YEAR>_Stations/<CODE>.parquet` - HKO station observations**

**One file per station per year (2020-2025), one row per day**, fetched by
`data_getters/HKO_station_data.py`. The first three columns are the station
identity; further columns exist only when the API serves that data type for
the station, so widths vary (tide-gauge stations such as `QUB` also carry
hourly tide and high/low-tide columns).

| Column | Meaning |
| --- | --- |
| `Station_Code` | HKO station code (e.g. `HKO`) |
| `Latitude`, `Longitude` | Station coordinates, decimal degrees |
| `Date` | `YYYY-MM-DD` |
| ... | One column per data type the API returned |

*Use:* the ground truth - labels for Task 3, and the observations forecasts
are scored against for Task 1.

**2. `raw_data/OM_<year>.parquet` - Open-Meteo hourly grid data**

**One row per (grid point, hour)** on the 0.1-degree Hong Kong grid (99
points), fetched by `data_getters/OM_data_getter.py` (2024-2025). Columns:
`latitude`, `longitude`, `time`, `weather_code`, plus ~40 hourly ERA5
variables (temperature, humidity, pressure, precipitation, clouds, wind,
solar, soil). The finest temporal resolution in the project.

**3. `raw_data/OM_daily_<YEAR>.parquet` - Open-Meteo daily grid data**

Same grid, **one row per (grid point, day)**, fetched by
`data_getters/OM_daily_data_getter.py` (2020-2025). Each day's 24 hours are
collapsed: numeric variables become `<var>_max`, `<var>_min`, `<var>_mean`,
`<var>_median`; wind directions become `<var>_dominant` (circular mean);
`weather_code` becomes `weather_code_max` (the most severe hour). Columns:
`latitude`, `longitude`, `date`, then the expanded variables.

*Use:* the convenient feature table for daily models - join to station rows
on `date`. `weather_code` values are decoded in `weather_codes.txt`.

**4. `raw_data/HKO_current_observations_<time>/<CODE>.parquet` - live station snapshot**

**Latest readings, one row per station**, fetched by
`data_getters/HKO_current_observations.py` from HKO's `rhrread` feed. Each run
writes a fresh timestamped folder, so re-running appends history instead of
overwriting.

| Column | Meaning |
| --- | --- |
| `Code`, `Latitude (N)`, `Longitude (E)` | Station identity (from `HKO_standard_codes.csv`) |
| `Temperature (C)`, `Humidity (%)` | Latest readings |
| `Rainfall (mm)` | Rainfall amount (HKO's `max` field); blank if none reported |
| `Wind Direction`, `Wind Speed (km/h)`, `Wind Gust (km/h)` | Blank when the feed omits wind |
| `Recorded At` | Feed timestamp, ISO 8601 (`+08:00`) |

*Use:* the closest thing to "live" HKO data - e.g. checking the conditions
behind a Task 3 label. Stations reporting nothing are skipped.

**5. `raw_data/HKO_current_forecasts_<time>/<CODE>.parquet` - current 9-day hourly forecast**

**One row per forecast hour (~230 rows = about nine days) per station**,
fetched by `data_getters/HKO_current_forecasts.py`. These HKO/OCF forecasts
are what Task 1 scores against the observations; stations without an OCF
forecast are skipped.

| Column | Meaning |
| --- | --- |
| `Code`, `Latitude (N)`, `Longitude (E)` | Station identity (from `HKO_standard_codes.csv`) |
| `Forecast Hour` | Valid time, `YYYYMMDDHH` stamp |
| `Temperature (C)`, `Relative Humidity (%)` | Forecast values |
| `Wind Direction (deg)`, `Wind Speed (km/h)` | Forecast wind |
| `Weather Code` | HKO icon code; blank when absent |
| `Model Time` | Model run the rows came from |
| `Last Modified` | When HKO regenerated the file |

*Use:* parse `Forecast Hour` with `pd.to_datetime(..., format="%Y%m%d%H")` and
join against observations to measure forecast error (Task 1). The trailing row
is often partial (weather code only) and is kept with blanks.

**6. `raw_data/HKO_nowcast_daily.parquet` - aggregated nowcast statistics**

**One row per (day, grid cell)** on the 121 x 121 grid; each cell holds `N`,
`Avg Rainfall (mm)`, `Median Rainfall (mm)`, `Max Rainfall (mm)`, `Min
Rainfall (mm)` and `Date` (`YYYY-MM-DD`, Hong Kong time). Built by
`data_getters/HKO_nowcast_aggregate.py`; raw snapshots are pulled on demand
with `data_getters/nowcast_api.py`.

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
