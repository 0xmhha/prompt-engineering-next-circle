#!/usr/bin/env python3
"""Sort employees into voluntary-turnover risk tiers (상/중/하) from an HR workbook.

The script applies a fixed points scorecard to records dated on or before the
as-of date and writes two files:

- ``<out>/hr_risk_individual.csv``: one row per employee, keyed by employee_id.
  Names and protected attributes are never read.
- ``<out>/hr_risk_summary.json``: aggregates only. The same JSON is printed to
  stdout so the calling agent can read it without opening the individual file.

Standard library only (Python 3.11+). Exit code 0 on success, 2 on an input error.
"""

from __future__ import annotations

import argparse
import csv
import json
import logging
import math
import re
import sys
import zipfile
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from enum import Enum
from pathlib import Path
from xml.etree import ElementTree

logger = logging.getLogger(__name__)

# --- Workbook contract -------------------------------------------------------

SHEET_EMPLOYEES = "v_employees_current"
SHEET_ATTENDANCE = "v_attendance_monthly"
SHEET_REVIEWS = "hr_performance_reviews"
SHEET_PROMOTIONS = "hr_promotion_reviews"
SHEET_COMPENSATION = "hr_compensation_history"
SHEET_TRAINING = "hr_training_enrollments"

# Only these columns are read. Anything else in the workbook (names, sex, birth
# date, survey answers, exit labels) is never loaded.
REQUIRED_COLUMNS: Mapping[str, tuple[str, ...]] = {
    SHEET_EMPLOYEES: (
        "employee_id", "as_of", "division_name", "org_unit_name", "job_family",
        "grade_level", "employment_type", "employment_status", "hire_date",
    ),
    SHEET_ATTENDANCE: ("employee_id", "pay_month", "late_count", "absent_days"),
    SHEET_REVIEWS: (
        "employee_id", "cycle_id", "status", "self_score", "final_rating", "finalized_at",
    ),
    SHEET_PROMOTIONS: ("employee_id", "result", "decided_at"),
    SHEET_COMPENSATION: (
        "employee_id", "effective_from", "effective_to", "base_annual_krw10k",
        "band_min_krw10k", "band_max_krw10k",
    ),
    SHEET_TRAINING: ("employee_id", "status", "completed_at", "hours"),
}

REVIEW_STATUS_FINAL = "확정"
TRAINING_STATUS_DONE = "수료"
PROMOTION_RESULT_HELD = "보류"
RATING_POINTS: Mapping[str, int] = {"S": 5, "A": 4, "B": 3, "C": 2, "D": 1}

# Excel stores dates as days since 1899-12-30 (the 1900 leap-year bug is folded in).
EXCEL_EPOCH = date(1899, 12, 30)

# --- Scorecard thresholds ----------------------------------------------------
# Taken from the prototype scorecard in docs/specs/hr-insight (draft D4). They
# were chosen after looking at this synthetic workbook, so they are a starting
# point, not validated cut-offs.

WINDOW_MONTHS = 12  # trailing window for attendance and training
LATE_WARN = 5
LATE_HIGH = 7
ABSENT_MIN = 1
LOW_TRAINING_HOURS = 8
COMPA_LOW = 0.97
COMPA_VERY_LOW = 0.92
PAY_STALE_MONTHS = 12
EXPECTATION_GAP_MIN = 1
DAYS_PER_YEAR = 365
DAYS_PER_MONTH = 30.44

# --- Tiering -----------------------------------------------------------------
# Share of employees aimed at for each tier, sized to what an HR team can follow
# up on in one quarter. Ties at a boundary go to the higher tier, so actual tier
# sizes can exceed these shares; the summary reports the actual sizes.
HIGH_SHARE = 0.20
HIGH_PLUS_MEDIUM_SHARE = 0.50

# Groups smaller than this are reported as suppressed in the summary, so that a
# count cannot be traced back to a person.
MIN_GROUP_SIZE = 5

DEFAULT_OUT_DIR = Path("out/hr-risk")
INDIVIDUAL_FILE = "hr_risk_individual.csv"
SUMMARY_FILE = "hr_risk_summary.json"
EXIT_INPUT_ERROR = 2


