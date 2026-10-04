"""Download historical snapshots of the HKO "Gridded Rainfall Nowcast" dataset.

The live file (a CSV of gridded rainfall nowcast values over Hong Kong) is
overwritten by HKO every ~6 minutes, so the only way to build a history is the
DATA.GOV.HK Historical Archive API, which keeps a versioned copy of every
change. This script:

  1. Asks the archive which versions of the target file exist in the date range
     (``list-file-versions`` -> a list of ``YYYYMMDD-HHMM`` timestamps).
  2. Downloads each version (``get-file``), parses the CSV payload and writes it
     to ``nowcast_<timestamp>.parquet``.

By default a host run does not write into ``raw_data/``. It re-executes this
same script inside the ``hko-nowcast`` container, so every Parquet file lands in
the Docker volume ``nowcast-data`` (mounted at ``/data``). Pass ``--local`` to
write to ``raw_data/HKO_nowcast`` on the host instead.

The download loop is resumable: a timestamp whose output file already exists is
skipped without a request, so the script can be re-run after an interruption
without re-fetching everything. Individual failures are logged and skipped
rather than aborting the run, since a full backfill is ~150k files.

Archive API docs: https://data.gov.hk/en/help/api-spec
"""

from __future__ import annotations

import argparse
import io
import os
import subprocess
import sys
import time
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import requests

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
# Project root (parent of data_getters/) and output directory.
# Inside the hko-nowcast Docker container HKO_NOWCAST_OUTPUT_DIR=/data.
ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUTPUT_DIR = os.environ.get(
    "HKO_NOWCAST_OUTPUT_DIR", str(ROOT / "raw_data" / "HKO_nowcast")
)
OUTPUT_DIR = Path(DEFAULT_OUTPUT_DIR)

# The live file we want the history of, and the archive endpoints that serve it
TARGET_URL = (
    "https://data.weather.gov.hk/weatherAPI/hko_data/F3/Gridded_rainfall_nowcast.csv"
)
LIST_VERSIONS_URL = "https://api.data.gov.hk/v1/historical-archive/list-file-versions"
GET_FILE_URL = "https://api.data.gov.hk/v1/historical-archive/get-file"

# Inclusive archive date range, as YYYYMMDD
START_DATE = "20220601"
END_DATE = "20260731"

REQUEST_TIMEOUT = 60  # seconds
PAUSE_BETWEEN_REQUESTS = 0.1  # seconds, be polite to the API / avoid HTTP 429
MAX_ATTEMPTS = 3  # retries for transient errors (429 / 5xx / timeouts)
RETRY_PAUSE = 2  # seconds, doubled after each failed attempt

# The archive API truncates the ``timestamps`` array at this many entries per
# response, even though ``version-count`` reports the true total. Anything over
# this must be fetched by paging through smaller date windows.
MAX_TIMESTAMPS_PER_RESPONSE = 10000


def _list_versions(start: date, end: date) -> list[str]:
    """Query list-file-versions for the inclusive window [start, end]."""
    params = {
        "url": TARGET_URL,
        "start": start.strftime("%Y%m%d"),
        "end": end.strftime("%Y%m%d"),
    }
    response = requests.get(LIST_VERSIONS_URL, params=params, timeout=REQUEST_TIMEOUT)
    response.raise_for_status()
    return [str(stamp) for stamp in (response.json().get("timestamps") or [])]


def _fetch_range(start: date, end: date) -> list[str]:
    """Recursively fetch all version timestamps in [start, end] (inclusive).

    A single request only ever returns up to 10,000 timestamps, so a full
    response is a signal that more versions exist beyond what was returned.
    When that happens we split the window in half and query each half
    separately, merging the results. The recursion bottoms out when a window
    returns fewer than the cap, or when a single day is still full (in which
    case we accept the truncated list rather than recursing forever).
    """
    timestamps = _list_versions(start, end)

    if len(timestamps) < MAX_TIMESTAMPS_PER_RESPONSE:
        return timestamps

    if start == end:
        print(
            f"  Warning: {start:%Y%m%d} has >= {MAX_TIMESTAMPS_PER_RESPONSE} "
            f"versions; accepting truncated list ({len(timestamps)})."
        )
        return timestamps

    mid = start + (end - start) // 2
    return _fetch_range(start, mid) + _fetch_range(mid + timedelta(days=1), end)


def fetch_timestamps(start_date: str, end_date: str) -> list[str]:
    """Step 1: return the archive's list of version timestamps for TARGET_URL.

    A failure here is fatal (there is nothing to download), so it raises.
    """
    start = date.fromisoformat(start_date)
    end = date.fromisoformat(end_date)
    return sorted(set(_fetch_range(start, end)))


