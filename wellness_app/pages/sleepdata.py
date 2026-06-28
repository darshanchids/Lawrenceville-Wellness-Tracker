# =========================
# sleepdata.py (Streamlit page)
# =========================
"""
SLEEP DATA PAGE (Student-friendly analytics)

What this page does:
1) Loads the current user's entries CSV from user_data/
2) Lets the user choose a time window (3 days, 1 week, etc.)
3) Shows a sleep trend chart with a trendline (are you sleeping more or less over time?)
4) Shows "Sleep vs Key Habits" bar charts (easy to understand)
7) Keeps your existing pattern sections:
   - Best Sleep Recipe (top 25% sleep days)
   - Worst Sleep Recipe (bottom 25% sleep days)
   - Journal words that differ on bad vs good sleep days

This file is written to be robust:
- If a column doesn't exist yet, it shows a friendly message instead of crashing.
- If there aren't enough data points, it shows a friendly message instead of crashing.

ORAL EXAM NOTE:
- Streamlit reruns the whole script after *any* interaction (buttons, sliders, etc.)
- That’s why we store selected window size in st.session_state
"""

# ---------------------------------------------------------------------
# IMPORTS (plain-English explanation for each)
# ---------------------------------------------------------------------

# streamlit:
# - Builds the web app UI (buttons, charts, columns, session state, etc.)
import streamlit as st

# pandas:
# - "Spreadsheet tool in Python" for filtering rows, grouping, averages, and tables.
import pandas as pd

# numpy:
# - Math helper library. Here we use it for NaN and fitting a trendline with polyfit.
import numpy as np

# timedelta:
# - Represents a time difference (like "7 days") used to filter time windows.
from datetime import timedelta

# Path:
# - Clean, cross-platform file paths (Mac/Windows). Used for user_data/entries_username.csv.
from pathlib import Path


# ---------------------------------------------------------------------
# BASIC PAGE CONFIG
# ---------------------------------------------------------------------
st.set_page_config(page_title="Sleep Data", page_icon="😴", layout="wide")
# layout="wide" gives charts more horizontal space (better readability)


# ---------------------------------------------------------------------
# FILE / FOLDER SETUP
# ---------------------------------------------------------------------
# All per-user data files live inside this folder.
DATA_DIR = Path("user_data")
# This is where files like entries_<username>.csv are stored


# ---------------------------------------------------------------------
# LOGIN HELPERS
# ---------------------------------------------------------------------
def require_login() -> None:
    """
    Enforces login. If the user isn't logged in, show a warning and stop.

    Why we do this:
    - This page reads a user-specific file (entries_<username>.csv)
    - If we don't have a username, we can't load the right file

    ORAL EXAM NOTE:
    - st.stop() is Streamlit-specific: it halts the current page execution safely
      (prevents KeyError / file path errors later).
    """
    if "logged_in" not in st.session_state:
        st.session_state.logged_in = False  # default: not logged in
    if "current_user" not in st.session_state:
        st.session_state.current_user = ""  # default: no username selected

    # If not logged in OR missing username, block access to this page
    if (not st.session_state.logged_in) or (st.session_state.current_user == ""):
        st.warning("Please log in first.")
        st.stop()  # stop execution so we don't try reading user-specific files


def user_entries_path() -> Path:
    """
    Returns the file path for the logged-in user's entries CSV.
    Example: user_data/entries_darshan.csv
    """
    # Path / Path is a clean way to join paths across operating systems
    return DATA_DIR / f"entries_{st.session_state.current_user}.csv"


# ---------------------------------------------------------------------
# FOOD GROUP DETECTION (simple keyword matching)
# ---------------------------------------------------------------------
# These are intentionally simple
# We scan the meal text fields and count hits for each group.
# there could be a way in the future where we can input from a huge database
# especially because a lot of these foods are western! we shouldn't discriminate in our apps.

# (extra clarity)
# This is a heuristic: it’s not “nutrition facts,” it’s “keyword mentions.”
# Example: if a user writes "banana and yogurt" -> fruit + protein each get +1 hits.
FOOD_GROUPS = {
    "fruit": ["apple", "banana", "berries", "berry", "fruit", "orange", "grape", "strawberry"],
    "vegetables": ["salad", "broccoli", "carrot", "vegetable", "spinach", "lettuce"],
    "protein": ["chicken", "eggs", "beef", "fish", "tofu", "protein", "yogurt", "nuts", "turkey"],
    "grains": ["bread", "toast", "rice", "pasta", "cereal", "wrap", "pizza", "bagel", "oatmeal"],
    "sweets": ["cookie", "cookies", "candy", "cake", "ice cream", "chocolate", "brownie"],
}

FOOD_COLS = list(FOOD_GROUPS.keys())
# FOOD_COLS becomes: ["fruit","vegetables","protein","grains","sweets"]