class Tier(Enum):
    """Risk tier label shown to HR users."""

    HIGH = "상"
    MEDIUM = "중"
    LOW = "하"


class Driver(Enum):
    """A scorecard rule. The value is (code, points, Korean label)."""

    LATE_WARN = ("late_5plus", 1, f"최근 {WINDOW_MONTHS}개월 지각 {LATE_WARN}회 이상")
    LATE_HIGH = ("late_7plus", 1, f"최근 {WINDOW_MONTHS}개월 지각 {LATE_HIGH}회 이상")
    ABSENT = ("absent", 1, f"최근 {WINDOW_MONTHS}개월 결근 {ABSENT_MIN}일 이상")
    LOW_TRAINING = ("low_training", 1, f"최근 {WINDOW_MONTHS}개월 교육 이수 {LOW_TRAINING_HOURS}시간 이하")
    PROMOTION_HELD = ("promotion_held", 1, "승진 심사 보류 이력")
    RATING_DROP = ("rating_drop", 1, "직전 평가 대비 등급 하락")
    EXPECTATION_GAP = ("expectation_gap", 1, "자기평가가 최종 등급보다 높음")
    COMPA_LOW = ("compa_lt_0.97", 1, f"밴드 중간값 대비 연봉 {COMPA_LOW:.0%} 미만")
    COMPA_VERY_LOW = ("compa_lt_0.92", 1, f"밴드 중간값 대비 연봉 {COMPA_VERY_LOW:.0%} 미만")
    PAY_STALE = ("pay_stale", 1, f"기본급 변동 없이 {PAY_STALE_MONTHS}개월 이상")

    @property
    def code(self) -> str:
        return self.value[0]

    @property
    def points(self) -> int:
        return self.value[1]

    @property
    def label(self) -> str:
        return self.value[2]


class WorkbookError(Exception):
    """The workbook is missing a sheet or column, or holds a value that cannot be read."""


# --- Reading the workbook ----------------------------------------------------

_NS_MAIN = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_NS_REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
_COLUMN_LETTERS = re.compile(r"[A-Z]+")


def _column_index(cell_ref: str) -> int:
    match = _COLUMN_LETTERS.match(cell_ref)
    if match is None:
        raise WorkbookError(f"unreadable cell reference {cell_ref!r}")
    index = 0
    for letter in match.group(0):
        index = index * 26 + ord(letter) - ord("A") + 1
    return index - 1


class Workbook:
    """Read-only access to the sheets of an .xlsx file, one dict per row."""

    def __init__(self, path: Path) -> None:
        try:
            self._zip = zipfile.ZipFile(path)
        except (FileNotFoundError, zipfile.BadZipFile) as err:
            raise WorkbookError(f"cannot open {path}: {err}") from err
        self._shared = self._read_shared_strings()
        self._targets = self._read_sheet_targets()

    def close(self) -> None:
        self._zip.close()

    def __enter__(self) -> Workbook:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def _read_shared_strings(self) -> list[str]:
        name = "xl/sharedStrings.xml"
        if name not in self._zip.namelist():
            return []
        root = ElementTree.fromstring(self._zip.read(name))
        return ["".join(t.text or "" for t in si.iter(f"{_NS_MAIN}t")) for si in root.findall(f"{_NS_MAIN}si")]

    def _read_sheet_targets(self) -> dict[str, str]:
        rels = ElementTree.fromstring(self._zip.read("xl/_rels/workbook.xml.rels"))
        rel_targets = {rel.get("Id"): rel.get("Target", "") for rel in rels}
        workbook = ElementTree.fromstring(self._zip.read("xl/workbook.xml"))
        sheets = workbook.find(f"{_NS_MAIN}sheets")
        targets: dict[str, str] = {}
        for sheet in sheets if sheets is not None else []:
            target = rel_targets.get(sheet.get(f"{_NS_REL}id"), "").lstrip("/")
            targets[sheet.get("name", "")] = target if target.startswith("xl/") else f"xl/{target}"
        return targets

    def _cell_text(self, cell: ElementTree.Element) -> str:
        cell_type = cell.get("t")
        if cell_type == "inlineStr":
            return "".join(t.text or "" for t in cell.iter(f"{_NS_MAIN}t"))
        value = cell.find(f"{_NS_MAIN}v")
        if value is None or value.text is None:
            return ""
        if cell_type == "s":
            return self._shared[int(value.text)]
        return value.text

    def rows(self, sheet: str, columns: Sequence[str]) -> list[dict[str, str]]:
        """Return the rows of ``sheet`` with only ``columns``, all as text.

        Raises:
            WorkbookError: the sheet or one of the columns is missing.
        """
        target = self._targets.get(sheet)
        if target is None:
            raise WorkbookError(f"sheet {sheet!r} not found")
        grid: list[list[str]] = []
        for row in ElementTree.fromstring(self._zip.read(target)).iter(f"{_NS_MAIN}row"):
            cells = {_column_index(c.get("r", "")): self._cell_text(c) for c in row.findall(f"{_NS_MAIN}c")}
            grid.append([cells.get(i, "") for i in range(max(cells) + 1)] if cells else [])
        if not grid:
            raise WorkbookError(f"sheet {sheet!r} is empty")
        header = grid[0]
        missing = [c for c in columns if c not in header]
        if missing:
            raise WorkbookError(f"sheet {sheet!r} is missing columns {missing}")
        positions = {c: header.index(c) for c in columns}
        return [
            {c: (row[i] if i < len(row) else "").strip() for c, i in positions.items()}
            for row in grid[1:]
            if any(row)
        ]


