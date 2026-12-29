"""Birthday list rows, localized display headers, and in-memory CSV export.

Querying a month is read-only: callers build rows and CSV text in memory.
This helper never writes a birthday list to disk.
"""
import pandas as pd

import funcUtils as fu

INTERNAL_COLUMNS = ("ID", "Name", "Gender", "Birthday", "Email")
_HEADER_KEYS = {
    "ID": ("id", "ID"),
    "Name": ("name", "Name"),
    "Gender": ("sex", "Gender"),
    "Birthday": ("birthday", "Birthday"),
    "Email": ("email", "Email"),
}


def _text(texts, key, fallback):
    if not isinstance(texts, dict):
        return fallback
    value = texts.get(key)
    return value if isinstance(value, str) and value else fallback


def gender_label(sex, texts=None):
    """Localized gender label for a stored sex code."""
    if sex == "M":
        return _text(texts, "sex_male", "Male")
    if sex == "F":
        return _text(texts, "sex_female", "Female")
    return _text(texts, "unknown", "Unknown")


def birthday_rows(members, texts=None):
    """Table rows with stable internal column names."""
    rows = []
    for member in members or []:
        if not isinstance(member, dict):
            continue
        rows.append({
            "ID": member.get("id", ""),
            "Name": member.get("name", ""),
            "Gender": gender_label(member.get("sex"), texts),
            "Birthday": fu.format_timestamp(member.get("born")),
            "Email": member.get("email", ""),
        })
    return rows


def birthday_frame(members, texts=None):
    """DataFrame with the internal ID/Name/Gender/Birthday/Email columns."""
    frame = pd.DataFrame(birthday_rows(members, texts), columns=list(INTERNAL_COLUMNS))
    if "Birthday" in frame.columns:
        frame["Birthday"] = frame["Birthday"].astype(str)
    return frame


def display_headers(texts=None):
    """Localized labels for the birthday result table."""
    return {
        column: _text(texts, key, fallback)
        for column, (key, fallback) in _HEADER_KEYS.items()
    }


def csv_text(frame):
    """In-memory CSV that keeps the internal export column names."""
    columns = [column for column in INTERNAL_COLUMNS if column in frame.columns]
    export = frame.loc[:, columns] if columns else frame
    return export.to_csv(index=False)


def csv_filename(month_label, year):
    """Download file name for one month's birthday list."""
    label = str(month_label or "month").strip().lower() or "month"
    return f"birthday_list_{label}_{year}.csv"


def publish_confirmed(confirmed):
    """True only when the publish checkbox was explicitly checked."""
    return confirmed is True


def publish_disabled(confirmed):
    """True when the publish button must stay disabled."""
    return not publish_confirmed(confirmed)


def empty_month_message(texts=None):
    """Localized warning when a birthday query finds no members."""
    return _text(texts, "birthday_month_none", "No members were found for this month.")
