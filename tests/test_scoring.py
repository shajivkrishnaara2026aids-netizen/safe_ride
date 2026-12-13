"""
tests/test_scoring.py - Pytest unit tests for Safe Ride scoring rules and check-in lifecycle.
Verifies all scoring rules, Changes 1 & 2 (expired check-ins, late responses),
and Change 3 (Test 4 deviation and recovery).
"""

import sys
import os

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import pytest
from scoring import (
    RideSafetyMonitor,
    get_level,
    calculate_total_score,
    classify_reading,
    CHECKIN_TIMEOUT_SECONDS,
    STOP_READINGS_LIMIT,
)


def test_normal_ride_morning_and_night():
    """
    Morning normal ride = 0 (Green); Night normal ride = 25 (Green).
    """
    # Morning (time base = 0)
    morning_monitor = RideSafetyMonitor(time_base=0)
    morning_monitor.process_reading(1000.0, current_time=0)
    morning_monitor.process_reading(950.0, current_time=5)
    morning_monitor.process_reading(900.0, current_time=10)
    assert morning_monitor.total_score == 0
    assert morning_monitor.level == "Green"

    # Night (time base = 25)
    night_monitor = RideSafetyMonitor(time_base=25)
    night_monitor.process_reading(1000.0, current_time=0)
    night_monitor.process_reading(950.0, current_time=5)
    night_monitor.process_reading(900.0, current_time=10)
    assert night_monitor.total_score == 25
    assert night_monitor.level == "Green"


def test_morning_5_away_readings():
    """
    Morning, 5 away readings = 50 (Yellow).
    """
    monitor = RideSafetyMonitor(time_base=0)
    monitor.process_reading(1000.0, current_time=0)

    for i in range(1, 6):
        monitor.process_reading(1000.0 + i * 10, current_time=i * 5)

    assert monitor.away_streak == 5
    assert monitor.warning_points == 50
    assert monitor.total_score == 50
    assert monitor.level == "Yellow"


def test_night_5_away_readings():
    """
    Night, 5 away readings = 75 (Yellow).
    """
    monitor = RideSafetyMonitor(time_base=25)
    monitor.process_reading(1000.0, current_time=0)

    for i in range(1, 6):
        monitor.process_reading(1000.0 + i * 10, current_time=i * 5)

    assert monitor.away_streak == 5
    assert monitor.warning_points == 50
    assert monitor.total_score == 75
    assert monitor.level == "Yellow"


def test_morning_5_away_unanswered_score_checkin():
    """
    Morning, 5 away readings + unanswered score check-in = 80 (Red).
    Change 1: Unanswered check-in becomes expired and remains on screen.
    """
    monitor = RideSafetyMonitor(time_base=0)
    monitor.process_reading(1000.0, current_time=0)

    t = 0
    for i in range(1, 6):
        t += 5
        monitor.process_reading(1000.0 + i * 10, current_time=t)

    assert monitor.checkin_type == "score"
    checkin_start = monitor.checkin_start_time

    # Advance time past 30 seconds with no reply
    t = checkin_start + CHECKIN_TIMEOUT_SECONDS + 1
    monitor.check_timeout(current_time=t)

    assert monitor.warning_points == 80  # 50 + 30
    assert monitor.total_score == 80
    assert monitor.level == "Red"
    assert monitor.checkin_status == "expired"
    assert monitor.checkin_type == "score"  # NOT removed


def test_night_5_away_stop_60_unanswered_stop_checkin():
    """
    Night, 5 away readings + stop of 60 readings + unanswered stop check-in = 90 (Red).
    """
    monitor = RideSafetyMonitor(time_base=25)
    monitor.process_reading(1000.0, current_time=0)

    t = 0
    for i in range(1, 6):
        t += 5
        monitor.process_reading(1000.0 + i * 10, current_time=t)
    assert monitor.warning_points == 50

    if monitor.checkin_type == "score":
        monitor.respond_checkin("okay", current_time=t)

    stop_dist = 1000.0 + 50
    for _ in range(60):
        t += 5
        monitor.process_reading(stop_dist, current_time=t)

    assert monitor.stopped_counter == 60
    assert monitor.checkin_type == "stop"

    t += CHECKIN_TIMEOUT_SECONDS + 1
    monitor.check_timeout(current_time=t)

    assert monitor.stop_points == 15
    assert monitor.total_score == 90
    assert monitor.level == "Red"
    assert monitor.checkin_status == "expired"
    assert monitor.checkin_type == "stop"  # NOT removed