# --- Value parsing -----------------------------------------------------------


def parse_date(text: str) -> date | None:
    """Parse an Excel serial number or an ISO date; return None for an empty cell.

    Raises:
        WorkbookError: the text is neither.
    """
    if not text:
        return None
    try:
        return EXCEL_EPOCH + timedelta(days=int(float(text)))
    except ValueError:
        pass
    try:
        return date.fromisoformat(text[:10])
    except ValueError as err:
        raise WorkbookError(f"unreadable date {text!r}") from err


def parse_number(text: str) -> float | None:
    """Parse a number; return None for an empty cell.

    Raises:
        WorkbookError: the text is not a number.
    """
    if not text:
        return None
    try:
        return float(text)
    except ValueError as err:
        raise WorkbookError(f"unreadable number {text!r}") from err


def month_key(day: date) -> str:
    return f"{day.year:04d}-{day.month:02d}"


def months_back(day: date, months: int) -> str:
    """Return the YYYY-MM key ``months`` months before ``day``'s month."""
    total = day.year * 12 + (day.month - 1) - months
    return f"{total // 12:04d}-{total % 12 + 1:02d}"


# --- Signals and scoring -----------------------------------------------------


@dataclass(frozen=True, slots=True)
class Employee:
    """Organisational fields of one employee, as used for grouping and output."""

    employee_id: str
    division: str
    org_unit: str
    job_family: str
    grade_level: str
    employment_type: str
    employment_status: str
    hire_date: date | None


@dataclass(slots=True)
class Signals:
    """Per-employee inputs to the scorecard, all dated on or before the as-of date."""

    late_count: float = 0.0
    absent_days: float = 0.0
    training_hours: float = 0.0
    training_eligible: bool = True
    promotion_held: bool = False
    ratings: list[tuple[str, int, int | None]] = field(default_factory=list)  # (cycle, final, self)
    compa_ratio: float | None = None
    months_since_pay_change: float | None = None


def evaluate(signals: Signals) -> list[Driver]:
    """Return the scorecard rules that ``signals`` triggers, in Driver order."""
    fired: list[Driver] = []
    if signals.late_count >= LATE_WARN:
        fired.append(Driver.LATE_WARN)
    if signals.late_count >= LATE_HIGH:
        fired.append(Driver.LATE_HIGH)
    if signals.absent_days >= ABSENT_MIN:
        fired.append(Driver.ABSENT)
    if signals.training_eligible and signals.training_hours <= LOW_TRAINING_HOURS:
        fired.append(Driver.LOW_TRAINING)
    if signals.promotion_held:
        fired.append(Driver.PROMOTION_HELD)
    ordered = sorted(signals.ratings)
    if len(ordered) >= 2 and ordered[-1][1] < ordered[-2][1]:
        fired.append(Driver.RATING_DROP)
    if ordered:
        _, final, self_score = ordered[-1]
        if self_score is not None and self_score - final >= EXPECTATION_GAP_MIN:
            fired.append(Driver.EXPECTATION_GAP)
    if signals.compa_ratio is not None and signals.compa_ratio < COMPA_LOW:
        fired.append(Driver.COMPA_LOW)
    if signals.compa_ratio is not None and signals.compa_ratio < COMPA_VERY_LOW:
        fired.append(Driver.COMPA_VERY_LOW)
    if signals.months_since_pay_change is not None and signals.months_since_pay_change >= PAY_STALE_MONTHS:
        fired.append(Driver.PAY_STALE)
    return fired