MEAL_TEXT_COLS = ["breakfast_text", "lunch_text", "dinner_text", "snacks_text"]
# These are free-response text columns where the user describes meals


def add_food_group_columns(df: pd.DataFrame) -> pd.DataFrame:
    """
    Adds numeric columns for food groups:
    - fruit, vegetables, protein, grains, sweets

    Each value is "keyword hit count" for that day.

    If meal text columns aren't present yet, it returns df unchanged.

    ORAL EXAM NOTE:
    - We copy the DataFrame to avoid side effects (safer, easier to debug).
    """
    df = df.copy()  # defensive copy so we don't mutate caller's df

    if df.empty:
        # If no rows exist, return immediately (prevents errors later)
        return df

    # If none of the meal text columns exist, we cannot compute food groups.
    if not any(col in df.columns for col in MEAL_TEXT_COLS):
        # any(...) checks if at least one meal column exists
        return df

    def _combine_meals(row) -> str:
        # This helper takes one row/day and merges meal text into one searchable string.
        parts = []  # collects text snippets
        for col in MEAL_TEXT_COLS:
            # Only use columns that exist AND are not missing (NaN)
            if col in df.columns and pd.notna(row.get(col)):
                parts.append(str(row.get(col)))  # convert to string for safety
        return " ".join(parts).lower()  # lowercase helps match keywords consistently

    df["food_all_text"] = df.apply(_combine_meals, axis=1)
    # df.apply(..., axis=1) runs on each row.
    # This creates one combined text field per day.

    # Count keyword hits using word boundaries to reduce false matches.
    for group, keywords in FOOD_GROUPS.items():
        counts = 0  # will accumulate hits across all keywords in this group
        for word in keywords:
            # \bword\b means "word boundary" before and after the word.
            # This reduces false matches (e.g., "rice" shouldn't match "price").
            # str.contains returns True/False for each row; astype(int) makes True->1, False->0
            counts += df["food_all_text"].str.contains(rf"\b{word}\b", regex=True).astype(int)
        df[group] = counts  # store total hit count for this category

    return df  # return updated df with new columns


# ---------------------------------------------------------------------
# LOADING + CLEANING ENTRIES
# ---------------------------------------------------------------------
def load_entries_csv(path: Path) -> pd.DataFrame:
    """
    Loads user entries from CSV and cleans the columns needed for sleep analysis.

    Handles older column names:
    - sleep -> sleep_hours
    - mood_slider -> mood
    - exercise -> exercise_minutes

    Ensures:
    - date is parsed into a real date
    - sleep_hours is numeric
    - stress is numeric if present
    - sorted by date

    ORAL EXAM NOTE:
    - errors="coerce" is a safe conversion strategy:
      bad values become NaN/NaT instead of crashing.
    """
    if not path.exists():
        # If the file doesn't exist yet, return empty df (no crash)
        return pd.DataFrame()

    df = pd.read_csv(path)
    # This reads the CSV into a DataFrame (table of rows/columns).

    # --- Date parsing ---
    if "date" in df.columns:
        # Convert to datetime and then to just the date (drops time)
        df["date"] = pd.to_datetime(df["date"], errors="coerce").dt.date
        # errors="coerce" turns invalid strings into NaT instead of raising ValueError
    else:
        df["date"] = pd.NaT  # placeholder missing date column

    # --- Standardize sleep into sleep_hours ---
    if "sleep_hours" in df.columns:
        # Preferred column name
        df["sleep_hours"] = pd.to_numeric(df["sleep_hours"], errors="coerce")
    elif "sleep" in df.columns:
        # Backward compatibility with old column name
        df["sleep_hours"] = pd.to_numeric(df["sleep"], errors="coerce")
    else:
        df["sleep_hours"] = np.nan  # ensure column exists even if missing

    # --- Convert stress to numeric if present ---
    if "stress" in df.columns:
        df["stress"] = pd.to_numeric(df["stress"], errors="coerce")
        # numeric conversion prevents issues in comparisons/means later

    # --- Optional: convert homework_load/water_cups if present ---
    for col in ["homework_load", "water_cups"]:
        # loop demonstrates for-loop usage for repeated cleaning logic
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")

    # --- Drop rows missing essentials for sleep charts ---
    # (We can still show other sections, but trend charts need these)
    df = df.dropna(subset=["date", "sleep_hours"])
    # dropna(subset=...) removes rows where date OR sleep_hours is missing

    # --- Sort by date so charts look correct ---
    df = df.sort_values("date")
    # sorting ensures line charts are in chronological order

    return df