def test_two_away_then_progress_no_false_alarm():
    """
    2 away readings then progress = 0 points (no false alarm).
    """
    monitor = RideSafetyMonitor(time_base=0)
    monitor.process_reading(1000.0, current_time=0)
    monitor.process_reading(1020.0, current_time=5)   # away 1
    monitor.process_reading(1040.0, current_time=10)  # away 2
    assert monitor.away_streak == 2
    assert monitor.warning_points == 0

    monitor.process_reading(1010.0, current_time=15)  # progress!
    assert monitor.away_streak == 0
    assert monitor.warning_points == 0
    assert monitor.total_score == 0
    assert monitor.level == "Green"


def test_progress_lowers_warning_points_step_by_step():
    """
    After 5 away readings (50 points), each progress reading lowers
    warning points by 10 until 0, never below 0.
    """
    monitor = RideSafetyMonitor(time_base=0)
    monitor.process_reading(1000.0, current_time=0)
    for i in range(1, 6):
        monitor.process_reading(1000.0 + i * 20, current_time=i * 5)
    assert monitor.warning_points == 50

    if monitor.checkin_type == "score":
        monitor.respond_checkin("okay", current_time=25)

    expected = [40, 30, 20, 10, 0, 0]
    curr_dist = 1100.0
    t = 25
    for exp_pts in expected:
        t += 5
        curr_dist -= 20.0
        monitor.process_reading(curr_dist, current_time=t)
        assert monitor.warning_points == exp_pts
        assert monitor.warning_points >= 0


def test_stop_under_60_readings():
    """
    A stop under 60 readings opens no check-in and adds no points.
    """
    monitor = RideSafetyMonitor(time_base=0)
    monitor.process_reading(1000.0, current_time=0)

    for i in range(1, 59):
        monitor.process_reading(1000.0, current_time=i * 5)

    assert monitor.stopped_counter == 58
    assert monitor.checkin_type is None
    assert monitor.stop_points == 0
    assert monitor.warning_points == 0


def test_stop_60_readings_opens_checkin_sends_no_alert():
    """
    A stop of 60 readings opens a stop check-in and sends NO alert yet.
    """
    monitor = RideSafetyMonitor(time_base=0)
    monitor.process_reading(1000.0, current_time=0)

    for i in range(1, 61):
        monitor.process_reading(1000.0, current_time=i * 5)

    assert monitor.stopped_counter == 60
    assert monitor.checkin_type == "stop"
    assert "Your vehicle has stopped for more than 5 minutes" in monitor.checkin_message
    assert len(monitor.alerts_to_send) == 0


def test_stop_checkin_okay():
    """
    Stop check-in 'I'm okay' adds no points and sends no alert.
    """
    monitor = RideSafetyMonitor(time_base=0)
    monitor.process_reading(1000.0, current_time=0)
    for i in range(1, 61):
        monitor.process_reading(1000.0, current_time=i * 5)

    assert monitor.checkin_type == "stop"
    monitor.respond_checkin("okay", current_time=310)

    assert monitor.checkin_type is None
    assert monitor.stop_points == 0
    assert len(monitor.alerts_to_send) == 0


def test_stop_checkin_not_okay():
    """
    Stop check-in 'I'm NOT okay' sends an alert immediately.
    """
    monitor = RideSafetyMonitor(time_base=0)
    monitor.process_reading(1000.0, current_time=0)
    for i in range(1, 61):
        monitor.process_reading(1000.0, current_time=i * 5)

    monitor.respond_checkin("not_okay", current_time=310)

    assert monitor.checkin_type is None
    assert "Rider not okay" in monitor.alerts_to_send


