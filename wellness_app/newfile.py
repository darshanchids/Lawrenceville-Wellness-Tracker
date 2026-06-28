import streamlit as st                    # Streamlit = UI library; reruns script on every interaction
from pathlib import Path                 # Path = safer file paths than raw strings
import pandas as pd                      # Pandas = table (DataFrame) manipulation + chart-ready data


# -------------------------
# User login file
# -------------------------
# This file stores accounts in the format:
#   username|password
# One account per line.
userinfo = Path("userinfo.txt")


# ---------- load_users ----------
def load_users():
    """
    Load usernames + passwords from userinfo.txt.

    Returns:
        users (dict): {username: password}

    Error handling:
    - FileNotFoundError is expected on first run -> return {}.
    """
    users = {}

    try:
        with open(userinfo, "r") as u:
            for line in u:
                line = line.strip()              # remove whitespace/newlines
                if line == "":
                    continue                     # skip blank lines

                parts = line.split("|")          # expected: ["username", "password"]

                # Guard: skip malformed lines (prevents index errors)
                if len(parts) != 2:
                    continue

                username = parts[0]
                password = parts[1]
                users[username] = password       # dictionary lookup later is fast (avg O(1))

    except FileNotFoundError:
        # First run: file may not exist yet
        pass

    return users


# ---------- save_user ----------
def save_user(username, password):
    """
    Append a new username/password pair to userinfo.txt.

    Error handling:
    - try/except ONLY around file I/O, because file I/O can fail unexpectedly.
    """
    try:
        with open(userinfo, "a") as f:
            f.write(f"{username}|{password}\n")
    except OSError:
        # Raise back to caller so UI can show a friendly error
        raise


# ---------- FRONT END STATE ----------
# Streamlit reruns scripts constantly, so session_state is how we "remember" login.
if "logged_in" not in st.session_state:
    st.session_state.logged_in = False

if "current_user" not in st.session_state:
    st.session_state.current_user = ""

# Used by wellnesshub page to focus a section (wellness / academic / diet)
if "hub_focus" not in st.session_state:
    st.session_state.hub_focus = "wellness"


# -------------------------
# Helpers for schema compatibility + safety
# -------------------------
def apply_column_aliases(df: pd.DataFrame) -> pd.DataFrame:
    """
    Support older saved data that used older column names.
    Prevents KeyError when older CSVs still exist.

    Old -> New:
      sleep        -> sleep_hours
      mood_slider  -> mood
      exercise     -> exercise_minutes
    """
    aliases = {
        "sleep": "sleep_hours",
        "mood_slider": "mood",
        "exercise": "exercise_minutes",
    }

    for old, new in aliases.items():
        if old in df.columns and new not in df.columns:
            df[new] = df[old]

    return df


def coerce_numeric(df: pd.DataFrame, cols: list[str]) -> pd.DataFrame:
    """
    Convert specific columns to numeric safely.

    Why this is safe:
    - errors="coerce" turns invalid values into NaN instead of crashing.
    """
    for c in cols:
        if c in df.columns:
            df[c] = pd.to_numeric(df[c], errors="coerce")
    return df


def safe_float(x):
    """
    Safely convert unknown values to float.

    Returns:
        float if conversion works, else None

    Why:
    - float("abc") -> ValueError
    - float(None)  -> TypeError
    This prevents those crashes.
    """
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


