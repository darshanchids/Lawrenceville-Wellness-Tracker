# pages/fooddata.py
"""
FOOD DATA PAGE (Dashboard + Interpretation)

What happens on this page:
1) We show the Tsai menu (viewer) by scraping the Lawrenceville Dining Menu site.
2) We load YOUR check-in history (written by the Daily Check-in page) and turn it into a table.
3) We summarize your recent food-related habits (water, caffeine timing, late food, workload).
4) We run a "Pattern Finder" in the SAME style as your Sleep Data page:
   - Pick an outcome (Sleep / Mood / Stress / Sentiment)
   - We compare your BEST 25% days vs the rest (Best Recipe)
   - We compare your WORST 25% days vs the rest (Worst Recipe)
   - We show a scorecard table of factor differences + simple takeaways
"""

from __future__ import annotations

# -------------------------
# Streamlit multi-page import fix
# -------------------------
# Pages run from /pages, so we add the project root folder to the import path.
# This prevents: ModuleNotFoundError: No module named '_data_store'
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1]))

# -------------------------
# Standard library imports
# -------------------------
import re
from datetime import date, datetime
from typing import Dict, List

# -------------------------
# Third-party imports
# -------------------------
import numpy as np
import pandas as pd
import requests
import streamlit as st

# -------------------------
# Optional import: BeautifulSoup
# -------------------------
# If bs4 isn't installed, we just won't show the menu viewer (but the page still runs).
try:
    from bs4 import BeautifulSoup
except Exception:
    BeautifulSoup = None

# -------------------------
# Local imports (shared data layer)
# -------------------------
from _data_store import load_entries


# -------------------------
# Page setup
# -------------------------
st.set_page_config(page_title="Food Data", page_icon="🍽️", layout="wide")
st.title("🍽️ Food Data")
st.caption("Menu + trends + patterns based on your check-ins.")


# =====================================================================
# LOGIN GUARD (keep it consistent with your other pages)
# =====================================================================
# We need the username so we know which user file to read.
username = st.session_state.get("current_user")

if not username:
    st.error("Please log in first.")
    st.stop()


# =====================================================================
# SECTION 1 — Tsai Menu Viewer (scraping)
# =====================================================================

# Dining menu page you asked to scrape
MENU_URL = "https://sites.google.com/lawrenceville.org/dining-menu/home"

# Meals we recognize in the scraped page text
MEAL_HEADERS = {"Breakfast", "Lunch", "Dinner", "Brunch"}

# Day-of-week text for matching date headers like "Tuesday, March 3"
DOW = "(Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)"


def _infer_year(month_name: str, day_num: int) -> int:
    """
    Infer the year for menu entries that show only "Month Day".

    Why this exists:
    - The menu page usually shows dates around 'now'.
    - We assume the current year, with a small fix for late Dec / early Jan rollover.
    """
    month_num = datetime.strptime(month_name, "%B").month
    today = date.today()
    year = today.year

    # Example rollover handling:
    # If today is Dec but menu says Jan -> likely next year
    if month_num == 1 and today.month == 12:
        year += 1

    # If today is Jan but menu says Dec -> likely last year
    if month_num == 12 and today.month == 1:
        year -= 1

    return year


def _extract_clean_lines(html: str) -> List[str]:
    """
    Convert raw HTML into a clean list of text lines.

    Steps:
    - BeautifulSoup pulls out visible text.
    - We split into lines.
    - We strip whitespace.
    - We remove empty lines and common Google Sites noise.
    """
    soup = BeautifulSoup(html, "html.parser")
    raw_text = soup.get_text("\n")

    lines: List[str] = []
    for line in raw_text.splitlines():
        s = line.strip()

        # Skip empty lines
        if not s:
            continue

        # Skip obvious junk that appears on Google Sites pages
        if s.lower() in {"report abuse", "page details", "embedded files", "search this site"}:
            continue

        lines.append(s)

    return lines


