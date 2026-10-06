"""Task 1 EDA - the OCF forecast side that we can actually see today.

We have only the forecasts the cron has captured since 2026-10-04 (a handful of
runs in ~20 hours), not the historical 9-day archive, and the OCF feed carries
no rain amount. So this file characterises the forecast's structure, how much it
changes between consecutive runs, and a small real forecast-vs-observation check.
"""

from __future__ import annotations

import json

import numpy as np
import pandas as pd

from eda_common import EDA, load_forecast_runs, load_observation_runs, plt, save, tiny_ax

RESULTS = EDA / "results"

fc = load_forecast_runs()
print(f"forecast rows: {len(fc):,}  runs: {fc['Run'].nunique()}  "
      f"stations: {fc['Code'].nunique()}")
print("runs:", sorted(fc["Run"].unique()))
print(f"valid range: {fc['Valid'].min()} .. {fc['Valid'].max()}")
print(f"lead hours: {fc['Lead_h'].min():.0f} .. {fc['Lead_h'].max():.0f}")
print("missing temperature:", fc["Temperature (C)"].isna().mean().round(4))
past = int((fc["Lead_h"] < 0).sum())
print(f"rows with a past valid time (feed glitch): {past}")

# ---- structure: diurnal cycle by lead day ---------------------------------
fc = fc[fc["Lead_h"] >= 0].copy()
latest = fc[fc["Run"] == fc["Run"].max()].copy()
latest["LeadDay"] = np.ceil(latest["Lead_h"] / 24).astype(int)
latest["Hour"] = latest["Valid"].dt.hour
by_lead = (latest.groupby(["LeadDay", "Hour"])["Temperature (C)"]
           .mean().reset_index())

fig, ax = plt.subplots(figsize=(7, 3.6))
for ld in sorted(by_lead["LeadDay"].unique()):
    sub = by_lead[by_lead["LeadDay"] == ld]
    ax.plot(sub["Hour"], sub["Temperature (C)"], marker=".", label=f"lead day {ld}")
ax.set_xlabel("Hour of day (forecast valid time)")
ax.set_ylabel("Mean forecast temp (C)")
ax.set_title("One run, nine days of hourly temperature: the shape is stable far out")
ax.legend(ncol=3, fontsize=8)
tiny_ax(ax)
save(fig, "fig_forecast_diurnal.png")

# ---- revisions between consecutive runs -----------------------------------
runs = sorted(fc["Run_dt"].unique())
revisions = []
for r1, r2 in zip(runs[:-1], runs[1:]):
    a = fc[fc["Run_dt"] == r1][["Code", "Valid", "Temperature (C)", "Lead_h"]]
    b = fc[fc["Run_dt"] == r2][["Code", "Valid", "Temperature (C)"]]
    m = a.merge(b, on=["Code", "Valid"], suffixes=("_1", "_2"))
    m["revision"] = m["Temperature (C)_2"] - m["Temperature (C)_1"]
    m["gap_h"] = (r2 - r1) / np.timedelta64(1, "h")
    revisions.append(m)
rev = pd.concat(revisions, ignore_index=True) if revisions else pd.DataFrame()
if not rev.empty:
    print(f"\nmatched forecast pairs between consecutive runs: {len(rev):,}")
    print(f"mean |revision|: {rev['revision'].abs().mean():.2f}C  "
          f"max |revision|: {rev['revision'].abs().max():.2f}C")

    fig, axes = plt.subplots(1, 2, figsize=(8.5, 3.3))
    axes[0].hist(rev["revision"].dropna(), bins=25, color="#2471a3")
    axes[0].set_title("Change in forecast temp between runs")
    axes[0].set_xlabel("Revision (C)"); axes[0].set_ylabel("Pairs")
    rev["lead_bin"] = (rev["Lead_h"] // 24).astype(int)
    mabs = rev.groupby("lead_bin")["revision"].apply(lambda s: s.abs().mean())
    axes[1].plot(mabs.index, mabs.values, "-o", color="#c0392b")
    axes[1].set_title("Mean |revision| by lead day")
    axes[1].set_xlabel("Lead day of the earlier issue"); axes[1].set_ylabel("|revision| (C)")
    for a in axes:
        tiny_ax(a)
    save(fig, "fig_forecast_revisions.png")

# ---- a small real validity check ------------------------------------------
obs = load_observation_runs()
obs = obs.rename(columns={"Code": "Code", "Temperature (C)": "obs_temp"})
obs = obs.dropna(subset=["obs_temp"]).copy()
# Observations are tz-aware (+08:00); forecasts use naive Hong Kong local time.
obs["Observed"] = pd.to_datetime(obs["Observed"]).dt.tz_localize(None)
obs["Valid"] = obs["Observed"].dt.floor("h")
obs_u = (obs.sort_values("Observed")
         .drop_duplicates(["Code", "Valid"], keep="last")[["Code", "Valid", "obs_temp"]])
print(f"\nunique station-hours observed: {len(obs_u)}")

pairs = []
for _, row in obs_u.iterrows():
    cand = fc[(fc["Code"] == row["Code"]) & (fc["Valid"] == row["Valid"])
              & (fc["Run_dt"] <= row["Valid"])]
    if cand.empty:
        continue
    best = cand.sort_values("Run_dt").iloc[-1]
    pairs.append({"Code": row["Code"], "Valid": row["Valid"],
                  "obs": row["obs_temp"], "fc": best["Temperature (C)"],
                  "lead_h": best["Lead_h"]})
val = pd.DataFrame(pairs)
if not val.empty:
    val["err"] = val["fc"] - val["obs"]
    print(f"forecast-vs-observation pairs: {len(val)}")
    print(f"bias (fc-obs): {val['err'].mean():.2f}C   MAE: {val['err'].abs().mean():.2f}C")
    fig, ax = plt.subplots(figsize=(4.6, 4.4))
    ax.scatter(val["obs"], val["fc"], s=28, alpha=0.7, color="#1a5276")
    lo = min(val["obs"].min(), val["fc"].min()) - 1
    hi = max(val["obs"].max(), val["fc"].max()) + 1
    ax.plot([lo, hi], [lo, hi], "k--", linewidth=1, label="perfect")
    ax.set_xlabel("Observed temp (C)"); ax.set_ylabel("Latest forecast temp (C)")
    ax.set_title("Forecast vs observation (tiny sample)")
    ax.legend()
    tiny_ax(ax)
    save(fig, "fig_forecast_vs_obs.png")

summary = {
    "forecast_runs": int(fc["Run"].nunique()),
    "forecast_stations": int(fc["Code"].nunique()),
    "forecast_rows": int(len(fc)),
    "valid_min": str(fc["Valid"].min()),
    "valid_max": str(fc["Valid"].max()),
    "rows_past_valid": past,
    "mean_abs_revision_C": round(float(rev["revision"].abs().mean()), 2) if not rev.empty else None,
    "validity_pairs": int(len(val)),
    "validity_bias_C": round(float(val["err"].mean()), 2) if not val.empty else None,
    "validity_mae_C": round(float(val["err"].abs().mean()), 2) if not val.empty else None,
}
(RESULTS / "task1_forecasts.json").write_text(json.dumps(summary, indent=2))
print("\nwrote EDA/results/task1_forecasts.json")
