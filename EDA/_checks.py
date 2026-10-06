"""Targeted data-quality checks that feed the EDA write-up. Read-only."""

from __future__ import annotations

import pandas as pd
import pyarrow.parquet as pq

from eda_common import NOWCAST, load_station_temps

print("== station table ==")
df = load_station_temps()
dupes = df.duplicated(["Station_Code", "Date"]).sum()
print(f"rows={len(df):,} stations={df['Station_Code'].nunique()} duplicate station-days={dupes}")
print(f"date span {df['Date'].min().date()}..{df['Date'].max().date()}")
per = df.groupby("Station_Code")["Date"].agg(["count", "min", "max"])
short = per[per["count"] < 2000]
print(f"stations with <2000 days: {len(short)} (of {len(per)})")
print(short.head(8).to_string())

print("\n== nowcast coordinates ==")
bad_lon = 0
bad_lat = 0
total = 0
example = None
n_stats = []
for f in sorted(NOWCAST.glob("*.parquet")):
    try:
        t = pq.read_table(f, columns=["Latitude (degree)", "Longitude (degree)", "N"]).to_pandas()
    except Exception:
        continue
    total += len(t)
    bl = t["Longitude (degree)"] < 100
    ba = (t["Latitude (degree)"] < 20.5) | (t["Latitude (degree)"] > 24.0)
    bad_lon += int(bl.sum())
    bad_lat += int(ba.sum())
    if example is None and bl.any():
        example = t[bl].head(1).to_dict("records")
    n_stats.append(t["N"])
print(f"cell-days scanned: {total:,}")
print(f"rows with longitude < 100E: {bad_lon:,} ({bad_lon/total*100:.4f}%)")
print(f"rows with latitude outside 20.5-24N: {bad_lat:,}")
if example:
    print("example bad row:", example)
ns = pd.concat(n_stats)
print(f"N (snapshots folded per cell-day): min={ns.min()} median={ns.median():.0f} "
      f"max={ns.max()}")
print(f"N == 0 cell-days: {(ns == 0).sum():,}")
