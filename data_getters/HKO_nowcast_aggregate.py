"""Aggregate the HKO "Gridded Rainfall Nowcast" archive into daily per-cell
statistics.

The archive holds ~150k snapshots (one per ~6-minute update of the live grid
file, only while rainfall is active). Storing them raw costs ~5 GB even as
Parquet, and raw data is rarely what downstream analysis wants. This script
instead downloads each snapshot, folds its values into **per-(day, grid cell)**
statistics, and discards the raw payload - the location resolution of the grid
is fully retained, only the time axis is summarised.

Output
------
- ``HKO_nowcast_daily/YYYYMMDD.parquet``   one file per day (resume
  marker: a day whose file exists is skipped without any requests)
- ``HKO_nowcast_daily.parquet``              the same rows concatenated

Columns: ``Date`` (``YYYY-MM-DD``, the archive version's Hong-Kong-time day),
``Latitude (degree)``, ``Longitude (degree)``, ``N``, ``Avg Rainfall (mm)``,
``Median Rainfall (mm)``, ``Max Rainfall (mm)``, ``Min Rainfall (mm)``.

The statistics cover every half-hourly nowcast value recorded for that cell on
that day (all snapshots x all forecast windows in the payload).

Run on the host (pandas + pyarrow + requests), e.g.::

    python data_getters/HKO_nowcast_aggregate.py --start 20250401 --end 20250430
"""

from __future__ import annotations

import argparse
import io
import threading
import time
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, as_completed
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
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

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
ROOT = Path(__file__).resolve().parent.parent
OUTPUT_DIR = ROOT / "HKO_nowcast_daily"              # one file per day
COMBINED_FILE = ROOT / "HKO_nowcast_daily.parquet"   # all days concatenated

# Inclusive archive date range, as YYYYMMDD
START_DATE = "20220601"
END_DATE = "20260731"

# Payload column names (see the live Gridded_rainfall_nowcast.csv header).
LATITUDE = "Latitude (degree)"
LONGITUDE = "Longitude (degree)"
VALUE_COL = "Half-hourly Nowcast Accumulated Rainfall (mm)"

# Output schema: dates are YYYY-MM-DD (matching the project's other data).
SCHEMA = pa.schema(
    [
        ("Date", pa.string()),
        ("Latitude (degree)", pa.float64()),
        ("Longitude (degree)", pa.float64()),
        ("N", pa.int64()),
        ("Avg Rainfall (mm)", pa.float64()),
        ("Median Rainfall (mm)", pa.float64()),
        ("Max Rainfall (mm)", pa.float64()),
        ("Min Rainfall (mm)", pa.float64()),
    ]
)


# One requests.Session per worker thread: keeps connections alive across the
# many small archive downloads instead of reconnecting on every request.
_thread_local = threading.local()


def _session() -> requests.Session:
    session = getattr(_thread_local, "session", None)
    if session is None:
        session = requests.Session()
        _thread_local.session = session
    return session


