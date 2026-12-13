"""
scoring.py - ALL rules and score logic for Safe Ride.
Pure Python only (no Streamlit code inside).
"""

# ==========================================
# Constants (easy to configure)
# ==========================================
READING_SECONDS = 5
MIN_CHANGE_METRES = 1
STOP_READINGS_LIMIT = 60        # 60 readings x 5 s = 5 minutes
CHECKIN_TIMEOUT_SECONDS = 30
RECHECK_SECONDS = 60
PROGRESS_REDUCTION = 10         # warning points removed per progress reading


def classify_reading(current_distance: float, prev_distance: float | None) -> str:
    """
    Rule 1: Compare current distance to destination with previous reading's distance:
    - distance increased = 'away'
    - distance decreased = 'progress'
    - distance unchanged = 'stopped'
    Treat a change smaller than 1 metre as 'unchanged'.
    The first reading has nothing to compare, so it returns 'start'.
    """
    if prev_distance is None:
        return "start"

    diff = current_distance - prev_distance
    if abs(diff) < MIN_CHANGE_METRES:
        return "stopped"
    elif diff > 0:
        return "away"
    else:
        return "progress"


def get_level(score: int) -> str:
    """
    Rule 12: Risk Levels:
    - Green: 0 to 30
    - Yellow: 31 to 75
    - Red: 76 to 100
    """
    if score <= 30:
        return "Green"
    elif score <= 75:
        return "Yellow"
    else:
        return "Red"


def calculate_total_score(time_base: int, warning_points: int, stop_points: int) -> int:
    """
    Rule 8: Total Score = Time Base + warning points + stop points, capped at 100.
    """
    raw_total = time_base + warning_points + stop_points
    return min(100, max(0, raw_total))


