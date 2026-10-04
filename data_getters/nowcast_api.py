"""Fetch specific HKO "Gridded Rainfall Nowcast" snapshots on demand.

The live nowcast grid file is overwritten every ~6 minutes while rainfall is
active, and the DATA.GOV.HK Historical Archive keeps a versioned copy of every
change. Storing the whole backfill costs ~150k files, so teammates instead use
``fetch_nowcast()`` to pull just the interval they need straight from the
archive - no Docker, no big download.

Example
-------
    from data_getters.nowcast_api import fetch_nowcast

    df = fetch_nowcast("20240420-1400", "20240420-1500")

Returns one row per (snapshot, grid point, forecast window) with a leading
``Version Time`` column identifying the archive version each row came from.

CLI
---
    python data_getters/nowcast_api.py --start 20240420-1400 --end 20240420-1500
    python data_getters/nowcast_api.py --start 20240420-1400 --end 20240420-1500 --out rain.parquet
"""

from __future__ import annotations

import argparse
import io
import time

import pandas as pd
import requests

from HKO_nowcast_forecasts import (
    GET_FILE_URL,
    MAX_ATTEMPTS,
    PAUSE_BETWEEN_REQUESTS,
    REQUEST_TIMEOUT,
    RETRY_PAUSE,
    TARGET_URL,
    fetch_timestamps,
)

VERSION_COLUMN = "Version Time"


def _download_version(timestamp: str) -> bytes | None:
    """Download one archived snapshot, retrying transient failures."""
    params = {"url": TARGET_URL, "time": timestamp}
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            response = requests.get(
                GET_FILE_URL, params=params, timeout=REQUEST_TIMEOUT
            )
            response.raise_for_status()
            if response.content:
                return response.content
            return None
        except requests.RequestException as exc:
            print(f"  Attempt {attempt}/{MAX_ATTEMPTS} failed for {timestamp}: {exc}")
            time.sleep(RETRY_PAUSE * attempt)
    return None


def fetch_nowcast(start: str, end: str) -> pd.DataFrame:
    """Fetch every archived nowcast snapshot in the inclusive interval.

    *start* and *end* are HKO archive version stamps, ``YYYYMMDD-HHMM``
    (lexicographic order is chronological, so plain string bounds work).

    Returns long-format rows: the snapshot's original columns plus a leading
    ``Version Time`` column. Snapshots that fail to download are skipped (with
    a warning) rather than aborting the whole call.
    """
    stamps = fetch_timestamps(start[:8], end[:8])
    stamps = [stamp for stamp in stamps if start <= stamp <= end]

    frames: list[pd.DataFrame] = []
    for stamp in stamps:
        content = _download_version(stamp)
        if content is None:
            print(f"  WARNING: skipping failed snapshot {stamp}")
            continue
        frame = pd.read_csv(io.BytesIO(content))
        frame.insert(0, VERSION_COLUMN, stamp)
        frames.append(frame)
        time.sleep(PAUSE_BETWEEN_REQUESTS)

    if not frames:
        return pd.DataFrame()

    return pd.concat(frames, ignore_index=True)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Fetch HKO gridded rainfall nowcast snapshots for an interval."
    )
    parser.add_argument("--start", required=True, help="Inclusive start, YYYYMMDD-HHMM")
    parser.add_argument("--end", required=True, help="Inclusive end, YYYYMMDD-HHMM")
    parser.add_argument(
        "--out",
        default=None,
        help="Save to this Parquet file instead of printing a preview",
    )
    args = parser.parse_args()

    df = fetch_nowcast(args.start, args.end)

    if df.empty:
        print(f"No snapshots found between {args.start} and {args.end}.")
        return

    n_snapshots = df[VERSION_COLUMN].nunique()
    print(
        f"Fetched {len(df)} row(s) from {n_snapshots} snapshot(s) "
        f"in [{args.start}, {args.end}]."
    )
    if args.out:
        df.to_parquet(args.out, index=False)
        print(f"Saved to {args.out}")
    else:
        print(df.head())


if __name__ == "__main__":
    main()