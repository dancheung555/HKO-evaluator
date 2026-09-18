import pandas as pd
import numpy as np
import sys
import os


df = pd.read_csv('open_meteo_2025.csv')

df = df.drop(columns=['showers'])


# what do you want me to clean lmk <3
# i'd gladly clean some OM data
# just not so glad to clean HKO data haha...
