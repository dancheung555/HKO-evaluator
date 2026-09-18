# HKO-evaluator
Evaluate HKO weather forecasts (Task 1) and predict HKO extreme weather labels (Task 3)

## Data sources

- **HKO Open Data** - see lecture notes below; fetched by `data_getters/HKO_data_getter.py`.
- **Open-Meteo (ERA5 reanalysis)** - fetched by `data_getters/OM_data_getter.py`
  from a self-hosted Open-Meteo server (unlimited API calls). Start it with
  `docker compose up -d` inside `open-meteo/`; see `open-meteo/README.md`.
  Output is one CSV per year: `raw_data/OM_2024.csv`, `raw_data/OM_2025.csv`, ...


Provided by class lecture:
HKO Open Data: https://www.hko.gov.hk/en/abouthko/opendata_intro.htm
Temperature/Heat related:
Heat Index/10min, Wet Bulb Globe Temp/10min Sea Temperature, Dew Point Temperature, daily min/mean/max temp, UV index, solar radiation, bright sunshine (hrs), grass temperature
Rainfall/water related:
Evapotranspiration, cloud amount/day, daily total evaporation, rainfall/hour/station, 
Miscellaneous:
Lightning count, Hours of Reduced Visibility, Cyclone track data (position+intensity), mean pressure/day, sunrise/sunset time, tidal heights, wind direction/speed