def filter_window(df: pd.DataFrame, days: int) -> pd.DataFrame:
    """
    Filters df to the last N days based on the latest date in the file.

    Why "latest date in file" instead of "today":
    - If someone stops logging for a bit, "today" would make the window empty.

    ORAL EXAM NOTE:
    - This uses boolean masking:
      df[(condition1) & (condition2)] selects only rows where both are True.
    """
    if df.empty:
        return df  # nothing to filter

    end_date = df["date"].max()
    # max() finds the latest recorded date in the dataset
    start_date = end_date - timedelta(days=days - 1)
    # start is N-1 days before end so "7 days" includes the end day

    # Boolean mask: keep rows within [start_date, end_date]
    return df[(df["date"] >= start_date) & (df["date"] <= end_date)].copy()
    # .copy() prevents SettingWithCopy warnings later


# ---------------------------------------------------------------------
# CHART HELPERS
# ---------------------------------------------------------------------
def add_trendline_time(df: pd.DataFrame, date_col: str, y_col: str) -> pd.DataFrame:
    """
    Adds a linear trendline column named 'trend' to a time series DataFrame.

    Steps:
    - Convert dates to datetime
    - Convert to x = days since first date
    - Fit line y = mx + b using np.polyfit
    - Add the trend values back into the DataFrame

    ORAL EXAM NOTE:
    - np.polyfit(x, y, 1) finds the best-fit line (degree 1 = linear)
      returning slope m and intercept b.
    """
    d = df[[date_col, y_col]].dropna().copy()
    # dropna ensures we don’t fit a trendline on missing points

    if len(d) < 2:
        # Need at least 2 points to fit a line
        return d

    d[date_col] = pd.to_datetime(d[date_col])
    # Ensure datetime so we can compute day differences
    d = d.sort_values(date_col)
    # sort for consistent x progression

    x = (d[date_col] - d[date_col].min()).dt.days.astype(float)
    # Convert dates into "days since first date" so x is numeric
    y = d[y_col].astype(float)
    # Ensure y is numeric float for polyfit

    m, b = np.polyfit(x, y, 1)
    # Linear regression: y ≈ m*x + b
    d["trend"] = m * x + b
    # Compute trend value for each x

    return d


def window_buttons(windows: dict, state_key: str, key_prefix: str) -> None:
    """
    Renders a row of buttons to select a time window.
    Stores the selected window size in st.session_state[state_key].

    ORAL EXAM NOTE:
    - We use session_state because Streamlit reruns on every click.
    - st.rerun() forces immediate refresh after updating the selection.
    """
    cols = st.columns(len(windows))
    # st.columns creates a horizontal row layout; one column per window option

    for i, (label, days) in enumerate(windows.items()):
        # enumerate gives us index i and the (label, days) pair
        with cols[i]:
            # Put each button in its own column for a row-of-buttons UI
            if st.button(label, key=f"{key_prefix}_{state_key}_{label}_{days}", use_container_width=True):
                st.session_state[state_key] = days
                # Store the selection so it persists across reruns
                st.rerun()
                # Immediately rerun so the page updates with the new window


# ---------------------------------------------------------------------
# UTILITY: robust boolean conversion
# ---------------------------------------------------------------------
def to_bool(value) -> bool:
    """
    Convert a variety of inputs into a real True/False.

    Examples that become True:
    - True, "True", "true", "yes", "y", "1", "t"

    Everything else becomes False.

    ORAL EXAM NOTE:
    - This is defensive programming: user data might be stored as strings.
    """
    s = str(value).strip().lower()
    # Convert anything to a string safely, remove spaces, and standardize case
    return s in {"true", "1", "yes", "y", "t"}
    # Membership test returns True/False


# ============================================================
# EXISTING PATTERN FINDER SECTIONS (kept)
# ============================================================
def build_candidates(df: pd.DataFrame) -> list[str]:
    """
    Decide which factor columns exist and have enough data to compare.

    Used by Best/Worst Sleep Recipe tables.

    ORAL EXAM NOTE:
    - This prevents KeyError because we only include columns that exist in df.
    - It also requires >=3 non-missing values so we don’t compute nonsense stats.
    """
    cands = []  # list of factor columns we will compare

    if "stress" in df.columns and df["stress"].notna().sum() >= 3:
        # notna().sum() counts how many real values exist
        cands.append("stress")

    for col in FOOD_COLS:
        # loop through food groups (fruit/vegetables/etc.)
        if col in df.columns and df[col].notna().sum() >= 3:
            cands.append(col)

    return cands


