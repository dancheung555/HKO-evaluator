"""Task 3 EDA - how rare is rainstorm-level rain, and when does it happen?

Rain is only available on grids (Open-Meteo ERA5 reanalysis, 2020-2025, and the
HKO gridded nowcast, 2022-06 onward), because the station feed carries no rain.
We quantify rarity (class imbalance), seasonality, time of day, and space, then
cross-check the two independent rainfall sources.
"""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from eda_common import EDA, MONTHS, NOWCAST, OM_DATA, OM_DAILY, plt, save, tiny_ax

RESULTS = EDA / "results"
YEARS = [2020, 2021, 2022, 2023, 2024, 2025]
THRESH = [0.1, 5, 10, 20, 30, 50, 70]

# ---- Open-Meteo hourly rainfall -------------------------------------------
monthly = None
diurnal = None
point_sum = None
total = 0
ge = {t: 0 for t in THRESH}
sample = []

for y in YEARS:
    t = pq.read_table(OM_DATA / f"OM_{y}.parquet",
                      columns=["latitude", "longitude", "time", "precipitation"]).to_pandas()
    t["time"] = pd.to_datetime(t["time"])
    p = t["precipitation"].astype("float64")
    total += len(p)
    for thr in THRESH:
        ge[thr] += int((p >= thr).sum())
    sample.append(p.sample(min(200_000, len(p)), random_state=0).to_numpy())

    t["month"] = t["time"].dt.month
    t["hour"] = t["time"].dt.hour
    for thr in (30, 50, 70):
        t[f"ge{thr}"] = (p >= thr).astype(int)
    mon = t.groupby("month").agg(precip_sum=("precipitation", "sum"),
                                 n=("precipitation", "size"),
                                 ge30=("ge30", "sum"), ge50=("ge50", "sum"),
                                 ge70=("ge70", "sum"))
    monthly = mon if monthly is None else monthly.add(mon, fill_value=0)

    d = t.groupby("hour")["precipitation"].agg(["sum", "size"])
    diurnal = d if diurnal is None else diurnal.add(d, fill_value=0)

    pt = t.groupby(["latitude", "longitude"])["precipitation"].sum()
    point_sum = pt if point_sum is None else point_sum.add(pt, fill_value=0)
    print(f"  {y}: {len(t):,} grid-hours, max hourly precip {p.max():.1f} mm")

samp = np.concatenate(sample)
print(f"\nOpen-Meteo hourly precipitation over {total:,} grid-hours")
for thr in THRESH:
    frac = ge[thr] / total
    print(f"  >= {thr:>4} mm/h: {ge[thr]:>8,}  ({frac*100:.4f}%  ~1 in {1/frac:,.0f})")

# distribution figure
pos = samp[(samp > 0) & (samp < 100)]
fig, ax = plt.subplots(figsize=(6.4, 3.2))
ax.hist(np.log10(pos), bins=60, color="#2c7fb8")
ax.set_xlabel("log10 hourly precipitation (mm)"); ax.set_ylabel("grid-hours")
ax.set_title(f"Rain is a heavy-tailed minority: only {(samp>0).mean()*100:.1f}% of hours are wet")
tiny_ax(ax)
save(fig, "fig_rain_om_hourly_dist.png")

# seasonality
monthly["mean_mm_per_gridhour"] = monthly["precip_sum"] / monthly["n"]
fig, ax = plt.subplots(figsize=(7, 3.4))
ax.bar(monthly.index, monthly["mean_mm_per_gridhour"], color="#1f78b4", label="mean mm/h")
ax2 = ax.twinx()
ax2.plot(monthly.index, monthly["ge30"], "-o", color="#c0392b", label="hours >= 30 mm/h")
ax.set_xticks(range(1, 13)); ax.set_xticklabels(MONTHS)
ax.set_ylabel("Mean grid-hour rain (mm)"); ax2.set_ylabel("Grid-hours >= 30 mm/h")
ax.set_title("A sharp wet season: rain and rainstorm hours both peak in summer")
ax2.grid(False)
tiny_ax(ax); tiny_ax(ax2)
save(fig, "fig_rain_om_seasonal.png")

