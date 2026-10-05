"""
Pull per-station historical data from the HKO Open Data API and save one Parquet
file per weather station.

For every station listed in HKO_standard_codes.csv, each dataType in
data_types is attempted; if the API returns nothing for that station, no
column is created for it. The first three columns of every output file are the
station's standard code, latitude and longitude.

API documentation:
https://data.weather.gov.hk/weatherAPI/doc/HKO_Open_Data_API_Documentation.pdf

Confirmed station-level dataTypes on opendata.php:
  - CLMMAXT / CLMMINT / CLMTEMP : daily max/min/mean temperature (most stations)
  - HHOT / HLT                  : tidal heights (tide-gauge stations only)
The remaining CLM* codes below are official HKO climate datasets that the
endpoint does not currently serve; they are still attempted for every station
so they are picked up automatically if HKO enables them.
"""

import time
from pathlib import Path

import pandas as pd
import requests

# Project root (parent of data_getters/) and station output directory
ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "HKO_Stations_Data"
CODES_FILE = ROOT / "HKO_standard_codes.csv"

# 1. HKO Open Data API Endpoint
url = "https://data.weather.gov.hk/weatherAPI/opendata/opendata.php"

# Year of data to pull (tide dataTypes require a year; CLM types accept one)
YEARS = [2020, 2021, 2022, 2023, 2024, 2025]

# Station files are grouped by year, e.g. HKO_Stations_Data/2025_Stations/BHD.parquet

# 2. All potential station-level dataTypes from the HKO Open Data API
#    {API dataType: base column name}
data_types = {
    # Temperature (°C)
    "CLMMAXT": "Max_Temp_C",
    "CLMMINT": "Min_Temp_C",
    "CLMTEMP": "Mean_Temp_C",
    "CLMDEW": "Mean_Dew_Point_C",
    "CLMWETB": "Mean_Wet_Bulb_C",
    "CLMGRASS": "Grass_Min_Temp_C",

    # Moisture, Pressure & Evaporation
    "CLMRH": "Mean_Relative_Humidity_pct",
    "CLMPRESS": "Mean_Pressure_hPa",
    "CLMRN": "Total_Rainfall_mm",
    "CLMEVAP": "Total_Evaporation_mm",
    "CLMCLOUD": "Mean_Cloud_Cover_pct",

    # Wind
    "CLMWIND": "Mean_Wind_Speed_kmh",
    "CLMDIR": "Prevailing_Wind_Dir",

    # Solar & Radiation
    "CLMSUN": "Bright_Sunshine_hours",
    "CLMGLOB": "Global_Solar_Radiation_MJm2",
    "CLMUV": "Max_UV_Index",

    # Tides (tide-gauge stations only)
    "HHOT": "Tide_Height_m",   # hourly heights -> one column per hour of day
    "HLT": "High_Low_Tide",    # high/low events -> time + height pairs
}

REQUEST_TIMEOUT = 60
RETRIES = 3
PAUSE_BETWEEN_REQUESTS = 0.1  # seconds, be polite to the API


def fetch_json(data_type: str, station: str, year: int):
    """GET one dataType for one station.

    Returns the parsed JSON dict, or None when the API reports no data for
    this station/dataType (it answers those with HTTP 200 + an HTML error
    page, which is a definitive "nothing" rather than a transient failure).
    """
    params = {
        "dataType": data_type,
        "station": station,
        "year": year,
        "rformat": "json",
        "lang": "en",
    }
    for attempt in range(1, RETRIES + 1):
        try:
            response = requests.get(url, params=params, timeout=REQUEST_TIMEOUT)
            response.raise_for_status()
            try:
                return response.json()
            except ValueError:
                return None
        except requests.RequestException as exc:
            print(f"    Attempt {attempt}/{RETRIES} failed for {data_type}@{station}: {exc}")
            time.sleep(1)
    return None


def parse_clm_daily(payload: dict, column: str) -> pd.DataFrame:
    """Daily climate rows [Year, Month, Day, Value, Completeness] -> Date + column."""
    records = []
    for row in payload.get("data") or []:
        year, month, day, value = row[:4]
        records.append({
            "Date": f"{int(year):04d}-{int(month):02d}-{int(day):02d}",
            column: pd.to_numeric(value, errors="coerce"),
        })
    return pd.DataFrame(records)


