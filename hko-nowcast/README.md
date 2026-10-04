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