def best_sleep_recipe(df_full: pd.DataFrame) -> None:
    """
    Best Sleep Recipe = compare factors on top 25% sleep days vs other days.

    ORAL EXAM NOTE:
    - This is a percentile-based method: top 25% uses quantile(0.75).
    """
    st.subheader("Your Best Sleep Recipe (all-time)")

    sleep_only = df_full.dropna(subset=["sleep_hours"]).copy()
    # ensure sleep exists for the distribution + threshold

    if sleep_only["date"].nunique() < 10:
        # unique days check prevents misleading patterns from tiny datasets
        st.info("Add ~10+ unique days of sleep data to generate a reliable 'Best Sleep Recipe.'")
        return

    candidates = build_candidates(df_full)
    # candidates = only columns that exist and have enough data

    if not candidates:
        st.info("Not enough stress/food data filled in yet to build the recipe.")
        return

    threshold = sleep_only["sleep_hours"].quantile(0.75)
    # top 25% cutoff
    best_days = set(sleep_only[sleep_only["sleep_hours"] >= threshold]["date"])
    # set() makes membership checks fast when using .isin()
    other_days = set(sleep_only[sleep_only["sleep_hours"] < threshold]["date"])

    st.caption(f"Best-sleep cutoff: **≥ {threshold:.2f} hours** (top 25% of your days).")

    rows = []  # will become a table later

    for col in candidates:
        # d keeps only rows where sleep_hours and this factor exist
        d = df_full[["date", "sleep_hours", col]].dropna(subset=["sleep_hours", col]).copy()
        if d.empty:
            continue

        best_vals = d[d["date"].isin(best_days)][col]
        other_vals = d[d["date"].isin(other_days)][col]

        if len(best_vals) < 2 or len(other_vals) < 2:
            # need enough overlap to compare fairly
            continue

        rows.append({
            "factor": col,
            "avg_best_days": float(best_vals.mean()),
            "avg_other_days": float(other_vals.mean()),
            "best_minus_other": float(best_vals.mean() - other_vals.mean()),
        })

    if not rows:
        st.info("Not enough overlapping stress/food data with sleep yet.")
        return

    scorecard = pd.DataFrame(rows).sort_values("best_minus_other", key=lambda s: s.abs(), ascending=False)
    # sort by absolute difference so strongest relationships show at top
    # key=lambda s: s.abs() means we sort by magnitude, not sign

    st.dataframe(
        scorecard.style.format({
            "avg_best_days": "{:.2f}",
            "avg_other_days": "{:.2f}",
            "best_minus_other": "{:+.2f}",
        }),
        use_container_width=True,
    )


def worst_sleep_recipe(df_full: pd.DataFrame) -> None:
    """
    Worst Sleep Recipe = compare factors on bottom 25% sleep days vs other days.

    ORAL EXAM NOTE:
    - bottom 25% uses quantile(0.25).
    """
    st.subheader("Your Worst Sleep Recipe (all-time)")

    sleep_only = df_full.dropna(subset=["sleep_hours"]).copy()
    if sleep_only["date"].nunique() < 10:
        st.info("Add ~10+ unique days of sleep data to generate a reliable 'Worst Sleep Recipe.'")
        return

    candidates = build_candidates(df_full)
    if not candidates:
        st.info("Not enough stress/food data filled in yet to build the recipe.")
        return

    threshold = sleep_only["sleep_hours"].quantile(0.25)
    worst_days = set(sleep_only[sleep_only["sleep_hours"] <= threshold]["date"])
    other_days = set(sleep_only[sleep_only["sleep_hours"] > threshold]["date"])

    st.caption(f"Worst-sleep cutoff: **≤ {threshold:.2f} hours** (bottom 25% of your days).")

    rows = []

    for col in candidates:
        d = df_full[["date", "sleep_hours", col]].dropna(subset=["sleep_hours", col]).copy()
        if d.empty:
            continue

        worst_vals = d[d["date"].isin(worst_days)][col]
        other_vals = d[d["date"].isin(other_days)][col]

        if len(worst_vals) < 2 or len(other_vals) < 2:
            continue

        rows.append({
            "factor": col,
            "avg_worst_days": float(worst_vals.mean()),
            "avg_other_days": float(other_vals.mean()),
            "worst_minus_other": float(worst_vals.mean() - other_vals.mean()),
        })

    if not rows:
        st.info("Not enough overlapping stress/food data with sleep yet.")
        return

    scorecard = pd.DataFrame(rows).sort_values("worst_minus_other", key=lambda s: s.abs(), ascending=False)

    st.dataframe(
        scorecard.style.format({
            "avg_worst_days": "{:.2f}",
            "avg_other_days": "{:.2f}",
            "worst_minus_other": "{:+.2f}",
        }),
        use_container_width=True,
    )


