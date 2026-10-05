"""
Fetch the 9-day hourly HKO/OCF forecast for each station and save one Parquet
file per station.

Each station code from HKO_standard_codes.csv is queried against the OCF
endpoint (https://maps.weather.gov.hk/ocf/dat/<CODE>.xml). Despite the ".xml"
extension the endpoint actually serves **JSON**: a single object holding a
"DailyForecast" list and an "HourlyWeatherForecast" list. We only keep the
hourly list (one row per forecast hour) and write
HKO_currents/HKO_current_forecasts_<time>/<CODE>.parquet.

Response key -> output column (see HOURLY_FIELDS): "ForecastHour" (a compact
YYYYMMDDHH stamp), "ForecastTemperature", "ForecastRelativeHumidity",
"ForecastWindDirection" (degrees), "ForecastWindSpeed", and the optional
"ForecastWeather" code. There is no "PSR" key. The final hourly entry is often
partial (e.g. only a weather code for the last hour of the run); those rows are
kept with NaN in the missing fields rather than dropped.

Codes that return nothing (outdated/inactive stations, 404s, non-JSON bodies,
or a payload with no hourly entries) are skipped silently and no blank Parquet file is
written for them.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pandas as pd
import requests

# ---------------------------------------------------------------------------
# Paths (resolved relative to this script, not the caller's working directory)
# ---------------------------------------------------------------------------
DATA_GETTERS_DIR = Path(__file__).resolve().parent
ROOT = DATA_GETTERS_DIR.parent
CODES_PATH = ROOT / "HKO_standard_codes.csv"
RUN_STAMP = datetime.now().strftime("%Y%m%d_%H%M%S")


def fresh_output_dir(prefix: str) -> Path:
    """Return HKO_currents/<prefix>_<RUN_STAMP>, guaranteed not to exist yet.

    The stamp has second resolution; if a directory with that name is somehow
    already taken (two runs in the same second), append _2, _3, ... so a new
    run can never overwrite a previous run's Parquet files.
    """
    candidate = ROOT / "HKO_currents" / f"{prefix}_{RUN_STAMP}"
    suffix = 1
    while candidate.exists():
        suffix += 1
        candidate = candidate.with_name(f"{prefix}_{RUN_STAMP}_{suffix}")
    return candidate


OUTPUT_DIR = fresh_output_dir("HKO_current_forecasts")

BASE_URL = "https://maps.weather.gov.hk/ocf/dat/"
REQUEST_TIMEOUT = 60

# Codes-file columns we depend on; these also become the three leading columns
# of every output frame, in file order: Code, Latitude (N), Longitude (E).
CODES_COLUMNS = ["Code", "Latitude (N)", "Longitude (E)"]

# "ForecastWeather" is a categorical HKO icon code rather than a measurement, so
# it is kept as a nullable integer instead of being coerced with the others.
WEATHER_CODE = "Weather Code"

# Response key -> (output column, is a measurement to coerce to numeric?).
# Codes and stamps stay as-is (see WEATHER_CODE); only real measurements are
# coerced, so a missing measurement becomes NaN instead of a string.
HOURLY_FIELDS = {
    "ForecastHour": ("Forecast Hour", False),
    "ForecastTemperature": ("Temperature (C)", True),
    "ForecastRelativeHumidity": ("Relative Humidity (%)", True),
    "ForecastWindDirection": ("Wind Direction (deg)", True),
    "ForecastWindSpeed": ("Wind Speed (km/h)", True),
    "ForecastWeather": (WEATHER_CODE, False),
}

# Provenance stamps carried by the payload, and the compact formats HKO uses.
STAMP_FIELDS = {
    "ModelTime": ("Model Time", "%Y%m%d%H"),
    "LastModified": ("Last Modified", "%Y%m%d%H%M%S"),
}


def fetch_forecast(code: str) -> dict | None:
    """GET one station's forecast payload, or None on any failure.

    The endpoint is named ``<CODE>.xml`` but serves JSON, so the body is decoded
    as JSON. Network errors, HTTP errors (e.g. 404 for unknown codes) and
    undecodable bodies all return None so the caller can skip the station.
    """
    url = f"{BASE_URL}{code}.xml"
    try:
        response = requests.get(url, timeout=REQUEST_TIMEOUT)
        response.raise_for_status()
        payload = response.json()
    except (requests.RequestException, ValueError):
        return None
    return payload if isinstance(payload, dict) else None


def parse_stamp(value: object, fmt: str) -> object:
    """Parse an HKO compact timestamp (e.g. 2026092212) into a datetime.

    Returns NaT when the value is missing or not in the expected format, so a
    surprise in the payload never breaks the run.
    """
    if value is None:
        return pd.NaT
    return pd.to_datetime(str(value), format=fmt, errors="coerce")


def build_rows(payload: dict) -> list[dict]:
    """Flatten the "HourlyWeatherForecast" entries into row dicts.

    Missing keys are simply absent from a row; ``DataFrame`` turns that into NaN,
    which is what we want for the partial trailing entry.
    """
    hourly = payload.get("HourlyWeatherForecast")
    if not isinstance(hourly, list):
        return []

    rows: list[dict] = []
    for entry in hourly:
        if not isinstance(entry, dict):
            continue
        rows.append(
            {column: entry.get(key) for key, (column, _) in HOURLY_FIELDS.items()}
        )
    return rows


def main() -> None:
    stations = pd.read_csv(
        CODES_PATH, encoding="utf-8-sig", usecols=CODES_COLUMNS
    )

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    saved = 0

    for _, station in stations.iterrows():
        code = str(station["Code"]).strip()
        if not code:
            continue

        payload = fetch_forecast(code)
        if payload is None:
            continue  # silently skip inactive/404/non-JSON stations

        rows = build_rows(payload)
        if not rows:
            continue  # nothing to save, so no blank Parquet file is written

        df = pd.DataFrame(rows)

        # Coerce the measurement columns; non-numeric values become NaN.
        for column, is_numeric in HOURLY_FIELDS.values():
            if is_numeric:
                df[column] = pd.to_numeric(df[column], errors="coerce")

        # "ForecastWeather" is an HKO icon code, not a measurement. It is only
        # present for some hours, so keep it as a nullable integer instead of
        # letting the gaps force an ugly 741.0-style float column.
        df[WEATHER_CODE] = pd.to_numeric(df[WEATHER_CODE], errors="coerce").astype(
            "Int64"
        )

        # Provenance: which model run produced these rows (throttled to the
        # whole file rather than repeated per row).
        for key, (column, fmt) in STAMP_FIELDS.items():
            df[column] = parse_stamp(payload.get(key), fmt)

        # Three metadata columns at the very front (leftmost), then forecast data.
        df.insert(0, "Longitude (E)", station["Longitude (E)"])
        df.insert(0, "Latitude (N)", station["Latitude (N)"])
        df.insert(0, "Code", code)

        df.to_parquet(OUTPUT_DIR / f"{code}.parquet", index=False)
        saved += 1
        print(f"Saved {OUTPUT_DIR / f'{code}.parquet'} ({len(df)} row(s))")

    print(f"\nWrote forecasts for {saved} station(s).")


if __name__ == "__main__":
    main()