def test_stop_checkin_no_reply():
    """
    Stop check-in with no reply adds 15 stop points once, sends an alert immediately,
    and changes status to expired without removing it.
    """
    monitor = RideSafetyMonitor(time_base=0)
    monitor.process_reading(1000.0, current_time=0)
    for i in range(1, 61):
        monitor.process_reading(1000.0, current_time=i * 5)

    monitor.check_timeout(current_time=300 + CHECKIN_TIMEOUT_SECONDS)

    assert monitor.stop_points == 15
    assert "No reply after stop" in monitor.alerts_to_send
    assert monitor.checkin_status == "expired"
    assert monitor.checkin_type == "stop"


def test_moving_again_after_stop_removes_stop_points():
    """
    Moving again after a stop removes the stop points.
    """
    monitor = RideSafetyMonitor(time_base=0)
    monitor.process_reading(1000.0, current_time=0)
    for i in range(1, 61):
        monitor.process_reading(1000.0, current_time=i * 5)

    monitor.check_timeout(current_time=300 + CHECKIN_TIMEOUT_SECONDS)
    assert monitor.stop_points == 15

    # Vehicle moves again (progress)
    monitor.process_reading(950.0, current_time=350)
    assert monitor.stopped_counter == 0
    assert monitor.stop_points == 0


def test_stop_checkin_opens_once_per_continuous_stop():
    """
    The stop check-in opens only once per continuous stop.
    """
    monitor = RideSafetyMonitor(time_base=0)
    monitor.process_reading(1000.0, current_time=0)
    for i in range(1, 61):
        monitor.process_reading(1000.0, current_time=i * 5)

    assert monitor.checkin_type == "stop"
    monitor.respond_checkin("okay", current_time=310)
    assert monitor.checkin_type is None

    # Stays stopped for readings 61 to 80
    for i in range(61, 81):
        monitor.process_reading(1000.0, current_time=i * 5)
        assert monitor.checkin_type is None


def test_score_never_exceeds_100():
    """
    The score never goes above 100.
    """
    score = calculate_total_score(time_base=25, warning_points=80, stop_points=15)
    assert score == 100

    monitor = RideSafetyMonitor(time_base=25)
    monitor.warning_points = 80
    monitor.stop_points = 15
    monitor.process_reading(1000.0, current_time=0)
    assert monitor.total_score <= 100


def test_alerts_single_automatic_and_emergency_always_allowed():
    """
    Only one automatic (Red) alert per ride;
    emergency alerts and SOS are always allowed.
    """
    monitor = RideSafetyMonitor(time_base=25)
    monitor.process_reading(1000.0, current_time=0)

    for i in range(1, 6):
        monitor.process_reading(1000.0 + i * 20, current_time=i * 5)

    monitor.check_timeout(current_time=30 + CHECKIN_TIMEOUT_SECONDS)
    assert "Red score" in monitor.alerts_to_send
    assert monitor.automatic_alert_sent is True

    monitor.process_reading(1120.0, current_time=80)
    assert "Red score" not in monitor.alerts_to_send

    monitor.trigger_sos()
    assert "SOS" in monitor.alerts_to_send


def test_level_boundaries():
    """
    Level boundaries: 30 = Green, 31 = Yellow, 75 = Yellow, 76 = Red.
    """
    assert get_level(0) == "Green"
    assert get_level(30) == "Green"
    assert get_level(31) == "Yellow"
    assert get_level(75) == "Yellow"
    assert get_level(76) == "Red"
    assert get_level(100) == "Red"


# =====================================================================
# Change 1 & Change 2 Tests
# =====================================================================

def test_unanswered_score_checkin_becomes_expired_and_not_removed():
    """
    Change 1: An unanswered score check-in becomes 'expired' after 30 seconds
    and is NOT removed.
    """
    monitor = RideSafetyMonitor(time_base=0)
    monitor.process_reading(1000.0, current_time=0)

    # 4 away readings -> streak 4 -> 40 points (Yellow)
    for i in range(1, 5):
        monitor.process_reading(1000.0 + i * 20, current_time=i * 5)

    assert monitor.checkin_type == "score"
    assert monitor.checkin_status == "open"
    start_t = monitor.checkin_start_time

    # Advance 30 seconds without response
    monitor.check_timeout(current_time=start_t + CHECKIN_TIMEOUT_SECONDS)

    assert monitor.checkin_status == "expired"
    assert monitor.checkin_type == "score"
    assert "30 points added" in monitor.checkin_message
    assert "Tap 'I'm okay' if you are safe." in monitor.checkin_message
    assert monitor.warning_points == 70  # 40 + 30


