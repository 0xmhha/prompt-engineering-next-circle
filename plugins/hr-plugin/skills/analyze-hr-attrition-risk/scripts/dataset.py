"""Load the workbook: allowlist, quality checks, cutoff at the reference date, guard.

Only the columns in schema.SPECS are read. Rows dated after the reference date
are cut, then a guard checks every feature input again: if anything later is
left, the run stops (exit 3), because the score would otherwise see the future.
"""

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Final, TypeVar

import rules
import schema
from errors import GuardTripped, InputRejected
from rules import Factor
from xlsx_io import Cell, Sheet, WorkbookError, read_workbook

__all__ = [
    "Attendance",
    "DataQuality",
    "Dataset",
    "Employee",
    "Label",
    "PersonnelAction",
    "Review",
    "YearMonth",
    "check_guard",
    "cutoff_month",
    "full_months",
    "load_dataset",
]

# Excel counts days from 1899-12-30 (it treats 1900 as a leap year).
_EXCEL_EPOCH: Final = date(1899, 12, 30)
_MAX_EXCEL_SERIAL: Final = 2958465
_DATE_TEXT: Final = re.compile(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})")
_MONTH_TEXT: Final = re.compile(r"(\d{4})[-/.](\d{1,2})")
_SERIAL: Final = re.compile(r"\d+(?:\.\d+)?")
_TRUE_TEXT: Final = frozenset({"1", "true", "y", "yes", "예"})
_FALSE_TEXT: Final = frozenset({"0", "false", "n", "no", "아니오"})
UNKNOWN_DIVISION: Final = "본부 미상"
UNKNOWN_TEAM: Final = "조직 미상"
_MONTHS_PER_YEAR: Final = 12

T = TypeVar("T")


