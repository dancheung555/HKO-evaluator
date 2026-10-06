"""Task 1 EDA - what the station ground truth actually looks like.

Focus: coverage, seasonal cycle, the urban/coastal temperature gradient, and
how often hot days occur. These set the bar a temperature forecast must clear.
"""

from __future__ import annotations

import json

import numpy as np
import pandas as pd

from eda_common import EDA, MONTHS, load_station_temps, plt, save, tiny_ax

RESULTS = EDA / "results"
RESULTS.mkdir(exist_ok=True)

df = load_station_temps()
print(f"station temperature rows: {len(df):,}")
print(f"stations: {df['Station_Code'].nunique()}  "
      f"dates: {df['Date'].min().date()} .. {df['Date'].max().date()}")

# ---- coverage -------------------------------------------------------------
per_year = df.groupby("Year").agg(rows=("Mean_Temp_C", "size"),
                                  stations=("Station_Code", "nunique"),
                                  days=("Date", "nunique"))
print("\ncoverage by year:\n", per_year.to_string())

missing = df[["Max_Temp_C", "Min_Temp_C", "Mean_Temp_C"]].isna().mean()
print("\nfraction missing:\n", missing.to_string())

# ---- seasonal cycle -------------------------------------------------------
seasonal = df.groupby("Month")["Mean_Temp_C"].agg(["mean", "std"])
q = df.groupby("Month")["Mean_Temp_C"].quantile([0.25, 0.75]).unstack()

fig, ax = plt.subplots(figsize=(7, 3.4))
ax.plot(seasonal.index, seasonal["mean"], "-o", color="#c0392b", label="mean daily temp")
ax.fill_between(q.index, q[0.25], q[0.75], color="#c0392b", alpha=0.15,
                label="middle 50% across stations/days")
ax.set_xticks(range(1, 13))
ax.set_xticklabels(MONTHS)
ax.set_ylabel("Temperature (C)")
ax.set_title("Hong Kong daily mean temperature - a clean May-September peak")
ax.legend()
tiny_ax(ax)
save(fig, "fig_temp_seasonal.png")

# wet/dry contrast from data rather than textbooks
wet = df[df["Month"].isin([5, 6, 7, 8, 9])]["Mean_Temp_C"].mean()
dry = df[~df["Month"].isin([5, 6, 7, 8, 9])]["Mean_Temp_C"].mean()
monthly = df.groupby("Month")["Mean_Temp_C"].mean()
print(f"\nmean temp May-Sep: {wet:.1f}C  vs rest: {dry:.1f}C")
print("hottest month:", MONTHS[int(monthly.idxmax()) - 1],
      f"({monthly.max():.1f}C); coolest:", MONTHS[int(monthly.idxmin()) - 1],
      f"({monthly.min():.1f}C)")

# ---- station map ----------------------------------------------------------
station = df.groupby("Station_Code").agg(
    lat=("Latitude", "first"), lon=("Longitude", "first"),
    mean_max=("Max_Temp_C", "mean"), mean_range=("Daily_Range_C", "mean"),
    n=("Mean_Temp_C", "size"))
fig, ax = plt.subplots(figsize=(6, 5))
sc = ax.scatter(station["lon"], station["lat"], c=station["mean_max"],
                cmap="inferno", s=45, edgecolor="k", linewidth=0.4)
for code in ["HKO", "HKA", "CCH", "TKL", "HKS", "WGL", "KP", "SSP"]:
    if code in station.index:
        r = station.loc[code]
        ax.annotate(code, (r["lon"], r["lat"]), fontsize=8,
                    xytext=(3, 3), textcoords="offset points")
fig.colorbar(sc, label="Mean daily Max Temp (C)")
ax.set_xlabel("Longitude (E)")
ax.set_ylabel("Latitude (N)")
ax.set_title("Station network: a small urban/coastal temperature gradient")
tiny_ax(ax)
save(fig, "fig_station_map.png")

hottest = station["mean_max"].sort_values(ascending=False)
print("\nhottest stations (mean daily max):\n", hottest.head(4).to_string())
print("coolest stations:\n", hottest.tail(4).to_string())
print(f"warmest-coolest spread: {hottest.max() - hottest.min():.1f}C")

# ---- hot days -------------------------------------------------------------
hot = df.assign(hot33=df["Max_Temp_C"] >= 33, hot35=df["Max_Temp_C"] >= 35)
hot_year = hot.groupby("Year")[["hot33", "hot35"]].mean() * 100
hot_station = hot.groupby("Station_Code")[["hot33", "hot35"]].mean() * 100

fig, ax = plt.subplots(figsize=(6, 3.2))
x = np.arange(len(hot_year))
ax.bar(x - 0.2, hot_year["hot33"], width=0.4, color="#e67e22", label="Max >= 33C")
ax.bar(x + 0.2, hot_year["hot35"], width=0.4, color="#922b21", label="Max >= 35C")
ax.set_xticks(x)
ax.set_xticklabels(hot_year.index)
ax.set_ylabel("Share of station-days (%)")
ax.set_title("Hot days are a steady ~12% of station-days every year")
ax.legend()
tiny_ax(ax)
save(fig, "fig_hot_days.png")

print("\nshare of station-days >= 33C by year:\n", hot_year["hot33"].round(1).to_string())
print("\ntop stations by >= 33C share:\n", hot_station["hot33"].sort_values(ascending=False).head(5).round(1).to_string())

summary = {
    "rows": int(len(df)),
    "stations": int(df["Station_Code"].nunique()),
    "date_min": str(df["Date"].min().date()),
    "date_max": str(df["Date"].max().date()),
    "mean_temp_wet": round(float(wet), 2),
    "mean_temp_dry": round(float(dry), 2),
    "hottest_month": MONTHS[int(monthly.idxmax()) - 1],
    "hottest_month_temp": round(float(monthly.max()), 2),
    "coolest_month": MONTHS[int(monthly.idxmin()) - 1],
    "coolest_month_temp": round(float(monthly.min()), 2),
    "hottest_station": hottest.index[0],
    "coolest_station": hottest.index[-1],
    "station_spread_C": round(float(hottest.max() - hottest.min()), 2),
    "pct_stationdays_ge33_2020": round(float(hot_year.loc[2020, "hot33"]), 1),
    "pct_stationdays_ge33_2025": round(float(hot_year.loc[2025, "hot33"]), 1),
    "missing_mean_temp": round(float(missing["Mean_Temp_C"]), 4),
}
(RESULTS / "task1_stations.json").write_text(json.dumps(summary, indent=2))
print("\nwrote EDA/results/task1_stations.json")
