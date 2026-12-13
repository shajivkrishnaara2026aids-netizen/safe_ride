"""
tests/test_alert.py - Unit tests for Twilio SMS alerting and phone validation.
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
    validate_and_format_phone,
    format_alert_sms,
    send_alert_sms,
    get_allowed_numbers,
)


def test_phone_validation():
    """
    Phone validation:
    - '9876543210' becomes '+919876543210'
    - '+919876543210' stays
    - letters and short numbers are rejected
    """
    assert validate_and_format_phone("9876543210") == "+919876543210"
    assert validate_and_format_phone("+919876543210") == "+919876543210"
    assert validate_and_format_phone("+14155552671") == "+14155552671"

    # Formatting characters are stripped
    assert validate_and_format_phone("98765-43210") == "+919876543210"
    assert validate_and_format_phone("+91 98765 43210") == "+919876543210"

    # Rejected
    assert validate_and_format_phone("abcdefghij") is None
    assert validate_and_format_phone("12345") is None
    assert validate_and_format_phone("") is None
    assert validate_and_format_phone("phone1234567") is None
    assert validate_and_format_phone("+0123456789") is None  # invalid country code


def test_sms_text_length_and_content():
    """
    SMS text must be under 300 characters, plain text, and contain
    the Google Maps link and the reason.
    """
    for reason in ["Red score", "Rider not okay", "No reply after stop", "SOS"]:
        msg = format_alert_sms(
            reason=reason,
            score=85,
            level="Red",
            lat=11.016800,
            lon=76.955800,
        )
        assert len(msg) < 300, f"SMS too long ({len(msg)} chars)"
        assert "SAFE RIDE ALERT: Rider may need help." in msg
        assert f"Reason: {reason}." in msg
        assert "Score: 85 (Red)." in msg
        assert "Location: https://www.google.com/maps?q=11.016800,76.955800" in msg


def test_send_alert_sms_missing_credentials_fails_gracefully():
    """
    The send function must return (False, reason) and never crash
    when Twilio credentials are missing.
    """
    with patch.dict(os.environ, {}, clear=True):
        success, reason = send_alert_sms("+919876543210", "Test message")
        assert success is False
        assert "credentials missing" in reason.lower() or "twilio" in reason.lower()


def test_send_alert_sms_invalid_phone():
    """Returns False gracefully when destination phone number is invalid."""
    with patch.dict(os.environ, {
        "TWILIO_ACCOUNT_SID": "AC1234567890abcdef1234567890abcdef",
        "TWILIO_AUTH_TOKEN": "authtoken1234567890abcdef123456",
        "TWILIO_FROM_NUMBER": "+15005550006",
    }):
        success, reason = send_alert_sms("invalid-phone", "Test message")
        assert success is False
        assert "invalid" in reason.lower()


def test_send_alert_sms_mocked_success():
    """
    Ensure Twilio API is called correctly with mock and does not send real SMS.
    """
    with patch.dict(os.environ, {
        "TWILIO_ACCOUNT_SID": "AC_TEST_SID",
        "TWILIO_AUTH_TOKEN": "AUTH_TEST_TOKEN",
        "TWILIO_FROM_NUMBER": "+15005550006",
    }):
        with patch("twilio.rest.Client") as mock_client_cls:
            mock_client = MagicMock()
            mock_message = MagicMock()
            mock_message.sid = "SM_MOCK_123456"
            mock_client.messages.create.return_value = mock_message
            mock_client_cls.return_value = mock_client

            success, info = send_alert_sms("9876543210", "Test alert text")

            assert success is True
            assert "SM_MOCK_123456" in info
            mock_client.messages.create.assert_called_once_with(
                body="Test alert text",
                from_="+15005550006",
                to="+919876543210",
            )


def test_allowed_numbers_no_restriction():
    """When ALLOWED_PHONE_NUMBERS is not set, get_allowed_numbers returns None (no restriction)."""
    with patch.dict(os.environ, {}, clear=True):
        result = get_allowed_numbers()
        assert result is None


def test_allowed_numbers_restriction():
    """When ALLOWED_PHONE_NUMBERS is set, only those numbers are returned."""
    with patch.dict(os.environ, {
        "ALLOWED_PHONE_NUMBERS": "+919876543210,+14155552671",
    }):
        result = get_allowed_numbers()
        assert result == ["+919876543210", "+14155552671"]


def test_send_blocked_by_allowed_list():
    """SMS is blocked and returns False for numbers not in the allowed list."""
    with patch.dict(os.environ, {
        "TWILIO_ACCOUNT_SID": "AC_TEST_SID",
        "TWILIO_AUTH_TOKEN": "AUTH_TEST_TOKEN",
        "TWILIO_FROM_NUMBER": "+15005550006",
        "ALLOWED_PHONE_NUMBERS": "+919999999999",  # only this number allowed
    }):
        success, reason = send_alert_sms("+919876543210", "Test message")
        assert success is False
        assert "disabled" in reason.lower() or "public demo" in reason.lower()


def test_send_allowed_by_allowed_list():
    """SMS proceeds when to_number is in the allowed list."""
    with patch.dict(os.environ, {
        "TWILIO_ACCOUNT_SID": "AC_TEST_SID",
        "TWILIO_AUTH_TOKEN": "AUTH_TEST_TOKEN",
        "TWILIO_FROM_NUMBER": "+15005550006",
        "ALLOWED_PHONE_NUMBERS": "+919876543210",
    }):
        with patch("twilio.rest.Client") as mock_client_cls:
            mock_client = MagicMock()
            mock_message = MagicMock()
            mock_message.sid = "SM_ALLOW_TEST"
            mock_client.messages.create.return_value = mock_message
            mock_client_cls.return_value = mock_client

            success, info = send_alert_sms("+919876543210", "Allowed test")
            assert success is True
            assert "SM_ALLOW_TEST" in info