def parse_tide_hourly(payload: dict, column: str) -> pd.DataFrame:
    """Hourly tide heights rows [MM, DD, h01..h24] -> one column per hour."""
    hour_labels = payload.get("fields", [None, None])[2:]
    records = []
    for row in payload.get("data") or []:
        month, day, heights = row[0], row[1], row[2:]
        record = {"Date": f"{YEAR:04d}-{int(month):02d}-{int(day):02d}"}
        for label, value in zip(hour_labels, heights):
            record[f"{column}_H{label}"] = pd.to_numeric(value, errors="coerce")
        records.append(record)
    return pd.DataFrame(records)


def parse_tide_high_low(payload: dict, column: str) -> pd.DataFrame:
    """High/low tide rows [Month, Date, (Time, Height) x 4] -> time/height pairs."""
    records = []
    for row in payload.get("data") or []:
        month, day, events = row[0], row[1], row[2:]
        record: dict = {"Date": f"{YEAR:04d}-{int(month):02d}-{int(day):02d}"}
        for i in range(0, len(events) - 1, 2):
            n = i // 2 + 1
            hhmm, height = events[i], events[i + 1]
            record[f"{column}_{n}_Time"] = f"{hhmm[:2]}:{hhmm[2:]}" if hhmm else None
            record[f"{column}_{n}_Height_m"] = pd.to_numeric(height, errors="coerce")
        records.append(record)
    return pd.DataFrame(records)


# Daily CLM types share one parser; tide types have their own shapes
PARSERS = {
    "HHOT": parse_tide_hourly,
    "HLT": parse_tide_high_low,
}


def load_stations() -> pd.DataFrame:
    """Station codes + coordinates from HKO_standard_codes.csv."""
    return pd.read_csv(CODES_FILE, encoding="utf-8-sig")




stations = load_stations()

for YEAR in YEARS:

    STATION_DIR = RAW_DIR / f"{YEAR}_Stations"

    STATION_DIR.mkdir(parents=True, exist_ok=True)

    for _, station in stations.iterrows():
        code = station["Code"]
        output = STATION_DIR / f"{code}.parquet"

        # Resume: a file already on disk means this station-year was fetched
        # before, so re-runs only download what is still missing.
        if output.exists():
            print(f"  {output.name} already exists; skipping {code}.")
            continue

        print(f"Fetching data for {code} ({station['Station Name']})...")

        merged = None
        got = []
        for data_type, column in data_types.items():
            payload = fetch_json(data_type, code, YEAR)
            time.sleep(PAUSE_BETWEEN_REQUESTS)

            # Nothing returned for this station -> no column for this data
            if not payload or not payload.get("data"):
                continue

            parser = PARSERS.get(data_type, parse_clm_daily)
            df = parser(payload, column)
            # Drop columns that are empty for every row (all-missing data)
            df = df.dropna(axis=1, how="all")
            if df.empty or df.columns.tolist() == ["Date"]:
                continue

            df = df.drop_duplicates(subset="Date")
            merged = df if merged is None else merged.merge(df, on="Date", how="outer")
            got.append(data_type)

        if merged is None:
            # No dataType returned anything; still write the station's Parquet
            # file with just the identity columns
            print("  No data available from any dataType; not saving Parquet file.")
            merged = pd.DataFrame()
        else:
            merged = merged.sort_values("Date").reset_index(drop=True)
            print(f"  Got: {', '.join(got)}")

            # Station code, latitude, longitude as the first 3 columns
            merged.insert(0, "Station_Code", code)
            merged.insert(1, "Latitude", station["Latitude (N)"])
            merged.insert(2, "Longitude", station["Longitude (E)"])

            merged.to_parquet(output, index=False)
            print(f"  Saved {len(merged)} rows x {len(merged.columns)} cols -> {output.name}")

print("\n=== Data Fetch Complete ===")
print(f"Station files written to '{STATION_DIR}'")
