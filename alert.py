"""
alert.py - SMS alert sending for Safe Ride using Twilio.
Reads credentials from st.secrets first, then from environment variables.
Never crashes the app: always returns (True, "Sent") or (False, "reason").

Functions & Classes:
  validate_and_format_phone  - validate / normalise a phone number to E.164
  format_alert_sms           - build an emergency alert SMS body
  format_allclear_sms        - build an all-clear SMS body
  get_allowed_numbers        - return the ALLOWED_PHONE_NUMBERS list (or None)
  send_alert_sms             - send via Twilio with graceful fallback
  AllClearTracker            - track alert / all-clear lifecycle
  send_allclear_sms          - send all-clear SMS with tracker enforcement
"""

import os
import re


# ---------------------------------------------------------------------------
# Helper: load a value from st.secrets safely (never crashes if file absent)
# ---------------------------------------------------------------------------
def _get_secret(key: str) -> str:
    """Return secret value from st.secrets or '' if unavailable."""
    try:
        import streamlit as st
        val = st.secrets.get(key)
        if val is not None:
            return str(val)
    except Exception:
        pass
    return ""


# ---------------------------------------------------------------------------
# Phone validation
# ---------------------------------------------------------------------------
def validate_and_format_phone(phone_input: str) -> str | None:
    """
    Validate phone number and convert to E.164 format.
    Accepts 10 digits (assumes +91) or full international format like +919876543210.
    Returns E.164 string on success, None on failure.
    """
    if not phone_input or not isinstance(phone_input, str):
        return None

    # Strip whitespace, hyphens, and parentheses
    clean = re.sub(r"[\s\-\(\)]", "", phone_input.strip())

    # Full international format: starts with +, followed by 10-15 digits
    if clean.startswith("+"):
        if re.match(r"^\+[1-9]\d{9,14}$", clean):
            return clean
        return None

    # 10 digits without country code -> assume India (+91)
    if clean.isdigit() and len(clean) == 10:
        return f"+91{clean}"

    return None


# ---------------------------------------------------------------------------
# SMS text formatter — emergency alert
# ---------------------------------------------------------------------------
def format_alert_sms(reason: str, score: int, level: str, lat: float, lon: float) -> str:
    """
    Format short, plain-text SMS (under 300 characters).
    'SAFE RIDE ALERT: Rider may need help. Reason: <reason>. Score: <score> (<level>).
     Location: https://www.google.com/maps?q=LAT,LON'
    Reason is one of: Red score / Rider not okay / No reply after stop / SOS
    """
    return (
        f"SAFE RIDE ALERT: Rider may need help. "
        f"Reason: {reason}. "
        f"Score: {score} ({level}). "
        f"Location: https://www.google.com/maps?q={lat:.6f},{lon:.6f}"
    )


# ---------------------------------------------------------------------------
# SMS text formatter — all-clear follow-up
# ---------------------------------------------------------------------------
def format_allclear_sms(score: int, level: str, lat: float, lon: float) -> str:
    """
    Format a short all-clear SMS (under 300 characters).
    'SAFE RIDE UPDATE: The rider has confirmed they are SAFE. Please ignore the
     earlier alert. Score: <score> (<level>).
     Location: https://www.google.com/maps?q=LAT,LON'
    Sent after the rider confirms safety following an earlier emergency alert.
    """
    return (
        f"SAFE RIDE UPDATE: The rider has confirmed they are SAFE. "
        f"Please ignore the earlier alert. "
        f"Score: {score} ({level}). "
        f"Location: https://www.google.com/maps?q={lat:.6f},{lon:.6f}"
    )