# ---------- HOMEPAGE ----------
def show_homepage(display_name="name"):
    """
    Main dashboard page after login.

    Responsibilities:
    - Navigation buttons
    - Load user entries
    - Show General Sleep Snapshot (restored feature)
    - Show Mood + Sleep trends
    - Show Daily Insights
    - Show To-Do list (tasks)
    """
    st.title(f"Welcome {display_name}!")
    st.write("Your Wellness Tracker — Dashboard")

    # -------------------------
    # Top navigation buttons
    # -------------------------
    # These send you to other Streamlit pages in pages/
    c1, c2, c3 = st.columns(3)

    with c1:
        if st.button("Sleep Data", use_container_width=True):
            st.switch_page("pages/sleepdata.py")

    with c2:
        if st.button("Food Data", use_container_width=True):
            st.switch_page("pages/fooddata.py")

    with c3:
        if st.button("Wellness Hub", use_container_width=True):
            st.session_state.hub_focus = "wellness"
            st.switch_page("pages/wellnesshub.py")

    st.divider()
    st.subheader("Your Dashboard")

    username = st.session_state.current_user

    # -------------------------
    # Load entries (file/database layer)
    # -------------------------
    # try/except prevents the entire dashboard from crashing if load_entries has a problem
    try:
        from _data_store import load_entries
        entries = load_entries(username)   # expected: list of dict rows
    except Exception:
        st.error("Could not load your check-ins (data file may be missing or corrupted).")
        entries = []

    # If no entries, we stop early (no charts possible)
    if not entries:
        st.info("No check-ins yet — submit your first check-in to unlock charts + insights.")
        st.divider()
    else:
        # Convert list-of-dicts -> DataFrame so charts and filters are easy
        df = pd.DataFrame(entries)

        # Upgrade old column names to standardized ones
        df = apply_column_aliases(df)

        # Parse date safely; bad dates become NaT instead of crashing
        if "date" in df.columns:
            df["date"] = pd.to_datetime(df["date"], errors="coerce")

        # Convert numeric columns safely (bad values -> NaN)
        df = coerce_numeric(
            df,
            cols=[
                "sleep_hours", "mood", "stress", "exercise_minutes", "sentiment_score",
                "homework_load", "water_cups"
            ]
        )

        # Sort by date so graphs draw in chronological order
        if "date" in df.columns:
            df = df.sort_values("date")

        # =========================================================
        # ✅ GENERAL SLEEP SNAPSHOT (RESTORED FEATURE, FIXED)
        # =========================================================
        # This is your quick "overall sleep trend" on the homepage.
        # FIX: we create a real date-only column before grouping so output is stable.
        st.subheader("General Sleep Snapshot")

        if "date" not in df.columns or "sleep_hours" not in df.columns:
            st.info("Sleep snapshot not available yet (missing date or sleep_hours).")
        else:
            sleep_chart_df = df.dropna(subset=["date", "sleep_hours"]).copy()

            if len(sleep_chart_df) == 0:
                st.info("Not enough valid sleep data to graph yet.")
            else:
                # Create a real column so groupby always returns 2 columns reliably
                sleep_chart_df["date_only"] = sleep_chart_df["date"].dt.date

                # Average sleep per day (handles multiple entries per day)
                daily_sleep = (
                    sleep_chart_df.groupby("date_only", as_index=False)["sleep_hours"]
                    .mean()
                    .sort_values("date_only")
                )

                # Rename to make the chart axis label nicer
                daily_sleep = daily_sleep.rename(columns={"date_only": "date"})

                st.line_chart(daily_sleep, x="date", y="sleep_hours", use_container_width=True)

       
        # -------------------------
        # Mood Over Time chart
        # -------------------------
        st.subheader("Mood Over Time")

        if "date" not in df.columns or "mood" not in df.columns:
            st.info("Mood chart not available yet (missing mood or date).")
        else:
            mood_df = df.dropna(subset=["date", "mood"]).copy()
            if len(mood_df) == 0:
                st.info("Not enough valid mood/date data to graph yet.")
            else:
                st.line_chart(mood_df, x="date", y="mood", use_container_width=True)

        st.divider()

        # -------------------------
        # Daily Insights (latest valid row)
        # -------------------------
        st.subheader("Daily Insights")

        # Choose the most recent row with a valid date if possible
        if "date" in df.columns:
            recent_df = df.dropna(subset=["date"])
            last = recent_df.iloc[-1] if len(recent_df) > 0 else df.iloc[-1]
        else:
            last = df.iloc[-1]

        # Pull values from the most recent entry
        sleep_val = last.get("sleep_hours")
        stress_val = last.get("stress")
        mood_val = last.get("mood")
        sentiment_val = last.get("sentiment_score")
        exercise_val = last.get("exercise_minutes")

        # Convert safely for comparisons
        sleep_f = safe_float(sleep_val)
        stress_f = safe_float(stress_val)
        mood_f = safe_float(mood_val)
        sentiment_f = safe_float(sentiment_val)
        exercise_f = safe_float(exercise_val)

        # Tough day = high stress + negative journaling sentiment (simple rule)
        tough_day = (stress_f is not None and stress_f > 8) and (sentiment_f is not None and sentiment_f < -2)

        if tough_day:
            st.warning("It looks like you’ve had a tough day. Consider checking out these resources.")
            b1, b2, b3 = st.columns(3)

            with b1:
                if st.button("Academic stress help"):
                    st.session_state.hub_focus = "academic"
                    st.switch_page("pages/wellnesshub.py")

            with b2:
                if st.button("Medical / mental health"):
                    st.session_state.hub_focus = "wellness"
                    st.switch_page("pages/wellnesshub.py")

            with b3:
                if st.button("Dietary / food support"):
                    st.session_state.hub_focus = "diet"
                    st.switch_page("pages/wellnesshub.py")

        # Build a set of messages based on today's values
        messages = []

        if sleep_f is not None and sleep_f < 6:
            messages.append("⚠️ Low sleep may affect focus today.")

        if stress_f is not None and stress_f > 8:
            messages.append("🌬 Try a 5-minute breathing break.")

        if sleep_f is not None and stress_f is not None and sleep_f >= 7 and stress_f <= 5:
            messages.append("✅ Nice balance today — solid sleep and manageable stress.")

        if exercise_f is not None and exercise_f > 0:
            messages.append("🏃 Great job getting movement in today.")

        if mood_f is not None and mood_f >= 8:
            messages.append("😄 Your mood looks strong today — keep it going.")

        if sentiment_f is not None and sentiment_f >= 2:
            messages.append("📝 Your journaling sounds positive today.")

        if len(messages) == 0 and not tough_day:
            messages.append("🙂 You’re doing okay — keep tracking and you’ll spot patterns over time.")

        for m in messages:
            st.info(m)

    # =========================================================
    # TO-DO LIST (TASK SYSTEM)
    # =========================================================
    st.divider()
    st.subheader("To-Do List")

    # Load task functions (centralized in data store)
    try:
        from _data_store import load_tasks, add_task, toggle_task_done, delete_task
    except Exception:
        st.error("Task system unavailable (data store import failed).")
        return

    # Form makes the add-task input clean (won't re-submit on rerun unless button clicked)
    with st.form("add_task_form", clear_on_submit=True):
        task_text = st.text_input("New task")
        due = st.date_input("Due date (optional)", value=None)
        priority = st.selectbox("Priority", ["Low", "Medium", "High"])
        submitted = st.form_submit_button("Add task")

        if submitted:
            if task_text.strip() == "":
                st.error("Task cannot be blank.")
            else:
                due_str = "" if due is None else str(due)
                try:
                    add_task(username, task_text.strip(), due_str, priority)
                    st.success("Task added!")
                    st.rerun()
                except Exception:
                    st.error("Could not save task (file may be locked or unavailable).")

    # Load tasks for display
    try:
        tasks = load_tasks(username)
    except Exception:
        st.error("Could not load tasks (data may be corrupted).")
        tasks = []

    if not tasks:
        st.info("No tasks yet. Add one above!")
    else:
        # Sort tasks: priority then due date
        priority_rank = {"High": 0, "Medium": 1, "Low": 2}

        def sort_key(t):
            p = t.get("priority", "Medium")
            due_str = t.get("due_date", "")
            return (priority_rank.get(p, 1), due_str)

        tasks_sorted = sorted(tasks, key=sort_key)

        for t in tasks_sorted:
            done = (t.get("done", "0") == "1")

            label = f'[{t.get("priority","Medium")}] {t.get("task","")}'
            if t.get("due_date"):
                label += f' (due {t["due_date"]})'

            c1, c2, c3 = st.columns([6, 2, 2])

            with c1:
                st.write(("✅ " if done else "⬜ ") + label)

            with c2:
                if st.button("Toggle", key=f"toggle_{t['id']}"):
                    try:
                        toggle_task_done(username, t["id"])
                        st.rerun()
                    except Exception:
                        st.error("Could not update task status.")

            with c3:
                if st.button("Delete", key=f"delete_{t['id']}"):
                    try:
                        delete_task(username, t["id"])
                        st.rerun()
                    except Exception:
                        st.error("Could not delete task.")

    # -------------------------
    # Logout button
    # -------------------------
    st.divider()
    if st.button("Log out"):
        st.session_state.logged_in = False
        st.session_state.current_user = ""
        st.rerun()


