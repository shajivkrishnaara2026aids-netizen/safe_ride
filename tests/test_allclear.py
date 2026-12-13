"""
tests/test_allclear.py - Unit tests for the Safe Ride all-clear follow-up message feature.
All network calls are strictly mocked. No real SMS is ever sent.
"""

import sys
import os
from unittest.mock import patch, MagicMock

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import pytest
from alert import (
    format_allclear_sms,
    send_allclear_sms,
    AllClearTracker,
)


def test_allclear_text_format_and_length():
    """
    Rule 5: Text format:
    'SAFE RIDE UPDATE: The rider has confirmed they are SAFE. Please ignore the earlier alert. Score: <score> (<level>). Location: https://www.google.com/maps?q=LAT,LON'
    Must be under 300 characters.
    """
    msg = format_allclear_sms(
        score=75,
        level="Yellow",
        lat=11.016800,
        lon=76.955800,
    )
    assert len(msg) < 300, f"SMS too long ({len(msg)} chars)"
    assert "SAFE RIDE UPDATE: The rider has confirmed they are SAFE. Please ignore the earlier alert." in msg
    assert "Score: 75 (Yellow)." in msg
    assert "Location: https://www.google.com/maps?q=11.016800,76.955800" in msg


def test_late_okay_after_alert_sends_exactly_one_all_clear():
    """
    Rule 1 & Rule 7:
    If an alert was already sent (e.g. Red score, 'I'm NOT okay', unanswered stop, or SOS)
    and the rider taps 'I'm okay' on an expired check-in, send ONE all-clear message.
    """
    tracker = AllClearTracker()
    tracker.record_alert()  # Alert was already sent

    with patch("alert.send_alert_sms") as mock_send:
        mock_send.return_value = (True, "Sent (SID: SM123)")

        # First late "I'm okay"
        success, info, body = send_allclear_sms(
            to_number="+919876543210",
            score=45,
            level="Yellow",
            lat=11.0168,
            lon=76.9558,
            tracker=tracker,
        )

        assert success is True
        assert "SAFE RIDE UPDATE: The rider has confirmed they are SAFE." in body
        mock_send.assert_called_once()

        # Calling again (e.g. repeated late tap) sends NONE (only one all-clear per alert)
        success2, info2, body2 = send_allclear_sms(
            to_number="+919876543210",
            score=35,
            level="Yellow",
            lat=11.0168,
            lon=76.9558,
            tracker=tracker,
        )
        assert success2 is False
        assert mock_send.call_count == 1  # Still exactly one!


def test_late_okay_with_no_alert_sends_none():
    """
    Rule 3: Never send an all-clear if no alert was sent.
    Tapping late "I'm okay" when no alert was sent does NOT send an all-clear.
    """
    tracker = AllClearTracker()
    # No alert was recorded!
    assert tracker.can_send_allclear is False

    with patch("alert.send_alert_sms") as mock_send:
        success, info, body = send_allclear_sms(
            to_number="+919876543210",
            score=40,
            level="Yellow",
            lat=11.0168,
            lon=76.9558,
            tracker=tracker,
        )

        assert success is False
        mock_send.assert_not_called()


def test_on_time_okay_sends_none():
    """
    Rule 3: An on-time "I'm okay" (before 30 seconds) sends no all-clear.
    Even if an alert had been sent previously, on-time checkin does not dispatch an all-clear.
    """
    tracker = AllClearTracker()
    tracker.record_alert()

    with patch("alert.send_alert_sms") as mock_send:
        # On-time okay flow does not call send_allclear_sms; tracker remains unaffected
        is_expired = False
        if is_expired and tracker.can_send_allclear:
            send_allclear_sms("+919876543210", 30, "Green", 11.0, 76.0, tracker=tracker)

        mock_send.assert_not_called()
        # Tracker still retains ability to send all-clear via button or subsequent late okay
        assert tracker.can_send_allclear is True


def test_im_safe_now_button_sends_one_all_clear_and_then_disappears():
    """
    Rule 2: "I'm safe now - send all-clear" appears after any alert has been sent
    and no all-clear has been sent since. It sends the same all-clear message and disappears.
    """
    tracker = AllClearTracker()

    # Before alert: button does not appear
    assert tracker.can_send_allclear is False

    # Alert happens (e.g. SOS or Red score)
    tracker.record_alert()
    assert tracker.can_send_allclear is True  # Button appears!

    with patch("alert.send_alert_sms") as mock_send:
        mock_send.return_value = (True, "Sent (SID: SM456)")

        # User taps "I'm safe now - send all-clear"
        success, info, body = send_allclear_sms(
            to_number="+919876543210",
            score=30,
            level="Green",
            lat=11.0168,
            lon=76.9558,
            tracker=tracker,
        )

        assert success is True
        mock_send.assert_called_once()

        # Button disappears!
        assert tracker.can_send_allclear is False

        # Tapping again sends none
        success2, _, _ = send_allclear_sms(
            to_number="+919876543210",
            score=30,
            level="Green",
            lat=11.0168,
            lon=76.9558,
            tracker=tracker,
        )
        assert success2 is False
        assert mock_send.call_count == 1


def test_second_alert_allows_second_all_clear():
    """
    Rule 4: Send only one all-clear per alert.
    If a new alert is sent later, a new all-clear is allowed after it.
    """
    tracker = AllClearTracker()

    # 1. First alert sent
    tracker.record_alert()
    assert tracker.can_send_allclear is True

    with patch("alert.send_alert_sms") as mock_send:
        mock_send.return_value = (True, "Sent (SID: SM1)")

        # Send first all-clear
        success1, _, _ = send_allclear_sms(
            "+919876543210", 50, "Yellow", 11.0168, 76.9558, tracker=tracker
        )
        assert success1 is True
        assert tracker.can_send_allclear is False
        assert mock_send.call_count == 1

        # 2. Second alert sent later (e.g. rider hits SOS again or Red score)
        tracker.record_alert()
        assert tracker.can_send_allclear is True  # Allowed again!

        # Send second all-clear
        success2, _, _ = send_allclear_sms(
            "+919876543210", 30, "Green", 11.0168, 76.9558, tracker=tracker
        )
        assert success2 is True
        assert tracker.can_send_allclear is False
        assert mock_send.call_count == 2


def test_failed_send_does_not_crash_the_app():
    """
    Rule 6: If the all-clear cannot be sent (no credentials, Twilio trial template mode,
    or a failure), show the full text on screen and add it to message log. Never crash.
    """
    tracker = AllClearTracker()
    tracker.record_alert()

    # Missing credentials / exception from Twilio
    with patch("alert.send_alert_sms", side_effect=RuntimeError("Network or credential failure")):
        success, info, body = send_allclear_sms(
            to_number="+919876543210",
            score=50,
            level="Yellow",
            lat=11.0168,
            lon=76.9558,
            tracker=tracker,
        )

        assert success is False
        assert "error" in info.lower()
        # Body text is still returned so the app can display it on screen in a green box!
        assert "SAFE RIDE UPDATE: The rider has confirmed they are SAFE." in body
