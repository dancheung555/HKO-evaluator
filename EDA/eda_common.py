"""Shared helpers for the EDA under EDA/.

Loads the locally collected data, sets up plotting, and saves figures to
EDA/figures/. Nothing here is required for the pipeline; it is analysis only.
"""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402
import pyarrow.parquet as pq  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
EDA = Path(__file__).resolve().parent
FIG = EDA / "figures"
FIG.mkdir(exist_ok=True)

STATIONS = ROOT / "HKO_Stations_Data"
CURRENTS = ROOT / "HKO_currents"
NOWCAST = ROOT / "HKO_nowcast_daily"
OM_DATA = ROOT / "OM_data"
OM_DAILY = ROOT / "OM_daily_data"

plt.rcParams.update(
    {
        "figure.dpi": 120,
        "savefig.bbox": "tight",
        "axes.grid": True,
        "grid.alpha": 0.3,
        "font.size": 10,
    }
)

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
          "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def save(fig, name: str) -> Path:
    path = FIG / name
    fig.savefig(path)
    plt.close(fig)
    print(f"  wrote {path.relative_to(ROOT)}")
    return path


def tiny_ax(ax) -> None:
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)


def load_station_temps() -> pd.DataFrame:
    """All station daily temperature rows that actually carry temperatures.

    The station getter only ever returned temperature (and tide), never rain, so
    this is the true station ground-truth table.
    """
    frames = []
    for p in sorted(STATIONS.glob("*/*.parquet")):
        names = pq.read_schema(p).names
        if "Mean_Temp_C" not in names:
            continue
        cols = [c for c in ["Station_Code", "Latitude", "Longitude", "Date",
                            "Max_Temp_C", "Min_Temp_C", "Mean_Temp_C"] if c in names]
        frames.append(pq.read_table(p, columns=cols).to_pandas())
    df = pd.concat(frames, ignore_index=True)
    df["Date"] = pd.to_datetime(df["Date"])
    df["Year"] = df["Date"].dt.year
    df["Month"] = df["Date"].dt.month
    df["Daily_Range_C"] = df["Max_Temp_C"] - df["Min_Temp_C"]
    return df


def load_forecast_runs() -> pd.DataFrame:
    """All OCF 9-day hourly forecast rows across every collected run.

    Adds ``Run`` (folder timestamp) and ``Valid`` (forecast valid time).
    """
    frames = []
    for d in sorted(CURRENTS.glob("HKO_current_forecasts_*")):
        run = d.name.replace("HKO_current_forecasts_", "")
        for p in d.glob("*.parquet"):
            df = pq.read_table(
                p,
                columns=["Code", "Forecast Hour", "Temperature (C)",
                         "Wind Speed (km/h)", "Model Time"],
            ).to_pandas()
            df["Run"] = run
            frames.append(df)
    if not frames:
        return pd.DataFrame()
    out = pd.concat(frames, ignore_index=True)
    out["Valid"] = pd.to_datetime(out["Forecast Hour"], format="%Y%m%d%H")
    out["Run_dt"] = pd.to_datetime(out["Run"], format="%Y%m%d_%H%M%S")
    out["Lead_h"] = (out["Valid"] - out["Run_dt"]).dt.total_seconds() / 3600.0
    return out


def load_observation_runs() -> pd.DataFrame:
    """All rhrread current-observation rows across every collected run."""
    frames = []
    for d in sorted(CURRENTS.glob("HKO_current_observations_*")):
        run = d.name.replace("HKO_current_observations_", "")
        for p in d.glob("*.parquet"):
            df = pq.read_table(p).to_pandas()
            df["Run"] = run
            frames.append(df)
    if not frames:
        return pd.DataFrame()
    out = pd.concat(frames, ignore_index=True)
    out["Observed"] = pd.to_datetime(out["Recorded At"])
    return out
