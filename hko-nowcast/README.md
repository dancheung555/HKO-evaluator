# HKO Nowcast Docker storage

Nowcast Parquet files are stored in the Docker volume `hko-nowcast_nowcast-data`
(mounted at `/data` in the container), not under `raw_data/` on the host.

## Download

From the repo root. The script rebuilds the image if needed, then re-runs
itself inside the container:

```bash
python data_getters/HKO_nowcast_forecasts.py --start 20230101 --end 20230107
```

Full archive range (the script defaults):

```bash
python data_getters/HKO_nowcast_forecasts.py
```

Already-downloaded timestamps are skipped, so an interrupted run can be
repeated safely.

Write to `raw_data/HKO_nowcast` on the host instead:

```bash
python data_getters/HKO_nowcast_forecasts.py --local --start 20230101 --end 20230107
```

## Inspect or wipe

```bash
cd hko-nowcast
docker compose run --rm -T --entrypoint ls nowcast /data
docker system df -v
docker compose down -v    # deletes every Parquet file in the volume
```

The compose file and Dockerfile are what get pushed to GitHub. The volume
itself stays on this machine; a clone can rebuild the image and re-download
from the DATA.GOV.HK archive.

## On-demand access and daily aggregation

You usually do not need the raw backfill at all:

- **Fetch a specific interval** (no Docker, works for anyone):

  ```bash
  python data_getters/nowcast_api.py --start 20240420-1400 --end 20240420-1500 --out rain.parquet
  ```

  Or from code:

  ```python
  from data_getters.nowcast_api import fetch_nowcast
  df = fetch_nowcast("20240420-1400", "20240420-1500")
  ```

- **Summarise the archive to daily per-cell statistics** (N, avg, median, max,
  min per day per grid cell) without storing raw snapshots:

  ```bash
  python data_getters/HKO_nowcast_aggregate.py --start 20250401 --end 20250430
  ```

  Output: `HKO_nowcast_daily/YYYYMMDD.parquet` plus a combined
  `HKO_nowcast_daily.parquet`. Re-running skips days that are already
  aggregated.

Note: raw snapshots stay local (Docker volume / `raw_data/`), but the daily
aggregates are published to the public HF dataset
`NotASI/HKO-EVALUATOR-DATA` - upload them with
`python data_getters/hf_storage.py upload HKO_nowcast_daily` (and the combined
`HKO_nowcast_daily.parquet`). See the main `README.md` for access.
