"""
app.py - Streamlit User Interface for Safe Ride.
Strictly UI layer: imports logic from scoring.py, utils.py, and alert.py.

Cloud-deployment ready:
- Uses only relative paths (no hardcoded Windows absolute paths).
- Reads secrets from st.secrets (graceful fallback when file is absent).
- Auto-generates CSV data files on first run.
- Limits SMS to 5 per browser session for the public demo.
- Each visitor has isolated state via st.session_state (no shared module globals).
- Mobile-friendly single-column layout with large touch buttons.
"""

import os
import time
import pandas as pd
import folium
from streamlit_folium import st_folium
import streamlit as st

from scoring import (
    READING_SECONDS,
    MIN_CHANGE_METRES,
    STOP_READINGS_LIMIT,
    CHECKIN_TIMEOUT_SECONDS,
    RECHECK_SECONDS,
    PROGRESS_REDUCTION,
    classify_reading,
    get_level,
    calculate_total_score,
)
from utils import haversine_distance, get_time_base, load_route_csv
from alert import (
    format_alert_sms,
    format_allclear_sms,
    send_alert_sms,
    send_allclear_sms,
    validate_and_format_phone,
    AllClearTracker,
)
import make_sample_data

# ---------------------------------------------------------------------------
# Page configuration
# ---------------------------------------------------------------------------
st.set_page_config(
    page_title="Safe Ride — Rider Safety Monitoring",
    page_icon="🛡️",
    layout="wide",
)

# ---------------------------------------------------------------------------
# Relative paths — works both locally and on Streamlit Community Cloud
# ---------------------------------------------------------------------------
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")

# ---------------------------------------------------------------------------
# Auto-generate CSV data files if the data/ folder is empty or missing.
# This makes a fresh Cloud deployment work without a manual step.
# ---------------------------------------------------------------------------
_csv_names = [
    "test1_normal.csv",
    "test2_detour.csv",
    "test3_wrong_direction.csv",
    "test4_deviation_recovery.csv",
]
_any_missing = any(
    not os.path.exists(os.path.join(DATA_DIR, name)) for name in _csv_names
)
if _any_missing:
    try:
        make_sample_data.create_all_sample_data()
    except Exception as _e:
        st.warning(f"Could not auto-generate CSV data: {_e}")

# ---------------------------------------------------------------------------
# SMS rate limit: allow at most 5 real SMS per browser session (public safety)
# ---------------------------------------------------------------------------
SMS_LIMIT_PER_SESSION = 5


