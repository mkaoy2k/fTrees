"""Sentinel dates and the PostgreSQL death-date model.

SQLite stored ``'0000-00-00'`` and ``'0000-01-01'`` in DATE columns because
those strings are not valid dates. On members.died the owner’s meaning is:

- ``'0000-00-00'`` — alive, death date unknown
- ``'0000-01-01'`` — deceased, death date unknown
- a real ``YYYY-MM-DD`` — deceased on that date

PostgreSQL rejects those strings, so a death is stored as:

- ``death_date DATE NULL``
- ``is_deceased BOOLEAN NOT NULL DEFAULT FALSE``
- ``death_date_precision`` in ``exact``, ``year``, ``unknown``
- ``CHECK (death_date IS NULL OR is_deceased)``

Other sentinel date columns do not carry the alive/dead distinction.
``plain_date_from_legacy`` maps both sentinels to NULL and records a note
when the old meaning was ambiguous. ``death_from_legacy`` is only for a
column that used the member death convention.
"""
from datetime import date, datetime

DATE_PRECISIONS = ("exact", "year", "unknown")

# Strings that are not calendar dates. Checked before strptime so year 0
# never reaches datetime (Python rejects year 0).
_EMPTY = {None, ""}
_DEATH_UNKNOWN_TOKENS = {"0", "0000-01-01", "YYYY", "YYYY-MM", "YYYY-MM-DD"}
_PLAIN_SENTINELS = {"0", "0000-00-00", "0000-01-01"}


class DateInputError(ValueError):
    """A form sent a sentinel or a date that does not match its precision."""


def _text(value):
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return str(value).strip()


def _year_of(value):
    if isinstance(value, datetime):
        return value.year
    if isinstance(value, date):
        return value.year
    text = _text(value)
    if len(text) >= 4 and text[:4].isdigit():
        year = int(text[:4])
        if 1 <= year <= 9999:
            return year
    return None


def _parse_full(text):
    if len(text) != 10 or text[4] != "-" or text[7] != "-":
        return None
    try:
        parsed = datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        return None
    if parsed.year < 1:
        return None
    return parsed


def _parse_month(text):
    """A real YYYY-MM value, not the literal token ``YYYY-MM``."""
    if text == "YYYY-MM" or len(text) != 7 or text[4] != "-":
        return None
    if not (text[:4].isdigit() and text[5:7].isdigit()):
        return None
    try:
        parsed = datetime.strptime(text + "-01", "%Y-%m-%d").date()
    except ValueError:
        return None
    if parsed.year < 1:
        return None
    return parsed


def death_from_legacy(value):
    """Map a members.died sentinel to (death_date, is_deceased, precision, note).

    ``note`` is set when the value is not one of the three owner mappings
    (alive-unknown, deceased-unknown, exact date) and not a 4-digit year.
    """
    if isinstance(value, datetime):
        value = value.date()
    if isinstance(value, date):
        if value.year < 1:
            return None, False, "unknown", "non-positive year mapped to alive/unknown"
        return value, True, "exact", None

    text = _text(value)
    if text in _EMPTY or text == "0000-00-00":
        return None, False, "unknown", None
    if text in _DEATH_UNKNOWN_TOKENS:
        return None, True, "unknown", None
    if len(text) == 4 and text.isdigit():
        year = int(text)
        if 1 <= year <= 9999:
            return date(year, 1, 1), True, "year", None
    full = _parse_full(text)
    if full is not None:
        return full, True, "exact", None
    if _parse_month(text) is not None:
        return (
            None,
            True,
            "unknown",
            "month-only death date is not in the precision enum; the month was dropped",
        )
    if text:
        return (
            None,
            False,
            "unknown",
            "unrecognized death text mapped to NULL / not deceased",
        )
    return None, False, "unknown", None


def mirror_death_from_legacy(value):
    """Map mirrors.Died. The column default ``0000-01-01`` is ambiguous.

    Born and Married use the same default, so on this column the sentinel
    means unset, not “deceased with an unknown date”. A real date or a
    4-digit year still marks the row deceased.
    """
    text = _text(value)
    if text in _EMPTY or text in _PLAIN_SENTINELS or text in {"YYYY", "YYYY-MM", "YYYY-MM-DD"}:
        note = None
        if text in {"0000-00-00", "0000-01-01", "0"}:
            note = (
                "mirrors.Died sentinel mapped to NULL and not deceased; "
                "the column default 0000-01-01 is shared with Born and Married"
            )
        return None, False, "unknown", note
    return death_from_legacy(value)


def plain_date_from_legacy(value):
    """Map a non-death sentinel to (date_or_none, precision, note).

    Both ``0000-00-00`` and ``0000-01-01`` become NULL / unknown. They are
    not a death flag on birth, marriage, join, or end columns.
    """
    if isinstance(value, datetime):
        value = value.date()
    if isinstance(value, date):
        if value.year < 1:
            return None, "unknown", "non-positive year mapped to NULL"
        return value, "exact", None

    text = _text(value)
    if text in _EMPTY:
        return None, "unknown", None
    if text in _PLAIN_SENTINELS or text in {"YYYY", "YYYY-MM", "YYYY-MM-DD"}:
        return (
            None,
            "unknown",
            f"sentinel {text!r} mapped to NULL; this column has no deceased flag",
        )
    if len(text) == 4 and text.isdigit():
        year = int(text)
        if 1 <= year <= 9999:
            return date(year, 1, 1), "year", None
    full = _parse_full(text)
    if full is not None:
        return full, "exact", None
    if _parse_month(text) is not None:
        return (
            None,
            "unknown",
            "month-only date is not in the precision enum; the month was dropped",
        )
    return None, "unknown", f"unrecognized date {text!r} mapped to NULL"


