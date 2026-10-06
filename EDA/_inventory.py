"""Quick inventory of the locally available data for EDA planning.

Prints schemas, coverage and a few sample rows for each dataset so we know
what is actually usable for Task 1 and Task 3. Read-only.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parent.parent

STATIONS = ROOT / "HKO_Stations_Data"
CURRENTS = ROOT / "HKO_currents"
NOWCAST = ROOT / "HKO_nowcast_daily"
OM_DATA = ROOT / "OM_data"
OM_DAILY = ROOT / "OM_daily_data"


def line(title: str) -> None:
    print("\n" + "=" * 78)
    print(title)
    print("=" * 78)


line("HKO_Stations_Data")
files = sorted(STATIONS.glob("*/*.parquet"))
print(f"files: {len(files)}")
col_counts: Counter = Counter()
schemas = {}
years = sorted({p.parent.name for p in files})
stations = sorted({p.stem for p in files})
print(f"years: {years}")
print(f"stations: {len(stations)} -> {stations[:12]} ...")
for p in files:
    names = tuple(pq.read_schema(p).names)
    schemas[names] = schemas.get(names, 0) + 1
    for n in names:
        col_counts[n] += 1
print(f"distinct schemas: {len(schemas)}")
print("column frequency (how many files contain each column):")
for name, c in col_counts.most_common():
    print(f"  {c:4d}  {name}")
# sample a common station across a year to see values
sample = STATIONS / "2024_Stations" / "HKO.parquet"
if sample.exists():
    df = pq.read_table(sample).to_pandas()
    print(f"\nsample {sample.relative_to(ROOT)} shape={df.shape}")
    print("columns:", list(df.columns))
    print(df.head(3).to_string())

line("HKO_currents")
run_dirs = sorted(p for p in CURRENTS.glob("HKO_current_*") if p.is_dir())
print(f"run folders: {len(run_dirs)}")
for d in run_dirs:
    print(f"  {d.name}  files={len(list(d.glob('*.parquet')))}")

obs_runs = sorted(CURRENTS.glob("HKO_current_observations_*"))
fc_runs = sorted(CURRENTS.glob("HKO_current_forecasts_*"))
if obs_runs:
    d = obs_runs[-1]
    f = sorted(d.glob("*.parquet"))
    print(f"\nlatest observations {d.name}: {len(f)} files")
    if f:
        df = pq.read_table(f[0]).to_pandas()
        print("columns:", list(df.columns))
        print(df.head(2).to_string())
if fc_runs:
    d = fc_runs[-1]
    f = sorted(d.glob("*.parquet"))
    print(f"\nlatest forecasts {d.name}: {len(f)} files")
    if f:
        df = pq.read_table(f[0]).to_pandas()
        print("columns:", list(df.columns))
        print(f"rows in {f[0].name}: {len(df)}")
        print(df.head(2).to_string())
        print(df.tail(2).to_string())

line("HKO_nowcast_daily")
nc = sorted(NOWCAST.glob("*.parquet"))
print(f"day files: {len(nc)}")
if nc:
    print(f"range: {nc[0].stem} .. {nc[-1].stem}")
    df = pq.read_table(nc[-1]).to_pandas()
    print(f"sample {nc[-1].name} shape={df.shape}")
    print("columns:", list(df.columns))
    print(df.head(3).to_string())
    print("Date values sample:", df["Date"].unique()[:3] if "Date" in df else "n/a")

for label, folder in [("OM_data (hourly)", OM_DATA), ("OM_daily_data", OM_DAILY)]:
    line(label)
    fs = sorted(folder.glob("*.parquet"))
    print(f"files: {len(fs)}")
    for p in fs:
        md = pq.ParquetFile(p).metadata
        print(f"  {p.name}: rows={md.num_rows:,} cols={md.num_columns}")
    if fs:
        sch = pq.read_schema(fs[0])
        print("columns:", sch.names[:60])
        print("dtypes:", [str(t) for t in sch.types][:60])
