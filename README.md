# 🛡️ Safe Ride — Rider Safety Alert System

> **A beginner-friendly, rule-based rider safety monitoring app built with Python and Streamlit.**
> Designed for college project presentations and vivas: zero AI / machine learning, 100% deterministic, explainable rules.

---

## 📖 Table of Contents
1. [Project Overview](#project-overview)
2. [Tech Stack](#tech-stack)
3. [Project Structure](#project-structure)
4. [Official Scoring Rules & Check-In Lifecycle](#official-scoring-rules--check-in-lifecycle)
5. [Installation & Setup](#installation--setup)
6. [Generating Demo Ride Data](#generating-demo-ride-data)
7. [Running the Unit Tests](#running-the-unit-tests)
8. [Starting the Streamlit App](#starting-the-streamlit-app)
9. [Demo Walkthrough (Test Scenarios 1 to 4)](#demo-walkthrough-test-scenarios-1-to-4)
10. [SMS Alert Configuration (Twilio)](#sms-alert-configuration-twilio)
11. [Deploy on Streamlit Community Cloud](#deploy-on-streamlit-community-cloud)
12. [Public Demo Safety](#public-demo-safety)
13. [Viva & Project Defense Questions](#viva--project-defense-questions)

---

## 🚗 Project Overview

**Safe Ride** monitors the GPS trajectory of a ride-sharing vehicle in real-time to detect route deviations and suspicious prolonged stops. It calculates a cumulative **Risk Score (0–100)** based on:
1. **Time-of-day risk** (Night rides start with higher risk base points).
2. **Route deviation away streak** (Consequent GPS points moving further away from destination).
3. **Prolonged stops** (Continuous stationary readings exceeding 5 minutes).

When abnormal behavior is detected, the app initiates interactive **Check-Ins** ("Are you okay?"). If the rider indicates danger, or does not reply within 30 seconds, or if the risk reaches the Red threshold (76+), the system sends immediate **Emergency SMS Alerts** to trusted contacts via Twilio and displays on-screen emergency dispatches with live Google Maps links.

---

## 🛠️ Tech Stack

- **Python 3.10+** (Pure Python 3 standard syntax)
- **Streamlit (>= 1.37)**: Modern interactive web dashboard using `@st.fragment` for non-blocking periodic updates
- **Folium & Streamlit-Folium**: Interactive OpenStreetMap visualization without any paid map API keys
- **Pandas**: Fast CSV reading and route coordinate parsing
- **Twilio**: Official Python package (`twilio`) for SMS dispatch
- **Pytest**: Complete automated unit test suite

---

## 📂 Project Structure

```text
safe_ride/
├── app.py                       # Streamlit user interface (presentation layer only)
├── scoring.py                   # Pure Python rule engine & scoring logic (no UI code)
├── utils.py                     # Distance calculation (Haversine), time base, CSV loading
├── alert.py                     # Twilio SMS dispatcher, phone validator, allowed-number filter
├── make_sample_data.py          # Generates test1–test4 CSV files in data/
├── requirements.txt             # Package dependencies
├── README.md                    # Complete documentation and viva guide
├── .gitignore                   # Excludes secrets, caches, venv
├── .streamlit/
│   ├── config.toml              # Streamlit configuration (headless = true for Cloud)
│   └── secrets.toml.example    # Template — copy to secrets.toml and fill in values
├── data/                        # GPS trajectory CSV files (lat, lon)
│   ├── test1_normal.csv
│   ├── test2_detour.csv
│   ├── test3_wrong_direction.csv
│   └── test4_deviation_recovery.csv
└── tests/                       # Automated Pytest suite
    ├── test_scoring.py          # All scoring & check-in lifecycle tests
    ├── test_scenarios.py        # Full integration tests on the 4 CSV datasets
    ├── test_alert.py            # Twilio SMS, phone validation & allowed-list tests
    ├── test_allclear.py         # All-clear follow-up & lifecycle unit tests
    └── test_utils_and_alert.py  # Utility tests for distance & time base
```

---

## 📐 Official Scoring Rules & Check-In Lifecycle

All constants are defined at the top of [`scoring.py`](scoring.py):
```python
READING_SECONDS = 5            # 1 GPS reading arrives every 5 seconds
MIN_CHANGE_METRES = 1          # Changes < 1 m considered stationary ("stopped")
STOP_READINGS_LIMIT = 60       # 60 readings x 5 s = 5 minutes of continuous stop
CHECKIN_TIMEOUT_SECONDS = 30   # Rider has 30 seconds to respond to check-in
RECHECK_SECONDS = 60           # 60-second delay between repeated Yellow check-ins
PROGRESS_REDUCTION = 10        # Warning points reduced per progress reading
```

### 1. Movement Classification
- Distance increased by ≥ 1 m → **`away`**
- Distance decreased by ≥ 1 m → **`progress`**
- Distance change < 1 m → **`stopped`**
- First reading → **`start`** (no previous comparison, changes nothing).

### 2. Away Streak & Warning Points
- `away_streak` tracks consecutive away readings.
- Streak reaches **3**: add **+30 warning points**.
- Streak reaches **4**: add **+10 warning points** (total 40).
- Streak reaches **5**: add **+10 warning points** (total 50).
- Streak > 5: add **nothing more** (capped at 50 deviation points per streak).

### 3. Progress (Moving Closer)
- Resets `away_streak` to 0.
- Resets `stopped_counter` to 0.
- Removes stop points (the 15 stop points from Rule 9 reset to 0).
- Decreases `warning_points` by **10 points** per progress reading (never below 0).

### 4. Vehicle Stopped
- Keeps all existing points; does not reset `away_streak`.
- Increments `stopped_counter`.
- When the vehicle moves again (`away` or `progress`), `stopped_counter` resets to 0 and the 15 stop points are removed.

### 5. Time-of-Day Base
- **Morning** (5 AM – 12 PM): `0 points`
- **Afternoon** (12 PM – 5 PM): `5 points`
- **Evening** (5 PM – 9 PM): `10 points`
- **Night** (9 PM – 5 AM): `25 points`

### 6. Total Score & Risk Levels
Total Score = min(100, Time Base + Warning Points + Stop Points)
- 🟢 **Green Level**: `0 to 30` (Safe)
- 🟡 **Yellow Level**: `31 to 75` (Caution / Warning)
- 🔴 **Red Level**: `76 to 100` (High Danger)

### 7. Check-In Lifecycle & All-Clear Follow-Up
- Each check-in has a status: **`open`** (< 30 s) or **`expired`** (≥ 30 s, no reply).
- **When 30 seconds pass with no reply**:
  - Score check-in: `+30 warning points` once. Status → expired.
  - Stop check-in: `+15 stop points` + emergency alert once. Status → expired.
  - Check-in **stays on screen** in red until the rider taps a button or the ride ends.
- **Late "I'm okay"** on an expired check-in:
  - Removes the no-reply points that were added (score goes down).
  - If an alert was already sent (Red score alert, "I'm NOT okay", unanswered stop check-in, or SOS), sends **ONE all-clear follow-up message** to the trusted contact!
  - The screen displays: *"Alert was already sent. All-clear sent to the trusted contact."*
- **"I'm safe now - send all-clear" button**:
  - Appears after any alert has been sent and no all-clear has been sent since.
  - Tapping it sends the all-clear message and the button immediately disappears!
- **All-Clear Rules**:
  - **Never send an all-clear if no alert was sent.** An on-time "I'm okay" (before 30 s) sends no all-clear.
  - Send **only one all-clear per alert**. If a new alert is sent later (e.g. SOS pressed again), a new all-clear is allowed after it.
  - Message text (under 300 characters):  
    `"SAFE RIDE UPDATE: The rider has confirmed they are SAFE. Please ignore the earlier alert. Score: <score> (<level>). Location: https://www.google.com/maps?q=LAT,LON"`
  - If the SMS cannot be sent (missing credentials, trial template mode, or network failure), the full text is shown on screen in a **green box** and added to the live event log. Never crashes.
- **Late "I'm NOT okay"** sends an alert if one was not already sent for this check-in.
- **On-time "I'm okay"** (before 30 s): closes check-in, no points added, no alert, no all-clear.

---

## 💻 Installation & Setup

### 1. Clone or download the project
```bash
git clone https://github.com/YOUR_USERNAME/safe_ride.git
cd safe_ride
```
Or simply download and extract the ZIP.

### 2. Install Required Packages
```bash
pip install -r requirements.txt
```

---

## 📍 Generating Demo Ride Data

The app generates the 4 CSV files automatically on first run. You can also generate them manually:
```bash
python make_sample_data.py
```
This creates:
- `data/test1_normal.csv` (50 rows: vehicle moves steadily closer)
- `data/test2_detour.csv` (49 rows: moves closer, detours for exactly 2 readings, then progresses)
- `data/test3_wrong_direction.csv` (90 rows: progress, moves away 8 readings, stops 66 readings, then closer)
- `data/test4_deviation_recovery.csv` (47 rows: 8 closer, 5 away, 34 closer; no stops)

---

## 🧪 Running the Unit Tests

```bash
pytest tests/ -v
```

**All 52 tests pass with 0 failures**:
- All-clear follow-up message lifecycle & button tests (`test_allclear.py`)
- Check-in expiration and late response tests (`test_scoring.py`)
- Full scenario integration tests (`test_scenarios.py`)
- Twilio phone validation, SMS format, allowed-list filter tests (`test_alert.py`)
- Haversine distance, time base, CSV loader tests (`test_utils_and_alert.py`)

---

## 🚀 Starting the Streamlit App

```bash
streamlit run app.py
```
On Windows, if you see Unicode errors:
```powershell
$env:PYTHONUTF8="1"; streamlit run app.py
```
Open **`http://localhost:8501`** in your browser.

---

## 🎬 Demo Walkthrough (Test Scenarios 1 to 4)

### Scenario 1: Test 1 (Normal Ride)
1. Select **Test 1 (Normal Ride)** from the sidebar.
2. Select **Morning** (Base = 0).
3. Click **Start Ride**.
4. **Result**: Every reading is `🟢 Progress`. Score stays **0 (Green)**. No alerts.

### Scenario 2: Test 2 (Detour)
1. Select **Test 2 (Detour)** and click **Start Ride**.
2. **Result**: Moves away for **exactly 2 readings** (streak = 2, 0 points added since < 3). Progress resets streak. Score stays **0 (Green)**.

### Scenario 3: Test 3 (Wrong Direction & Stop with Expired Check-In)
1. Select **Test 3 (Wrong Direction & Stop)** and **Night** time (Base = 25).
2. Click **Start Ride**.
3. **Deviation**: 8 away readings → 50 warning points → Yellow check-in → Tap **"I'm okay"**.
4. **Stop**: Vehicle stops for 60 readings → **Stop Check-In** opens.
5. **Wait 30 s without answering**: Status → expired. +15 stop points. Alert sent. Score = 90 (Red).
6. **Tap late "I'm okay"**: 15 stop points removed → Score drops to 75. Log: *"Alert was already sent. Rider confirmed safe."*

### Scenario 4: Test 4 (Deviation and Recovery)
1. Select **Test 4: Deviation and recovery**, leave **Morning** (Base = 0).
2. Click **Start Ride**.
3. **Deviation**: 8 progress readings, then 5 away → streak 3 (+30), 4 (+40), 5 (+50) → Score 50 (Yellow) → check-in opens → Tap **"I'm okay"**.
4. **Recovery**: Each progress reading removes 10 points: 40 → 30 → 20 → 10 → 0. Score returns to 0.

---

## 📲 SMS Alert Configuration (Twilio)

The app works **100% out of the box without Twilio credentials**: if credentials are not configured, it shows an on-screen emergency alert box with GPS coordinates and a clickable Google Maps link.

### Steps to Set Up Twilio:
1. Sign up for a free trial account at [twilio.com](https://www.twilio.com/).
2. From the Twilio Console, copy your **Account SID**, **Auth Token**, and a free **Twilio Phone Number**.
3. Verify the recipient number in the Console (*Phone Numbers → Verified Caller IDs*).
4. Create `.streamlit/secrets.toml` (copy from `secrets.toml.example`):
   ```toml
   TWILIO_ACCOUNT_SID = "ACxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"
   TWILIO_AUTH_TOKEN  = "your_auth_token"
   TWILIO_FROM_NUMBER = "+15005550006"
   ```
5. Click **"📲 Send test SMS"** in the sidebar to verify delivery.

> **Never commit `secrets.toml` to git.** It is excluded by `.gitignore`.

---

## 🌐 Deploy on Streamlit Community Cloud

Share a live link with anyone for free — no server needed.

### Step 1: Create a GitHub Repository
1. Go to [github.com](https://github.com) and sign in.
2. Click **New repository**, give it a name (e.g. `safe-ride`), set it to **Public**, and click **Create**.

### Step 2: Upload the Project
Push the project to GitHub. From your project folder:
```bash
git init
git add .
git commit -m "Initial commit: Safe Ride app"
git remote add origin https://github.com/YOUR_USERNAME/safe-ride.git
git branch -M main
git push -u origin main
```
Make sure `.gitignore` is included so `secrets.toml` is never uploaded.

### Step 3: Deploy on Streamlit Community Cloud
1. Go to [share.streamlit.io](https://share.streamlit.io) and sign in with your GitHub account.
2. Click **New app**.
3. Choose your repository (`safe-ride`), branch (`main`), and set **Main file path** to `app.py`.
4. Click **Advanced settings** → paste your secrets in the **Secrets** box in TOML format:
   ```toml
   TWILIO_ACCOUNT_SID = "ACxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"
   TWILIO_AUTH_TOKEN  = "your_auth_token"
   TWILIO_FROM_NUMBER = "+15005550006"
   ALLOWED_PHONE_NUMBERS = "+919876543210"
   ```
5. Click **Deploy!**

After a minute or two your app is live at a public URL like:
`https://your-username-safe-ride-app-XXXX.streamlit.app`

> The CSV data files are auto-generated on first startup, so the app works on a fresh deployment without any manual step.

---

## 🔒 Public Demo Safety

When the app is shared with the public link, three safeguards prevent misuse:

| Safeguard | How it works |
|-----------|-------------|
| **Allowed number list** | Set `ALLOWED_PHONE_NUMBERS` in secrets (comma-separated E.164). Real SMS is only sent to those numbers; others get the on-screen alert. |
| **Session SMS limit** | At most **5 SMS per browser session**. After that, alerts are shown on-screen only. |
| **Demo notice** | A note in the sidebar reads: *"Demo prototype. Alerts are simulated unless the contact is on the allowed list."* |

---

## 🎓 Viva & Project Defense Questions

### Q1: Why use SMS alerts (Twilio) instead of emails?
> **Answer**: SMS alerts are delivered directly to the trusted contact's cellular network without requiring active mobile data or an email app open. In an emergency, SMS notifications provide higher visibility and faster response times.

### Q2: How does the expired check-in system protect the rider?
> **Answer**: Previously, timed-out check-ins disappeared immediately. Now, an unanswered check-in stays permanently visible in red. This allows an incapacitated or delayed rider to still respond late. If the rider later taps "I'm okay", the system immediately relieves false penalty points while keeping a log that the rider confirmed safety.

### Q3: What happens in Test 4 (Deviation and Recovery)?
> **Answer**: Test 4 demonstrates that deviation points are not permanent. When a driver temporarily deviates (away streak 5 → 50 points), the passenger can confirm safety. As soon as the vehicle resumes moving toward the destination, each reading restores confidence by peeling off 10 warning points until the score returns to 0.

### Q4: How is the trusted contact phone number validated?
> **Answer**: In `alert.py`, `validate_and_format_phone()` checks the input. If a 10-digit number is provided (e.g. `9876543210`), it automatically prepends the Indian country code `+91`. Full international E.164 numbers (e.g. `+14155552671`) are validated according to ITU standards. If invalid, the app blocks the ride from starting with an instructive error message.

### Q5: How is the app safe to share publicly?
> **Answer**: Three layers of protection: (1) `ALLOWED_PHONE_NUMBERS` restricts real SMS to pre-approved numbers only; (2) a session-level counter caps SMS at 5 per browser session; (3) a sidebar notice tells visitors the app is a demo prototype. If Twilio credentials are absent, only on-screen alerts are shown — no SMS is ever sent.

### Q6: Why does the app work without any secrets configured?
> **Answer**: `send_alert_sms()` is wrapped in a try/except that returns `(False, "reason")` instead of raising an exception. The app checks the return value and shows an on-screen alert box containing the reason, the GPS coordinates, and a live Google Maps link so the demo still works without any external service.

### Q7: What is the "All-Clear" follow-up message and when is it sent?
> **Answer**: If an emergency alert was already dispatched to a trusted contact (e.g. from an unanswered stop check-in, Red score, "I'm NOT okay", or SOS), the contact is in a state of distress. If the rider later confirms they are safe (by tapping late "I'm okay" or the "I'm safe now - send all-clear" button), the system sends an immediate follow-up SMS: *"SAFE RIDE UPDATE: The rider has confirmed they are SAFE. Please ignore the earlier alert."* This reassures the trusted contact and eliminates false panic.

### Q8: How does the system prevent duplicate all-clear messages?
> **Answer**: Through the `AllClearTracker` state machine:
> 1. An all-clear can **never** be sent if no emergency alert was dispatched first.
> 2. Exactly **one** all-clear message is allowed per alert.
> 3. Once sent, the "I'm safe now - send all-clear" button immediately disappears from the UI.
> 4. If a new alert is triggered later in the ride, the tracker re-arms, permitting a new all-clear follow-up.
