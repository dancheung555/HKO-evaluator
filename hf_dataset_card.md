---
pretty_name: HKO Evaluator Data
tags:
  - weather
  - hong-kong
  - time-series
  - parquet
---

# HKO Evaluator Data

Raw (uncleaned) data for the HKO-evaluator project: evaluating Hong Kong
Observatory forecasts (Task 1) and predicting HKO extreme-rain labels (Task 3).

This repo is the single home for the project's getter output; the GitHub repo
holds only code and config.

## Layout

| Path | Granularity |
| --- | --- |
| `HKO_Stations_Data/<YEAR>_Stations/<CODE>.parquet` | Daily per station, 2020-2025 (ground truth / labels) |
| `HKO_currents/HKO_current_observations_<time>/<CODE>.parquet` | Snapshot per station, appended each run |
| `HKO_currents/HKO_current_forecasts_<time>/<CODE>.parquet` | 9-day hourly forecast per station, appended each run |
| `HKO_nowcast_daily/YYYYMMDD.parquet` | Daily per grid cell nowcast rainfall stats |
| `HKO_nowcast_daily.parquet` | All nowcast days concatenated |
| `OM_data/OM_<year>.parquet` | Hourly Open-Meteo (ERA5) grid, 2020-2025 |
| `OM_daily_data/OM_daily_<year>.parquet` | Daily Open-Meteo (ERA5) grid, 2020-2025 |

All files are Parquet. See the code repo's `README.md` for column meanings and
how to fetch a subset with `data_getters/hf_storage.py`.

## Access

The dataset is public - no token needed:

```python
from data_getters.hf_storage import fetch_file, snapshot

df = pd.read_parquet(fetch_file("OM_data/OM_2024.parquet"))
snapshot("data")
```

Or from the shell:

```bash
hf download NotASI/HKO-EVALUATOR-DATA --repo-type dataset --local-dir data
```