def parse_tsai_menu_from_lines(lines: List[str]) -> Dict[str, Dict[str, List[str] | str]]:
    """
    Turn clean text lines into a structured menu dictionary.

    Output structure:
    {
      "YYYY-MM-DD": {
          "Lunch": ["item1", "item2"] OR "CLOSED",
          "Dinner": ["..."]
      }
    }

    Logic:
    - Detect date headers like "Tuesday, March 3"
    - Detect meal headers like "Lunch"
    - Everything after a meal header becomes menu items until the next header
    - If we see "CLOSED", we store "CLOSED"
    """
    date_re = re.compile(rf"^{DOW},\s+([A-Za-z]+)\s+(\d{{1,2}})$")

    menu: Dict[str, Dict[str, List[str] | str]] = {}

    current_date_key: str | None = None  # the day we're currently filling in
    current_meal: str | None = None      # the meal section we're currently filling in

    for s in lines:
        # --- 1) Date header? ---
        m = date_re.match(s)
        if m:
            month_name = m.group(2)
            day_num = int(m.group(3))

            # Convert month/day to real date
            year = _infer_year(month_name, day_num)
            dt = datetime.strptime(f"{year} {month_name} {day_num}", "%Y %B %d").date()

            # Start a new date bucket
            current_date_key = dt.isoformat()
            menu[current_date_key] = {}

            # Reset meal because we moved to a new date
            current_meal = None
            continue

        # If we haven't found any date yet, ignore everything else
        if current_date_key is None:
            continue

        # --- 2) Meal header? ---
        if s in MEAL_HEADERS:
            current_meal = s

            # Create an empty list for this meal (unless it later becomes CLOSED)
            if current_meal not in menu[current_date_key]:
                menu[current_date_key][current_meal] = []
            continue

        # If we haven't found a meal yet, ignore the lines
        if current_meal is None:
            continue

        # --- 3) Closed rule ---
        if "CLOSED" in s.upper():
            menu[current_date_key][current_meal] = "CLOSED"
            continue

        # --- 4) Otherwise, it's a menu item ---
        val = menu[current_date_key].get(current_meal)
        if isinstance(val, list):
            val.append(s)

    # Cleanup: remove meals that ended up empty
    for dkey in list(menu.keys()):
        for meal in list(menu[dkey].keys()):
            if isinstance(menu[dkey][meal], list) and len(menu[dkey][meal]) == 0:
                del menu[dkey][meal]

    return menu


@st.cache_data(ttl=60 * 30)
def fetch_tsai_menu() -> Dict[str, Dict[str, List[str] | str]]:
    """
    Download + parse the Tsai menu.

    Notes:
    - Cached for 30 minutes to avoid constant scraping.
    - If BeautifulSoup isn't available, return {} so the page still runs.
    """
    if BeautifulSoup is None:
        return {}

    resp = requests.get(MENU_URL, timeout=15)
    resp.raise_for_status()

    lines = _extract_clean_lines(resp.text)
    return parse_tsai_menu_from_lines(lines)


def render_tsai_menu_viewer(menu: Dict[str, Dict[str, List[str] | str]]) -> None:
    """
    Show the Tsai menu in a simple, student-friendly viewer.
    """
    st.subheader("🍴 Tsai Menu")

    # If scrape failed or bs4 isn't installed, menu will be empty
    if not menu:
        st.info("Tsai menu is unavailable right now.")
        return

    # Let user pick a date
    available_dates = sorted(menu.keys())

    # Default date selection: today if present, else last available
    today_iso = date.today().isoformat()
    default_idx = available_dates.index(today_iso) if today_iso in available_dates else len(available_dates) - 1
    chosen_date = st.selectbox("Menu date", available_dates, index=default_idx)

    # Let user pick a meal within that date
    meals_available = list(menu.get(chosen_date, {}).keys())
    if not meals_available:
        st.info("No meals found for that date.")
        return

    chosen_meal = st.selectbox("Meal", meals_available)

    # Pull the meal data
    meal_data = menu[chosen_date].get(chosen_meal)

    # Your rule: if closed, say Tsai is closed
    if isinstance(meal_data, str) and "CLOSED" in meal_data.upper():
        st.error("Tsai is closed.")
        return

    # Otherwise show items
    items = meal_data if isinstance(meal_data, list) else []
    if not items:
        st.info("No items listed for this meal.")
        return

    st.markdown("**Menu items**")
    st.write("\n".join([f"• {x}" for x in items]))