# diurnal
diurnal["mean"] = diurnal["sum"] / diurnal["size"]
fig, ax = plt.subplots(figsize=(6.4, 3.0))
ax.plot(diurnal.index, diurnal["mean"], "-o", color="#6a51a3")
ax.set_xlabel("Hour of day (local)"); ax.set_ylabel("Mean grid-hour rain (mm)")
ax.set_title("Afternoon-to-evening maximum: when flash flooding is most likely")
tiny_ax(ax)
save(fig, "fig_rain_om_diurnal.png")
peak_hour = int(diurnal["mean"].idxmax())
print(f"\nwettest hour of day: {peak_hour:02d}:00  "
      f"(driest: {int(diurnal['mean'].idxmin()):02d}:00)")
print(f"wettest month: {MONTHS[int(monthly['mean_mm_per_gridhour'].idxmax())-1]}, "
      f"driest: {MONTHS[int(monthly['mean_mm_per_gridhour'].idxmin())-1]}")

# spatial
pt = point_sum.reset_index()
pt["annual_mm"] = pt["precipitation"] / len(YEARS)
fig, ax = plt.subplots(figsize=(6, 5))
sc = ax.scatter(pt["longitude"], pt["latitude"], c=pt["annual_mm"], cmap="YlGnBu", s=55)
fig.colorbar(sc, label="Mean annual rain (mm)")
ax.set_xlabel("Longitude (E)"); ax.set_ylabel("Latitude (N)")
ax.set_title("Mean annual rainfall is not uniform across the 0.1-degree grid")
tiny_ax(ax)
save(fig, "fig_rain_om_spatial.png")
print(f"annual rain range across grid: {pt['annual_mm'].min():.0f}-{pt['annual_mm'].max():.0f} mm")

# ---- HKO nowcast daily (rainfall-only, higher resolution) ------------------
frames = []
skipped = 0
for f in sorted(NOWCAST.glob("*.parquet")):
    try:
        frames.append(pq.read_table(f, columns=["Date", "Latitude (degree)",
                                                "Longitude (degree)", "Max Rainfall (mm)"]).to_pandas())
    except Exception:
        skipped += 1
nc_all = pd.concat(frames, ignore_index=True)
nc_all["day"] = pd.to_datetime(nc_all["Date"])
nc_all["month"] = nc_all["day"].dt.month
nc_all = nc_all.rename(columns={"Latitude (degree)": "lat", "Longitude (degree)": "lon",
                                "Max Rainfall (mm)": "maxmm"})
print(f"\nnowcast: {nc_all['day'].nunique()} days, {len(nc_all):,} cell-days "
      f"({nc_all['day'].min().date()}..{nc_all['day'].max().date()}); skipped {skipped}")
print(f"nowcast grid bounds: lat {nc_all['lat'].min():.2f}..{nc_all['lat'].max():.2f}, "
      f"lon {nc_all['lon'].min():.2f}..{nc_all['lon'].max():.2f}")

# Surprise: the 121x121 grid reaches far outside Hong Kong, so a naive
# "wettest cell in the grid" is not Hong Kong rain. Restrict to an HK box.
HK_BOX = (nc_all["lat"].between(22.15, 22.60)) & (nc_all["lon"].between(113.80, 114.45))
print(f"cells inside the HK box: {HK_BOX.mean()*100:.1f}%")

fig, ax = plt.subplots(figsize=(5, 4.6))
ax.scatter(nc_all["lon"], nc_all["lat"], s=2, color="#bdbdbd", label="all nowcast cells")
ax.scatter(nc_all.loc[HK_BOX, "lon"], nc_all.loc[HK_BOX, "lat"], s=2,
           color="#238b45", label="HK box used")
ax.set_xlabel("Longitude (E)"); ax.set_ylabel("Latitude (N)")
ax.set_title("The nowcast grid covers far more than Hong Kong")
ax.legend()
tiny_ax(ax)
save(fig, "fig_nowcast_grid_extent.png")

nc = nc_all[HK_BOX].copy()