# ---------------------------------------------------------------------------
# All-Clear Tracker
# ---------------------------------------------------------------------------
class AllClearTracker:
    """
    Tracks alert and all-clear lifecycles.
    Rules:
    - Never send an all-clear if no alert was sent.
    - Send only one all-clear per alert.
    - If a new alert is sent later, a new all-clear is allowed after it.
    """

    def __init__(self):
        self.alert_count = 0
        self.allclear_count = 0

    def record_alert(self):
        """Called whenever an emergency alert is dispatched."""
        self.alert_count += 1

    @property
    def can_send_allclear(self) -> bool:
        """True if at least one alert was sent and no all-clear has been sent since."""
        return self.alert_count > self.allclear_count

    def record_allclear(self) -> bool:
        """
        Record that an all-clear was sent.
        Returns True if allowed (and increments allclear_count),
        or False if not allowed.
        """
        if not self.can_send_allclear:
            return False
        self.allclear_count += 1
        return True

    def reset(self):
        """Reset counters back to initial state."""
        self.alert_count = 0
        self.allclear_count = 0


# ---------------------------------------------------------------------------
# All-Clear sender
# ---------------------------------------------------------------------------
def send_allclear_sms(
    to_number: str,
    score: int,
    level: str,
    lat: float,
    lon: float,
    tracker: AllClearTracker | None = None,
) -> tuple[bool, str, str]:
    """
    Format and send an all-clear follow-up SMS using send_alert_sms.
    Enforces tracker rules if a tracker is passed.
    Returns (success: bool, info: str, body: str).
    Never crashes.
    """
    if tracker is not None and not tracker.can_send_allclear:
        return False, "No alert pending all-clear", ""

    body = format_allclear_sms(score=score, level=level, lat=lat, lon=lon)

    if tracker is not None:
        tracker.record_allclear()

    try:
        success, info = send_alert_sms(to_number, body)
        return success, info, body
    except Exception as e:
        return False, f"All-clear sending error: {str(e)}", body

def get_allowed_numbers() -> list[str] | None:
    """
    Return a list of E.164 numbers that may receive real SMS, or None if no
    restriction is configured (meaning all numbers are allowed).
    Reads ALLOWED_PHONE_NUMBERS from st.secrets first, then environment.
    Format: comma-separated E.164 strings, e.g. '+919876543210,+14155552671'.
    """
    raw = _get_secret("ALLOWED_PHONE_NUMBERS") or os.environ.get("ALLOWED_PHONE_NUMBERS", "")
    raw = raw.strip()
    if not raw:
        return None  # No restriction
    numbers = [n.strip() for n in raw.split(",") if n.strip()]
    return numbers if numbers else None


# ---------------------------------------------------------------------------
# SMS sender
# ---------------------------------------------------------------------------
def send_alert_sms(to_number: str, body: str) -> tuple[bool, str]:
    """
    Send an SMS using Twilio.
    Priority order for credentials: st.secrets -> environment variables.
    Never crashes the app; returns (True, "Sent...") or (False, "reason").

    Public demo safety: if ALLOWED_PHONE_NUMBERS is configured and to_number
    is not in the list, returns (False, "SMS is disabled for this number in
    the public demo") without calling Twilio.
    """
    # --- Read credentials: st.secrets first, then env vars ---
    account_sid = _get_secret("TWILIO_ACCOUNT_SID") or os.environ.get("TWILIO_ACCOUNT_SID", "")
    auth_token = _get_secret("TWILIO_AUTH_TOKEN") or os.environ.get("TWILIO_AUTH_TOKEN", "")
    from_number = _get_secret("TWILIO_FROM_NUMBER") or os.environ.get("TWILIO_FROM_NUMBER", "")

    if not account_sid or not auth_token or not from_number:
        return False, "Twilio credentials missing (set TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_FROM_NUMBER)"

    # --- Validate destination number ---
    validated_to = validate_and_format_phone(to_number)
    if not validated_to:
        return False, f"Invalid destination phone number: '{to_number}'"

    # --- Public demo safety: check allowed list ---
    allowed = get_allowed_numbers()
    if allowed is not None and validated_to not in allowed:
        return False, "SMS is disabled for this number in the public demo"

    # --- Send via Twilio ---
    try:
        from twilio.rest import Client
        client = Client(account_sid, auth_token)
        message = client.messages.create(
            body=body,
            from_=from_number,
            to=validated_to,
        )
        return True, f"Sent (SID: {message.sid})"
    except Exception as e:
        return False, f"Twilio error: {str(e)}"