def test_no_reply_points_applied_only_once():
    """
    Change 1: No-reply points are applied only once for the same check-in.
    """
    monitor = RideSafetyMonitor(time_base=0)
    monitor.process_reading(1000.0, current_time=0)

    for i in range(1, 5):
        monitor.process_reading(1000.0 + i * 20, current_time=i * 5)

    start_t = monitor.checkin_start_time
    monitor.check_timeout(current_time=start_t + CHECKIN_TIMEOUT_SECONDS)
    assert monitor.warning_points == 70

    # Advance further: 40s, 50s, 60s
    monitor.check_timeout(current_time=start_t + 40)
    assert monitor.warning_points == 70

    monitor.check_timeout(current_time=start_t + 60)
    assert monitor.warning_points == 70


def test_late_okay_on_expired_score_checkin_removes_30_warning_points():
    """
    Change 2: Late 'I'm okay' on an expired score check-in removes exactly
    30 warning points and the score decreases by 30 (never below 0).
    """
    monitor = RideSafetyMonitor(time_base=0)
    monitor.process_reading(1000.0, current_time=0)

    for i in range(1, 5):
        monitor.process_reading(1000.0 + i * 20, current_time=i * 5)

    start_t = monitor.checkin_start_time
    monitor.check_timeout(current_time=start_t + CHECKIN_TIMEOUT_SECONDS)
    assert monitor.warning_points == 70
    assert monitor.total_score == 70

    # Rider clicks "I'm okay" late
    monitor.respond_checkin("okay", current_time=start_t + 45)

    assert monitor.warning_points == 40  # 70 - 30
    assert monitor.total_score == 40
    assert monitor.level == "Yellow"
    assert monitor.checkin_type is None
    assert monitor.checkin_status is None


def test_late_okay_on_expired_stop_checkin_removes_15_stop_points():
    """
    Change 2: Late 'I'm okay' on an expired stop check-in removes exactly
    15 stop points and sends NO new alert.
    """
    monitor = RideSafetyMonitor(time_base=0)
    monitor.process_reading(1000.0, current_time=0)

    for i in range(1, 61):
        monitor.process_reading(1000.0, current_time=i * 5)

    # Expire stop check-in
    monitor.check_timeout(current_time=300 + CHECKIN_TIMEOUT_SECONDS)
    assert monitor.stop_points == 15
    assert monitor.checkin_status == "expired"
    assert "No reply after stop" in monitor.alerts_to_send

    # Clear cycle alerts
    monitor.alerts_to_send = []

    # Rider clicks "I'm okay" late
    msg = monitor.respond_checkin("okay", current_time=360)

    assert monitor.stop_points == 0  # removed 15 stop points
    assert monitor.total_score == 0
    assert len(monitor.alerts_to_send) == 0  # NO new alert sent
    assert msg == "Alert was already sent. Rider confirmed safe."
    assert monitor.checkin_type is None


def test_late_okay_does_not_cancel_earlier_alert():
    """
    Change 2: Late 'I'm okay' does not cancel the earlier alert
    (the automatic_alert_sent flag stays True).
    """
    monitor = RideSafetyMonitor(time_base=25)
    monitor.process_reading(1000.0, current_time=0)

    # 5 away readings: warning 50, night base 25 -> 75
    for i in range(1, 6):
        monitor.process_reading(1000.0 + i * 20, current_time=i * 5)

    # Score checkin times out -> 50 + 30 = 80 warning points + 25 = 100 Red
    monitor.check_timeout(current_time=25 + CHECKIN_TIMEOUT_SECONDS)
    assert monitor.level == "Red"
    assert monitor.automatic_alert_sent is True

    # Rider answers late "I'm okay"
    monitor.respond_checkin("okay", current_time=70)

    assert monitor.total_score == 75  # 100 - 30 = 70 or 25 + 50 = 75
    assert monitor.automatic_alert_sent is True  # Flag stays True!


