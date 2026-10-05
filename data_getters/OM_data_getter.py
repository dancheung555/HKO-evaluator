"""Fetch full years of Open-Meteo historical (ERA5) data for the HK grid.

Pulls from a self-hosted Open-Meteo API (see open-meteo/README.md) so there
are no call limits. Each year is saved to OM_data/OM_<year>.parquet.

To use the public API instead (rate limited, ~10k calls/day):
    set OM_API_URL=https://archive-api.open-meteo.com/v1/archive
"""

from __future__ import annotations

import datetime as dt
import os
import time
from pathlib import Path

import numpy as np
import pandas as pd
import requests

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
# One Parquet file per year: OM_data/OM_<year>.parquet
YEARS = [2020, 2021, 2022, 2023, 2024, 2025]

# Self-hosted Open-Meteo server (docker compose up -d inside open-meteo/).
API_URL = os.environ.get("OM_API_URL", "http://localhost:8080/v1/archive")

# First request for a new region/year makes the server download ERA5 files,
# which can take several minutes - hence the generous timeout.
REQUEST_TIMEOUT = 600  # seconds
MAX_ATTEMPTS = 3
RETRY_PAUSE = 10  # seconds, doubled after each failed attempt

# ERA5 archive lags real time by ~5 days; clamp requests for the current year.
LAST_ERA5_DAY = dt.date.today() - dt.timedelta(days=6)

# Project root (parent of data_getters/) and output path
ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "OM_data"

# Grid over Hong Kong, increment by 0.1 degrees
INCREMENT = 0.1
MIN_LAT = 22.00
MAX_LAT = 22.80
MIN_LON = 113.70
MAX_LON = 114.70

locations = [
    (round(lat, 1), round(lon, 1))
    for lat in np.arange(MIN_LAT, MAX_LAT + INCREMENT, INCREMENT)
    for lon in np.arange(MIN_LON, MAX_LON + INCREMENT, INCREMENT)
]

# Parameters (Mapped to ERA5 Historical strings)
hourly_vars = [
    # Temperature
    "temperature_2m",
    "apparent_temperature",
    "dew_point_2m",
    "wet_bulb_temperature_2m",
    # Moisture, Pressure, Visibility
    "relative_humidity_2m",
    "surface_pressure",
    "pressure_msl",
    "vapor_pressure_deficit",
    # Precipitation + Clouds
    "precipitation",
    "rain",
    "showers",
    "cloud_cover",
    "cloud_cover_low",
    "cloud_cover_mid",
    "cloud_cover_high",
    # Wind
    "wind_speed_10m",
    "wind_direction_10m",
    "wind_speed_100m",
    "wind_direction_100m",
    "wind_gusts_10m",
    # Solar
    "shortwave_radiation",
    "direct_radiation",
    "diffuse_radiation",
    "direct_normal_irradiance",
    "global_tilted_irradiance",
    "sunshine_duration",
    # Atmosphere & Soil
    "is_day",
    "weather_code",
    "boundary_layer_height",
    "soil_temperature_0_to_7cm",
    "soil_temperature_7_to_28cm",
    "soil_temperature_28_to_100cm",
    "soil_temperature_100_to_255cm",
    "soil_moisture_0_to_7cm",
    "soil_moisture_7_to_28cm",
    "soil_moisture_28_to_100cm",
    "soil_moisture_100_to_255cm",
]


def year_end_date(year: int) -> str:
    """Last day to request for a given year (clamped to ERA5 availability)."""
    end = dt.date(year, 12, 31)
    return min(end, LAST_ERA5_DAY).isoformat()


def fetch_location_year(lat: float, lon: float, year: int) -> pd.DataFrame | None:
    """Fetch one location-year of hourly data, or None if it cannot be fetched."""
    params = {
        "latitude": lat,
        "longitude": lon,
        "start_date": f"{year}-01-01",
        "end_date": year_end_date(year),
        "hourly": ",".join(hourly_vars),
        "timezone": "Asia/Hong_Kong",
    }

    last_error = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            response = requests.get(API_URL, params=params, timeout=REQUEST_TIMEOUT)
            response.raise_for_status()
            data = response.json()
        except (requests.RequestException, ValueError) as exc:
            last_error = exc
            print(f"  Attempt {attempt}/{MAX_ATTEMPTS} failed for {lat}, {lon}: {exc}")
            time.sleep(RETRY_PAUSE * attempt)
            continue

        # Catch any bad requests (like typos in parameter names)
        if data.get("error"):
            print(f"  API error for ({lat}, {lon}): {data.get('reason')}")
            return None

        return pd.DataFrame(data["hourly"])

    print(f"  Giving up on ({lat}, {lon}) after {MAX_ATTEMPTS} attempts: {last_error}")
    return None


def fetch_year(year: int) -> Path | None:
    """Fetch every grid location for one year and save OM_data/OM_<year>.parquet."""
    print(f"\n=== Fetching {year} ({len(locations)} locations) from {API_URL} ===")
    frames: list[pd.DataFrame] = []
    failed: list[tuple[float, float]] = []

    for i, (lat, lon) in enumerate(locations, start=1):
        print(f"[{i:>3}/{len(locations)}] {lat}, {lon} ...", flush=True)
        df = fetch_location_year(lat, lon, year)
        if df is None:
            failed.append((lat, lon))
            continue
        df.insert(0, "latitude", lat)
        df.insert(1, "longitude", lon)
        frames.append(df)

    if not frames:
        print(f"No data fetched for {year}; skipping.")
        return None

    final_df = pd.concat(frames, ignore_index=True)

    RAW_DIR.mkdir(parents=True, exist_ok=True)
    output_file = RAW_DIR / f"OM_{year}.parquet"
    final_df.to_parquet(output_file, index=False)

    n_locations = len(final_df[["latitude", "longitude"]].drop_duplicates())
    n_hours = final_df["time"].nunique()
    print(f"\n=== {year} Fetch Complete ===")
    print(f"Total Rows: {len(final_df)} ({n_hours} hours x {n_locations} locations)")
    print(f"Saved to '{output_file}'")

    if failed:
        print(f"WARNING: {len(failed)} location(s) failed for {year}: {failed}")

    return output_file


def main() -> None:
    for year in YEARS:
        fetch_year(year)


if __name__ == "__main__":
    main()
