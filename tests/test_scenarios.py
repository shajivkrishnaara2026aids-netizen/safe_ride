"""
tests/test_scenarios.py - Integration tests for the 4 generated demo CSV files.
Verifies that:
- Test 1 stays Green.
- Test 2 shows no alert and the score stays Green / drops back.
- Test 3 shows stop check-in at 60 stopped readings, and:
  - "I'm okay" sends no alert.
  - "I'm NOT okay" sends an emergency alert.
  - No reply sends an alert and adds 15 stop points.
- Test 4 (Deviation and recovery): away streak reaches 50 pts, then decreases to 0.
"""

import sys
import os

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import pytest
from utils import load_route_csv, haversine_distance
from scoring import RideSafetyMonitor, CHECKIN_TIMEOUT_SECONDS


def test_scenario_1_stays_green():
    """Test 1: Normal ride must stay Green throughout with 0 warning points."""
    csv_path = os.path.join(PROJECT_ROOT, "data", "test1_normal.csv")
    coords = load_route_csv(csv_path)
    assert coords is not None and len(coords) >= 40

    dest = coords[-1]
    monitor = RideSafetyMonitor(time_base=0)

    for i, pt in enumerate(coords):
        dist = haversine_distance(pt, dest)
        monitor.process_reading(dist, current_time=i * 5)
        assert monitor.level == "Green"
        assert monitor.warning_points == 0
        assert monitor.stop_points == 0
        assert len(monitor.alerts_to_send) == 0

    assert monitor.total_score == 0
    assert monitor.level == "Green"


def test_scenario_2_detour_no_alert_and_drops_back():
    """
    Test 2: Detour scenario moves away for exactly 2 readings,
    so away streak reaches 2 (< 3) and adds 0 points.
    No alert is ever triggered and score stays Green.
    """
    csv_path = os.path.join(PROJECT_ROOT, "data", "test2_detour.csv")
    coords = load_route_csv(csv_path)
    assert coords is not None and len(coords) >= 40

    dest = coords[-1]
    monitor = RideSafetyMonitor(time_base=0)

    max_streak = 0
    for i, pt in enumerate(coords):
        dist = haversine_distance(pt, dest)
        monitor.process_reading(dist, current_time=i * 5)
        max_streak = max(max_streak, monitor.away_streak)
        assert len(monitor.alerts_to_send) == 0

    assert max_streak == 2  # exactly 2 readings away
    assert monitor.warning_points == 0
    assert monitor.total_score == 0
    assert monitor.level == "Green"


def test_scenario_3_stop_checkin_okay():
    """
    Test 3: Wrong direction + stop scenario.
    Vehicle stops for >= 60 readings.
    At 60 readings, stop check-in opens.
    Tapping "I'm okay" sends no alert and adds no points.
    When moving again, warning points decrease.
    """
    csv_path = os.path.join(PROJECT_ROOT, "data", "test3_wrong_direction.csv")
    coords = load_route_csv(csv_path)
    assert coords is not None and len(coords) >= 40

    dest = coords[-1]
    monitor = RideSafetyMonitor(time_base=0)

    stop_checkin_seen = False

    for i, pt in enumerate(coords):
        dist = haversine_distance(pt, dest)
        t = i * 5
        monitor.process_reading(dist, current_time=t)

        # When score check-in opens during away streak, rider says okay
        if monitor.checkin_type == "score":
            monitor.respond_checkin("okay", current_time=t)

        # When stop check-in opens, rider says okay
        if monitor.checkin_type == "stop":
            stop_checkin_seen = True
            assert "Your vehicle has stopped for more than 5 minutes" in monitor.checkin_message
            monitor.respond_checkin("okay", current_time=t)
            assert monitor.stop_points == 0
            assert len(monitor.alerts_to_send) == 0

    assert stop_checkin_seen is True
    # At the end, vehicle made progress back towards destination
    assert monitor.warning_points < 50
    assert monitor.stop_points == 0


def test_scenario_3_stop_checkin_not_okay_sends_alert():
    """
    Test 3 with rider responding 'I'm NOT okay' to stop check-in.
    Emergency alert must be sent immediately.
    """
    csv_path = os.path.join(PROJECT_ROOT, "data", "test3_wrong_direction.csv")
    coords = load_route_csv(csv_path)
    dest = coords[-1]
    monitor = RideSafetyMonitor(time_base=0)

    alert_sent_on_not_okay = False

    for i, pt in enumerate(coords):
        dist = haversine_distance(pt, dest)
        t = i * 5
        monitor.process_reading(dist, current_time=t)

        if monitor.checkin_type == "score":
            monitor.respond_checkin("okay", current_time=t)

        if monitor.checkin_type == "stop":
            monitor.respond_checkin("not_okay", current_time=t)
            if "Rider not okay" in monitor.alerts_to_send or "Not okay" in monitor.alerts_to_send:
                alert_sent_on_not_okay = True
            break

    assert alert_sent_on_not_okay is True


def test_scenario_3_stop_checkin_unanswered_sends_alert_and_adds_15_points():
    """
    Test 3 with no response to stop check-in.
    Must add 15 stop points, send emergency alert, and stay expired on screen.
    """
    csv_path = os.path.join(PROJECT_ROOT, "data", "test3_wrong_direction.csv")
    coords = load_route_csv(csv_path)
    dest = coords[-1]
    monitor = RideSafetyMonitor(time_base=0)

    stop_checkin_timed_out = False

    for i, pt in enumerate(coords):
        dist = haversine_distance(pt, dest)
        t = i * 5
        monitor.process_reading(dist, current_time=t)

        if monitor.checkin_type == "score":
            monitor.respond_checkin("okay", current_time=t)

        if monitor.checkin_type == "stop":
            # Simulate 30s timeout
            monitor.check_timeout(current_time=t + CHECKIN_TIMEOUT_SECONDS + 1)
            if monitor.stop_points == 15 and "No reply after stop" in monitor.alerts_to_send:
                stop_checkin_timed_out = True
            assert monitor.checkin_status == "expired"
            break

    assert stop_checkin_timed_out is True


def test_scenario_4_deviation_and_recovery():
    """
    Change 3: Test 4 (Deviation and recovery scenario).
    8 readings getting closer to the destination,
    then exactly 5 consecutive readings moving AWAY,
    then at least 12 readings getting closer again until destination.
    No stops.
    Score rises to 50 (Yellow) and then falls step by step to time base (0).
    """
    csv_path = os.path.join(PROJECT_ROOT, "data", "test4_deviation_recovery.csv")
    coords = load_route_csv(csv_path)
    assert coords is not None and len(coords) >= 45

    dest = coords[-1]
    monitor = RideSafetyMonitor(time_base=0)

    max_score = 0
    for i, pt in enumerate(coords):
        dist = haversine_distance(pt, dest)
        t = i * 5
        monitor.process_reading(dist, current_time=t)
        max_score = max(max_score, monitor.total_score)

        # When score check-in opens during deviation, presenter taps "I'm okay"
        if monitor.checkin_type == "score":
            monitor.respond_checkin("okay", current_time=t)

    assert max_score == 50, f"Expected peak score 50, got {max_score}"
    assert monitor.warning_points == 0
    assert monitor.total_score == 0
    assert monitor.level == "Green"
