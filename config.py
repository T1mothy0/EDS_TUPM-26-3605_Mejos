"""Project settings for the Engineering Data Analytics project.

Student : TUPM-26-3605, Mejos
Topic   : IND-03  Effluent Cooling Rates (Industrial Process and Waste)
"""
import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# ---- Project identity ----
STUDENT_NUMBER = "TUPM-26-3605"
SURNAME = "Mejos"
TOPIC_ID = "IND-03"
PROJECT_TITLE = ("Influent-to-Effluent Temperature Change in Small "
                 "Wastewater Package Plants")

# ---- Dataset ----
RAW_FILE = os.path.join(BASE_DIR, "data", "Wastewater_package_plants.xlsx")
RAW_SHEET = "Wastewater parameters"
CLEAN_FILE = os.path.join(BASE_DIR, "data", "cleaned_data.csv")
DATASET_URL = "https://researchdata.se/en/catalogue/dataset/2023-17-1/1"
DATASET_NAME = ("Wastewater influent and effluent concentrations from "
                "on-site package plants in Northern Sweden and Finland")
# Write the real license here after you read the dataset page.
DATASET_LICENSE = "https://researchdata.se/en/catalogue/dataset/2023-17-1/1"

# Columns that must exist in the raw file
REQUIRED_COLUMNS = [
    "Facility",
    "Date_sampling",
    "Wastewater_type",
    "Air_temperature_(°C)",
    "Wastewater_temperature_(°C)",
]

# ---- Unique filter (change these to change the subset) ----
# Only these facilities are kept.
FILTER_FACILITIES = ["ASC", "ASF1", "ASF2", "ASF3", "TF",
                     "RBC", "SBR1", "SBR2", "SBR3", "SBR4", "SBR5"]
FILTER_START = "2019-01-01"
FILTER_END = "2021-12-31"

# ---- Cleaning rules ----
MAX_PAIR_LAG_DAYS = 3        # effluent sample must be 0 to 3 days after influent
TEMP_MIN = 0.0               # valid water temperature range in degrees C
TEMP_MAX = 40.0
LAST_VALID_YEAR = 2021       # dates after this year are treated as typing errors

# ---- Output folders ----
OUT_STATIC = os.path.join(BASE_DIR, "outputs", "static")
OUT_ANIM = os.path.join(BASE_DIR, "outputs", "animations")
OUT_TABLES = os.path.join(BASE_DIR, "outputs", "tables")
