# Self-hosted Open-Meteo API

Runs the official [`ghcr.io/open-meteo/open-meteo`](https://github.com/open-meteo/open-meteo)
Docker image, which serves the same API as open-meteo.com from your own machine.
Because it is your own server, there are **no call limits** (the public API caps
free use at ~10,000 requests/day).

## Quick start

```bash
cd open-meteo
docker compose up -d          # first run pulls the image (~1-2 GB)
docker compose logs -f open-meteo   # wait for "Server listening on port 8080"
```

Test it:

```bash
curl "http://localhost:8080/v1/archive?latitude=22.3&longitude=114.2&start_date=2024-01-01&end_date=2024-01-02&hourly=temperature_2m"
```

## How data storage works

- The container keeps all downloaded weather data in the Docker named volume
  `open-meteo_open-meteo-data` (mounted at `/app/data`).
- Data files are **downloaded on demand** from Open-Meteo's S3 bucket
  (`REMOTE_DATA_DIRECTORY`). The first request for a new region/year triggers a
  download and can take several minutes; repeat requests are fast because the
  files are cached in the volume.
- The volume survives restarts and reboots. Check its size with:

  ```bash
  docker system df -v | grep open-meteo
  ```

- To wipe the cache and start fresh: `docker compose down -v` (then `up -d`).

## Using it from the data getters

`data_getters/OM_data_getter.py` already points at
`http://localhost:8080/v1/archive` by default and writes one Parquet file per
year (`OM_data/OM_2024.parquet`, `OM_data/OM_2025.parquet`, ...).

```bash
python data_getters/OM_data_getter.py
```

The server is only needed to **generate** the files. The results are published
to the public HF dataset `NotASI/HKO-EVALUATOR-DATA`, so other machines can
read them without running a server:

```bash
python data_getters/hf_storage.py upload OM_data
python data_getters/hf_storage.py upload OM_daily_data
```

See the main `README.md` for how to authenticate and download.

To temporarily fall back to the public (rate-limited) API:

```bash
set OM_API_URL=https://archive-api.open-meteo.com/v1/archive   # Windows cmd
python data_getters/OM_data_getter.py
```

## If the server gets disrupted

The container has `restart: always`, so it restarts itself whenever the Docker
daemon is running. Most disruptions fix themselves - just make sure Docker
Desktop is running (whale icon in the system tray), then give it a minute.

If it is still not up:

```bash
cd open-meteo
docker compose up -d          # starts the container (creates it if missing)
# or, if the container exists but is stopped:
docker compose start
```

Verify it is healthy:

```bash
docker ps --filter name=open-meteo          # STATUS should say "Up ..."
docker logs --tail 20 open-meteo            # should end with "Server started"
curl "http://localhost:8080/v1/archive?latitude=22.3&longitude=114.2&start_date=2024-06-01&end_date=2024-06-01&hourly=temperature_2m"
```

A 200 response with hourly values means it is working. Downloaded ERA5 data
lives in the `open-meteo_open-meteo-data` volume and survives crashes,
restarts and reboots - only `docker compose down -v` deletes it.

If a data getter was running during the outage, check the end of its console
output for `WARNING: N location(s) failed` - those grid points are missing
from that year's Parquet file and the year needs to be re-run.

## Notes

- The first full run downloads ERA5 files for the Hong Kong grid into the
  volume (expect a few GB of disk for multiple years of soil/pressure
  variables).
- The archive (ERA5) data lags real time by ~5 days; the getter clamps the end
  date for the current year accordingly.
- Stop the server with `docker compose down` (keeps data); `down -v` deletes data.