def login(users):
    """
    Login screen logic.

    Notes:
    - Invalid credentials are expected input, so we use if-statements (validation).
    """
    st.subheader("Login")

    username = st.text_input("Input Username", key="login_username")
    password = st.text_input("Input Password", type="password", key="login_password")

    if st.button("Submit Login"):
        if username in users and users[username] == password:
            st.success("successful login!")
            st.session_state.logged_in = True
            st.session_state.current_user = username
            st.rerun()
        else:
            st.error("username and/or password invalid")


def register(users):
    """
    Register screen logic.

    Rules:
    - Guard clauses handle expected user mistakes (blank, duplicate, bad delimiter).
    - try/except wraps ONLY file I/O, because that can fail unexpectedly.
    """
    st.subheader("Register")

    username = st.text_input("Create Username", key="reg_username")
    password = st.text_input("Create Password", type="password", key="reg_password")

    if st.button("Submit Register"):
        # Clean inputs so accidental spaces don't create "different" usernames
        username = username.strip()
        password = password.strip()

        # Guard clause: expected input problems
        if username == "":
            st.error("Username cannot be blank.")
            return

        if password == "":
            st.error("Password cannot be blank.")
            return

        # Prevent breaking the file format "username|password"
        if "|" in username or "|" in password:
            st.error("Username/password cannot contain '|'.")
            return

        if username in users:
            st.error("User already registered. Please log in or choose a different username.")
            return

        # File write = place where try/except makes sense
        try:
            save_user(username, password)
        except OSError:
            st.error("Unexpected file error while creating your account. Please try again.")
            st.stop()

        # Auto-login after registration
        st.session_state.logged_in = True
        st.session_state.current_user = username

        st.success("Account created — you are now logged in!")
        st.rerun()


# ---------- APP ROUTER ----------
# Load users once at startup
users = load_users()

# If logged in, show the homepage; otherwise show login/register tabs
if st.session_state.logged_in:
    show_homepage(st.session_state.current_user)
else:
    st.write("Login to the Student Wellness Tracker")

    tab1, tab2 = st.tabs(["Login", "Register"])
    with tab1:
        login(users)
    with tab2:
        register(users)

    st.info("Not logged in yet.")