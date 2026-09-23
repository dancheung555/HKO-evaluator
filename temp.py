import pandas as pd
import numpy as np
import os

# df = pd.read_csv("HKO_standard_codes.csv")


# lats = df["Latitude (N)"]
# longs = df["Longitude (E)"]
# # print(lats)
# # print(max(lats))
# # print(min(lats))
# # print(max(longs))
# # print(min(longs))

# INCREMENT = 0.1
# MIN_LAT = 22.00
# MAX_LAT = 22.80
# MIN_LON = 113.70
# MAX_LON = 114.00

# locations = [(round(x, 1),round(y, 1))
#     for x in np.arange(MIN_LAT, MAX_LAT+INCREMENT, INCREMENT)
#     for y in np.arange(MIN_LON, MAX_LON+INCREMENT, INCREMENT)]

# for i in range(len(locations)):
#     print(locations[i])


stations_dir = "raw_data/2024_Stations"

header_only = []
for fname in sorted(os.listdir(stations_dir)):
    if not fname.endswith(".csv"):
        continue
    fpath = os.path.join(stations_dir, fname)
    with open(fpath, "r") as f:
        lines = f.readlines()
    # A header-only file has exactly 1 line (the header) or only empty lines
    non_empty = [ln for ln in lines if ln.strip()]
    if len(non_empty) <= 1:
        header_only.append(fname)

print("CSV files containing only a header:")
for name in header_only:
    print(name)
