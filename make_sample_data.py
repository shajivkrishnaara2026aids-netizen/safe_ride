"""
make_sample_data.py - Generates demo CSV files for Safe Ride.
City: Coimbatore, Tamil Nadu
Pickup: Gandhipuram (11.0168, 76.9558)
Destination: Coimbatore Airport (11.0300, 77.0434)
"""

import os
import pandas as pd
from utils import haversine_distance

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
PICKUP = (11.0168, 76.9558)
DESTINATION = (11.0300, 77.0434)


def interpolate_points(p1, p2, count):
    """Generate linear points between p1 and p2."""
    points = []
    lat1, lon1 = p1
    lat2, lon2 = p2
    for i in range(count):
        t = i / max(1, count - 1)
        lat = lat1 + t * (lat2 - lat1)
        lon = lon1 + t * (lon2 - lon1)
        points.append((round(lat, 6), round(lon, 6)))
    return points


def generate_test1_normal():
    """
    Test 1: Normal ride.
    Every reading moves steadily closer to the destination.
    50 readings.
    """
    points = interpolate_points(PICKUP, DESTINATION, 50)
    for i in range(1, len(points)):
        d_curr = haversine_distance(points[i], DESTINATION)
        d_prev = haversine_distance(points[i - 1], DESTINATION)
        assert d_curr < d_prev, f"Reading {i} must be closer than previous"
    return points


def generate_test2_detour():
    """
    Test 2: Detour scenario.
    Starts closer for 15 readings, moves away for EXACTLY 2 readings,
    then moves closer again until destination.
    Total 50 readings.
    """
    p_detour_start = (11.0205, 76.9800)
    part1 = interpolate_points(PICKUP, p_detour_start, 15)

    p_away1 = (11.0225, 76.9770)
    p_away2 = (11.0245, 76.9740)
    part2 = [p_away1, p_away2]

    part3 = interpolate_points(p_away2, DESTINATION, 33)

    points = part1 + part2 + part3[1:]

    d_before = haversine_distance(part1[-1], DESTINATION)
    d_away1 = haversine_distance(part2[0], DESTINATION)
    d_away2 = haversine_distance(part2[1], DESTINATION)
    d_after = haversine_distance(points[17], DESTINATION)

    assert d_away1 > d_before + 1, "Reading 15 must be away"
    assert d_away2 > d_away1 + 1, "Reading 16 must be away"
    assert d_after < d_away2 - 1, "Reading 17 must be progress"

    return points


def generate_test3_wrong_direction():
    """
    Test 3: Wrong direction + stop scenario.
    - Gets closer for 5 readings (progress).
    - Moves away for 8 readings (away streak reaches 5+, warning points = 50).
    - Stays at the SAME coordinate for 66 readings (stopped >= 60 -> stop check-in).
    - Moves closer to destination for 11 readings (resets stop, reduces warning points).
    Total 90 readings.
    """
    p_start = PICKUP
    p_turn = (11.0180, 76.9650)
    part1 = interpolate_points(p_start, p_turn, 5)

    part2 = []
    curr_lat, curr_lon = part1[-1]
    for _ in range(8):
        curr_lat -= 0.0015
        curr_lon -= 0.0015
        part2.append((round(curr_lat, 6), round(curr_lon, 6)))

    stop_point = part2[-1]
    part3 = [stop_point] * 66

    part4 = interpolate_points(stop_point, DESTINATION, 12)[1:]

    points = part1 + part2 + part3 + part4
    return points


def generate_test4_deviation_recovery():
    """
    Test 4: Deviation and recovery scenario (Change 3).
    At least 45 rows:
    - 8 readings getting closer to the destination
    - exactly 5 consecutive readings moving AWAY
    - at least 12 readings getting closer again until the end.
    No stops.
    """
    # 1. 8 readings getting closer to destination
    p_turn = (11.0210, 76.9800)
    part1 = interpolate_points(PICKUP, p_turn, 8)
    for i in range(1, len(part1)):
        d_curr = haversine_distance(part1[i], DESTINATION)
        d_prev = haversine_distance(part1[i - 1], DESTINATION)
        assert d_curr < d_prev - 1, f"Part 1 reading {i} must get closer"

    # 2. Exactly 5 consecutive readings moving AWAY
    part2 = []
    curr_lat, curr_lon = part1[-1]
    prev_d = haversine_distance(part1[-1], DESTINATION)
    for _ in range(5):
        curr_lat -= 0.0015
        curr_lon -= 0.0015
        p = (round(curr_lat, 6), round(curr_lon, 6))
        d = haversine_distance(p, DESTINATION)
        assert d > prev_d + 1, "Each step in Part 2 must strictly move away"
        prev_d = d
        part2.append(p)

    # 3. At least 12 readings getting closer again until the end (use 35)
    part3 = interpolate_points(part2[-1], DESTINATION, 35)[1:]
    for i in range(1, len(part3)):
        d_curr = haversine_distance(part3[i], DESTINATION)
        d_prev = haversine_distance(part3[i - 1], DESTINATION)
        assert d_curr < d_prev - 1, f"Part 3 reading {i} must get closer"

    points = part1 + part2 + part3
    assert len(points) >= 45, f"Must have at least 45 rows, got {len(points)}"
    return points


def create_all_sample_data():
    """Create data folder and write all 4 CSV files."""
    os.makedirs(DATA_DIR, exist_ok=True)

    files = {
        "test1_normal.csv": generate_test1_normal(),
        "test2_detour.csv": generate_test2_detour(),
        "test3_wrong_direction.csv": generate_test3_wrong_direction(),
        "test4_deviation_recovery.csv": generate_test4_deviation_recovery(),
    }

    for filename, points in files.items():
        filepath = os.path.join(DATA_DIR, filename)
        df = pd.DataFrame(points, columns=["lat", "lon"])
        df.to_csv(filepath, index=False)
        print(f"Created {filepath} ({len(points)} rows)")


if __name__ == "__main__":
    create_all_sample_data()
