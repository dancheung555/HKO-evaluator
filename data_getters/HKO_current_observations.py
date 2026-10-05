"""
Fetch current (real-time) HKO weather observations and save one Parquet file
per station.

The HKO "rhrread" endpoint returns a single JSON payload. The weather
parameters live under the top-level keys "temperature", "humidity", "rainfall"
and "wind", each of which is an *object* of the form::

    {"data": [ {...}, ... ], "recordTime": "..."}

Every entry in "data" is keyed by a human-readable *place* name. Those place
names correspond to the "Station Name" column in HKO_standard_codes.csv, so we
align each observation back to its station code by string-matching the place
name, then write one row per station to
HKO_currents/HKO_current_observations_<time>/<CODE>.parquet.

Stations with no matching observation (or an outdated/inactive code) are skipped
silently and no (blank) Parquet file is written for them.
"""

from __future__ import annotations

import re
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


OUTPUT_DIR = fresh_output_dir("HKO_current_observations")

ENDPOINT = "https://data.weather.gov.hk/weatherAPI/opendata/weather.php"
REQUEST_TIMEOUT = 60

# Codes-file columns we depend on.
CODES_COLUMNS = ["Code", "Latitude (N)", "Longitude (E)", "Station Name"]

# The three identity columns that must lead every output DataFrame.
IDENTITY_COLUMNS = ["Code", "Latitude (N)", "Longitude (E)"]


def normalize(text: object) -> str:
    """Lowercase a label and drop everything that isn't a letter/digit.

    Used for a forgiving match between the API's "place" names (e.g.
    "Hong Kong Observatory") and the codes-file "Station Name"
    (e.g. "Hong Kong Observatory Headquarters").
    """
    return re.sub(r"[^a-z0-9]", "", str(text).lower())


def extract_entries(payload: dict, key: str) -> list[dict]:
    """Return the observation list under *key*.

    rhrread wraps each parameter in an object with a "data" list, but tolerate
    a bare list too so the parser keeps working if HKO changes the shape.
    """
    block = payload.get(key)
    if isinstance(block, dict):
        return block.get("data") or []
    if isinstance(block, list):
        return block
    return []


def match_entry(entries: list[dict], station_name: str) -> dict | None:
    """Return the entry whose place name matches *station_name*, or None.

    Two passes so an exact match always wins over a looser one: e.g. the API
    place "Cheung Chau" must map to the "Cheung Chau" station, not to
    "Cheung Chau Beach". Only if no exact match exists do we fall back to
    containment either way (guarded by a 4-character minimum so short names
    like "A" don't match everything).
    """
    target = normalize(station_name)
    if not target:
        return None

    # Pass 1: exact (normalized) equality.
    for entry in entries:
        place = entry.get("place")
        if place and normalize(place) == target:
            return entry

    # Pass 2: containment either way.
    for entry in entries:
        place = entry.get("place")
        if not place:
            continue
        normalized_place = normalize(place)
        short, long = sorted((normalized_place, target), key=len)
        if len(short) >= 4 and short in long:
            return entry

    return None


def fetch_json(url: str) -> dict | None:
    """GET the observation feed; return parsed JSON or None on any failure."""
    try:
        response = requests.get(
            url,
            params={"dataType": "rhrread", "lang": "en"},
            timeout=REQUEST_TIMEOUT,
        )
        response.raise_for_status()
        return response.json()
    except (requests.RequestException, ValueError):
        return None


def build_station_rows(stations: pd.DataFrame, payload: dict) -> list[dict]:
    """Align one observation row per station in *stations*.

    Each returned dict already carries the station metadata, so the caller only
    needs to prepend the three identity columns in the right order.
    """
    temperatures = extract_entries(payload, "temperature")
    humidities = extract_entries(payload, "humidity")
    rainfalls = extract_entries(payload, "rainfall")
    winds = extract_entries(payload, "wind")

    rows: list[dict] = []
    for _, station in stations.iterrows():
        code = str(station["Code"]).strip()
        name = str(station["Station Name"])

        temp = match_entry(temperatures, name)
        hum = match_entry(humidities, name)
        rain = match_entry(rainfalls, name)
        wind = match_entry(winds, name)

        # Skip stations that expose no observation at all.
        if not any((temp, hum, rain, wind)):
            continue

        rows.append(
            {
                "Code": code,
                "Latitude (N)": station["Latitude (N)"],
                "Longitude (E)": station["Longitude (E)"],
                "Temperature (C)": temp.get("value") if temp else None,
                "Humidity (%)": hum.get("value") if hum else None,
                # rhrread rainfall entries carry "max" (mm) and a "main"
                # TRUE/FALSE flag; the numeric amount is "max".
                "Rainfall (mm)": rain.get("max") if rain else None,
                "Wind Direction": wind.get("direction") if wind else None,
                "Wind Speed (km/h)": wind.get("speed") if wind else None,
                "Wind Gust (km/h)": wind.get("gust") if wind else None,
            }
        )
    return rows


def main() -> None:
    stations = pd.read_csv(
        CODES_PATH, encoding="utf-8-sig", usecols=CODES_COLUMNS
    )

    payload = fetch_json(ENDPOINT)
    if payload is None:
        print("Failed to fetch observations; nothing written.")
        return

    rows = build_station_rows(stations, payload)
    if not rows:
        print("No stations matched any observation; nothing written.")
        return

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    df = pd.DataFrame(rows)

    # Recorded once for the whole feed rather than per row.
    df["Recorded At"] = payload.get("updateTime")

    # Guarantee the three identity columns lead the frame, in order.
    df = df[IDENTITY_COLUMNS + [c for c in df.columns if c not in IDENTITY_COLUMNS]]

    for code, group in df.groupby("Code", sort=False):
        out = group.reset_index(drop=True)
        out.to_parquet(OUTPUT_DIR / f"{code}.parquet", index=False)
        print(f"Saved {OUTPUT_DIR / f'{code}.parquet'} ({len(out)} row(s))")

    print(f"\nWrote {len(df)} observation(s) for {df['Code'].nunique()} stations.")


if __name__ == "__main__":
    main()