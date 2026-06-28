"""
newentry.py

This is the ONLY page that WRITES data.

Plain English:
- Students submit their daily check-in here.
- If they submit again, we OVERWRITE today's entry instead of making duplicates.
- Every other page (Sleep, Food Data, Journal analysis) should become a VIEW:
  it reads the same master table and displays graphs / patterns.
"""

import streamlit as st
# streamlit is what creates the UI (inputs, buttons, layouts).

from datetime import date
# date.today() gives us today's date so we can save "today's entry".

# Import our data layer functions (so we don't duplicate file logic on every page).
from _data_store import load_entries, upsert_entry, simple_sentiment_score, fetch_tsai_menu_safe

import sys
from pathlib import Path

# Add the project root directory to Python’s path
sys.path.append(str(Path(__file__).resolve().parents[1]))
from _data_store import load_entries, upsert_entry, simple_sentiment_score, fetch_tsai_menu_safe
# -------------------------
# Session State (login tracking)
# -------------------------
# We use session_state so Streamlit remembers login status while the app is open.

if "logged_in" not in st.session_state:
    st.session_state.logged_in = False

if "current_user" not in st.session_state:
    st.session_state.current_user = None


# -------------------------
# Page header
# -------------------------
st.title("Wellness Tracker")
st.subheader("Daily Check-in")
st.caption("Submitting multiple times updates today's entry (no duplicates).")


# -------------------------
# Require login
# -------------------------
# We do not allow writing to files unless we know who the user is.
username = st.session_state.current_user

if not username:
    st.error("Please log in first.")
    st.stop()


# -------------------------
# Load menu (scrape)
# -------------------------
# We try to scrape the Tsai menu.
# If bs4 isn't installed or the website fails, this returns {} and the page still works.
with st.spinner("Loading Tsai menu…"):
    tsai_menu = fetch_tsai_menu_safe()

st.divider()


# -------------------------
# Section 1: Core wellness inputs
# -------------------------
st.markdown("## 🛌 Sleep + Mindset")

# Hours of sleep as a number (float).
sleep_hours = st.number_input(
    "Hours of sleep",
    min_value=0.0,
    max_value=24.0,
    step=0.5
)

# Mood and stress as simple 1–10 sliders.
mood = st.slider("Mood (1–10)", 1, 10, 5)
stress = st.slider("Stress (1–10)", 1, 10, 5)

# Exercise minutes as an integer input.
exercise_minutes = st.number_input(
    "Exercise minutes",
    min_value=0,
    max_value=300,
    step=5
)

st.divider()


# -------------------------
# Section 2: Schedule-aware context
# -------------------------
st.markdown("## 📚 Schedule Context (Lawrenceville-aware)")
st.caption("This makes pattern finding way more accurate, because it explains *why* days feel different.")

colA, colB, colC = st.columns(3)

with colA:
    practice = st.selectbox(
        "Practice / workout intensity",
        ["none", "light", "normal", "hard"]
    )

with colB:
    homework_load = st.slider(
        "Homework load (1 = light, 10 = brutal)",
        1, 10, 5
    )

with colC:
    test_or_deadline = st.radio(
        "Test / big deadline today?",
        ["no", "yes"],
        horizontal=True
    )

day_type = st.selectbox(
    "Day type",
    ["weekday", "saturday", "sunday", "travel", "other"]
)

st.divider()


# -------------------------
# Section 3: Drinks + timing
# -------------------------
st.markdown("## 🥤 Drinks + Timing")

col1, col2, col3 = st.columns(3)

with col1:
    water_cups = st.slider("Water (cups)", 0, 12, 4)

with col2:
    caffeine_type = st.selectbox(
        "Caffeine",
        ["none", "coffee", "tea", "energy drink", "soda", "other"]
    )

with col3:
    caffeine_after_3pm = st.radio(
        "Any caffeine after 3pm?",
        ["no", "yes"],
        horizontal=True
    )

late_food = st.radio(
    "Ate within ~2 hours of bedtime?",
    ["no", "yes"],
    horizontal=True
)

st.divider()


# -------------------------
# Section 4: Food (Tsai scraping + holistic text)
# -------------------------
st.markdown("## 🍽️ Food Log (Tsai menu + text)")
st.caption("Use Tsai picks if you ate at Tsai. Use text boxes for dorm snacks / off-campus / anything else.")

# Defaults (in case menu isn't available)
selected_items = []
selected_menu_date = date.today().isoformat()
selected_meal = "Lunch"