# =====================================================================
# State Initialization — ALL ride data lives in st.session_state.
# No module-level mutable variables are shared between visitors.
# =====================================================================
def init_session_state():
    """Set default values for every key used in the app."""
    defaults = {
        "current_index": 0,
        "streak": 0,
        "stopped_counter": 0,
        "warning_points": 0,
        "stop_points": 0,
        "total_score": 0,
        "level": "Green",
        "checkin_type": None,          # 'stop', 'score', or None
        "checkin_status": None,        # 'open', 'expired', or None
        "checkin_start_time": None,
        "checkin_message": "",
        "checkin_points_added": 0,     # points added on timeout
        "checkin_alert_sent": False,   # whether alert was sent for this check-in
        "stop_checkin_triggered": False,
        "pending_stop_checkin": False,
        "last_score_checkin_closed_time": None,
        "alert_sent": False,           # automatic Red alert sent flag
        "running": False,
        "ride_finished": False,
        "log": ["Ready to start. Choose settings in sidebar and click 'Start Ride'."],
        "time_base": 0,
        "prev_dist": None,
        "readings_history": [],
        "route_coords": [],
        "active_alert": None,
        "last_reading_time": 0.0,
        "pickup_name": "Gandhipuram, Coimbatore",
        "dest_name": "Coimbatore Airport, Peelamedu",
        "trusted_contact": "",
        # SMS rate-limit counter: increments every time a real SMS is sent
        "sms_sent_count": 0,
        "allclear_tracker": AllClearTracker(),
        "active_allclear": None,
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value


init_session_state()


def reset_ride_state():
    """Reset all ride-specific parameters back to fresh state."""
    st.session_state.current_index = 0
    st.session_state.streak = 0
    st.session_state.stopped_counter = 0
    st.session_state.warning_points = 0
    st.session_state.stop_points = 0
    st.session_state.total_score = st.session_state.time_base
    st.session_state.level = get_level(st.session_state.time_base)
    st.session_state.checkin_type = None
    st.session_state.checkin_status = None
    st.session_state.checkin_start_time = None
    st.session_state.checkin_message = ""
    st.session_state.checkin_points_added = 0
    st.session_state.checkin_alert_sent = False
    st.session_state.stop_checkin_triggered = False
    st.session_state.pending_stop_checkin = False
    st.session_state.last_score_checkin_closed_time = None
    st.session_state.alert_sent = False
    st.session_state.running = False
    st.session_state.ride_finished = False
    st.session_state.prev_dist = None
    st.session_state.readings_history = []
    st.session_state.active_alert = None
    st.session_state.active_allclear = None
    if "allclear_tracker" in st.session_state:
        st.session_state.allclear_tracker.reset()
    st.session_state.last_reading_time = 0.0
    st.session_state.log.insert(0, "🔄 Ride reset to initial state.")


def dispatch_alert(reason: str):
    """
    Format and send an SMS alert via Twilio.
    If the session SMS limit is reached, or Twilio fails, shows the on-screen
    emergency alert box so the demo still works without credentials.
    """
    if "allclear_tracker" in st.session_state:
        st.session_state.allclear_tracker.record_alert()
    st.session_state.active_allclear = None

    coords = st.session_state.route_coords
    if coords and len(coords) > 0:
        idx = max(0, min(st.session_state.current_index - 1, len(coords) - 1))
        lat, lon = coords[idx]
    else:
        lat, lon = (11.0168, 76.9558)  # Default: Coimbatore

    body = format_alert_sms(
        reason=reason,
        score=st.session_state.total_score,
        level=st.session_state.level,
        lat=lat,
        lon=lon,
    )

    phone = (
        validate_and_format_phone(st.session_state.trusted_contact)
        or st.session_state.trusted_contact
    )

    # Enforce session-level SMS rate limit for public demo safety
    if st.session_state.sms_sent_count >= SMS_LIMIT_PER_SESSION:
        warning_msg = (
            f"ALERT (SMS limit reached for this session): {reason} | "
            f"Max {SMS_LIMIT_PER_SESSION} SMS per session."
        )
        st.session_state.log.insert(0, f"⚠️ {warning_msg}")
        st.session_state.active_alert = {
            "success": False,
            "message": warning_msg,
            "body": body,
        }
        return

    success, info = send_alert_sms(phone, body)

    if success:
        st.session_state.sms_sent_count += 1
        st.session_state.log.insert(0, f"✅ Alert SMS sent to {phone} ({reason})")
        st.session_state.active_alert = {
            "success": True,
            "message": f"Alert SMS sent to {phone} ({reason})",
            "body": body,
        }
    else:
        # Show on-screen emergency alert box so the demo still works
        warning_msg = f"ALERT (SMS could not be sent): {reason} | {info}"
        st.session_state.log.insert(0, f"⚠️ {warning_msg}")
        st.session_state.active_alert = {
            "success": False,
            "message": warning_msg,
            "body": body,
        }


def dispatch_allclear(source: str = "checkin"):
    """
    Format and send an all-clear follow-up message to the trusted contact.
    Rules:
    - If an alert was already sent and rider confirms safety, send ONE all-clear message.
    - Sends via send_alert_sms (same channel as alerts).
    - If sending fails or no credentials, shows full text in a green box on screen
      and logs to message log.
    - The screen shows: "Alert was already sent. All-clear sent to the trusted contact."
    - Never crashes.
    """
    if "allclear_tracker" not in st.session_state or not st.session_state.allclear_tracker.can_send_allclear:
        return

    coords = st.session_state.route_coords
    if coords and len(coords) > 0:
        idx = max(0, min(st.session_state.current_index - 1, len(coords) - 1))
        lat, lon = coords[idx]
    else:
        lat, lon = (11.0168, 76.9558)

    body = format_allclear_sms(
        score=st.session_state.total_score,
        level=st.session_state.level,
        lat=lat,
        lon=lon,
    )

    phone = (
        validate_and_format_phone(st.session_state.trusted_contact)
        or st.session_state.trusted_contact
    )

    # Record the all-clear send in tracker
    st.session_state.allclear_tracker.record_allclear()

    # Clear active emergency alert
    st.session_state.active_alert = None

    header_text = "Alert was already sent. All-clear sent to the trusted contact."

    # Enforce session limit
    if st.session_state.sms_sent_count >= SMS_LIMIT_PER_SESSION:
        reason_info = f"SMS limit reached for this session ({SMS_LIMIT_PER_SESSION})"
        st.session_state.log.insert(0, f"ℹ️ All-clear logged: {body} | ({reason_info})")
        st.session_state.active_allclear = {
            "success": False,
            "header": header_text,
            "body": body,
            "info": f"({reason_info})",
        }
        return

    try:
        success, info = send_alert_sms(phone, body)
    except Exception as e:
        success, info = False, str(e)

    if success:
        st.session_state.sms_sent_count += 1
        st.session_state.log.insert(0, f"✅ All-clear SMS sent to {phone}")
        st.session_state.active_allclear = {
            "success": True,
            "header": header_text,
            "body": body,
            "info": f"Sent to {phone}",
        }
    else:
        # Rule 6: If the all-clear cannot be sent (no credentials, Twilio trial template mode,
        # or a failure), show the full text on screen in a green box and add it to the message log.
        # Never crash.
        st.session_state.log.insert(0, f"ℹ️ All-clear logged: {body} | (SMS could not be sent: {info})")
        st.session_state.active_allclear = {
            "success": False,
            "header": header_text,
            "body": body,
            "info": f"(SMS could not be sent: {info})",
        }


# =====================================================================
# Sidebar
# =====================================================================
st.sidebar.markdown("## 🛡️ Safe Ride Controls")

# --- Public demo notice (Change 4 of cloud prep) ---
st.sidebar.info(
    "🔔 **Demo prototype.** Alerts are simulated unless the contact is on "
    "the allowed list."
)

pickup_input = st.sidebar.text_input(
    "Pickup Location",
    value=st.session_state.pickup_name,
    key="input_pickup",
)
st.session_state.pickup_name = pickup_input

dest_input = st.sidebar.text_input(
    "Destination",
    value=st.session_state.dest_name,
    key="input_dest",
)
st.session_state.dest_name = dest_input

contact_input = st.sidebar.text_input(
    "Trusted contact phone number",
    value=st.session_state.trusted_contact,
    key="input_contact",
    help="Enter 10 digits (assumes +91) or international format (e.g. +919876543210)",
)
st.session_state.trusted_contact = contact_input

# Validate phone number and show error if invalid
validated_phone = validate_and_format_phone(contact_input)
if contact_input.strip() and not validated_phone:
    st.sidebar.error(
        "❌ Invalid phone number. Enter 10 digits or E.164 format (e.g. +919876543210)."
    )

# Send test SMS button
if st.sidebar.button("📲 Send test SMS", key="btn_send_test_sms", use_container_width=True):
    if not validated_phone:
        st.sidebar.error("Please enter a valid trusted contact phone number first.")
    elif st.session_state.sms_sent_count >= SMS_LIMIT_PER_SESSION:
        st.sidebar.warning(
            f"Session SMS limit ({SMS_LIMIT_PER_SESSION}) reached. Showing on-screen only."
        )
    else:
        test_msg = (
            f"SAFE RIDE TEST: Test SMS alert sent to {validated_phone}. "
            "Systems operational."
        )
        test_success, test_info = send_alert_sms(validated_phone, test_msg)
        if test_success:
            st.session_state.sms_sent_count += 1
            st.sidebar.success(f"Test SMS sent to {validated_phone}!")
            st.session_state.log.insert(
                0, f"📲 Test SMS sent successfully to {validated_phone}"
            )
        else:
            st.sidebar.warning(f"Test SMS could not be sent: {test_info}")
            st.session_state.log.insert(
                0, f"⚠️ Test SMS could not be sent: {test_info}"
            )

ride_time = st.sidebar.selectbox(
    "Ride Time (Time Base Risk)",
    options=["Morning", "Afternoon", "Evening", "Night"],
    index=0,
    key="select_ride_time",
    help="Morning (5 AM-12 PM) = 0, Afternoon = 5, Evening = 10, Night = 25",
)

scenario_choice = st.sidebar.selectbox(
    "Demo Scenario",
    options=[
        "Test 1 (Normal Ride)",
        "Test 2 (Detour)",
        "Test 3 (Wrong Direction & Stop)",
        "Test 4: Deviation and recovery",
    ],
    index=0,
    key="select_scenario",
)

fast_demo = st.sidebar.checkbox(
    "Fast demo (1 sec / reading)",
    value=True,
    key="check_fast_demo",
    help="1s per reading instead of 5s; 30s/60s timers stay in real seconds.",
)

scenario_files = {
    "Test 1 (Normal Ride)": os.path.join(DATA_DIR, "test1_normal.csv"),
    "Test 2 (Detour)": os.path.join(DATA_DIR, "test2_detour.csv"),
    "Test 3 (Wrong Direction & Stop)": os.path.join(DATA_DIR, "test3_wrong_direction.csv"),
    "Test 4: Deviation and recovery": os.path.join(DATA_DIR, "test4_deviation_recovery.csv"),
}
selected_csv_path = scenario_files[scenario_choice]
csv_missing = not os.path.exists(selected_csv_path)

col_s1, col_s2 = st.sidebar.columns(2)

if col_s1.button(
    "▶️ Start Ride", key="btn_start_ride", type="primary", use_container_width=True
):
    if not validated_phone:
        st.sidebar.error(
            "Cannot start ride: Please enter a valid trusted contact phone number."
        )
    elif csv_missing:
        st.sidebar.error("CSV file missing! Click 'Create Sample CSV Files' first.")
    else:
        coords = load_route_csv(selected_csv_path)
        if coords:
            st.session_state.route_coords = coords
            st.session_state.time_base = get_time_base(ride_time)
            reset_ride_state()
            st.session_state.running = True
            st.session_state.log.insert(
                0,
                (
                    f"▶️ Started {scenario_choice} | Time: {ride_time} "
                    f"(Base {st.session_state.time_base} pts) | {len(coords)} readings loaded"
                ),
            )
            st.rerun()

if col_s2.button("🔄 Reset", key="btn_reset_ride", use_container_width=True):
    reset_ride_state()
    st.rerun()

# Emergency SOS (always visible during a ride)
st.sidebar.markdown("---")
if st.sidebar.button(
    "🚨 EMERGENCY SOS", key="btn_sos_trigger", type="primary", use_container_width=True
):
    st.session_state.log.insert(0, "🚨 SOS BUTTON PRESSED BY RIDER!")
    dispatch_alert("SOS")
    st.rerun()

# Rule 2: "I'm safe now - send all-clear" button (appears after any alert and no all-clear since)
if "allclear_tracker" in st.session_state and st.session_state.allclear_tracker.can_send_allclear:
    if st.sidebar.button(
        "I'm safe now - send all-clear", key="btn_sidebar_all_clear", use_container_width=True
    ):
        dispatch_allclear(source="button")
        st.rerun()


# =====================================================================
# Main content
# =====================================================================
st.title("Safe Ride — Rider Safety Monitoring System")
st.caption("A beginner-friendly rule-based safety app for rideshare passengers.")

# Missing CSV warning banner (shown if auto-generation failed)
if csv_missing:
    st.warning("⚠️ Demo data files were not found in the `data/` folder.")
    if st.button("📁 Create Sample CSV Files Now", key="btn_create_samples"):
        make_sample_data.create_all_sample_data()
        st.success("Demo CSV files generated successfully! You can now start the ride.")
        st.rerun()

# Ride finished notification
if st.session_state.ride_finished:
    st.success("🏁 **Ride finished! Vehicle arrived safely at destination.**")


# =====================================================================
# Periodic Update Fragment — moves ride forward & updates countdowns
# =====================================================================
@st.fragment(run_every=1.0)
def ride_dashboard():
    now = time.time()

    # -----------------------------------------------------------------
    # Check active check-in timeout (Change 1)
    # -----------------------------------------------------------------
    if (
        st.session_state.checkin_type is not None
        and st.session_state.checkin_status == "open"
        and st.session_state.checkin_start_time is not None
    ):
        elapsed = now - st.session_state.checkin_start_time
        if elapsed >= CHECKIN_TIMEOUT_SECONDS:
            st.session_state.checkin_status = "expired"

            if st.session_state.checkin_type == "stop":
                st.session_state.stop_points += 15
                st.session_state.checkin_points_added = 15
                st.session_state.checkin_alert_sent = True
                dispatch_alert("No reply after stop")
                st.session_state.log.insert(
                    0,
                    "⚠️ Stop check-in unanswered (30s) -> +15 stop points & Emergency alert!",
                )
                st.session_state.checkin_message = (
                    "No reply in 30 seconds. Alert sent. Tap 'I'm okay' if you are safe."
                )

            elif st.session_state.checkin_type == "score":
                st.session_state.warning_points += 30
                st.session_state.checkin_points_added = 30
                st.session_state.log.insert(
                    0, "⚠️ Score check-in unanswered (30s) -> +30 warning points"
                )
                st.session_state.checkin_message = (
                    "No reply in 30 seconds. 30 points added. Tap 'I'm okay' if you are safe."
                )

            st.session_state.total_score = calculate_total_score(
                st.session_state.time_base,
                st.session_state.warning_points,
                st.session_state.stop_points,
            )
            st.session_state.level = get_level(st.session_state.total_score)

            if st.session_state.level == "Red" and not st.session_state.alert_sent:
                st.session_state.alert_sent = True
                dispatch_alert("Red score")
                st.session_state.log.insert(
                    0, "🚨 Level reached RED (Score >= 76) -> Automatic alert sent!"
                )

    # -----------------------------------------------------------------
    # Step execution: process next reading
    # -----------------------------------------------------------------
    if st.session_state.running and not st.session_state.ride_finished:
        step_interval = 1.0 if fast_demo else READING_SECONDS
        if (now - st.session_state.last_reading_time) >= step_interval:
            coords = st.session_state.route_coords
            idx = st.session_state.current_index

            if idx >= len(coords):
                st.session_state.running = False
                st.session_state.ride_finished = True
                st.session_state.checkin_type = None
                st.session_state.checkin_status = None
                st.session_state.log.insert(
                    0, "🏁 Ride finished! Vehicle arrived at destination."
                )
            else:
                curr_coord = coords[idx]
                dest_coord = coords[-1]
                curr_dist = haversine_distance(curr_coord, dest_coord)

                label = classify_reading(curr_dist, st.session_state.prev_dist)
                st.session_state.prev_dist = curr_dist
                st.session_state.last_reading_time = now
                st.session_state.current_index += 1

                st.session_state.readings_history.append({
                    "step": idx + 1,
                    "label": label,
                    "dist": round(curr_dist, 1),
                })

                # Rules 2-6: update streak, stopped counter, points
                if label == "away":
                    if st.session_state.stopped_counter > 0:
                        st.session_state.stopped_counter = 0
                        st.session_state.stop_points = 0
                        st.session_state.stop_checkin_triggered = False
                        st.session_state.log.insert(
                            0, "🚗 Vehicle moving again: stop points reset to 0"
                        )

                    st.session_state.streak += 1
                    if st.session_state.streak == 3:
                        st.session_state.warning_points += 30
                        st.session_state.log.insert(0, "⚠️ Away streak 3: +30 warning points")
                    elif st.session_state.streak == 4:
                        st.session_state.warning_points += 10
                        st.session_state.log.insert(0, "⚠️ Away streak 4: +10 warning points")
                    elif st.session_state.streak == 5:
                        st.session_state.warning_points += 10
                        st.session_state.log.insert(0, "⚠️ Away streak 5: +10 warning points")

                elif label == "progress":
                    if st.session_state.stopped_counter > 0:
                        st.session_state.stop_points = 0
                        st.session_state.stop_checkin_triggered = False
                        st.session_state.log.insert(
                            0, "🚗 Vehicle moving again: stop points reset to 0"
                        )

                    st.session_state.streak = 0
                    st.session_state.stopped_counter = 0
                    if st.session_state.warning_points > 0:
                        st.session_state.warning_points = max(
                            0, st.session_state.warning_points - PROGRESS_REDUCTION
                        )
                        st.session_state.log.insert(
                            0,
                            f"✅ Progress: Warning points -> {st.session_state.warning_points}",
                        )

                elif label == "stopped":
                    st.session_state.stopped_counter += 1

                # Rule 9: Stop check-in
                if (
                    st.session_state.stopped_counter >= STOP_READINGS_LIMIT
                    and not st.session_state.stop_checkin_triggered
                ):
                    st.session_state.stop_checkin_triggered = True
                    if st.session_state.checkin_type is None:
                        st.session_state.checkin_type = "stop"
                        st.session_state.checkin_status = "open"
                        st.session_state.checkin_message = (
                            "Your vehicle has stopped for more than 5 minutes. Are you okay?"
                        )
                        st.session_state.checkin_start_time = now
                        st.session_state.checkin_points_added = 0
                        st.session_state.checkin_alert_sent = False
                        st.session_state.log.insert(
                            0, "🔔 Vehicle stopped >= 5 mins. Stop check-in opened."
                        )
                    else:
                        st.session_state.pending_stop_checkin = True
                        st.session_state.log.insert(
                            0, "🔔 Stop check-in queued (another check-in active)"
                        )

                # Rules 8 & 12: Recalculate total score and level
                st.session_state.total_score = calculate_total_score(
                    st.session_state.time_base,
                    st.session_state.warning_points,
                    st.session_state.stop_points,
                )
                st.session_state.level = get_level(st.session_state.total_score)

                # Rule 10: Score check-in if Yellow and moving
                if (
                    st.session_state.level == "Yellow"
                    and st.session_state.checkin_type is None
                    and st.session_state.stopped_counter == 0
                ):
                    can_open = False
                    if st.session_state.last_score_checkin_closed_time is None:
                        can_open = True
                    elif (
                        now - st.session_state.last_score_checkin_closed_time
                    ) >= RECHECK_SECONDS:
                        can_open = True

                    if can_open:
                        st.session_state.checkin_type = "score"
                        st.session_state.checkin_status = "open"
                        st.session_state.checkin_message = "Are you okay?"
                        st.session_state.checkin_start_time = now
                        st.session_state.checkin_points_added = 0
                        st.session_state.checkin_alert_sent = False
                        st.session_state.log.insert(
                            0, "⚠️ Score is Yellow. Score check-in opened."
                        )

                # Rule 13: Automatic alert if Red
                if st.session_state.level == "Red" and not st.session_state.alert_sent:
                    st.session_state.alert_sent = True
                    dispatch_alert("Red score")
                    st.session_state.log.insert(
                        0, "🚨 Level reached RED (Score >= 76) -> Automatic alert sent!"
                    )

                if st.session_state.current_index >= len(coords):
                    st.session_state.running = False
                    st.session_state.ride_finished = True
                    st.session_state.checkin_type = None
                    st.session_state.checkin_status = None
                    st.session_state.log.insert(
                        0, "🏁 Ride finished! Vehicle arrived at destination."
                    )

    # -----------------------------------------------------------------
    # Active alert banner
    # -----------------------------------------------------------------
    if st.session_state.active_alert:
        alert = st.session_state.active_alert
        if alert["success"]:
            st.success(f"📱 **{alert['message']}**")
        else:
            st.error(f"🚨 **{alert['message']}**")
        with st.expander("📄 View Alert Message Details", expanded=False):
            st.code(alert["body"], language="text")

    # -----------------------------------------------------------------
    # Active all-clear banner (Green Box)
    # -----------------------------------------------------------------
    if st.session_state.active_allclear:
        ac = st.session_state.active_allclear
        st.markdown(
            f"""
            <div style="background-color:#e8f5e9;border:2px solid #2e7d32;
                        border-radius:12px;padding:16px;margin:15px 0;">
                <div style="font-size:18px;font-weight:700;color:#1b5e20;margin-bottom:6px;">
                    ✅ {ac['header']}
                </div>
                <div style="font-size:14px;color:#1b5e20;margin-bottom:6px;">
                    <b>Message:</b> {ac['body']}
                </div>
                {"<div style='font-size:12px;color:#33691e;'><i>" + ac['info'] + "</i></div>" if ac.get('info') else ""}
            </div>
            """,
            unsafe_allow_html=True,
        )

    # -----------------------------------------------------------------
    # "I'm safe now - send all-clear" Button
    # -----------------------------------------------------------------
    if "allclear_tracker" in st.session_state and st.session_state.allclear_tracker.can_send_allclear:
        if st.button(
            "I'm safe now - send all-clear",
            key="btn_send_all_clear",
            type="primary",
            use_container_width=True,
        ):
            dispatch_allclear(source="button")
            st.rerun()

    # -----------------------------------------------------------------
    # Check-in box: open (amber) or expired (red) — Changes 1 & 2
    # -----------------------------------------------------------------
    if st.session_state.checkin_type is not None:
        is_expired = st.session_state.checkin_status == "expired"

        if not is_expired:
            elapsed = now - (st.session_state.checkin_start_time or now)
            seconds_left = max(0, int(CHECKIN_TIMEOUT_SECONDS - elapsed))
            st.markdown(
                f"""
                <div style="background-color:#fff8e1;border:2px solid #ffb300;
                            border-radius:12px;padding:18px;margin:15px 0;">
                    <div style="font-size:20px;font-weight:700;color:#b78103;margin-bottom:6px;">
                        ⚠️ Rider Safety Check-In
                    </div>
                    <div style="font-size:18px;color:#212121;margin-bottom:10px;">
                        {st.session_state.checkin_message}
                    </div>
                    <div style="font-size:15px;font-weight:600;color:#c62828;">
                        ⏱️ Time remaining: <b>{seconds_left} seconds</b>
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )
        else:
            # Expired check-in stays on screen in red
            st.markdown(
                f"""
                <div style="background-color:#ffebee;border:2px solid #c62828;
                            border-radius:12px;padding:18px;margin:15px 0;">
                    <div style="font-size:20px;font-weight:700;color:#c62828;margin-bottom:6px;">
                        🚨 Rider Safety Check-In (Expired)
                    </div>
                    <div style="font-size:18px;color:#b71c1c;font-weight:600;margin-bottom:10px;">
                        {st.session_state.checkin_message}
                    </div>
                    <div style="font-size:14px;color:#5f1010;">
                        Please tap an option below to update your status.
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )

        # Large touch-friendly check-in buttons (mobile-friendly)
        col_c1, col_c2 = st.columns(2)
        if col_c1.button(
            "🟢 I'm okay",
            key="btn_rider_ok",
            use_container_width=True,
        ):
            if is_expired:
                # Change 2: late "I'm okay" reduces score
                st.session_state.log.insert(
                    0, "👤 Rider clicked: 'I'm okay' (Late — expired check-in)"
                )
                if st.session_state.checkin_type == "score":
                    st.session_state.warning_points = max(
                        0,
                        st.session_state.warning_points - st.session_state.checkin_points_added,
                    )
                    st.session_state.last_score_checkin_closed_time = now
                elif st.session_state.checkin_type == "stop":
                    st.session_state.stop_points = max(
                        0,
                        st.session_state.stop_points - st.session_state.checkin_points_added,
                    )
                # Recalculate (score goes down)
                st.session_state.total_score = calculate_total_score(
                    st.session_state.time_base,
                    st.session_state.warning_points,
                    st.session_state.stop_points,
                )
                st.session_state.level = get_level(st.session_state.total_score)

                # Rules 1, 3, 4, 7:
                # If an alert was already sent and no all-clear has been sent since,
                # send ONE all-clear message to the trusted contact.
                # The screen shows: "Alert was already sent. All-clear sent to the trusted contact."
                if "allclear_tracker" in st.session_state and st.session_state.allclear_tracker.can_send_allclear:
                    dispatch_allclear(source="checkin")
            else:
                st.session_state.log.insert(0, "👤 Rider clicked: 'I'm okay'")
                if st.session_state.checkin_type == "score":
                    st.session_state.last_score_checkin_closed_time = now

            # Close check-in
            st.session_state.checkin_type = None
            st.session_state.checkin_status = None
            st.session_state.checkin_message = ""
            st.session_state.checkin_start_time = None
            st.session_state.checkin_points_added = 0
            st.session_state.checkin_alert_sent = False

            # Rule 11: open queued stop check-in if pending
            if st.session_state.pending_stop_checkin:
                st.session_state.pending_stop_checkin = False
                st.session_state.checkin_type = "stop"
                st.session_state.checkin_status = "open"
                st.session_state.checkin_message = (
                    "Your vehicle has stopped for more than 5 minutes. Are you okay?"
                )
                st.session_state.checkin_start_time = now
                st.session_state.checkin_points_added = 0
                st.session_state.checkin_alert_sent = False
                st.session_state.log.insert(
                    0, "🔔 Vehicle stopped >= 5 mins. Stop check-in opened."
                )
            st.rerun()

        if col_c2.button(
            "🚨 I'm NOT okay",
            key="btn_rider_not_ok",
            type="primary",
            use_container_width=True,
        ):
            if is_expired:
                if not st.session_state.checkin_alert_sent:
                    dispatch_alert("Rider not okay")
                    st.session_state.checkin_alert_sent = True
                    st.session_state.log.insert(
                        0, "👤 Rider clicked: 'I'm NOT okay' -> Emergency alert sent!"
                    )
                else:
                    st.session_state.log.insert(0, "ℹ️ Alert already sent")
            else:
                st.session_state.log.insert(
                    0, "👤 Rider clicked: 'I'm NOT okay' -> Emergency alert sent!"
                )
                dispatch_alert("Rider not okay")

            # Close check-in
            st.session_state.checkin_type = None
            st.session_state.checkin_status = None
            st.session_state.checkin_message = ""
            st.session_state.checkin_start_time = None
            st.session_state.checkin_points_added = 0
            st.session_state.checkin_alert_sent = False

            if st.session_state.pending_stop_checkin:
                st.session_state.pending_stop_checkin = False
                st.session_state.checkin_type = "stop"
                st.session_state.checkin_status = "open"
                st.session_state.checkin_message = (
                    "Your vehicle has stopped for more than 5 minutes. Are you okay?"
                )
                st.session_state.checkin_start_time = now
                st.session_state.checkin_points_added = 0
                st.session_state.checkin_alert_sent = False
                st.session_state.log.insert(
                    0, "🔔 Vehicle stopped >= 5 mins. Stop check-in opened."
                )
            st.rerun()

    # -----------------------------------------------------------------
    # Layout: map on the left, score on the right.
    # On small screens Streamlit stacks columns automatically.
    # -----------------------------------------------------------------
    col_left, col_right = st.columns([1.3, 1.0])

    with col_left:
        st.subheader("🗺️ Live Route Map")
        coords = st.session_state.route_coords
        if coords and len(coords) > 0:
            idx = (
                max(0, min(st.session_state.current_index - 1, len(coords) - 1))
                if st.session_state.current_index > 0
                else 0
            )
            curr_lat, curr_lon = coords[idx]

            m = folium.Map(location=[curr_lat, curr_lon], zoom_start=13)
            folium.PolyLine(coords, color="#1976D2", weight=4, opacity=0.7).add_to(m)

            folium.Marker(
                coords[0],
                popup=f"Pickup: {st.session_state.pickup_name}",
                tooltip="Pickup",
                icon=folium.Icon(color="green", icon="play", prefix="fa"),
            ).add_to(m)

            folium.Marker(
                coords[-1],
                popup=f"Destination: {st.session_state.dest_name}",
                tooltip="Destination",
                icon=folium.Icon(color="red", icon="flag", prefix="fa"),
            ).add_to(m)

            folium.Marker(
                [curr_lat, curr_lon],
                popup=f"Vehicle Reading {st.session_state.current_index}/{len(coords)}",
                tooltip="Current Position",
                icon=folium.Icon(color="blue", icon="car", prefix="fa"),
            ).add_to(m)

            # use_container_width makes the map fill the available width on mobile
            st_folium(
                m, height=360, use_container_width=True,
                returned_objects=[], key="safe_ride_map",
            )
            st.caption(
                f"📍 GPS: `{curr_lat:.5f}, {curr_lon:.5f}` | "
                f"Reading {st.session_state.current_index} of {len(coords)}"
            )
        else:
            m = folium.Map(location=[11.0168, 76.9558], zoom_start=13)
            st_folium(
                m, height=360, use_container_width=True,
                returned_objects=[], key="safe_ride_map_placeholder",
            )
            st.info("Load a scenario and press 'Start Ride' to display route.")

        # Last 5 readings table
        st.subheader("📋 Last 5 GPS Readings")
        recent = st.session_state.readings_history[-5:]
        if recent:
            table_rows = []
            for r in reversed(recent):
                lbl = r["label"]
                if lbl == "progress":
                    status = "🟢 Progress (closer)"
                elif lbl == "away":
                    status = "🔴 Away (deviating)"
                elif lbl == "stopped":
                    status = "⏸️ Stopped (< 1 m)"
                else:
                    status = "🔵 Start position"
                table_rows.append({
                    "Reading #": r["step"],
                    "Movement": status,
                    "Distance to Dest": f"{r['dist']} m",
                })
            st.table(pd.DataFrame(table_rows))
        else:
            st.caption("No readings processed yet.")

    with col_right:
        # Score box
        score = st.session_state.total_score
        level = st.session_state.level

        palette = {
            "Green":  {"bg": "#e8f5e9", "border": "#43a047", "text": "#1b5e20", "badge": "#2e7d32"},
            "Yellow": {"bg": "#fffde7", "border": "#fbc02d", "text": "#f57f17", "badge": "#f9a825"},
            "Red":    {"bg": "#ffebee", "border": "#e53935", "text": "#b71c1c", "badge": "#c62828"},
        }
        theme = palette.get(level, palette["Green"])

        st.markdown(
            f"""
            <div style="background-color:{theme['bg']};border:3px solid {theme['border']};
                        border-radius:14px;padding:18px;text-align:center;margin-bottom:15px;">
                <div style="font-size:13px;font-weight:700;text-transform:uppercase;
                            letter-spacing:1.5px;color:{theme['text']};">
                    Current Risk Score
                </div>
                <div style="font-size:54px;font-weight:900;color:{theme['text']};
                            line-height:1.1;margin:4px 0;">
                    {score} <span style="font-size:22px;font-weight:600;">/ 100</span>
                </div>
                <div style="display:inline-block;background-color:{theme['badge']};color:white;
                            padding:4px 20px;border-radius:20px;font-size:16px;font-weight:700;">
                    LEVEL: {level.upper()}
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        st.markdown("##### 📊 Score Breakdown")
        m_c1, m_c2, m_c3, m_c4 = st.columns(4)
        m_c1.metric("Time Base",   f"{st.session_state.time_base}")
        m_c2.metric("Warning Pts", f"{st.session_state.warning_points}")
        m_c3.metric("Stop Pts",    f"{st.session_state.stop_points}")
        m_c4.metric("Total",       f"{st.session_state.total_score}")

        if st.session_state.stopped_counter > 0:
            stop_mins = (st.session_state.stopped_counter * READING_SECONDS) / 60.0
            st.warning(
                f"⏸️ **Stopped for: {stop_mins:.1f} minutes** "
                f"({st.session_state.stopped_counter} readings)"
            )

        if st.session_state.streak > 0:
            st.info(f"↗️ Away Streak: **{st.session_state.streak} readings** consecutive")

        st.markdown("##### 📜 Live Event Log")
        log_box = st.container(height=230)
        with log_box:
            for entry in st.session_state.log[:20]:
                st.text(entry)


# Render the auto-refreshing dashboard fragment
ride_dashboard()