@dataclass(frozen=True, slots=True)
class TierCutoffs:
    """Lowest score that still lands in each upper tier (None: tier is empty)."""

    high_min_score: int | None
    medium_min_score: int | None


def assign_tiers(scores: Mapping[str, int]) -> tuple[dict[str, Tier], TierCutoffs]:
    """Rank scores into 상/중/하. A score of 0 is always 하; ties go to the higher tier."""
    if not scores:
        return {}, TierCutoffs(None, None)
    ranked = sorted(scores.values(), reverse=True)
    high_cut = ranked[math.ceil(len(ranked) * HIGH_SHARE) - 1]
    medium_cut = ranked[math.ceil(len(ranked) * HIGH_PLUS_MEDIUM_SHARE) - 1]
    tiers: dict[str, Tier] = {}
    for key, score in scores.items():
        if score > 0 and score >= high_cut:
            tiers[key] = Tier.HIGH
        elif score > 0 and score >= medium_cut:
            tiers[key] = Tier.MEDIUM
        else:
            tiers[key] = Tier.LOW
    high_scores = [s for k, s in scores.items() if tiers[k] is Tier.HIGH]
    medium_scores = [s for k, s in scores.items() if tiers[k] is Tier.MEDIUM]
    return tiers, TierCutoffs(min(high_scores, default=None), min(medium_scores, default=None))


# --- Building signals from the workbook --------------------------------------


@dataclass(slots=True)
class QualityLog:
    """Counts of records that were skipped or look wrong, reported in the summary."""

    counts: Counter[str] = field(default_factory=Counter)
    notes: list[str] = field(default_factory=list)

    def add(self, key: str, amount: int = 1) -> None:
        self.counts[key] += amount


def load_employees(book: Workbook) -> tuple[list[Employee], date]:
    rows = book.rows(SHEET_EMPLOYEES, REQUIRED_COLUMNS[SHEET_EMPLOYEES])
    as_of_values = {r["as_of"] for r in rows if r["as_of"]}
    if len(as_of_values) != 1:
        raise WorkbookError(f"{SHEET_EMPLOYEES}.as_of must hold one date, found {sorted(as_of_values)}")
    as_of = parse_date(as_of_values.pop())
    if as_of is None:
        raise WorkbookError(f"{SHEET_EMPLOYEES}.as_of is empty")
    employees = [
        Employee(
            employee_id=r["employee_id"],
            division=r["division_name"],
            org_unit=r["org_unit_name"],
            job_family=r["job_family"],
            grade_level=r["grade_level"],
            employment_type=r["employment_type"],
            employment_status=r["employment_status"],
            hire_date=parse_date(r["hire_date"]),
        )
        for r in rows
    ]
    return employees, as_of