# ---------------------------------------------------------------------
# JOURNAL WORD COMPARISON (BAD vs GOOD sleep)
# ---------------------------------------------------------------------
STOPWORDS = {
    # (extra clarity)
    # STOPWORDS = "uninformative words" we remove so results are meaningful
    "the", "a", "an", "and", "or", "but", "to", "of", "in", "on", "for", "with", "at", "by", "from",
    "is", "are", "was", "were", "be", "been", "being",
    "it", "this", "that", "these", "those",
    "i", "me", "my", "mine", "we", "our", "you", "your", "yours", "he", "she", "they", "them",
    "his", "her", "their",
    "as", "so", "if", "then", "than", "too", "very", "just", "not",
    "im", "dont", "didnt", "cant", "couldnt", "wont", "its", "ive", "ill", "id",
    "today", "yesterday", "tomorrow", "day", "week", "month",
    "felt", "feel", "feels", "feeling",
    "really", "pretty", "kind", "sort", "maybe",
    "got", "get", "getting", "go", "went",
    "thing", "things", "stuff",
    "sleep", "slept", "sleeping", "tired", "awake", "woke", "wakeup", "wake",
    "hour", "hours", "hrs",
    "am", "pm", "morning", "night", "tonight", "late", "early",
    "class", "classes", "school", "homework",
}


def compare_bad_vs_good_words(df_full: pd.DataFrame, top_n: int = 12, min_total_count: int = 2) -> None:
    """
    Compares journal words on bad sleep days vs good sleep days.

    Bad sleep = bottom 25% of sleep
    Good sleep = top 25% of sleep

    ORAL EXAM NOTE:
    - This is a lightweight NLP approach:
      tokenize -> count words -> compare relative rates.
    - We compare *rates*, not raw counts, so it’s fair even if one side has more words.
    """
    st.subheader("Journal words that differ on bad vs good sleep days")

    # Defensive checks to avoid KeyError (missing columns)
    if "date" not in df_full.columns:
        st.info("No date column found.")
        return
    if "journal_text" not in df_full.columns:
        st.info("No journal_text column found (need journals to analyze words).")
        return
    if "sleep_hours" not in df_full.columns:
        st.info("No sleep column found.")
        return

    sleep_only = df_full.dropna(subset=["date", "sleep_hours"]).copy()
    # Keep only rows that have date and sleep recorded

    if sleep_only["date"].nunique() < 10:
        st.info("Add ~10+ days of sleep data to unlock this comparison.")
        return

    q25 = sleep_only["sleep_hours"].quantile(0.25)
    q75 = sleep_only["sleep_hours"].quantile(0.75)

    bad_days = set(sleep_only[sleep_only["sleep_hours"] <= q25]["date"])
    good_days = set(sleep_only[sleep_only["sleep_hours"] >= q75]["date"])

    st.caption(
        f"Bad sleep days: ≤ {q25:.2f} hrs (bottom 25%)  |  "
        f"Good sleep days: ≥ {q75:.2f} hrs (top 25%)"
    )

    # Build one big string for bad days and one for good days
    bad_text = " ".join(df_full[df_full["date"].isin(bad_days)]["journal_text"].dropna().astype(str).tolist())
    good_text = " ".join(df_full[df_full["date"].isin(good_days)]["journal_text"].dropna().astype(str).tolist())

    if bad_text.strip() == "" or good_text.strip() == "":
        st.info("Not enough journal entries on both bad and good sleep days yet.")
        return

    def tokenize(text: str) -> list[str]:
        # Tokenize = split into words and clean them
        tokens = []
        for raw in str(text).lower().split():
            # split() splits on whitespace
            w = raw.strip(".,!?;:()[]\"'")
            # strip punctuation around word
            if w == "":
                continue
            if any(ch.isdigit() for ch in w):
                # remove tokens with digits (e.g., "7pm", "hw2")
                continue
            w = "".join(ch for ch in w if ch.isalpha())
            # keep only letters (drops punctuation inside)
            if len(w) < 3:
                # skip very short words (usually not meaningful)
                continue
            if w in STOPWORDS:
                # skip boring/common words
                continue
            tokens.append(w)
        return tokens

    bad_tokens = tokenize(bad_text)
    good_tokens = tokenize(good_text)

    if len(bad_tokens) == 0 or len(good_tokens) == 0:
        st.info("After filtering, not enough meaningful words remain. Try writing more detail in journals.")
        return

    def count_words(tokens: list[str]) -> dict:
        # Dictionary word counter: {word: count}
        counts = {}
        for w in tokens:
            counts[w] = counts.get(w, 0) + 1
            # .get(w,0) means “if missing, start at 0”
        return counts

    bad_counts = count_words(bad_tokens)
    good_counts = count_words(good_tokens)

    total_bad = len(bad_tokens)
    total_good = len(good_tokens)

    all_words = set(bad_counts.keys()) | set(good_counts.keys())
    # union of word sets so we compare all words seen in either group

    rows = []

    for w in all_words:
        b = bad_counts.get(w, 0)
        g = good_counts.get(w, 0)

        if (b + g) < min_total_count:
            # ignore extremely rare words (noise)
            continue

        bad_rate = b / total_bad
        good_rate = g / total_good
        # rates normalize by total words so comparison is fair

        score = bad_rate - good_rate
        # positive score means word appears more on bad-sleep days
        # negative score means word appears more on good-sleep days

        rows.append({"word": w, "bad_count": b, "good_count": g, "score_bad_minus_good": score})

    if not rows:
        st.info("No meaningful comparison words found after filtering.")
        return

    score_df = pd.DataFrame(rows).sort_values("score_bad_minus_good", ascending=False)

    worse_df = score_df.head(top_n).copy()
    better_df = score_df.tail(top_n).sort_values("score_bad_minus_good").copy()

    c1, c2 = st.columns(2)

    with c1:
        st.markdown("### 🔴 Words linked to **worse** sleep")
        st.bar_chart(worse_df.set_index("word")["score_bad_minus_good"], use_container_width=True)
        with st.expander("Details"):
            st.dataframe(worse_df, use_container_width=True)

    with c2:
        st.markdown("### 🟢 Words linked to **better** sleep")
        plot_better = better_df.copy()
        plot_better["good_minus_bad"] = -plot_better["score_bad_minus_good"]
        # flip sign so the bar chart points "up" for good sleep association
        st.bar_chart(plot_better.set_index("word")["good_minus_bad"], use_container_width=True)
        with st.expander("Details"):
            st.dataframe(better_df, use_container_width=True)


