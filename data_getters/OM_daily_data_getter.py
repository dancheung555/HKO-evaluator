"""Fetch full years of Open-Meteo historical (ERA5) data for the HK grid,
aggregated to one row per day.

Pulls hourly data from a self-hosted Open-Meteo API (see open-meteo/README.md)
so there are no call limits, then collapses each day's 24 hourly values:

- Numeric variables -> <var>_max, <var>_min, <var>_mean, <var>_median
- Wind directions   -> <var>_dominant (circular mean; an arithmetic mean of
                       directions is meaningless, e.g. 350 and 10 -> 180)
- weather_code      -> weather_code_max, the most severe condition observed
                       that day (any rain/thunderstorm hour shows up in it)
- is_day            -> numeric stats; the daily mean is the fraction of the
                       day with daylight

Each year is saved to OM_daily_data/OM_daily_<year>.parquet.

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
# One Parquet file per year: OM_daily_data/OM_daily_<year>.parquet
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
RAW_DIR = ROOT / "OM_daily_data"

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

# Parameters (Mapped to ERA5 Historical strings) - fetched hourly, then
# aggregated to daily rows by aggregate_daily().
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

# Wind directions are circular (0-360 degrees): an arithmetic mean/median is
# meaningless (350 and 10 average to 180), so only the dominant direction -
# the circular mean - is recorded per day.
DIRECTION_VARS = ("wind_direction_10m", "wind_direction_100m")

# Categorical variables. weather_code is recorded as the day's most severe
# code (WMO codes roughly order by severity, so any rain/storm hour shows up
# in the max). is_day stays numeric on purpose: its daily mean is the fraction
# of the day with daylight, while an "occurred" flag would be true every day.
CATEGORICAL_VARS = {"weather_code"}

NUMERIC_STATS = ("max", "min", "mean", "median")


def year_end_date(year: int) -> str:
    """Last day to request for a given year (clamped to ERA5 availability)."""
    end = dt.date(year, 12, 31)
    return min(end, LAST_ERA5_DAY).isoformat()


def aggregate_daily(hourly_df: pd.DataFrame) -> pd.DataFrame:
    """Collapse one location-year of hourly rows into one row per day."""
    df = hourly_df.copy()
    df["date"] = df["time"].str[:10]

    # sin/cos components for the circular mean of wind directions
    for var in DIRECTION_VARS:
        rad = np.deg2rad(df[var])
        df[f"_{var}_sin"] = np.sin(rad)
        df[f"_{var}_cos"] = np.cos(rad)

    agg_args: dict[str, tuple[str, str]] = {}
    for var in hourly_vars:
        if var in DIRECTION_VARS:
            continue  # aggregated separately below
        if var in CATEGORICAL_VARS:
            agg_args[f"{var}_max"] = (var, "max")
        else:
            for stat in NUMERIC_STATS:
                agg_args[f"{var}_{stat}"] = (var, stat)

    grouped = df.groupby("date", sort=True)
    daily = grouped.agg(**agg_args)

    for var in DIRECTION_VARS:
        angle = np.arctan2(
            grouped[f"_{var}_sin"].mean(), grouped[f"_{var}_cos"].mean()
        )
        daily[f"{var}_dominant"] = np.degrees(angle) % 360

    return daily.reset_index()


def fetch_location_year(lat: float, lon: float, year: int) -> pd.DataFrame | None:
    """Fetch one location-year of hourly data, aggregated to daily rows."""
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

        return aggregate_daily(pd.DataFrame(data["hourly"]))

    print(f"  Giving up on ({lat}, {lon}) after {MAX_ATTEMPTS} attempts: {last_error}")
    return None


def fetch_year(year: int) -> Path | None:
    """Fetch every grid location for one year and save OM_daily_data/OM_daily_<year>.parquet."""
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
    output_file = RAW_DIR / f"OM_daily_{year}.parquet"
    final_df.to_parquet(output_file, index=False)

    n_locations = len(final_df[["latitude", "longitude"]].drop_duplicates())
    n_days = final_df["date"].nunique()
    print(f"\n=== {year} Fetch Complete ===")
    print(f"Total Rows: {len(final_df)} ({n_days} days x {n_locations} locations)")
    print(f"Saved to '{output_file}'")

    if failed:
        print(f"WARNING: {len(failed)} location(s) failed for {year}: {failed}")

    return output_file


def main() -> None:
    for year in YEARS:
        fetch_year(year)


if __name__ == "__main__":
    main()
