"""
utils.py - Utility functions for Safe Ride app.
Provides distance calculation (Haversine), time base lookup, and CSV loading.
"""

import math
import os
import pandas as pd


def haversine_distance(coord1, coord2) -> float:
    """
    Calculate the great circle distance between two (lat, lon) points in metres.
    Uses the standard Haversine formula.
    """
    lat1, lon1 = coord1
    lat2, lon2 = coord2
    radius_earth_m = 6371000.0  # Earth's radius in metres

    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_lambda = math.radians(lon2 - lon1)

    a = (math.sin(delta_phi / 2.0) ** 2 +
         math.cos(phi1) * math.cos(phi2) * (math.sin(delta_lambda / 2.0) ** 2))
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))

    return radius_earth_m * c


def get_time_base(time_of_day: str) -> int:
    """
    Return the time-of-day base points according to Rule 7:
    - Morning (5 AM - 12 PM): 0
    - Afternoon (12 PM - 5 PM): 5
    - Evening (5 PM - 9 PM): 10
    - Night (9 PM - 5 AM): 25
    """
    mapping = {
        "Morning": 0,
        "Afternoon": 5,
        "Evening": 10,
        "Night": 25,
    }
    return mapping.get(time_of_day, 0)


def load_route_csv(file_path: str):
    """
    Load ride coordinates from a CSV file.
    Returns a list of (lat, lon) tuples, or None if the file does not exist.
    """
    if not os.path.exists(file_path):
        return None
    df = pd.read_csv(file_path)
    if "lat" not in df.columns or "lon" not in df.columns:
        raise ValueError("CSV must contain 'lat' and 'lon' columns")
    return list(zip(df["lat"].astype(float), df["lon"].astype(float)))