# ============================================================
# PAGE UI (what the user sees)
# ============================================================
st.title("Sleep Analytics")
# Main page title shown in the app

# Enforce login first
require_login()
# If not logged in, this stops the page before it tries to read user files

# Load the user's data
path = user_entries_path()
# Uses current_user from session_state to build the correct file path
df_full = load_entries_csv(path)
# Reads CSV and performs cleaning so we can do reliable analysis

# If there is no data, stop early with a friendly message
if df_full.empty:
    st.info("No sleep entries found yet. Submit a daily check-in to see analytics here.")
    st.stop()
    # st.stop prevents the rest of the charts from running on empty data

# Add food group columns (keeps your earlier functionality)
df_full = add_food_group_columns(df_full)
# This adds fruit/vegetables/etc. columns if meal text exists

# Time window options
WINDOWS = {
    "3 days": 3,
    "1 week": 7,
    "3 weeks": 21,
    "1 month": 30,
    "6 months": 183,
    "1 year": 365,
}
# Mapping label -> days. The label is what users click.

# Default time window if user hasn't clicked anything yet
if "sleep_window_days" not in st.session_state:
    st.session_state.sleep_window_days = 7
    # session_state persists selection across reruns

st.subheader("Time window")

# Show the row of buttons
window_buttons(WINDOWS, state_key="sleep_window_days", key_prefix="sleepdata_window")
# Clicking a button updates session_state["sleep_window_days"] and reruns the app

# Show a little description under the buttons
st.caption(
    f"Showing last {st.session_state.sleep_window_days} days "
    f"(based on latest date in your file)."
)

# Filter down to the chosen window
df_window = filter_window(df_full, st.session_state.sleep_window_days)
# This produces the subset of rows that fall within the selected time window

# -------------------------
# Sleep trend chart (kept)
# -------------------------
st.markdown("---")
st.subheader("Sleep trend (avg + trendline)")

if df_window.empty:
    st.info("No sleep entries found in this time window.")
else:
    # If someone logs multiple entries in one day, average them
    daily = (
        df_window.groupby("date", as_index=False)["sleep_hours"]
        .mean()
        .rename(columns={"sleep_hours": "avg_sleep_hours"})
    )
    # groupby("date") groups rows per date
    # .mean() computes average sleep per date
    # rename makes chart label clearer

    # Add trendline
    daily_trend = add_trendline_time(daily, "date", "avg_sleep_hours")
    # Returns a DF with avg_sleep_hours + trend

    # Plot both average + trendline
    chart_df = daily_trend.set_index("date")[["avg_sleep_hours", "trend"]]
    # set_index makes date the x-axis for the chart
    st.line_chart(chart_df, use_container_width=True)
    # line_chart auto-plots columns over the index

# -------------------------
# Best/Worst recipes (all-time) (kept)
# -------------------------
st.markdown("---")
best_sleep_recipe(df_full)

st.markdown("---")
worst_sleep_recipe(df_full)

# -------------------------
# Journal word comparison (all-time) (kept)
# -------------------------
st.markdown("---")
compare_bad_vs_good_words(df_full, top_n=12, min_total_count=2)

# -------------------------
# Holistic plan section divider
# -------------------------
st.markdown("---")  # draw a horizontal line to separate this section visually
st.subheader("🛌 Your Sleep Improvement Plan")  # title for the section
st.caption("A personalized, realistic plan based on your own patterns (not generic advice).")  # short helper text