def fetch_version(timestamp: str) -> bytes | None:
    """Step 2: download one archived version, or None if it cannot be fetched.

    Transient problems (timeouts, HTTP 429/5xx) are retried with a growing
    pause; anything still failing returns None so the caller can log and move
    on. An empty body is also treated as a failure, so we never leave a
    zero-byte file behind that a later resume would mistake for a good download.
    """
    params = {"url": TARGET_URL, "time": timestamp}
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            response = requests.get(
                GET_FILE_URL, params=params, timeout=REQUEST_TIMEOUT
            )
            response.raise_for_status()
            if response.content:
                return response.content
            print(f"  Empty body for {timestamp}; not saving.")
            return None
        except requests.RequestException as exc:
            print(f"  Attempt {attempt}/{MAX_ATTEMPTS} failed for {timestamp}: {exc}")
            time.sleep(RETRY_PAUSE * attempt)
    return None


def save_version(content: bytes, output_file: Path) -> bool:
    """Parse one downloaded CSV payload and write it as Parquet.

    Returns True on success and False if the payload cannot be parsed or
    written, removing any (possibly partial) file left behind so a later
    resume does not mistake it for a completed download.
    """
    try:
        df = pd.read_csv(io.BytesIO(content))
        df.to_parquet(output_file, index=False)
    except Exception as exc:
        print(f"  Convert failed for {output_file.name}: {exc}")
        output_file.unlink(missing_ok=True)
        return False
    return True


def _in_docker() -> bool:
    """True when this process is already the containerized downloader."""
    return os.environ.get("HKO_NOWCAST_IN_DOCKER") == "1" or Path(
        "/.dockerenv"
    ).exists()


def _delegate_to_docker(argv: list[str]) -> None:
    """Re-run this script inside the nowcast container.

    The container bind-mounts this file and the ``nowcast-data`` volume, so
    the download loop below writes Parquet files into Docker rather than
    ``raw_data/``.
    """
    compose_file = ROOT / "hko-nowcast" / "docker-compose.yaml"
    if not compose_file.is_file():
        raise SystemExit(f"Docker compose file not found: {compose_file}")

    forwarded = [arg for arg in argv if arg != "--local"]
    cmd = [
        "docker",
        "compose",
        "-f",
        str(compose_file),
        "run",
        "--rm",
        "-T",
        "--build",
        "nowcast",
        *forwarded,
    ]
    print("Storing nowcast Parquet files in Docker volume 'hko-nowcast_nowcast-data'.")
    print("Run with --local to write to raw_data/HKO_nowcast instead.\n")
    raise SystemExit(subprocess.call(cmd))


def main() -> None:
    # Host invocations delegate before parsing dates, so a missing local
    # Python package never blocks a Docker run. --local opts out.
    if not _in_docker() and "--local" not in sys.argv[1:]:
        _delegate_to_docker(sys.argv[1:])

    parser = argparse.ArgumentParser(
        description="Download HKO gridded rainfall nowcast history."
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
        help="Directory for the Parquet files (default: HKO_NOWCAST_OUTPUT_DIR env "
        "var, or raw_data/HKO_nowcast). Ignored unless --local.",
    )
    parser.add_argument(
        "--local",
        action="store_true",
        help="Write Parquet files to the local filesystem instead of the Docker volume",
    )
    args = parser.parse_args()

    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    print(f"Listing archived versions of {TARGET_URL}")
    print(f"  range {args.start}..{args.end}")
    timestamps = fetch_timestamps(args.start, args.end)
    total = len(timestamps)
    print(f"Found {total} version(s).\n")

    saved = 0
    skipped = 0
    failed: list[str] = []

    for i, timestamp in enumerate(timestamps, start=1):
        output_file = output_dir / f"nowcast_{timestamp}.parquet"

        # Resume: an existing file means this version was already downloaded.
        if output_file.exists():
            skipped += 1
            print(f"[{i}/{total}] Skipping {output_file.name} (already exists)")
            continue

        content = fetch_version(timestamp)
        if content is None:
            failed.append(timestamp)
            print(f"[{i}/{total}] FAILED {timestamp}")
        elif save_version(content, output_file):
            saved += 1
            print(f"[{i}/{total}] Saved {output_file.name}")
        else:
            failed.append(timestamp)
            print(f"[{i}/{total}] FAILED {timestamp}")

        time.sleep(PAUSE_BETWEEN_REQUESTS)

    print("\n=== Nowcast Fetch Complete ===")
    print(f"Saved {saved}, skipped {skipped}, failed {len(failed)} of {total}.")
    if _in_docker():
        print("Files written to Docker volume 'hko-nowcast_nowcast-data' (/data).")
    else:
        print(f"Files written to '{output_dir}'")
    if failed:
        print(f"Failed timestamps ({len(failed)}): {', '.join(failed)}")


if __name__ == "__main__":
    main()