# =====================================================================
# SECTION 2 — Load + clean user entries
# =====================================================================

def build_entries_df(rows: list[dict]) -> pd.DataFrame:
    """
    Convert load_entries() output into a clean DataFrame.

    Important:
    - CSV data comes in as strings, so we convert numeric columns safely.
    - We also support older column names (sleep/mood_slider/exercise) if they exist.
    """
    df = pd.DataFrame(rows)

    # If there is no data, return early
    if df.empty:
        return df

    # --- Backwards compatibility aliases (if old columns exist) ---
    if "mood_slider" in df.columns and "mood" not in df.columns:
        df["mood"] = df["mood_slider"]

    if "sleep" in df.columns and "sleep_hours" not in df.columns:
        df["sleep_hours"] = df["sleep"]

    if "exercise" in df.columns and "exercise_minutes" not in df.columns:
        df["exercise_minutes"] = df["exercise"]

    # --- Parse date ---
    if "date" in df.columns:
        df["date"] = pd.to_datetime(df["date"], errors="coerce")

    # --- Convert numeric columns safely ---
    for c in ["sleep_hours", "mood", "stress", "exercise_minutes", "water_cups", "homework_load", "sentiment_score"]:
        if c in df.columns:
            df[c] = pd.to_numeric(df[c], errors="coerce")

    # Sort by date so “recent” filtering is easy and consistent
    if "date" in df.columns:
        df = df.sort_values("date")

    return df


def _to_bool_series(x: pd.Series) -> pd.Series:
    """
    Convert mixed yes/no values into True/False.

    Why:
    - CSV often stores True/False as strings ("True", "yes", "1", etc.)
    - We want consistent booleans for analysis.
    """
    if x.dtype == bool:
        return x.fillna(False)

    s = x.astype(str).str.strip().str.lower()
    truthy = {"true", "yes", "y", "1", "t"}
    falsy = {"false", "no", "n", "0", "f", "nan", ""}

    return s.apply(lambda v: True if v in truthy else (False if v in falsy else False)).fillna(False)


# =====================================================================
# SECTION 3 — Weekly snapshot + recent meals table
# =====================================================================

def render_weekly_snapshot(df: pd.DataFrame) -> None:
    """
    Quick last-7-days summary.

    We intentionally keep this “simple dashboard style”:
    - water
    - caffeine after 3pm
    - late food
    - homework load
    """
    st.subheader("📊 Weekly Fuel Snapshot")

    if df.empty or "date" not in df.columns:
        st.info("No entries yet.")
        return

    # Last 7 days including today
    recent = df.dropna(subset=["date"]).copy()
    recent = recent[recent["date"] >= pd.Timestamp(date.today() - pd.Timedelta(days=6))]

    if recent.empty:
        st.info("No entries in the last 7 days.")
        return

    # Compute metrics only if the column exists (prevents KeyErrors)
    water_avg = recent["water_cups"].mean() if "water_cups" in recent.columns else np.nan
    caf_after_3_pct = (
        _to_bool_series(recent["caffeine_after_3pm"]).mean() * 100
        if "caffeine_after_3pm" in recent.columns else np.nan
    )
    late_food_pct = (
        _to_bool_series(recent["late_food"]).mean() * 100
        if "late_food" in recent.columns else np.nan
    )
    hw_avg = recent["homework_load"].mean() if "homework_load" in recent.columns else np.nan

    # Show in a row of cards
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Avg water (cups)", "—" if np.isnan(water_avg) else f"{water_avg:.1f}")
    c2.metric("% days caffeine after 3pm", "—" if np.isnan(caf_after_3_pct) else f"{caf_after_3_pct:.0f}%")
    c3.metric("% days late food", "—" if np.isnan(late_food_pct) else f"{late_food_pct:.0f}%")
    c4.metric("Avg homework load", "—" if np.isnan(hw_avg) else f"{hw_avg:.1f}")