class RideSafetyMonitor:
    """
    Stateful rule-based engine tracking rider safety across readings.
    Pure Python: no UI or Streamlit dependencies.
    """

    def __init__(self, time_base: int = 0):
        # Time-of-day base points (Rule 7)
        self.time_base = time_base

        # Point pools
        self.warning_points = 0
        self.stop_points = 0
        self.total_score = calculate_total_score(self.time_base, 0, 0)
        self.level = get_level(self.total_score)

        # Counters & Streaks
        self.away_streak = 0
        self.stopped_counter = 0

        # Check-in State (Rules 9, 10, 11 + Changes 1 & 2)
        self.checkin_type = None          # 'stop', 'score', or None
        self.checkin_status = None        # 'open', 'expired', or None
        self.checkin_message = None       # string message displayed to rider
        self.checkin_start_time = None    # timestamp when check-in was triggered
        self.checkin_points_added = 0     # points added by timeout (30 or 15)
        self.checkin_alert_sent = False   # True if an alert was sent for this check-in
        self.stop_checkin_triggered = False  # opened once per continuous stop
        self.pending_stop_checkin = False    # queued if another check-in is open/expired
        self.last_score_checkin_closed_time = None  # for 60-second recheck delay
        self.latest_event_message = None  # user-facing event message (e.g. for log)

        # Alert State (Rules 13, 14)
        self.automatic_alert_sent = False
        self.alerts_to_send = []          # Reason strings triggered in current cycle

        # History Tracking
        self.prev_distance = None
        self.last_label = None
        self.readings_history = []        # list of dicts: {"label": str, "distance": float}

    def process_reading(self, current_distance: float, current_time: float = 0.0):
        """
        Process a new incoming GPS reading.
        Executes strictly in the 7 specified steps.
        """
        # Clear cycle alerts
        self.alerts_to_send = []
        self.latest_event_message = None

        # -----------------------------------------------------------------
        # Step 1: Distance comparison with previous reading (Rule 1)
        # -----------------------------------------------------------------
        label = classify_reading(current_distance, self.prev_distance)
        self.prev_distance = current_distance
        self.last_label = label
        self.readings_history.append({"label": label, "distance": current_distance})

        # -----------------------------------------------------------------
        # Step 2: Update streak, stopped counter, and points (Rules 2-6)
        # -----------------------------------------------------------------
        if label == "away":
            # Rule 6: If moving after a stop, reset stopped counter and remove stop points
            if self.stopped_counter > 0:
                self.stopped_counter = 0
                self.stop_points = 0
                self.stop_checkin_triggered = False

            # Rule 2 & 3: Away streak & warning points
            self.away_streak += 1
            if self.away_streak == 3:
                self.warning_points += 30
            elif self.away_streak == 4:
                self.warning_points += 10
            elif self.away_streak == 5:
                self.warning_points += 10
            # Beyond 5: add nothing more (capped at 50 per streak)

        elif label == "progress":
            # Rule 6: moving after stop resets stopped counter and removes stop points
            if self.stopped_counter > 0:
                self.stop_points = 0
                self.stop_checkin_triggered = False

            # Rule 4: away streak & stopped counter reset to 0
            self.away_streak = 0
            self.stopped_counter = 0
            self.warning_points = max(0, self.warning_points - PROGRESS_REDUCTION)

        elif label == "stopped":
            # Rule 5: keeps existing points, streak unchanged, count stopped readings
            self.stopped_counter += 1

        # 'start' reading leaves streak, stopped counter, and points unchanged

        # -----------------------------------------------------------------
        # Step 3: Check stop check-in rule (Rule 9)
        # -----------------------------------------------------------------
        if self.stopped_counter >= STOP_READINGS_LIMIT and not self.stop_checkin_triggered:
            self.stop_checkin_triggered = True
            if self.checkin_type is None:
                self.checkin_type = "stop"
                self.checkin_status = "open"
                self.checkin_message = "Your vehicle has stopped for more than 5 minutes. Are you okay?"
                self.checkin_start_time = current_time
                self.checkin_points_added = 0
                self.checkin_alert_sent = False
            else:
                # Rule 11 / Change 1: Queue if another check-in is currently open or expired
                self.pending_stop_checkin = True

        # -----------------------------------------------------------------
        # Step 4: Calculate total score and level (Rules 8 & 12)
        # -----------------------------------------------------------------
        self.total_score = calculate_total_score(self.time_base, self.warning_points, self.stop_points)
        self.level = get_level(self.total_score)

        # -----------------------------------------------------------------
        # Step 5: If level is Yellow and rules allow it, open a score check-in (Rule 10)
        # While stopped, Rule 9 (Stop Check-in) governs.
        # Only open if no check-in is currently open or expired.
        # -----------------------------------------------------------------
        if self.level == "Yellow" and self.checkin_type is None and self.stopped_counter == 0:
            can_open_score = False
            if self.last_score_checkin_closed_time is None:
                can_open_score = True
            elif (current_time - self.last_score_checkin_closed_time) >= RECHECK_SECONDS:
                can_open_score = True

            if can_open_score:
                self.checkin_type = "score"
                self.checkin_status = "open"
                self.checkin_message = "Are you okay?"
                self.checkin_start_time = current_time
                self.checkin_points_added = 0
                self.checkin_alert_sent = False

        # -----------------------------------------------------------------
        # Step 6: If a check-in has timed out, apply rule and recalculate (Rules 9, 10, 11 + Change 1)
        # -----------------------------------------------------------------
        self.check_timeout(current_time)

        # -----------------------------------------------------------------
        # Step 7: If level is Red and no automatic alert sent yet, send alert (Rule 13)
        # -----------------------------------------------------------------
        if self.level == "Red" and not self.automatic_alert_sent:
            self.automatic_alert_sent = True
            self.alerts_to_send.append("Red score")

    def check_timeout(self, current_time: float):
        """
        Check if the active check-in has exceeded CHECKIN_TIMEOUT_SECONDS (30 seconds).
        Change 1:
        - When 30 seconds pass with no reply, apply the existing no-reply rule ONCE:
          (+30 warning points for a score check-in; +15 stop points and an emergency alert for a stop check-in).
        - Then change status to "expired". Do NOT remove the check-in!
        - An expired check-in stays visible, in red, with the required message.
        - Never apply the no-reply points twice for the same check-in.
        """
        if self.checkin_type is not None and self.checkin_status == "open" and self.checkin_start_time is not None:
            elapsed = current_time - self.checkin_start_time
            if elapsed >= CHECKIN_TIMEOUT_SECONDS:
                self.checkin_status = "expired"

                if self.checkin_type == "stop":
                    # Rule 9: No reply in 30 seconds -> add 15 stop points once AND send emergency alert immediately
                    self.stop_points += 15
                    self.checkin_points_added = 15
                    self.checkin_alert_sent = True
                    self.alerts_to_send.append("No reply after stop")
                    self.checkin_message = "No reply in 30 seconds. Alert sent. Tap 'I\'m okay' if you are safe."

                elif self.checkin_type == "score":
                    # Rule 10: No reply in 30 seconds -> add 30 points once to warning points
                    self.warning_points += 30
                    self.checkin_points_added = 30
                    self.checkin_message = "No reply in 30 seconds. 30 points added. Tap 'I\'m okay' if you are safe."

                # Recalculate score and level
                self.total_score = calculate_total_score(self.time_base, self.warning_points, self.stop_points)
                self.level = get_level(self.total_score)

                # Step 7 check after timeout score increase
                if self.level == "Red" and not self.automatic_alert_sent:
                    self.automatic_alert_sent = True
                    self.alerts_to_send.append("Red score")

    def respond_checkin(self, answer: str, current_time: float = 0.0) -> str | None:
        """
        Handle rider button click: answer is 'okay' or 'not_okay'.
        Change 1 & Change 2:
        - Works for both 'open' and 'expired' check-ins.
        - Late "I'm okay" on an expired check-in removes the no-reply points that were added,
          recalculates the score and level, and closes the check-in. The score must go down.
        - Do NOT send a new alert and do NOT cancel an alert that was already sent.
        - Shows "Alert was already sent. Rider confirmed safe." if alert was sent for this check-in.
        - Late "I'm NOT okay" sends an emergency alert if one was not already sent for this check-in;
          otherwise shows "Alert already sent".
        - An on-time "I'm okay" works as before (no points, no alert).
        """
        if self.checkin_type is None:
            return None

        event_msg = None
        closing_type = self.checkin_type
        is_expired = (self.checkin_status == "expired")

        if answer == "okay":
            if is_expired:
                # Change 2: Remove the no-reply points that this check-in added
                if closing_type == "score":
                    self.warning_points = max(0, self.warning_points - self.checkin_points_added)
                elif closing_type == "stop":
                    self.stop_points = max(0, self.stop_points - self.checkin_points_added)

                # Recalculate score and level (score goes down)
                self.total_score = calculate_total_score(self.time_base, self.warning_points, self.stop_points)
                self.level = get_level(self.total_score)

                # If an alert was sent for this check-in, set confirmation message
                if self.checkin_alert_sent:
                    event_msg = "Alert was already sent. Rider confirmed safe."

                if closing_type == "score":
                    # After late "I'm okay" on score check-in, if still Yellow, recheck after 60s
                    self.last_score_checkin_closed_time = current_time
            else:
                # On-time "I'm okay" (before 30 seconds): no points added, no alert
                if closing_type == "score":
                    self.last_score_checkin_closed_time = current_time
                elif closing_type == "stop":
                    pass

        elif answer == "not_okay":
            if is_expired:
                # Late "I'm NOT okay": send alert if not already sent for this check-in
                if not self.checkin_alert_sent:
                    self.alerts_to_send.append("Rider not okay")
                    self.checkin_alert_sent = True
                else:
                    event_msg = "Alert already sent"
            else:
                # On-time "I'm NOT okay": send emergency alert immediately
                self.alerts_to_send.append("Rider not okay")
                self.checkin_alert_sent = True

        # Close the check-in
        self.checkin_type = None
        self.checkin_status = None
        self.checkin_message = None
        self.checkin_start_time = None
        self.checkin_points_added = 0
        self.checkin_alert_sent = False
        self.latest_event_message = event_msg

        # Rule 11: If a stop check-in was pending, open it now!
        if self.pending_stop_checkin:
            self.pending_stop_checkin = False
            self.checkin_type = "stop"
            self.checkin_status = "open"
            self.checkin_message = "Your vehicle has stopped for more than 5 minutes. Are you okay?"
            self.checkin_start_time = current_time
            self.checkin_points_added = 0
            self.checkin_alert_sent = False

        return event_msg

    def trigger_sos(self):
        """
        Rule 14: Emergency SOS button always triggers an alert,
        even if an automatic alert was already sent.
        """
        self.alerts_to_send.append("SOS")
