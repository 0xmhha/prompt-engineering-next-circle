"""Choose the reference date and check it against the workbook's as_of.

Order: the --reference-date argument, a date in the input file name, the single
as_of value in v_employees_current, then the last day of the previous month.
Whatever the source, a date that differs from as_of is rejected unless the
caller allows it: a wrong month runs to the end and looks like a normal result.
"""

import re
from collections.abc import Collection
from dataclasses import dataclass
from datetime import date, timedelta
from enum import StrEnum
from typing import Final

from errors import InputRejected

__all__ = [
    "DateSource",
    "ReferenceChoice",
    "dates_in_file_name",
    "ensure_matches_as_of",
    "last_day_of_previous_month",
    "resolve",
]

# Day patterns first; a month pattern must not match inside a day.
_FULL_DATE: Final = (
    re.compile(r"(?<!\d)(\d{4})-(\d{2})-(\d{2})(?!\d)"),
    re.compile(r"(?<!\d)(\d{4})(\d{2})(\d{2})(?!\d)"),
)
_MONTH: Final = (
    re.compile(r"(?<!\d)(\d{4})-(\d{2})(?![\d-])"),
    re.compile(r"(?<!\d)(\d{4})(\d{2})(?!\d)"),
)
_MIN_YEAR: Final = 2000
_MAX_YEAR: Final = 2099
_LAST_MONTH: Final = 12


class DateSource(StrEnum):
    """Where the reference date came from, as printed to the user."""

    ARGUMENT = "the --reference-date argument"
    FILE_NAME = "the input file name"
    AS_OF = "as_of in v_employees_current"
    DEFAULT = "the default, last day of the previous month"


@dataclass(frozen=True, slots=True)
class ReferenceChoice:
    """The reference date and where it came from."""

    value: date
    source: DateSource


def last_day_of_previous_month(today: date) -> date:
    """Return the last day of the month before today."""
    return today.replace(day=1) - timedelta(days=1)


def _month_end(year: int, month: int) -> date:
    first_of_next = date(year + 1, 1, 1) if month == _LAST_MONTH else date(year, month + 1, 1)
    return first_of_next - timedelta(days=1)


def _valid_year(year: int) -> bool:
    return _MIN_YEAR <= year <= _MAX_YEAR


def dates_in_file_name(name: str) -> set[date]:
    """Return every date in a file name: YYYY-MM-DD, YYYYMMDD, YYYY-MM, or YYYYMM (month end).

    Only the name counts, not the folders above it. Digit runs that are not a
    real date are ignored.
    """
    stem = name.rsplit(".", 1)[0]
    found: set[date] = set()
    for pattern in _FULL_DATE:
        for year, month, day in pattern.findall(stem):
            if not _valid_year(int(year)):
                continue
            try:
                found.add(date(int(year), int(month), int(day)))
            except ValueError:
                continue
    for pattern in _MONTH:
        for year, month in pattern.findall(stem):
            if _valid_year(int(year)) and 1 <= int(month) <= _LAST_MONTH:
                found.add(_month_end(int(year), int(month)))
    return found


def resolve(given: date | None, file_name: str, as_of: Collection[date], today: date) -> ReferenceChoice:
    """Pick the reference date in the documented order.

    Raises:
        InputRejected: the file name holds more than one date.
    """
    if given is not None:
        return ReferenceChoice(given, DateSource.ARGUMENT)
    named = dates_in_file_name(file_name)
    if len(named) > 1:
        listed = ", ".join(d.isoformat() for d in sorted(named))
        raise InputRejected(f"The input file name holds more than one date ({listed}). Give --reference-date.")
    if named:
        return ReferenceChoice(named.pop(), DateSource.FILE_NAME)
    if len(as_of) == 1:
        return ReferenceChoice(next(iter(as_of)), DateSource.AS_OF)
    return ReferenceChoice(last_day_of_previous_month(today), DateSource.DEFAULT)


def ensure_matches_as_of(choice: ReferenceChoice, as_of: Collection[date], *, allowed: bool) -> None:
    """Reject a reference date that is not one of the workbook's as_of dates.

    A workbook without as_of passes. allowed lets an intended difference through;
    the load still records it as a warning.

    Raises:
        InputRejected: the date differs from as_of and the difference was not allowed.
    """
    if allowed or not as_of or choice.value in as_of:
        return
    listed = ", ".join(d.isoformat() for d in sorted(as_of))
    raise InputRejected(
        f"Reference date {choice.value.isoformat()} (from {choice.source}) differs from as_of {listed} "
        "in v_employees_current. Rerun with the matching --reference-date, "
        "or add --allow-as-of-mismatch if the difference is intended."
    )
