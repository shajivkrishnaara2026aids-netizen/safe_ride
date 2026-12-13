"""
tests/test_utils_and_alert.py - Tests for utils.py (distance, time base, CSV loading).
"""

import sys
import os

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import pytest
from utils import haversine_distance, get_time_base, load_route_csv


def test_haversine_distance_zero():
    """Distance between same point should be 0."""
    coord = (11.0168, 76.9558)
    assert haversine_distance(coord, coord) == 0.0


def test_haversine_distance_known():
    """Distance between Coimbatore Gandhipuram and Airport is approx 9.6 km."""
    p1 = (11.0168, 76.9558)
    p2 = (11.0300, 77.0434)
    dist = haversine_distance(p1, p2)
    assert 9000 < dist < 11000  # Between 9 km and 11 km


def test_get_time_base():
    """Test all time base values."""
    assert get_time_base("Morning") == 0
    assert get_time_base("Afternoon") == 5
    assert get_time_base("Evening") == 10
    assert get_time_base("Night") == 25
    assert get_time_base("Unknown") == 0


def test_load_route_csv_existing():
    """Load sample CSV file."""
    csv_path = os.path.join(PROJECT_ROOT, "data", "test1_normal.csv")
    coords = load_route_csv(csv_path)
    assert coords is not None
    assert len(coords) >= 40
    assert isinstance(coords[0], tuple)
