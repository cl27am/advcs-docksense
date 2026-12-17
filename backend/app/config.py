"""Settings, read from environment variables with sensible local defaults."""
import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = Path(os.environ.get("DOCKSENSE_DATA_DIR", REPO_ROOT / "data"))
DB_PATH = Path(os.environ.get("DOCKSENSE_DB", DATA_DIR / "docksense.db"))
MODEL_DIR = DATA_DIR / "models"
CALENDAR_OVERRIDES = DATA_DIR / "calendar_overrides.csv"

GBFS_BASE = os.environ.get("DOCKSENSE_GBFS_BASE", "https://gbfs.citibikenyc.com/gbfs/en")
STATION_STATUS_URL = f"{GBFS_BASE}/station_status.json"
STATION_INFO_URL = f"{GBFS_BASE}/station_information.json"

# Midtown Manhattan; Open-Meteo gives one forecast for the whole city.
WEATHER_LAT = 40.75
WEATHER_LON = -73.98
WEATHER_URL = "https://api.open-meteo.com/v1/forecast"
WEATHER_EVERY_S = 15 * 60

# Run the collectors inside the API process (set to 0 to run `python -m app.collect` separately).
COLLECT_IN_API = os.environ.get("DOCKSENSE_COLLECT", "1") == "1"

HORIZONS = (15, 30, 45, 60)  # minutes ahead the model predicts
GRID_MIN = 5                 # training grid, minutes
BIKE_KMH = 12.0              # average Citi Bike speed
WALK_KMH = 5.0
DETOUR = 1.3                 # street distance / straight-line distance
LOCATION_ROUND = 3           # decimals kept on user locations (~100 m)
EVENT_RETENTION_DAYS = 365