# If the menu scrape worked, show the menu picker.
if tsai_menu:
    available_dates = sorted(tsai_menu.keys())

    # Pick default date = today if possible, otherwise latest available.
    today_iso = date.today().isoformat()
    default_idx = available_dates.index(today_iso) if today_iso in available_dates else len(available_dates) - 1

    selected_menu_date = st.selectbox("Tsai menu date", available_dates, index=default_idx)

    meals_available = list(tsai_menu.get(selected_menu_date, {}).keys())

    if meals_available:
        selected_meal = st.selectbox("Tsai meal", meals_available)

        meal_data = tsai_menu[selected_menu_date].get(selected_meal)

        # If the meal says closed, show the message you asked for.
        if isinstance(meal_data, str) and "CLOSED" in meal_data.upper():
            st.error("Tsai is closed.")
            selected_items = []
        else:
            # Otherwise give a multiselect of the menu items.
            items = meal_data if isinstance(meal_data, list) else []
            selected_items = st.multiselect("Select what you actually ate at Tsai", options=items)
    else:
        st.info("No meals found for that date.")
else:
    st.info("Tsai menu not available right now (either scrape failed or BeautifulSoup isn't installed).")

# These are holistic text fields that capture everything that isn't in the menu list.
breakfast_text = st.text_area("What did you eat for breakfast? (text)", height=80)
lunch_text = st.text_area("What did you eat for lunch? (text)", height=80)
dinner_text = st.text_area("What did you eat for dinner? (text)", height=80)
snacks_text = st.text_area("What did you snack on today? (text)", height=80)

food_notes = st.text_area(
    "Food notes (optional)",
    height=80,
    placeholder="Example: ‘felt more focused after protein’ or ‘late snacks made me groggy’"
)

st.divider()


# -------------------------
# Section 5: Journal
# -------------------------
st.markdown("## 📝 Journal")
journal_text = st.text_area("How was your day? (write freely)", height=160)


# -------------------------
# Submit button (UPsert entry)
# -------------------------
if st.button("Submit"):
    # ----- Intentional assumptions (assert) -----
    # These are meant to show error-handling / correctness checks for class.
    assert 0.0 <= sleep_hours <= 14.0
    assert 1 <= mood <= 10
    assert 1 <= stress <= 10
    assert 0 <= exercise_minutes <= 300

    # Combine text fields for a simple sentiment score.
    combined_text = f"{journal_text} {breakfast_text} {lunch_text} {dinner_text} {snacks_text} {food_notes}"
    sentiment = simple_sentiment_score(combined_text)

    # Build the updates dictionary (these are the columns we update for today).
    updates = {
        # wellness
        "sleep_hours": sleep_hours,
        "mood": mood,
        "stress": stress,
        "exercise_minutes": exercise_minutes,

        # schedule context
        "practice": practice,
        "homework_load": homework_load,
        "test_or_deadline": (test_or_deadline == "yes"),
        "day_type": day_type,

        # drinks + timing
        "water_cups": water_cups,
        "caffeine_type": caffeine_type,
        "caffeine_after_3pm": (caffeine_after_3pm == "yes"),
        "late_food": (late_food == "yes"),

        # food details
        "tsai_menu_date": selected_menu_date,
        "tsai_meal": selected_meal,
        "tsai_items": "; ".join(selected_items) if selected_items else "",
        "breakfast_text": breakfast_text,
        "lunch_text": lunch_text,
        "dinner_text": dinner_text,
        "snacks_text": snacks_text,
        "food_notes": food_notes,

        # journal
        "journal_text": journal_text,
        "sentiment_score": sentiment,
    }

    # Save the entry using UPSERT (overwrite today's row if it already exists)
    upsert_entry(username, date.today(), updates)

    st.success(f"Saved your check-in for {username} (updated today’s entry). ✅")


# -------------------------
# Preview old entries
# -------------------------
st.subheader("Past Check-ins (preview)")

rows = load_entries(username)

if len(rows) == 0:
    st.info("No entries yet — submit your first check-in above.")
else:
    # load_entries returns a list[dict], so turn it into a DataFrame for sorting/display
    import pandas as pd

    preview = pd.DataFrame(rows)

    # Sort newest first if we have a date column
    if "date" in preview.columns:
        preview = preview.sort_values("date", ascending=False)

    st.dataframe(preview, use_container_width=True)