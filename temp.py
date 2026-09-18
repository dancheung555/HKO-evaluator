import pandas as pd
import numpy as np

df = pd.read_csv("HKO_standard_codes.csv")


lats = df["Latitude (N)"]
longs = df["Longitude (E)"]
# print(lats)
# print(max(lats))
# print(min(lats))
# print(max(longs))
# print(min(longs))

INCREMENT = 0.1
MIN_LAT = 22.00
MAX_LAT = 22.80
MIN_LON = 113.70
MAX_LON = 114.00

locations = [(round(x, 1),round(y, 1))
    for x in np.arange(MIN_LAT, MAX_LAT+INCREMENT, INCREMENT)
    for y in np.arange(MIN_LON, MAX_LON+INCREMENT, INCREMENT)]

for i in range(len(locations)):
    print(locations[i])