def render_recent_meals_table(df: pd.DataFrame) -> None:
    """
    Show a recent meals table for quick reflection.

    Uses:
    - tsai_meal / tsai_items (if logged in the daily check-in)
    - breakfast_text / lunch_text / dinner_text / snacks_text / food_notes
    """
    st.subheader("🗓️ Recent Meals (last 7 days)")

    if df.empty or "date" not in df.columns:
        st.info("No entries yet.")
        return

    # Filter to last week
    recent = df.dropna(subset=["date"]).copy()
    recent = recent[recent["date"] >= pd.Timestamp(date.today() - pd.Timedelta(days=6))]

    if recent.empty:
        st.info("No entries in the last 7 days.")
        return

    # Only include columns that exist (prevents crashes)
    cols_order = [
        "date",
        "tsai_meal", "tsai_items",
        "breakfast_text", "lunch_text", "dinner_text", "snacks_text",
        "food_notes",
    ]
    cols = [c for c in cols_order if c in recent.columns]

    show = recent[cols].sort_values("date", ascending=False)
    st.dataframe(show, use_container_width=True)


# =====================================================================
# SECTION 4 — Pattern Finder (Sleep page format, but outcome-selectable)
# =====================================================================

def build_factor_candidates(df: pd.DataFrame) -> list[str]:
    """
    Decide which columns are usable as factors.

    Factors are the “inputs” we think might relate to outcomes like sleep/mood/stress.
    """
    candidates: list[str] = []

    # Boolean-style factors (yes/no)
    for col in ["caffeine_after_3pm", "late_food", "test_or_deadline"]:
        if col in df.columns and df[col].notna().sum() >= 5:
            candidates.append(col)

    # Numeric factors
    for col in ["water_cups", "homework_load"]:
        if col in df.columns and pd.to_numeric(df[col], errors="coerce").notna().sum() >= 5:
            candidates.append(col)

    # Practice intensity (categorical)
    if "practice" in df.columns and df["practice"].astype(str).str.strip().ne("").sum() >= 5:
        candidates.append("practice")

    return candidates


def factor_to_numeric(df: pd.DataFrame, col: str) -> pd.Series:
    """
    Convert factor columns into numeric so we can compute averages.

    Examples:
    - caffeine_after_3pm -> 1/0
    - late_food -> 1/0
    - practice -> none/light/normal/hard -> 0/1/2/3
    - water_cups -> numeric
    """
    if col in ["caffeine_after_3pm", "late_food", "test_or_deadline"]:
        return _to_bool_series(df[col]).astype(int)

    if col == "practice":
        p = df[col].astype(str).str.strip().str.lower()
        mapping = {"none": 0, "light": 1, "normal": 2, "hard": 3}
        return p.map(mapping)

    return pd.to_numeric(df[col], errors="coerce")


def _recipe_cutoffs(outcome_col: str) -> tuple[float, float, str]:
    """
    Decide what "best" and "worst" mean for an outcome.

    For most outcomes:
    - best = top 25%
    - worst = bottom 25%

    For stress specifically:
    - best = bottom 25% (LOW stress)
    - worst = top 25% (HIGH stress)

    Returns:
    - best_quantile, worst_quantile, mode_string
    """
    if outcome_col == "stress":
        return 0.25, 0.75, "stress_is_reversed"
    return 0.75, 0.25, "normal"


def _min_unique_days_required() -> int:
    """
    Require enough data before calling anything a 'recipe'.

    This matches the vibe of your Sleep page gating.
    """
    return 10