def test_late_not_okay_does_not_send_duplicate_alert():
    """
    Change 2: Late 'I'm NOT okay' does not send a duplicate alert
    for the same check-in if one was already sent.
    """
    monitor = RideSafetyMonitor(time_base=0)
    monitor.process_reading(1000.0, current_time=0)

    for i in range(1, 61):
        monitor.process_reading(1000.0, current_time=i * 5)

    # Times out -> sends emergency alert
    monitor.check_timeout(current_time=300 + CHECKIN_TIMEOUT_SECONDS)
    assert "No reply after stop" in monitor.alerts_to_send
    monitor.alerts_to_send = []

    # Rider clicks "I'm NOT okay" on the expired stop check-in
    msg = monitor.respond_checkin("not_okay", current_time=350)
    assert len(monitor.alerts_to_send) == 0  # No duplicate alert sent
    assert msg == "Alert already sent"


def test_while_expired_checkin_open_no_new_checkin_opens():
    """
    Change 1: While an expired check-in is on screen, do not open another check-in
    (only one at a time).
    """
    monitor = RideSafetyMonitor(time_base=0)
    monitor.process_reading(1000.0, current_time=0)

    for i in range(1, 5):
        monitor.process_reading(1000.0 + i * 20, current_time=i * 5)

    # Score checkin times out -> expired
    monitor.check_timeout(current_time=20 + CHECKIN_TIMEOUT_SECONDS)
    assert monitor.checkin_status == "expired"
    assert monitor.checkin_type == "score"

    # Now vehicle stops for 60 readings
    for i in range(60):
        monitor.process_reading(1080.0, current_time=60 + i * 5)

    # Stop check-in should NOT open because expired score check-in is still active
    assert monitor.checkin_type == "score"
    assert monitor.pending_stop_checkin is True

    # When rider finally responds to the expired check-in:
    monitor.respond_checkin("okay", current_time=400)

    # Now the queued stop check-in opens!
    assert monitor.checkin_type == "stop"
    assert monitor.checkin_status == "open"


def test_test4_data_five_away_and_five_progress():
    """
    Change 3: Test 4 data behaviour:
    5 away readings give warning points 50, then 5 progress readings
    give 40, 30, 20, 10, 0.
    """
    monitor = RideSafetyMonitor(time_base=0)
    monitor.process_reading(1000.0, current_time=0)

    # 5 consecutive away readings
    for i in range(1, 6):
        monitor.process_reading(1000.0 + i * 25, current_time=i * 5)

    assert monitor.away_streak == 5
    assert monitor.warning_points == 50
    assert monitor.total_score == 50
    assert monitor.level == "Yellow"

    # Presenter clicks "I'm okay" on score check-in
    if monitor.checkin_type:
        monitor.respond_checkin("okay", current_time=25)

    # 5 progress readings decrease warning points: 40, 30, 20, 10, 0
    expected = [40, 30, 20, 10, 0]
    dist = 1125.0
    t = 25
    for exp_pts in expected:
        t += 5
        dist -= 25.0
        monitor.process_reading(dist, current_time=t)
        assert monitor.warning_points == exp_pts

    assert monitor.warning_points == 0
    assert monitor.total_score == 0
    assert monitor.level == "Green"


def test_on_time_okay_adds_no_points_and_sends_no_alert():
    """
    Change 2: An on-time 'I'm okay' (before 30 seconds) works exactly
    as before: no points added, no alert.
    """
    monitor = RideSafetyMonitor(time_base=0)
    monitor.process_reading(1000.0, current_time=0)

    for i in range(1, 5):
        monitor.process_reading(1000.0 + i * 20, current_time=i * 5)

    assert monitor.checkin_status == "open"
    assert monitor.warning_points == 40

    # On-time response at 5 seconds after opening
    monitor.respond_checkin("okay", current_time=monitor.checkin_start_time + 5)

    assert monitor.checkin_type is None
    assert monitor.checkin_status is None
    assert monitor.warning_points == 40  # NO timeout points added
    assert len(monitor.alerts_to_send) == 0  # NO alert sent