def iso_or_blank(value):
    """ISO date text for a form or label. Blank when the value is missing."""
    if value is None or value == "":
        return ""
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    text = str(value).strip()
    if text in {"None", "0000-00-00", "0000-01-01", "0"}:
        return ""
    return text


def form_date_value(value, precision):
    """Text shown in a date field for the stored precision."""
    precision = precision or "unknown"
    if precision == "unknown" or value is None or value == "":
        return ""
    if precision == "year":
        year = _year_of(value)
        return str(year) if year else ""
    return iso_or_blank(value)


def born_summary(member):
    """Birth text for a label. Blank when the birth date is unknown."""
    if not member:
        return ""
    precision = member.get("born_date_precision") or "unknown"
    if precision == "unknown" or member.get("born") in (None, ""):
        return ""
    if precision == "year":
        year = _year_of(member.get("born"))
        return str(year) if year else ""
    return iso_or_blank(member.get("born"))


def death_summary(member):
    """Death text for a label. Blank when the member is alive."""
    if not member or not member.get("is_deceased"):
        return ""
    precision = member.get("death_date_precision") or "unknown"
    if precision == "unknown" or not member.get("death_date"):
        return "unknown"
    if precision == "year":
        year = _year_of(member.get("death_date"))
        return str(year) if year else "unknown"
    return iso_or_blank(member.get("death_date"))


def _form_date(text, precision, label):
    precision = (precision or "unknown").strip().lower()
    if precision not in DATE_PRECISIONS:
        raise DateInputError(f"{label} precision must be exact, year, or unknown.")
    raw = "" if text is None else str(text).strip()
    if raw in _PLAIN_SENTINELS or raw in {"YYYY", "YYYY-MM", "YYYY-MM-DD"}:
        raise DateInputError(
            f"{label} cannot be a sentinel such as 0000-00-00 or 0000-01-01. "
            "Leave the field blank and set precision to unknown."
        )
    if raw == "" or precision == "unknown":
        return None, "unknown"
    if precision == "year":
        if len(raw) == 4 and raw.isdigit():
            year = int(raw)
        else:
            year = _year_of(raw) if _parse_full(raw) or (len(raw) >= 4 and raw[:4].isdigit()) else None
            if _parse_full(raw) is None and not (len(raw) == 4 and raw.isdigit()):
                year = None
        if year is None or not 1 <= year <= 9999:
            raise DateInputError(f"{label} year must be a 4-digit year.")
        return date(year, 1, 1), "year"
    parsed = _parse_full(raw)
    if parsed is None:
        raise DateInputError(f"{label} must be YYYY-MM-DD when precision is exact.")
    return parsed, "exact"


def member_dates_from_form(born, born_precision, is_deceased, death_precision, death_text):
    """Build the member date columns from the form controls."""
    born_date, born_prec = _form_date(born, born_precision, "Birth date")
    if not is_deceased:
        return {
            "born": born_date,
            "born_date_precision": born_prec,
            "death_date": None,
            "is_deceased": False,
            "death_date_precision": "unknown",
        }
    requested = (death_precision or "unknown").strip().lower()
    death_date, death_prec = _form_date(death_text, death_precision, "Death date")
    if requested in ("exact", "year") and death_date is None:
        raise DateInputError(
            "Enter a death date or year, or set death precision to unknown."
        )
    return {
        "born": born_date,
        "born_date_precision": born_prec,
        "death_date": death_date,
        "is_deceased": True,
        "death_date_precision": death_prec,
    }


def relation_dates_from_form(join_text, join_precision, end_text, end_precision):
    """Build join/end columns. A blank field is NULL, not a sentinel."""
    join_date, join_prec = _form_date(join_text, join_precision, "Join date")
    end_date, end_prec = _form_date(end_text, end_precision, "End date")
    return {
        "join_date": join_date,
        "join_date_precision": join_prec,
        "end_date": end_date,
        "end_date_precision": end_prec,
    }


def normalize_member_payload(data):
    """Rewrite a member write that still carries ``died`` or a sentinel ``born``."""
    if not isinstance(data, dict):
        return data
    payload = dict(data)
    if "died" in payload and "is_deceased" not in payload:
        death_date, is_deceased, precision, _note = death_from_legacy(payload.pop("died"))
        payload["death_date"] = death_date
        payload["is_deceased"] = is_deceased
        payload["death_date_precision"] = precision
    else:
        payload.pop("died", None)
    if "born" in payload:
        born = payload.get("born")
        if isinstance(born, datetime):
            born = born.date()
        if isinstance(born, date):
            payload["born"] = born
            payload.setdefault("born_date_precision", "exact")
        else:
            mapped, precision, _note = plain_date_from_legacy(born)
            payload["born"] = mapped
            payload.setdefault("born_date_precision", precision)
    if payload.get("is_deceased") is False:
        payload["death_date"] = None
        payload["death_date_precision"] = "unknown"
    return payload


def normalize_relation_payload(data):
    """Rewrite join/end sentinels to NULL before a relation write."""
    if not isinstance(data, dict):
        return data
    payload = dict(data)
    for field, prec_field in (
        ("join_date", "join_date_precision"),
        ("end_date", "end_date_precision"),
    ):
        if field not in payload:
            continue
        value = payload.get(field)
        if isinstance(value, datetime):
            value = value.date()
        if isinstance(value, date):
            payload[field] = value
            payload.setdefault(prec_field, "exact")
            continue
        mapped, precision, _note = plain_date_from_legacy(value)
        payload[field] = mapped
        payload.setdefault(prec_field, precision)
    return payload