def best_recipe(df_full: pd.DataFrame, outcome_col: str) -> None:
    """
    Best Recipe panel (Sleep page format), for a chosen outcome.

    Process:
    - Take all days with a valid outcome value
    - Define best days by percentile cutoff
    - Compare factor averages on best days vs other days
    """
    # Pick a friendly title based on which outcome we are analyzing
    title_map = {
        "sleep_hours": "✅ Your Best Sleep Recipe (all-time)",
        "mood": "✅ Your Best Mood Recipe (all-time)",
        "stress": "✅ Your Best Low-Stress Recipe (all-time)",
        "sentiment_score": "✅ Your Best Sentiment Recipe (all-time)",
    }
    st.subheader(title_map.get(outcome_col, f"✅ Your Best {outcome_col} Recipe (all-time)"))

    # Need outcome + date to do percentile split
    if outcome_col not in df_full.columns or "date" not in df_full.columns:
        st.info("Not enough data for this recipe yet.")
        return

    # Keep only rows with valid dates and valid outcome values
    d0 = df_full.dropna(subset=["date"]).copy()
    d0[outcome_col] = pd.to_numeric(d0[outcome_col], errors="coerce")
    d0 = d0.dropna(subset=[outcome_col])

    # If not enough days, stop early (prevents misleading patterns)
    if d0["date"].nunique() < _min_unique_days_required():
        st.info(f"Add ~{_min_unique_days_required()}+ unique days of data to generate reliable recipes.")
        return

    # Choose cutoffs based on outcome type (stress is reversed)
    best_q, _, mode = _recipe_cutoffs(outcome_col)
    best_cutoff = float(d0[outcome_col].quantile(best_q))

    # Define the set of "best" dates
    if mode == "stress_is_reversed":
        # best = LOW stress
        best_days = set(d0[d0[outcome_col] <= best_cutoff]["date"])
        st.caption(f"Best-day cutoff: **≤ {best_cutoff:.2f}** (bottom 25%, lower is better for stress).")
    else:
        # best = HIGH outcome
        best_days = set(d0[d0[outcome_col] >= best_cutoff]["date"])
        st.caption(f"Best-day cutoff: **≥ {best_cutoff:.2f}** (top 25% of your days).")

    # Other days are everything else with a valid outcome
    other_days = set(d0[~d0["date"].isin(best_days)]["date"])

    # Figure out which factors we can analyze
    candidates = build_factor_candidates(df_full)
    if not candidates:
        st.info("Not enough food/schedule fields filled in yet to build the recipe.")
        return

    # Build the scorecard table
    rows = []
    for factor in candidates:
        # Work with only relevant columns
        sub = df_full[["date", outcome_col, factor]].dropna(subset=["date"]).copy()

        # Ensure outcome numeric and present
        sub[outcome_col] = pd.to_numeric(sub[outcome_col], errors="coerce")
        sub = sub.dropna(subset=[outcome_col])

        # Convert factor to numeric for averaging
        sub["_factor_num"] = factor_to_numeric(sub, factor)

        # Split factor values by best vs other
        best_vals = sub[sub["date"].isin(best_days)]["_factor_num"].dropna()
        other_vals = sub[sub["date"].isin(other_days)]["_factor_num"].dropna()

        # Need at least a couple values on each side
        if len(best_vals) < 2 or len(other_vals) < 2:
            continue

        rows.append({
            "factor": factor,
            "avg_best_days": float(best_vals.mean()),
            "avg_other_days": float(other_vals.mean()),
            "best_minus_other": float(best_vals.mean() - other_vals.mean()),
        })

    if not rows:
        st.info("Not enough overlapping factor data with your best days yet.")
        return

    scorecard = pd.DataFrame(rows)

    # Sort by magnitude of difference (like a “most important factors first” view)
    scorecard = scorecard.sort_values("best_minus_other", key=lambda s: s.abs(), ascending=False)

    # Show the scorecard (this is the sleep-page-style “recipe table”)
    st.dataframe(
        scorecard.style.format({
            "avg_best_days": "{:.2f}",
            "avg_other_days": "{:.2f}",
            "best_minus_other": "{:.2f}",
        }),
        use_container_width=True
    )

    # Give simple, human-friendly takeaways (not too many)
    tips = []
    for _, r in scorecard.head(6).iterrows():
        factor = str(r["factor"])
        diff = float(r["best_minus_other"])

        # Interpret boolean factors in plain English
        if factor == "caffeine_after_3pm":
            tips.append(f"- Best days had **{'more' if diff > 0 else 'less'} caffeine after 3pm** (difference ≈ {diff:+.2f}).")
        elif factor == "late_food":
            tips.append(f"- Best days had **{'more' if diff > 0 else 'less'} late food** (difference ≈ {diff:+.2f}).")
        elif factor == "water_cups":
            tips.append(f"- Best days had **{'more' if diff > 0 else 'less'} water** (difference ≈ {diff:+.2f} cups).")
        elif factor == "homework_load":
            tips.append(f"- Best days had **{'higher' if diff > 0 else 'lower'} homework load** (difference ≈ {diff:+.2f}).")
        elif factor == "practice":
            tips.append(f"- Best days had **{'harder' if diff > 0 else 'lighter'} practice intensity** (difference ≈ {diff:+.2f}).")
        elif factor == "test_or_deadline":
            tips.append(f"- Best days had **{'more' if diff > 0 else 'fewer'} test/deadline days** (difference ≈ {diff:+.2f}).")

    if tips:
        st.success("**Best-day patterns detected:**\n" + "\n".join(tips))