def build_signals(book: Workbook, employees: Iterable[Employee], as_of: date, quality: QualityLog) -> dict[str, Signals]:
    """Compute Signals per employee, ignoring every record dated after ``as_of``."""
    by_id = {e.employee_id: e for e in employees}
    signals = {e.employee_id: Signals() for e in by_id.values()}
    window_start = as_of - timedelta(days=DAYS_PER_YEAR * WINDOW_MONTHS // 12)
    first_month, last_month = months_back(as_of, WINDOW_MONTHS - 1), month_key(as_of)

    for e in by_id.values():
        signals[e.employee_id].training_eligible = e.hire_date is not None and e.hire_date <= window_start

    for r in book.rows(SHEET_ATTENDANCE, REQUIRED_COLUMNS[SHEET_ATTENDANCE]):
        s = signals.get(r["employee_id"])
        if s is None:
            continue
        if r["pay_month"] > last_month:
            quality.add("attendance_rows_after_as_of")
            continue
        if r["pay_month"] < first_month:
            continue
        s.late_count += parse_number(r["late_count"]) or 0.0
        s.absent_days += parse_number(r["absent_days"]) or 0.0

    for r in book.rows(SHEET_TRAINING, REQUIRED_COLUMNS[SHEET_TRAINING]):
        s = signals.get(r["employee_id"])
        done = parse_date(r["completed_at"])
        if s is None or r["status"] != TRAINING_STATUS_DONE or done is None:
            continue
        if done > as_of:
            quality.add("training_rows_after_as_of")
        elif done > window_start:
            s.training_hours += parse_number(r["hours"]) or 0.0

    promotion_results: Counter[str] = Counter()
    for r in book.rows(SHEET_PROMOTIONS, REQUIRED_COLUMNS[SHEET_PROMOTIONS]):
        decided = parse_date(r["decided_at"])
        if decided is None or decided > as_of:
            quality.add("promotion_rows_after_as_of_or_undated")
            continue
        promotion_results[r["result"]] += 1
        s = signals.get(r["employee_id"])
        if s is not None and r["result"] == PROMOTION_RESULT_HELD:
            s.promotion_held = True
    if promotion_results and set(promotion_results) == {PROMOTION_RESULT_HELD}:
        quality.notes.append(
            f"All {promotion_results[PROMOTION_RESULT_HELD]} promotion reviews are '{PROMOTION_RESULT_HELD}'. "
            "With no promoted cases to compare against, the promotion rule only marks who was reviewed."
        )

    for r in book.rows(SHEET_REVIEWS, REQUIRED_COLUMNS[SHEET_REVIEWS]):
        s = signals.get(r["employee_id"])
        finalized = parse_date(r["finalized_at"])
        if s is None or r["status"] != REVIEW_STATUS_FINAL or finalized is None:
            continue
        if finalized > as_of:
            quality.add("reviews_finalized_after_as_of")
            continue
        final = RATING_POINTS.get(r["final_rating"])
        if final is None:
            quality.add("reviews_with_unknown_rating")
            continue
        self_score = parse_number(r["self_score"])
        s.ratings.append((r["cycle_id"], final, None if self_score is None else int(self_score)))

    for r in book.rows(SHEET_COMPENSATION, REQUIRED_COLUMNS[SHEET_COMPENSATION]):
        s = signals.get(r["employee_id"])
        start, end = parse_date(r["effective_from"]), parse_date(r["effective_to"])
        if s is None or start is None:
            continue
        employee = by_id[r["employee_id"]]
        if employee.hire_date is not None and start < employee.hire_date:
            quality.add("compensation_starts_before_hire")
        if start > as_of or (end is not None and end < as_of):
            continue
        base, low, high = (parse_number(r[c]) for c in ("base_annual_krw10k", "band_min_krw10k", "band_max_krw10k"))
        if base is not None and low is not None and high is not None and low + high > 0:
            s.compa_ratio = base / ((low + high) / 2)
        s.months_since_pay_change = (as_of - start).days / DAYS_PER_MONTH

    for s in signals.values():
        if not s.ratings:
            quality.add("employees_without_final_review")
        if s.compa_ratio is None:
            quality.add("employees_without_pay_band")
        if not s.training_eligible:
            quality.add("employees_exempt_from_training_rule")
    return signals


# --- Output ------------------------------------------------------------------


def group_counts(employees: Iterable[Employee], tiers: Mapping[str, Tier], key: str) -> list[dict[str, object]]:
    """Tier counts per group, with groups below MIN_GROUP_SIZE suppressed."""
    groups: dict[str, Counter[Tier]] = defaultdict(Counter)
    for e in employees:
        groups[getattr(e, key)][tiers[e.employee_id]] += 1
    result: list[dict[str, object]] = []
    for name in sorted(groups):
        counts = groups[name]
        size = sum(counts.values())
        if size < MIN_GROUP_SIZE:
            result.append({"group": name, "n": f"<{MIN_GROUP_SIZE}", "suppressed": True})
            continue
        result.append({
            "group": name,
            "n": size,
            **{t.value: counts[t] for t in Tier},
            "high_share": round(counts[Tier.HIGH] / size, 3),
        })
    return result


def build_summary(
    employees: Sequence[Employee],
    as_of: date,
    tiers: Mapping[str, Tier],
    cutoffs: TierCutoffs,
    drivers: Mapping[str, list[Driver]],
    quality: QualityLog,
    individual_path: Path,
) -> dict[str, object]:
    tier_sizes = Counter(tiers.values())
    driver_by_tier = {
        t.value: dict(
            Counter(d.label for e in employees if tiers[e.employee_id] is t for d in drivers[e.employee_id]).most_common()
        )
        for t in Tier
    }
    return {
        "as_of": as_of.isoformat(),
        "employees": len(employees),
        "tiers": {t.value: tier_sizes[t] for t in Tier},
        "tier_rule": {
            "target_shares": {Tier.HIGH.value: HIGH_SHARE, Tier.MEDIUM.value: HIGH_PLUS_MEDIUM_SHARE - HIGH_SHARE},
            "high_min_score": cutoffs.high_min_score,
            "medium_min_score": cutoffs.medium_min_score,
            "max_score": sum(d.points for d in Driver),
            "note": "Ties at a boundary go to the higher tier; score 0 is always 하.",
        },
        "rules": {d.code: {"points": d.points, "label": d.label} for d in Driver},
        "drivers_by_tier": driver_by_tier,
        "by_division": group_counts(employees, tiers, "division"),
        "by_org_unit": group_counts(employees, tiers, "org_unit"),
        "data_quality": {"counts": dict(sorted(quality.counts.items())), "notes": quality.notes},
        "not_used": [
            "name and personal attributes (sex, birth date, age, nationality, marital status, residence)",
            "survey answers",
            "exit labels",
            f"records dated after {as_of.isoformat()}",
        ],
        "suppression": f"groups with fewer than {MIN_GROUP_SIZE} employees are not broken down",
        "individual_file": str(individual_path),
    }


def write_individual(path: Path, employees: Sequence[Employee], tiers: Mapping[str, Tier],
                     scores: Mapping[str, int], drivers: Mapping[str, list[Driver]]) -> None:
    tier_order = {t: i for i, t in enumerate(Tier)}
    ordered = sorted(employees, key=lambda e: (tier_order[tiers[e.employee_id]], -scores[e.employee_id], e.employee_id))
    with path.open("w", newline="", encoding="utf-8-sig") as handle:  # BOM so Excel reads Korean text
        writer = csv.writer(handle)
        writer.writerow([
            "employee_id", "division", "org_unit", "job_family", "grade_level",
            "employment_type", "employment_status", "tier", "score", "drivers",
        ])
        for e in ordered:
            writer.writerow([
                e.employee_id, e.division, e.org_unit, e.job_family, e.grade_level,
                e.employment_type, e.employment_status, tiers[e.employee_id].value,
                scores[e.employee_id], "; ".join(d.label for d in drivers[e.employee_id]),
            ])


def run(workbook_path: Path, out_dir: Path) -> dict[str, object]:
    """Score the workbook and write both output files; return the summary.

    Raises:
        WorkbookError: the workbook does not match the expected layout.
    """
    quality = QualityLog()
    with Workbook(workbook_path) as book:
        employees, as_of = load_employees(book)
        signals = build_signals(book, employees, as_of, quality)
    drivers = {eid: evaluate(s) for eid, s in signals.items()}
    scores = {eid: sum(d.points for d in fired) for eid, fired in drivers.items()}
    tiers, cutoffs = assign_tiers(scores)
    out_dir.mkdir(parents=True, exist_ok=True)
    individual_path = out_dir / INDIVIDUAL_FILE
    write_individual(individual_path, employees, tiers, scores, drivers)
    summary = build_summary(employees, as_of, tiers, cutoffs, drivers, quality, individual_path)
    (out_dir / SUMMARY_FILE).write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("workbook", type=Path, help="path to the HR .xlsx workbook")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT_DIR, help=f"output directory (default: {DEFAULT_OUT_DIR})")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    try:
        summary = run(args.workbook, args.out)
    except WorkbookError as err:
        logger.error("input error: %s", err)
        return EXIT_INPUT_ERROR
    json.dump(summary, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