@dataclass(frozen=True, slots=True, order=True)
class YearMonth:
    """A calendar month, such as a pay month."""

    year: int
    month: int

    @classmethod
    def of(cls, day: date) -> "YearMonth":
        """Return the month that contains the day."""
        return cls(day.year, day.month)

    def shift(self, months: int) -> "YearMonth":
        """Return the month this many months later (earlier if negative)."""
        index = self.year * _MONTHS_PER_YEAR + (self.month - 1) + months
        return YearMonth(index // _MONTHS_PER_YEAR, index % _MONTHS_PER_YEAR + 1)

    def __str__(self) -> str:
        return f"{self.year:04d}-{self.month:02d}"


@dataclass(frozen=True, slots=True)
class Employee:
    """One person in the population."""

    employee_id: str
    division: str
    team: str
    hire_date: date


@dataclass(frozen=True, slots=True)
class Attendance:
    """Overtime hours of one employee in one pay month."""

    employee_id: str
    month: YearMonth
    overtime_hours: float


@dataclass(frozen=True, slots=True)
class Review:
    """One finalized performance review."""

    employee_id: str
    cycle_id: str
    rank: int
    finalized_at: date
    status: str


@dataclass(frozen=True, slots=True)
class PersonnelAction:
    """One personnel action such as 입사 or 승진."""

    employee_id: str
    effective_date: date
    action_type: str


@dataclass(frozen=True, slots=True)
class Label:
    """Exit labels of one employee. Used only by the backtest."""

    employee_id: str
    left: bool
    left_any: bool


@dataclass(frozen=True, slots=True)
class Dataset:
    """Feature inputs after the allowlist, quality checks, and cutoff.

    actions is None when the personnel actions sheet is missing; labels is None
    when the label sheet is missing.
    """

    reference_date: date
    cutoff_month: YearMonth
    employees: tuple[Employee, ...]
    attendance: tuple[Attendance, ...]
    reviews: tuple[Review, ...]
    actions: tuple[PersonnelAction, ...] | None
    labels: Mapping[str, Label] | None
    factors_off: Mapping[Factor, str]


@dataclass(slots=True)
class DataQuality:
    """What the load found, for analysis.json and the result workbook."""

    sheets_used: list[str] = field(default_factory=list)
    sheets_ignored: list[str] = field(default_factory=list)
    sheets_refused: list[str] = field(default_factory=list)
    protected_present_not_used: list[str] = field(default_factory=list)
    missing_share: dict[str, dict[str, float]] = field(default_factory=dict)
    factors_off: list[dict[str, str]] = field(default_factory=list)
    invalid_rows: dict[str, int] = field(default_factory=dict)
    duplicates: dict[str, int] = field(default_factory=dict)
    rows_cut: dict[str, int] = field(default_factory=dict)
    coverage: dict[str, int] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    def to_json(self) -> dict[str, object]:
        """Return the report as plain data."""
        return {
            "sheets_used": self.sheets_used,
            "sheets_ignored": self.sheets_ignored,
            "sheets_refused": self.sheets_refused,
            "protected_present_not_used": self.protected_present_not_used,
            "missing_share": self.missing_share,
            "factors_off": self.factors_off,
            "invalid_rows": self.invalid_rows,
            "duplicates": self.duplicates,
            "rows_cut": self.rows_cut,
            "coverage": self.coverage,
            "warnings": self.warnings,
        }


# --- dates and values --------------------------------------------------------


def full_months(start: date, end: date) -> int:
    """Return the number of full months from start to end."""
    months = (end.year - start.year) * _MONTHS_PER_YEAR + (end.month - start.month)
    return months - 1 if end.day < start.day else months


def cutoff_month(reference_date: date) -> YearMonth:
    """Return the last complete pay month on or before the reference date."""
    month = YearMonth.of(reference_date)
    is_month_end = (reference_date + timedelta(days=1)).month != reference_date.month
    return month if is_month_end else month.shift(-1)


def _text(cell: Cell) -> str:
    return (cell or "").strip()


def _parse_date(cell: Cell) -> date | None:
    text = _text(cell)
    if not text:
        return None
    match = _DATE_TEXT.match(text)
    if match:
        try:
            return date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
        except ValueError:
            return None
    if _SERIAL.fullmatch(text):
        serial = int(float(text))
        if 0 < serial <= _MAX_EXCEL_SERIAL:
            return _EXCEL_EPOCH + timedelta(days=serial)
    return None


def _parse_month(cell: Cell) -> YearMonth | None:
    text = _text(cell)
    match = _MONTH_TEXT.fullmatch(text)
    if match:
        month = int(match.group(2))
        return YearMonth(int(match.group(1)), month) if 1 <= month <= _MONTHS_PER_YEAR else None
    day = _parse_date(cell)
    return YearMonth.of(day) if day else None


def _parse_number(cell: Cell) -> float | None:
    text = _text(cell).replace(",", "")
    try:
        value = float(text)
    except ValueError:
        return None
    return value if value == value and abs(value) != float("inf") else None


def _parse_flag(cell: Cell) -> bool | None:
    text = _text(cell).lower()
    number = _parse_number(cell)
    if number is not None and number in (0.0, 1.0):
        return number == 1.0
    if text in _TRUE_TEXT:
        return True
    if text in _FALSE_TEXT:
        return False
    return None


# --- loading -----------------------------------------------------------------

Row = dict[str, Cell]


def _read(path: Path) -> dict[str, Sheet]:
    if not path.is_file():
        raise InputRejected(f"Workbook '{path}' not found.")
    try:
        return read_workbook(path)
    except WorkbookError as err:
        raise InputRejected(str(err)) from err


def _extract(sheet: Sheet, spec: schema.SheetSpec) -> list[Row]:
    """Return rows with the allowlisted columns only, after checking required columns."""
    index: dict[str, int] = {}
    for position, column in enumerate(sheet.header):
        index.setdefault(column, position)
    for column in spec.required:
        if column not in index:
            present = ", ".join(column for column in sheet.header if column)
            raise InputRejected(f"Column '{column}' missing in sheet '{spec.name}'. Columns present: {present}")
    wanted = [column for column in spec.columns if column in index]
    return [{column: row[index[column]] for column in wanted} for row in sheet.rows]


def _missing_share(rows: Sequence[Row], spec: schema.SheetSpec) -> dict[str, float]:
    if not rows:
        return dict.fromkeys(spec.required, 1.0)
    return {
        column: round(sum(1 for row in rows if not _text(row.get(column))) / len(rows), 4)
        for column in spec.required
    }


class _SheetLoader:
    """Counts invalid rows, duplicates, and cut rows for one sheet while parsing."""

    def __init__(self, sheet_name: str, quality: DataQuality) -> None:
        self._sheet = sheet_name
        self._quality = quality
        self._keys: set[tuple[object, ...]] = set()
        self.invalid = 0
        self.duplicates = 0
        self.cut = 0

    def is_duplicate(self, key: tuple[object, ...]) -> bool:
        """Return True, and count it, if the key was seen before."""
        if key in self._keys:
            self.duplicates += 1
            return True
        self._keys.add(key)
        return False

    def finish(self) -> None:
        """Write the counts into the quality report."""
        self._quality.invalid_rows[self._sheet] = self.invalid
        self._quality.duplicates[self._sheet] = self.duplicates
        self._quality.rows_cut[self._sheet] = self.cut


def _load_employees(rows: Sequence[Row], reference_date: date, quality: DataQuality) -> list[Employee]:
    loader = _SheetLoader(schema.EMPLOYEES.name, quality)
    employees: list[Employee] = []
    as_of_dates: set[date] = set()
    for row in rows:
        employee_id = _text(row["employee_id"])
        hire_date = _parse_date(row["hire_date"])
        as_of = _parse_date(row.get("as_of"))
        if as_of:
            as_of_dates.add(as_of)
        if not employee_id or not _text(row["hire_date"]):
            continue
        if hire_date is None:
            loader.invalid += 1
            continue
        if loader.is_duplicate((employee_id,)):
            continue
        if hire_date > reference_date:
            loader.cut += 1
            continue
        division = _text(row["division_name"]) or UNKNOWN_DIVISION
        team = _text(row["org_unit_name"]) or UNKNOWN_TEAM
        employees.append(Employee(employee_id, division, team, hire_date))
    loader.finish()
    for as_of in sorted(as_of_dates - {reference_date}):
        quality.warnings.append(
            f"v_employees_current의 as_of가 {as_of.isoformat()}로 기준일 {reference_date.isoformat()}와 다릅니다."
        )
    return employees


def _load_attendance(rows: Sequence[Row], population: set[str], cutoff: YearMonth, quality: DataQuality) -> list[Attendance]:
    loader = _SheetLoader(schema.ATTENDANCE.name, quality)
    records: list[Attendance] = []
    for row in rows:
        employee_id = _text(row["employee_id"])
        if employee_id not in population or not _text(row["pay_month"]) or not _text(row["overtime_hours"]):
            continue
        month = _parse_month(row["pay_month"])
        hours = _parse_number(row["overtime_hours"])
        if month is None or hours is None or hours < 0:
            loader.invalid += 1
            continue
        if loader.is_duplicate((employee_id, month)):
            continue
        if month > cutoff:
            loader.cut += 1
            continue
        records.append(Attendance(employee_id, month, hours))
    loader.finish()
    return records


def _load_reviews(rows: Sequence[Row], population: set[str], reference_date: date, quality: DataQuality) -> list[Review]:
    loader = _SheetLoader(schema.REVIEWS.name, quality)
    records: list[Review] = []
    not_finalized = 0
    for row in rows:
        employee_id = _text(row["employee_id"])
        cycle_id = _text(row["cycle_id"])
        rating = _text(row["final_rating"]).upper()
        status = _text(row["status"])
        if employee_id not in population or not (cycle_id and rating and status and _text(row["finalized_at"])):
            continue
        finalized_at = _parse_date(row["finalized_at"])
        if finalized_at is None or rating not in rules.RATING_RANKS:
            loader.invalid += 1
            continue
        if loader.is_duplicate((employee_id, cycle_id)):
            continue
        if finalized_at > reference_date:
            loader.cut += 1
            continue
        if status != rules.FINALIZED_STATUS:
            not_finalized += 1
            continue
        records.append(Review(employee_id, cycle_id, rules.RATING_RANKS[rating], finalized_at, status))
    loader.finish()
    if not_finalized:
        quality.warnings.append(
            f"hr_performance_reviews에서 상태가 '{rules.FINALIZED_STATUS}'가 아닌 평가 {not_finalized}건을 쓰지 않았습니다."
        )
    return records


def _load_actions(rows: Sequence[Row], population: set[str], reference_date: date, quality: DataQuality) -> list[PersonnelAction]:
    loader = _SheetLoader(schema.ACTIONS.name, quality)
    records: list[PersonnelAction] = []
    for row in rows:
        employee_id = _text(row["employee_id"])
        action_type = _text(row["action_type"])
        if employee_id not in population or not action_type or not _text(row["effective_date"]):
            continue
        effective = _parse_date(row["effective_date"])
        if effective is None:
            loader.invalid += 1
            continue
        if loader.is_duplicate((employee_id, effective, action_type)):
            continue
        if effective > reference_date:
            loader.cut += 1
            continue
        records.append(PersonnelAction(employee_id, effective, action_type))
    loader.finish()
    return records


def _load_labels(rows: Sequence[Row], population: set[str], quality: DataQuality) -> dict[str, Label]:
    loader = _SheetLoader(schema.LABELS.name, quality)
    labels: dict[str, Label] = {}
    for row in rows:
        employee_id = _text(row["employee_id"])
        if employee_id not in population:
            continue
        left = _parse_flag(row["left"])
        left_any = _parse_flag(row["left_any_90d"])
        if left is None or left_any is None:
            loader.invalid += 1
            continue
        if loader.is_duplicate((employee_id,)):
            continue
        labels[employee_id] = Label(employee_id, left, left_any)
    loader.finish()
    return labels


def _factors_off(quality: DataQuality, actions_present: bool) -> dict[Factor, str]:
    off: dict[Factor, str] = {}
    for factor, inputs in schema.FACTOR_INPUTS.items():
        if factor is Factor.MANAGER_CHANGE:
            off[factor] = "관리자 이력 데이터가 입력에 없음"
            continue
        if factor is Factor.PROMOTION_GAP and not actions_present:
            off[factor] = f"{schema.ACTIONS.name} 시트가 없음"
            continue
        for sheet, column in inputs:
            share = quality.missing_share.get(sheet, {}).get(column, 0.0)
            if share > rules.MAX_MISSING_SHARE:
                off[factor] = (
                    f"{sheet}.{column} 결측 비율 {share:.0%}가 기준 {rules.MAX_MISSING_SHARE:.0%}를 넘음"
                )
                break
    return off


def _coverage(employees: Sequence[Employee], attendance: Sequence[Attendance], reviews: Sequence[Review], cutoff: YearMonth) -> dict[str, int]:
    recent = {cutoff.shift(-offset) for offset in range(rules.LAST_MONTHS)}
    with_recent = {record.employee_id for record in attendance if record.month in recent}
    review_counts: dict[str, int] = {}
    for review in reviews:
        review_counts[review.employee_id] = review_counts.get(review.employee_id, 0) + 1
    return {
        "no_recent_attendance": sum(1 for e in employees if e.employee_id not in with_recent),
        "fewer_than_two_reviews": sum(1 for e in employees if review_counts.get(e.employee_id, 0) < 2),
    }


def read_as_of_dates(path: Path) -> set[date]:
    """Return the distinct as_of dates in v_employees_current; empty when the column is absent.

    Raises:
        InputRejected: the file is unreadable, or the sheet or a required column is missing.
    """
    workbook = _read(path)
    sheet = workbook.get(schema.EMPLOYEES.name)
    if sheet is None:
        raise InputRejected(f"Sheet '{schema.EMPLOYEES.name}' not found. Sheets in the workbook: {', '.join(workbook)}")
    return {as_of for row in _extract(sheet, schema.EMPLOYEES) if (as_of := _parse_date(row.get("as_of")))}


def load_dataset(path: Path, reference_date: date) -> tuple[Dataset, DataQuality]:
    """Load the allowlisted data, check quality, apply the cutoff, and run the guard.

    Raises:
        InputRejected: the file is unreadable, or a needed sheet or a required column is missing.
        GuardTripped: data dated after the reference date survived the cutoff.
    """
    workbook = _read(path)
    quality = DataQuality()
    classes = schema.classify_sheets(workbook)
    quality.sheets_used = list(classes.used)
    quality.sheets_ignored = list(classes.ignored)
    quality.sheets_refused = list(classes.refused)
    quality.protected_present_not_used = schema.protected_columns_present(workbook)

    for spec in schema.SPECS:
        if spec.needed and spec.name not in workbook:
            raise InputRejected(f"Sheet '{spec.name}' not found. Sheets in the workbook: {', '.join(workbook)}")
    tables = {spec.name: _extract(workbook[spec.name], spec) for spec in schema.SPECS if spec.name in workbook}
    for spec in schema.SPECS:
        if spec.name in tables:
            quality.missing_share[spec.name] = _missing_share(tables[spec.name], spec)

    cutoff = cutoff_month(reference_date)
    employees = _load_employees(tables[schema.EMPLOYEES.name], reference_date, quality)
    population = {employee.employee_id for employee in employees}
    attendance = _load_attendance(tables[schema.ATTENDANCE.name], population, cutoff, quality)
    reviews = _load_reviews(tables[schema.REVIEWS.name], population, reference_date, quality)
    actions = _optional(tables, schema.ACTIONS, lambda rows: _load_actions(rows, population, reference_date, quality))
    labels = _optional(tables, schema.LABELS, lambda rows: _load_labels(rows, population, quality))

    factors_off = _factors_off(quality, actions is not None)
    quality.factors_off = [
        {"id": factor.value, "name": rules.RULE_BY_FACTOR[factor].name, "reason": reason}
        for factor, reason in factors_off.items()
    ]
    quality.coverage = _coverage(employees, attendance, reviews, cutoff)
    if not employees:
        raise InputRejected(
            f"Sheet '{schema.EMPLOYEES.name}' has no employee hired on or before the reference date."
        )

    dataset = Dataset(
        reference_date=reference_date,
        cutoff_month=cutoff,
        employees=tuple(employees),
        attendance=tuple(attendance),
        reviews=tuple(reviews),
        actions=tuple(actions) if actions is not None else None,
        labels=labels,
        factors_off=factors_off,
    )
    check_guard(dataset)
    return dataset, quality


def _optional(tables: Mapping[str, list[Row]], spec: schema.SheetSpec, load: Callable[[list[Row]], T]) -> T | None:
    return load(tables[spec.name]) if spec.name in tables else None


def check_guard(dataset: Dataset) -> None:
    """Stop if any feature input is dated after the reference date.

    Raises:
        GuardTripped: naming the sheet and the number of late rows, never a value.
    """
    reference = dataset.reference_date
    late = {
        schema.EMPLOYEES.name: sum(1 for e in dataset.employees if e.hire_date > reference),
        schema.ATTENDANCE.name: sum(1 for a in dataset.attendance if a.month > dataset.cutoff_month),
        schema.REVIEWS.name: sum(
            1 for r in dataset.reviews if r.finalized_at > reference or r.status != rules.FINALIZED_STATUS
        ),
        schema.ACTIONS.name: sum(1 for a in dataset.actions or () if a.effective_date > reference),
    }
    for sheet, count in late.items():
        if count:
            raise GuardTripped(
                f"Guard: {count} rows of sheet '{sheet}' are dated after the reference date after the cutoff."
            )