def sleep_improvement_plan(df_full: pd.DataFrame) -> None:
    """
    Build a simple, personalized plan to improve sleep based on the user's data.

    The goal:
    - Find patterns in YOUR entries (not generic health tips)
    - Turn those patterns into a short plan that a Lawrenceville student can follow
    - If there isn't enough data, show a friendly message instead of crashing

    ORAL EXAM NOTE:
    - This function shows defensive programming:
      we check required columns before running calculations.
    """

    # --- Safety checks: do we have the data we need? ---

    if df_full.empty:  # if the DataFrame has no rows at all
        st.info("Not enough data yet to generate a plan.")  # show a friendly message
        return  # stop this function early

    if "sleep_hours" not in df_full.columns:  # if the sleep column isn't present
        st.info("Not enough data yet to generate a plan (missing sleep_hours).")  # message
        return  # stop early

    if "date" not in df_full.columns:  # if we don't have a date column
        st.info("Not enough data yet to generate a plan (missing date).")  # message
        return  # stop early

    # --- Only keep rows where sleep is actually recorded ---

    d = df_full.dropna(subset=["sleep_hours"]).copy()  # remove rows missing sleep, and copy so we don't mutate df_full
    # copy() avoids setting-with-copy issues and keeps df_full unchanged

    # --- Check that we have enough *different days* to say anything meaningful ---

    if d["date"].nunique() < 7:  # count unique dates; if fewer than 7 days logged
        st.info("Log at least 7 days of sleep to get a personalized plan.")  # guidance
        return  # stop early

    # --- Compute basic summary stats we’ll display to the user ---

    avg_sleep = float(d["sleep_hours"].mean())  # average sleep across all logged days
    # float(...) ensures it's a plain Python float (nice for formatting)

    # get the last ~7 entries in date order, then average sleep (recent trend)
    recent_sleep = float(
        d.sort_values("date").tail(7)["sleep_hours"].mean()
    )  # mean sleep for last 7 logged rows
    # sort_values ensures "tail(7)" truly means the latest entries

    # define "low sleep days" as the bottom 25% of the user's own sleep distribution
    low_cutoff = float(d["sleep_hours"].quantile(0.25))  # 25th percentile
    # This makes “low sleep” personalized to the user, not a generic 8-hour rule

    # store the rows that are considered "low sleep days"
    low_days = d[d["sleep_hours"] <= low_cutoff].copy()  # filter to low sleep days and copy
    # boolean mask keeps only rows meeting the condition

    # --- Helper function: compute "Yes vs No" sleep difference for a boolean factor ---

    def yes_no_diff(col: str):
        """
        For a column like caffeine_after_3pm / late_food:
        - Convert values to True/False
        - Compute average sleep when True vs when False
        - Return (avg_when_true - avg_when_false)

        ORAL EXAM NOTE:
        - Returning a difference makes it easy to interpret:
          negative means the habit is associated with less sleep.
        """
        if col not in d.columns:  # if the column doesn't exist
            return None  # no result

        sub = d[["sleep_hours", col]].dropna().copy()  # keep only rows where both sleep and the factor exist
        # dropna prevents comparing missing values

        if len(sub) < 8:  # need enough rows to avoid nonsense patterns
            return None  # skip

        sub[col] = sub[col].apply(to_bool)  # convert strings like "True"/"False"/"yes"/"no" into real booleans
        # apply() runs to_bool on each cell

        yes = sub[sub[col] == True]["sleep_hours"]  # sleep values when factor is True
        no = sub[sub[col] == False]["sleep_hours"]  # sleep values when factor is False

        if len(yes) < 3 or len(no) < 3:  # require at least 3 data points in each group
            return None  # skip

        return float(yes.mean() - no.mean())  # difference (True - False)

    # --- Measure impacts for key habits (negative = habit is linked to less sleep) ---

    impacts = {}  # dictionary to store label -> difference values

    for col, label in [  # list of (column_name, user_friendly_label)
        ("caffeine_after_3pm", "Caffeine after 3pm"),
        ("late_food", "Late food"),
        ("test_or_deadline", "Test / deadline day"),
    ]:
        diff = yes_no_diff(col)  # compute the True - False sleep difference
        if diff is not None:  # only store it if we had enough data
            impacts[label] = diff  # save it

    # --- Stress impact: compare high-stress vs low-stress days ---

    stress_diff = None  # will store the sleep difference (high stress - low stress)

    if "stress" in d.columns:  # only do this if stress exists
        ssub = d[["sleep_hours", "stress"]].dropna().copy()  # keep rows where both sleep and stress exist

        if len(ssub) >= 10:  # need a decent number of rows
            high = ssub[ssub["stress"] >= 7]["sleep_hours"]  # sleep on high-stress days
            low = ssub[ssub["stress"] <= 3]["sleep_hours"]  # sleep on low-stress days

            if len(high) >= 3 and len(low) >= 3:  # ensure enough in both groups
                stress_diff = float(high.mean() - low.mean())  # difference (high - low)

    # --- Homework impact: compare high homework vs low homework days ---

    hw_diff = None  # will store difference (high homework - low homework)

    if "homework_load" in d.columns:  # only do this if homework_load exists
        hsub = d[["sleep_hours", "homework_load"]].dropna().copy()  # keep rows with both sleep + homework data

        if len(hsub) >= 10:  # need enough rows
            low_hw = hsub[hsub["homework_load"] <= 3]["sleep_hours"]  # sleep on low homework days
            high_hw = hsub[hsub["homework_load"] >= 7]["sleep_hours"]  # sleep on high homework days

            if len(low_hw) >= 3 and len(high_hw) >= 3:  # enough data on both sides
                hw_diff = float(high_hw.mean() - low_hw.mean())  # difference (high - low)

    # --- Display summary metrics (these are simple and student-friendly) ---

    c1, c2, c3 = st.columns(3)  # create three side-by-side boxes
    c1.metric("Your average sleep", f"{avg_sleep:.2f} hrs")  # show average sleep
    c2.metric("Your recent sleep (last ~7 logs)", f"{recent_sleep:.2f} hrs")  # show recent average
    c3.metric("Your 'low sleep' cutoff (bottom 25%)", f"{low_cutoff:.2f} hrs")  # show cutoff definition

    st.write("")  # small spacing line

    # --- Find the top 2 habits most linked to less sleep (most negative diffs) ---

    harmful = [(k, v) for k, v in impacts.items() if v < 0]  # keep only habits where True is linked to less sleep
    harmful.sort(key=lambda x: x[1])  # sort by the difference value (most negative first)
    # key=lambda x: x[1] means “sort by the numeric diff”

    # --- Build the actual plan (list of bullet-point strings) ---

    plan_steps = []  # this list will hold the final plan bullet points

    # If we found harmful habits, pick the top 2 and create suggested actions
    if harmful:  # if list isn't empty
        top_harmful = harmful[:2]  # grab the two most harmful habits
        for label, diff in top_harmful:  # loop through them
            plan_steps.append(  # add a recommendation sentence
                f"**Target {label}:** In your data, 'Yes' is linked to about **{abs(diff):.2f} fewer hours** of sleep."
            )

    # If we have stress data, add a stress-specific plan step
    if stress_diff is not None:  # if stress comparison was possible
        if stress_diff < 0:  # high stress linked to less sleep (usual case)
            plan_steps.append(  # add a suggestion
                f"**Stress lever:** On high-stress days, you sleep about **{abs(stress_diff):.2f} fewer hours**. "
                "Plan: protect sleep on busy days (start work earlier + set a stop-time)."
            )
        else:  # weird case: high stress linked to more sleep (possible but rare)
            plan_steps.append(  # still report it honestly
                f"**Stress lever:** High stress days show **{stress_diff:.2f} more hours** of sleep in your data. "
                "This might be a data quirk — keep logging to confirm."
            )

    # If we have homework comparison, add a homework-specific plan step
    if hw_diff is not None:  # if homework comparison was possible
        if hw_diff < 0:  # high homework linked to less sleep (common)
            plan_steps.append(
                f"**Homework lever:** High homework days are linked to about **{abs(hw_diff):.2f} fewer hours** of sleep. "
                "Plan: when homework is heavy, set a hard bedtime and prioritize the highest-impact tasks first."
            )
        else:  # if high homework linked to more sleep (rare)
            plan_steps.append(
                f"**Homework lever:** High homework days show **{hw_diff:.2f} more hours** of sleep in your data. "
                "This could happen if you're more structured on busy days."
            )

    # If we couldn't find enough patterns, give a generic but still student-friendly plan
    if len(plan_steps) == 0:  # if no plan steps were generated
        plan_steps.append(
            "Keep logging for another week — once you have more data, this plan will become much more personalized."
        )
        plan_steps.append(
            "For now: aim for a consistent bedtime and avoid caffeine late in the day (if you use it)."
        )

    # --- Display the plan as readable bullets ---

    st.markdown("### Your Plan (next 7 days)")  # subtitle
    for step in plan_steps:  # go through each bullet
        st.markdown(f"- {step}")  # print it as a bullet point

    # --- Bonus: specific “if your sleep was low last night…” quick rescue plan ---

    if not low_days.empty:  # if we have any low-sleep days
        st.markdown("### Quick reset plan (after a low-sleep night)")  # subtitle
        st.markdown("- **Morning:** hydrate + get sunlight for 5–10 minutes if possible.")
        st.markdown("- **Afternoon:** keep caffeine earlier (before 3pm).")
        st.markdown("- **Evening:** avoid heavy food very late, and start winding down 30 minutes before bed.")
        st.markdown("- **Homework strategy:** do your hardest task earlier, and finish with easy tasks.")


# Actually run the plan generator on your full dataset
sleep_improvement_plan(df_full)
# This executes the plan section on the already-loaded data for the user.