def worst_recipe(df_full: pd.DataFrame, outcome_col: str) -> None:
    """
    Worst Recipe panel (Sleep page format), for a chosen outcome.

    Process:
    - Define worst days by percentile cutoff
    - Compare factor averages on worst days vs other days
    """
    title_map = {
        "sleep_hours": "❌ Your Worst Sleep Recipe (all-time)",
        "mood": "❌ Your Worst Mood Recipe (all-time)",
        "stress": "❌ Your Worst High-Stress Recipe (all-time)",
        "sentiment_score": "❌ Your Worst Sentiment Recipe (all-time)",
    }
    st.subheader(title_map.get(outcome_col, f"❌ Your Worst {outcome_col} Recipe (all-time)"))

    if outcome_col not in df_full.columns or "date" not in df_full.columns:
        st.info("Not enough data for this recipe yet.")
        return

    d0 = df_full.dropna(subset=["date"]).copy()
    d0[outcome_col] = pd.to_numeric(d0[outcome_col], errors="coerce")
    d0 = d0.dropna(subset=[outcome_col])

    if d0["date"].nunique() < _min_unique_days_required():
        st.info(f"Add ~{_min_unique_days_required()}+ unique days of data to generate reliable recipes.")
        return

    _, worst_q, mode = _recipe_cutoffs(outcome_col)
    worst_cutoff = float(d0[outcome_col].quantile(worst_q))

    # Define worst days
    if mode == "stress_is_reversed":
        # worst = HIGH stress
        worst_days = set(d0[d0[outcome_col] >= worst_cutoff]["date"])
        st.caption(f"Worst-day cutoff: **≥ {worst_cutoff:.2f}** (top 25%, higher is worse for stress).")
    else:
        # worst = LOW outcome
        worst_days = set(d0[d0[outcome_col] <= worst_cutoff]["date"])
        st.caption(f"Worst-day cutoff: **≤ {worst_cutoff:.2f}** (bottom 25% of your days).")

    other_days = set(d0[~d0["date"].isin(worst_days)]["date"])

    candidates = build_factor_candidates(df_full)
    if not candidates:
        st.info("Not enough food/schedule fields filled in yet to build the recipe.")
        return

    rows = []
    for factor in candidates:
        sub = df_full[["date", outcome_col, factor]].dropna(subset=["date"]).copy()

        sub[outcome_col] = pd.to_numeric(sub[outcome_col], errors="coerce")
        sub = sub.dropna(subset=[outcome_col])

        sub["_factor_num"] = factor_to_numeric(sub, factor)

        worst_vals = sub[sub["date"].isin(worst_days)]["_factor_num"].dropna()
        other_vals = sub[sub["date"].isin(other_days)]["_factor_num"].dropna()

        if len(worst_vals) < 2 or len(other_vals) < 2:
            continue

        rows.append({
            "factor": factor,
            "avg_worst_days": float(worst_vals.mean()),
            "avg_other_days": float(other_vals.mean()),
            "worst_minus_other": float(worst_vals.mean() - other_vals.mean()),
        })

    if not rows:
        st.info("Not enough overlapping factor data with your worst days yet.")
        return

    scorecard = pd.DataFrame(rows)
    scorecard = scorecard.sort_values("worst_minus_other", key=lambda s: s.abs(), ascending=False)

    st.dataframe(
        scorecard.style.format({
            "avg_worst_days": "{:.2f}",
            "avg_other_days": "{:.2f}",
            "worst_minus_other": "{:.2f}",
        }),
        use_container_width=True
    )

    tips = []
    for _, r in scorecard.head(6).iterrows():
        factor = str(r["factor"])
        diff = float(r["worst_minus_other"])

        if factor == "caffeine_after_3pm":
            tips.append(f"- Worst days had **{'more' if diff > 0 else 'less'} caffeine after 3pm** (difference ≈ {diff:+.2f}).")
        elif factor == "late_food":
            tips.append(f"- Worst days had **{'more' if diff > 0 else 'less'} late food** (difference ≈ {diff:+.2f}).")
        elif factor == "water_cups":
            tips.append(f"- Worst days had **{'more' if diff > 0 else 'less'} water** (difference ≈ {diff:+.2f} cups).")
        elif factor == "homework_load":
            tips.append(f"- Worst days had **{'higher' if diff > 0 else 'lower'} homework load** (difference ≈ {diff:+.2f}).")
        elif factor == "practice":
            tips.append(f"- Worst days had **{'harder' if diff > 0 else 'lighter'} practice intensity** (difference ≈ {diff:+.2f}).")
        elif factor == "test_or_deadline":
            tips.append(f"- Worst days had **{'more' if diff > 0 else 'fewer'} test/deadline days** (difference ≈ {diff:+.2f}).")

    if tips:
        st.error("**Worst-day patterns detected:**\n" + "\n".join(tips))


