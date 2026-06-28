import csv
from pathlib import Path
from datetime import date, datetime
import requests
import re

# NOTE:
# We keep your original folder name and approach.
DATA_DIR = Path("user_data")
DATA_DIR.mkdir(exist_ok=True)

"""
DATA STORE (What this file is for)

This file is the “data hub” for the entire Wellness Tracker app.

Main idea:
- All pages should use the SAME set of functions to save and load data.
- That way, every page is looking at the same “source of truth” instead of creating
  conflicting CSV files with different column names.

What this file handles (in plain English):
1) File locations:
   - It decides where each user’s data lives (inside the user_data folder).
   - It makes one entries file per user: entries_<username>.csv

2) The master entries table:
   - It defines the official list of columns (HEADER).
   - If you update the app and add new columns later, this file upgrades old CSV files
     so they still work (no KeyErrors, no missing columns crashes).

3) Writing daily check-ins safely:
   - append_entry(...) adds a brand new row every time (older behavior).
   - upsert_entry(...) is the new “daily check-in” behavior:
     it creates today’s row if it doesn’t exist, OR overwrites/updates it if it does.
     This prevents duplicate entries for the same date.

4) Reading data for all pages:
   - load_entries(...) reads the entries file and returns the rows so other pages can
     display graphs, summaries, and pattern-finder insights.

5) Simple sentiment scoring:
   - simple_sentiment_score(...) gives a basic score for journal/food text by counting
     a small list of positive vs negative words (intentionally simple for class).

6) Task list support:
   - This file also stores and updates a separate tasks_<username>.csv for the to-do list page.

Bottom line:
- This file keeps the app consistent.
- It prevents data conflicts.
- It makes it easy for every page to become a “view” that reads the same master dataset.
"""


HEADER = [
    # identity
    "date",

    # wellness (standardized names for consistency across pages)
    "sleep_hours",
    "mood",
    "stress",
    "exercise_minutes",

    # schedule-aware context
    "practice",
    "homework_load",
    "test_or_deadline",
    "day_type",

    # drinks + timing
    "water_cups",
    "caffeine_type",
    "caffeine_after_3pm",
    "late_food",

    # Tsai menu integration
    "tsai_menu_date",
    "tsai_meal",
    "tsai_items",

    # food text inputs
    "breakfast_text",
    "lunch_text",
    "dinner_text",
    "snacks_text",
    "food_notes",

    # journal + sentiment
    "journal_text",
    "sentiment_score",
]

# -------------------------
# Backward-compatibility mapping
# -------------------------
# Plain English:
# Your old file used these names:
# - sleep, mood_slider, exercise
# We map them into the new standard names automatically on load/upsert.
OLD_TO_NEW = {
    "sleep": "sleep_hours",
    "mood_slider": "mood",
    "exercise": "exercise_minutes",
    # breakfast (Yes/No) existed before; we no longer store it as a separate boolean field
    # because we now have breakfast_text + meal-level detail.
}

POSITIVE = {"good", "great", "happy", "excited", "fun", "love", "proud", "relaxed", "calm", "awesome"}
NEGATIVE = {"bad", "sad", "angry", "stressed", "tired", "anxious", "hate", "upset", "overwhelmed"}

def simple_sentiment_score(text):
    if text is None:
        return 0
    words = text.lower().split()
    score = 0
    for w in words:
        w = w.strip(".,!?;:()[]\"'")
        if w in POSITIVE:
            score += 1
        elif w in NEGATIVE:
            score -= 1
    return score

def safe_username(username: str) -> str:
    """
    Make username safe for filenames.
    Keeps letters/numbers/_/-. Converts other characters to '_'.
    """
    if username is None:
        return "unknown_user"

    username = username.strip()
    if username == "":
        return "unknown_user"

    out = []
    for ch in username:
        if ch.isalnum() or ch in ("_", "-", "."):
            out.append(ch)
        else:
            out.append("_")
    return "".join(out)

def user_file(username):
    uname = safe_username(username)
    return DATA_DIR / f"entries_{uname}.csv"

# -------------------------
# Header + upgrade helpers
# -------------------------
def _read_header(path: Path) -> list[str]:
    """
    Read the first row (header) of a CSV file, or return [] if unreadable.
    """
    try:
        with open(path, "r", newline="") as f:
            reader = csv.reader(f)
            return next(reader, [])
    except Exception:
        return []