def download_version(timestamp: str) -> bytes | None:
    """Download one archived snapshot, retrying transient failures."""
    params = {"url": TARGET_URL, "time": timestamp}
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            response = _session().get(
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


def group_by_day(timestamps: list[str]) -> list[list[str]]:
    """Split an ascending ``YYYYMMDD-HHMM`` list into one group per day."""
    days: list[list[str]] = []
    current: list[str] = []
    current_day = ""
    for stamp in timestamps:
        day = stamp[:8]
        if day != current_day:
            if current:
                days.append(current)
            current = []
            current_day = day
        current.append(stamp)
    if current:
        days.append(current)
    return days


def _accumulate(content: bytes, values: dict[tuple[float, float], list[float]]) -> bool:
    """Fold one snapshot's CSV payload into *values*; False if unusable."""
    try:
        frame = pd.read_csv(io.BytesIO(content))
    except ValueError:
        return False
    if frame.empty or VALUE_COL not in frame.columns:
        return False

    rainfall = pd.to_numeric(frame[VALUE_COL], errors="coerce")
    for lat, lon, value in zip(frame[LATITUDE], frame[LONGITUDE], rainfall):
        if pd.isna(value):
            continue
        values[(float(lat), float(lon))].append(float(value))
    return True


def aggregate_day(timestamps: list[str], workers: int = 1) -> pd.DataFrame:
    """Fold one day's snapshots into per-cell N/mean/median/max/min rows.

    Cell values are collected as Python lists so the median is exact; a day is
    at most a few hundred snapshots x ~58k rows (~10-15M values), which fits
    comfortably in memory for the duration of this call.

    Downloads are I/O-bound, so with ``workers > 1`` the snapshots are fetched
    concurrently while parsing/accumulation stay on the main thread (no locking
    needed). This is the main speed-up for the full-archive backfill.
    """
    values: dict[tuple[float, float], list[float]] = defaultdict(list)
    failed = 0

    if workers > 1:
        with ThreadPoolExecutor(max_workers=workers) as executor:
            futures = {
                executor.submit(download_version, stamp): stamp
                for stamp in timestamps
            }
            for future in as_completed(futures):
                try:
                    content = future.result()
                except Exception:  # noqa: BLE001
                    content = None
                if content is None or not _accumulate(content, values):
                    failed += 1
    else:
        for stamp in timestamps:
            content = download_version(stamp)
            if content is None:
                failed += 1
                continue
            if not _accumulate(content, values):
                print(f"  Skipping malformed/empty {stamp}")
                failed += 1
            time.sleep(PAUSE_BETWEEN_REQUESTS)

    day = timestamps[0][:8]
    date_str = f"{day[:4]}-{day[4:6]}-{day[6:]}"

    # Deterministic cell order: latitude descending, longitude ascending,
    # matching the order rows appear in HKO's grid files.
    rows = []
    for (lat, lon), cell in sorted(values.items(), key=lambda kv: (-kv[0][0], kv[0][1])):
        arr = np.asarray(cell, dtype=np.float64)
        rows.append(
            {
                "Date": date_str,
                "Latitude (degree)": lat,
                "Longitude (degree)": lon,
                "N": len(arr),
                "Avg Rainfall (mm)": float(arr.mean()),
                "Median Rainfall (mm)": float(np.median(arr)),
                "Max Rainfall (mm)": float(arr.max()),
                "Min Rainfall (mm)": float(arr.min()),
            }
        )

    if failed:
        print(f"  {date_str}: {failed}/{len(timestamps)} snapshot(s) failed; "
              f"aggregated {len(rows)} cell(s) from the rest.")

    if not rows:
        return pd.DataFrame(columns=SCHEMA.names)

    return pd.DataFrame(rows)


def write_day(day_str: str, table: pd.DataFrame, output_dir: Path) -> Path:
    """Write one day's stats to ``output_dir/YYYY-MM-DD.parquet``."""
    part = output_dir / f"{day_str}.parquet"
    arrow_table = pa.Table.from_pandas(table, schema=SCHEMA, preserve_index=False)
    pq.write_table(arrow_table, part)
    return part


def aggregate_and_write(
    day: list[str], output_dir_str: str, workers: int
) -> tuple[str, int]:
    """Worker for the process pool: aggregate one day and write its file.

    Each day is fully independent (its own downloads, parsing and output file),
    so this parallelises the CPU-bound work as well as the downloads. Must stay
    a module-level function so it can be pickled to spawned processes.
    """
    table = aggregate_day(day, workers=workers)
    day_str = day[0][:8]
    write_day(day_str, table, Path(output_dir_str))
    return day_str, len(table)


def combine_day_files(output_dir: Path, combined: Path) -> int:
    """Concatenate every day file (ascending date) into one Parquet file."""
    parts = sorted(output_dir.glob("*.parquet"))
    writer = None
    try:
        for part in parts:
            table = pq.read_table(part)
            if writer is None:
                writer = pq.ParquetWriter(combined, table.schema)
            writer.write_table(table)
    finally:
        if writer is not None:
            writer.close()
    return len(parts)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Aggregate the HKO nowcast archive into daily per-cell statistics."
    )
    parser.add_argument(
        "--start", default=START_DATE, help="Inclusive start date, YYYYMMDD"
    )
    parser.add_argument(
        "--end", default=END_DATE, help="Inclusive end date, YYYYMMDD"
    )
    parser.add_argument(
        "--output-dir",
        default=str(OUTPUT_DIR),
        help="Directory for the per-day Parquet files",
    )
    parser.add_argument(
        "--no-combine",
        action="store_true",
        help="Skip rebuilding the combined single-file output",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=2,
        help="Concurrent snapshot downloads per day process (default: 2). Total "
        "download concurrency is roughly --processes x --workers; lower it if "
        "the archive API starts returning 429/5xx errors.",
    )
    parser.add_argument(
        "--processes",
        type=int,
        default=4,
        help="Days aggregated in parallel across processes (default: 4). Use 1 "
        "for the original single-process behaviour.",
    )
    args = parser.parse_args()

    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    print("Listing archived versions "
          f"of {TARGET_URL} ({args.start}..{args.end}) ...")
    timestamps = fetch_timestamps(args.start, args.end)
    print(f"Found {len(timestamps)} version(s).\n")

    days = group_by_day(timestamps)
    todo = [
        day for day in days
        if not (output_dir / f"{day[0][:8]}.parquet").exists()
    ]
    print(f"{len(todo)} day(s) to process, "
          f"{len(days) - len(todo)} already done.\n")

    if args.processes > 1:
        with ProcessPoolExecutor(max_workers=args.processes) as executor:
            futures = [
                executor.submit(
                    aggregate_and_write, day, str(output_dir), args.workers
                )
                for day in todo
            ]
            for i, future in enumerate(as_completed(futures), start=1):
                day_str, n_cells = future.result()
                print(f"[{i}/{len(todo)}] Saved {day_str}.parquet ({n_cells} cell(s))")
    else:
        for i, day in enumerate(todo, start=1):
            day_str = day[0][:8]
            table = aggregate_day(day, workers=args.workers)
            part = write_day(day_str, table, output_dir)
            print(f"[{i}/{len(todo)}] Saved {part.name} ({len(table)} cell(s))")

    if not args.no_combine and any(output_dir.glob("*.parquet")):
        n_parts = combine_day_files(output_dir, COMBINED_FILE)
        print(f"\nCombined {n_parts} day file(s) into '{COMBINED_FILE}'")

    if not todo:
        print("\nNothing to do; every day in range is already aggregated.")


if __name__ == "__main__":
    main()