# =====================================================================
# MAIN FLOW (put the page together)
# =====================================================================

# --- Load entries from the shared data store ---
# load_entries returns list[dict] (CSV DictReader style)
rows = load_entries(username)

# --- Convert to DataFrame for analysis ---
df = build_entries_df(rows)

# --- Show Tsai menu viewer ---
# We scrape inside a try so the page never crashes if the website is down.
st.markdown("---")
with st.spinner("Loading Tsai menu…"):
    try:
        menu = fetch_tsai_menu()
    except Exception:
        menu = {}

render_tsai_menu_viewer(menu)

# --- Show summary metrics ---
st.markdown("---")
render_weekly_snapshot(df)

# --- Show recent meal logs ---
st.markdown("---")
render_recent_meals_table(df)

# --- Pattern Finder: outcome selector + best/worst recipes ---
st.markdown("---")
st.header("🧠 Pattern Finder")
st.caption("Pick a metric. We compare your best 25% days to the rest, and your worst 25% days to the rest.")

# Only show outcomes that actually exist in the data
possible_outcomes = []
if "sleep_hours" in df.columns:
    possible_outcomes.append(("Sleep (hours)", "sleep_hours"))
if "mood" in df.columns:
    possible_outcomes.append(("Mood (1–10)", "mood"))
if "stress" in df.columns:
    possible_outcomes.append(("Stress (1–10)", "stress"))
if "sentiment_score" in df.columns:
    possible_outcomes.append(("Sentiment score", "sentiment_score"))

if df.empty or not possible_outcomes:
    st.info("Log a few days of data first (sleep/mood/stress/sentiment) and patterns will show up here.")
else:
    label_to_col = {label: col for label, col in possible_outcomes}
    chosen_label = st.selectbox("Outcome to analyze", list(label_to_col.keys()), index=0)
    outcome_col = label_to_col[chosen_label]

    # Best recipe panel
    best_recipe(df_full=df, outcome_col=outcome_col)

    st.markdown("---")

    # Worst recipe panel
    worst_recipe(df_full=df, outcome_col=outcome_col)