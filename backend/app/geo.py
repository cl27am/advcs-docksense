"""Distances and travel-time estimates. No routing API: straight line x detour factor."""
import math

from . import config

EARTH_KM = 6371.0


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_KM * math.asin(math.sqrt(a))


def travel_minutes(lat1, lon1, lat2, lon2, kmh: float) -> float:
    return haversine_km(lat1, lon1, lat2, lon2) * config.DETOUR / kmh * 60


def ride_minutes(lat1, lon1, lat2, lon2) -> float:
    return travel_minutes(lat1, lon1, lat2, lon2, config.BIKE_KMH)


def walk_minutes(lat1, lon1, lat2, lon2) -> float:
    return travel_minutes(lat1, lon1, lat2, lon2, config.WALK_KMH)


def round_location(x: float | None) -> float | None:
    return None if x is None else round(float(x), config.LOCATION_ROUND)