fig, axes = plt.subplots(1, 2, figsize=(8.6, 3.3))
axes[0].hist(nc["maxmm"].clip(upper=40), bins=60, color="#238b45")
axes[0].set_yscale("log")
axes[0].set_xlabel("Daily cell max 30-min rain (mm)"); axes[0].set_ylabel("cell-days (log)")
axes[0].set_title("Most cell-days are dry; heavy tails are rare")
bym = nc.groupby("month")["maxmm"].apply(lambda s: (s >= 15).mean() * 100)
axes[1].bar(bym.index, bym.values, color="#d94801")
axes[1].set_xticks(range(1, 13)); axes[1].set_xticklabels(MONTHS, fontsize=8)
axes[1].set_ylabel("% cell-days >= 15 mm/30min")
axes[1].set_title("Nowcast heavy cells by month")
for a in axes:
    tiny_ax(a)
save(fig, "fig_nowcast_daily_max.png")

for thr, lab in [(15, "Amber-equiv (>=15 mm/30min)"), (25, "Red-equiv"), (35, "Black-equiv")]:
    print(f"  nowcast HK cell-days >= {thr} mm/30min: "
          f"{(nc['maxmm'] >= thr).mean()*100:.4f}%  ({lab})")

# ---- cross-source agreement ----------------------------------------------
omd = pd.concat([
    pq.read_table(OM_DAILY / f"OM_daily_{y}.parquet",
                  columns=["date", "latitude", "longitude", "precipitation_max"]).to_pandas()
    for y in (2022, 2023)
], ignore_index=True)
omd["day"] = pd.to_datetime(omd["date"])
om_hk = omd.groupby("day")["precipitation_max"].max()          # wettest grid cell per day
nc_hk = nc.groupby("day")["maxmm"].max()                       # wettest nowcast cell per day
joint = pd.concat([om_hk.rename("om"), nc_hk.rename("nc")], axis=1).dropna()
joint = joint[(joint.index >= nc["day"].min()) & (joint.index <= nc["day"].max())]
print(f"\ncross-source days: {len(joint)}")
if len(joint) > 5:
    r = joint["om"].corr(joint["nc"])
    print(f"daily HK-wide max: OM(hourly) vs nowcast(30-min) correlation r = {r:.2f}")
    fig, ax = plt.subplots(figsize=(4.6, 4.2))
    ax.scatter(joint["om"], joint["nc"], s=16, alpha=0.5, color="#0b6e4f")
    lim = max(joint["om"].max(), joint["nc"].max())
    ax.plot([0, lim], [0, lim], "k--", linewidth=1)
    ax.set_xlabel("Open-Meteo daily max hourly rain (mm)")
    ax.set_ylabel("Nowcast daily max 30-min rain (mm)")
    ax.set_title("Two independent rain sources broadly agree on heavy days")
    tiny_ax(ax)
    save(fig, "fig_rain_crosscheck.png")

summary = {
    "om_grid_hours": int(total),
    "om_pct_wet": round(float((samp > 0).mean() * 100), 2),
    "om_pct_ge30": round(float(ge[30] / total * 100), 5),
    "om_pct_ge50": round(float(ge[50] / total * 100), 5),
    "om_pct_ge70": round(float(ge[70] / total * 100), 6),
    "om_hours_ge30": int(ge[30]),
    "wettest_hour": peak_hour,
    "wettest_month": MONTHS[int(monthly["mean_mm_per_gridhour"].idxmax()) - 1],
    "driest_month": MONTHS[int(monthly["mean_mm_per_gridhour"].idxmin()) - 1],
    "nowcast_days": int(nc["day"].nunique()),
    "nowcast_pct_celldays_ge15": round(float((nc["maxmm"] >= 15).mean() * 100), 3),
    "nowcast_pct_celldays_ge25": round(float((nc["maxmm"] >= 25).mean() * 100), 4),
    "crosscheck_days": int(len(joint)),
    "crosscheck_r": round(float(joint["om"].corr(joint["nc"])), 2) if len(joint) > 5 else None,
}
(RESULTS / "task3_rain.json").write_text(json.dumps(summary, indent=2))
print("\nwrote EDA/results/task3_rain.json")