def ensure_file_has_header(username):
    """
    Ensure the user's entries file exists AND has the updated master header.

    Plain English:
    - If file doesn't exist: create it with the new HEADER.
    - If file exists with an old header: upgrade it by rewriting to the new HEADER.
    """
    path = user_file(username)

    if not path.exists():
        with open(path, "w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(HEADER)
        return

    # If it exists, check the existing header
    existing_header = _read_header(path)

    # If header already matches, do nothing
    if existing_header == HEADER:
        return

    # Otherwise, upgrade the file:
    # - read all rows as dicts using the existing header
    # - rewrite file with the new HEADER
    # - keep old values where possible
    try:
        with open(path, "r", newline="") as f:
            reader = csv.DictReader(f)
            rows = list(reader)
            old_fieldnames = reader.fieldnames or []
    except Exception:
        # If file is broken, we won't crash the app; we reset to a clean file.
        with open(path, "w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(HEADER)
        return

    # Rewrite with the new header
    with open(path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=HEADER)
        writer.writeheader()

        for r in rows:
            upgraded = {col: "" for col in HEADER}

            # Copy old values into matching columns
            for k, v in r.items():
                if k in upgraded:
                    upgraded[k] = v

            # Map old column names into new names
            for old_name, new_name in OLD_TO_NEW.items():
                if old_name in r and new_name in upgraded and upgraded[new_name] in ("", None):
                    upgraded[new_name] = r.get(old_name, "")

            # Normalize date into YYYY-MM-DD if possible
            d = upgraded.get("date", "")
            try:
                upgraded["date"] = str(pd_to_date(d))
            except Exception:
                # if parsing fails, keep as-is
                upgraded["date"] = str(d)

            writer.writerow(upgraded)

def pd_to_date(d) -> date:
    """
    Convert many possible date formats into a Python date.

    Plain English:
    - Your old file might have "2026-03-03" OR "2026-03-03 00:00:00" OR other.
    - We try to parse safely.
    """
    if isinstance(d, date) and not isinstance(d, datetime):
        return d
    s = str(d).strip()
    if s == "" or s.lower() == "nat":
        return date.today()
    # Try ISO first
    try:
        return datetime.fromisoformat(s).date()
    except Exception:
        pass
    # Try common format "YYYY-MM-DD"
    try:
        return datetime.strptime(s, "%Y-%m-%d").date()
    except Exception:
        pass
    # Fallback: today
    return date.today()

# -------------------------
# Writing entries
# -------------------------
def append_entry(username, entry_dict):
    """
    KEEPING your original function for compatibility.

    Plain English:
    - This appends a new row no matter what.
    - BUT: going forward, you should prefer upsert_entry() for daily check-in
      so you don't get duplicate dates.
    """
    ensure_file_has_header(username)
    path = user_file(username)

    # Build a row that matches the NEW HEADER
    row = {}
    for col in HEADER:
        if col == "date":
            row["date"] = str(entry_dict.get("date", date.today()))
        else:
            row[col] = entry_dict.get(col, "")

    # Also map old keys (sleep/mood_slider/exercise) into new keys if they exist
    for old_name, new_name in OLD_TO_NEW.items():
        if old_name in entry_dict and (row.get(new_name, "") in ("", None)):
            row[new_name] = entry_dict.get(old_name, "")

    with open(path, "a", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=HEADER)
        # header already exists because ensure_file_has_header ran
        writer.writerow(row)

def upsert_entry(username, entry_date: date, entry_dict: dict):
    """
    NEW: Insert or update a single day's entry (overwrite by date).

    Plain English:
    - If there is already a row for that date, overwrite its values.
    - If not, add a new row.
    - This is what you want for a "Daily Check-in" workflow.
    """
    ensure_file_has_header(username)
    path = user_file(username)

    target_date = str(entry_date.isoformat())

    # Load existing rows
    with open(path, "r", newline="") as f:
        reader = csv.DictReader(f)
        rows = list(reader)

    # Normalize incoming dict keys to the NEW schema
    normalized_updates = {}

    # Copy direct matches
    for k, v in entry_dict.items():
        if k in HEADER:
            normalized_updates[k] = v

    # Map legacy keys if present
    for old_name, new_name in OLD_TO_NEW.items():
        if old_name in entry_dict and new_name in HEADER and new_name not in normalized_updates:
            normalized_updates[new_name] = entry_dict.get(old_name)

    # Always set the date
    normalized_updates["date"] = target_date

    updated = False

    # Walk through rows and overwrite the matching date row
    for r in rows:
        r_date = str(r.get("date", "")).strip()
        try:
            r_date = str(pd_to_date(r_date))
        except Exception:
            pass

        if r_date == target_date:
            # Overwrite only the provided fields, keep everything else
            for k, v in normalized_updates.items():
                r[k] = v
            updated = True
            break

    # If no row matched, create a new one with blanks for all columns
    if not updated:
        new_row = {col: "" for col in HEADER}
        for k, v in normalized_updates.items():
            new_row[k] = v
        rows.append(new_row)

    # Rewrite the whole file (small file, so this is fine)
    with open(path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=HEADER)
        writer.writeheader()
        for r in rows:
            # Ensure all columns exist in every row
            out = {col: r.get(col, "") for col in HEADER}
            # Normalize date
            try:
                out["date"] = str(pd_to_date(out.get("date", "")))
            except Exception:
                pass
            writer.writerow(out)

def load_entries(username):
    """
    Load entries as a list of dictionaries (your original return style).

    Plain English:
    - Ensures the file exists and is upgraded to the latest HEADER first.
    - Returns list[dict] so your existing pages don’t break.
    """
    ensure_file_has_header(username)
    path = user_file(username)
    if not path.exists():
        return []

    with open(path, "r", newline="") as f:
        reader = csv.DictReader(f)
        rows = list(reader)

    # Normalize legacy column names into the new names in-memory
    # (so pages can use sleep_hours, mood, exercise_minutes consistently)
    for r in rows:
        for old_name, new_name in OLD_TO_NEW.items():
            if (new_name not in r or r.get(new_name, "") in ("", None)) and old_name in r:
                r[new_name] = r.get(old_name, "")

        # Normalize date
        try:
            r["date"] = str(pd_to_date(r.get("date", "")))
        except Exception:
            pass

    return rows


# ============================================================
# TASKS SYSTEM (UNCHANGED)
# ============================================================

TASK_HEADER = ["id", "created", "task", "due_date", "priority", "done"]

def tasks_file(username: str) -> Path:
    uname = safe_username(username)
    return DATA_DIR / f"tasks_{uname}.csv"

def ensure_tasks_file(username: str):
    path = tasks_file(username)
    if not path.exists():
        with open(path, "w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(TASK_HEADER)

def load_tasks(username: str):
    ensure_tasks_file(username)
    path = tasks_file(username)
    with open(path, "r", newline="") as f:
        return list(csv.DictReader(f))

def save_tasks(username: str, tasks: list[dict]):
    path = tasks_file(username)
    with open(path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=TASK_HEADER)
        writer.writeheader()
        for t in tasks:
            writer.writerow(t)

def add_task(username: str, task_text: str, due_date: str = "", priority: str = "Medium"):
    tasks = load_tasks(username)

    # simple unique id: next integer
    next_id = 1
    if tasks:
        try:
            next_id = max(int(t["id"]) for t in tasks) + 1
        except Exception:
            next_id = len(tasks) + 1

    tasks.append({
        "id": str(next_id),
        "created": str(date.today()),
        "task": task_text,
        "due_date": due_date,
        "priority": priority,
        "done": "0",
    })
    save_tasks(username, tasks)

def toggle_task_done(username: str, task_id: str):
    tasks = load_tasks(username)
    for t in tasks:
        if t["id"] == str(task_id):
            t["done"] = "0" if t.get("done", "0") == "1" else "1"
            break
    save_tasks(username, tasks)

def delete_task(username: str, task_id: str):
    tasks = load_tasks(username)
    tasks = [t for t in tasks if t["id"] != str(task_id)]
    save_tasks(username, tasks)


# ============================================================
# OPTIONAL: Tsai menu scraping (safe)
# ============================================================

MENU_URL = "https://sites.google.com/lawrenceville.org/dining-menu/home"
MEAL_HEADERS = {"Breakfast", "Lunch", "Dinner", "Brunch"}
DOW = "(Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)"

def fetch_tsai_menu_safe() -> dict:
    """
    Try to scrape the Tsai menu page.

    Plain English:
    - If BeautifulSoup (bs4) isn't installed, this returns {} instead of crashing.
    - Your app can still run, just without menu scraping.
    """
    try:
        from bs4 import BeautifulSoup
    except Exception:
        return {}

    try:
        resp = requests.get(MENU_URL, timeout=15)
        resp.raise_for_status()
    except Exception:
        return {}

    soup = BeautifulSoup(resp.text, "html.parser")
    raw_text = soup.get_text("\n")

    lines = []
    for line in raw_text.splitlines():
        s = line.strip()
        if not s:
            continue
        if s.lower() in {"report abuse", "page details", "embedded files", "search this site"}:
            continue
        lines.append(s)

    return _parse_tsai_menu_lines(lines)

def _infer_year(month_name: str, day_num: int) -> int:
    month_num = datetime.strptime(month_name, "%B").month
    today = date.today()
    year = today.year
    if month_num == 1 and today.month == 12:
        year += 1
    if month_num == 12 and today.month == 1:
        year -= 1
    return year

def _parse_tsai_menu_lines(lines: list[str]) -> dict:
    date_re = re.compile(rf"^{DOW},\s+([A-Za-z]+)\s+(\d{{1,2}})$")

    menu = {}
    current_date_key = None
    current_meal = None

    for s in lines:
        m = date_re.match(s)
        if m:
            month_name = m.group(2)
            day_num = int(m.group(3))
            year = _infer_year(month_name, day_num)
            dt = datetime.strptime(f"{year} {month_name} {day_num}", "%Y %B %d").date()
            current_date_key = dt.isoformat()
            menu[current_date_key] = {}
            current_meal = None
            continue

        if current_date_key is None:
            continue

        if s in MEAL_HEADERS:
            current_meal = s
            if current_meal not in menu[current_date_key]:
                menu[current_date_key][current_meal] = []
            continue

        if current_meal is None:
            continue

        if "CLOSED" in s.upper():
            menu[current_date_key][current_meal] = "CLOSED"
            continue

        meal_val = menu[current_date_key].get(current_meal)
        if isinstance(meal_val, list):
            meal_val.append(s)
            menu[current_date_key][current_meal] = meal_val

    # Remove empty meals
    for d in list(menu.keys()):
        for meal in list(menu[d].keys()):
            if isinstance(menu[d][meal], list) and len(menu[d][meal]) == 0:
                del menu[d][meal]

    return menu