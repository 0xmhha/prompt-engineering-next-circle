#!/usr/bin/env python3
"""Monthly turnover-risk report: 상/중/하 for employees and teams from an HR workbook.

Writes to ``<out-root>/<as-of>/``:

- ``hr_risk_report.xlsx``: summary, team table, individual table, drivers,
  scoring rules, validation and data checks. No names or employee IDs.
- ``hr_risk_summary.json``: aggregates only, also printed to stdout.

Score cut-offs are set in the first run and saved to
``<out-root>/calibration.json``; later runs reuse them so months can be compared.

Standard library only (Python 3.11+). Exit code 0 on success, 2 on an input error.
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import sys
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from enum import Enum
from pathlib import Path

# Run with `python3 -I` the script's own folder is not on sys.path; add it so the
# sibling module loads, and only from here, not from the current directory.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from xlsx_io import Cell, WorkbookError, WorkbookReader, write_workbook  # noqa: E402

logger = logging.getLogger(__name__)

SCORECARD_VERSION = "0.2.0"

# --- Workbook contract -------------------------------------------------------

SHEET_EMPLOYEES = "v_employees_current"
SHEET_ATTENDANCE = "v_attendance_monthly"
SHEET_REVIEWS = "hr_performance_reviews"
SHEET_PROMOTIONS = "hr_promotion_reviews"
SHEET_COMPENSATION = "hr_compensation_history"
SHEET_TRAINING = "hr_training_enrollments"
SHEET_LABELS = "퇴사라벨"  # optional; validation only
SHEET_PEOPLE = "hr_employees"  # optional; fairness audit only

REQUIRED_COLUMNS: Mapping[str, tuple[str, ...]] = {
    SHEET_EMPLOYEES: (
        "employee_id", "as_of", "division_name", "org_unit_name", "job_family",
        "employment_type", "employment_status", "hire_date", "contract_end_date",
    ),
    SHEET_ATTENDANCE: ("employee_id", "pay_month", "late_count", "absent_days", "overtime_hours"),
    SHEET_REVIEWS: ("employee_id", "cycle_id", "status", "self_score", "final_rating", "finalized_at"),
    SHEET_PROMOTIONS: ("employee_id", "result", "decided_at"),
    SHEET_COMPENSATION: (
        "employee_id", "effective_from", "effective_to", "base_annual_krw10k",
        "band_min_krw10k", "band_max_krw10k",
    ),
    SHEET_TRAINING: ("employee_id", "status", "completed_at", "hours"),
}
LABEL_COLUMNS = ("employee_id", "left_date", "left_type")
AUDIT_COLUMNS = ("employee_id", "sex", "birth_date")

REVIEW_STATUS_FINAL = "확정"
TRAINING_STATUS_DONE = "수료"
PROMOTION_RESULT_HELD = "보류"
LEFT_VOLUNTARY = "자발적"
CONTRACT_TYPE_MARKER = "기간제"
RATING_POINTS: Mapping[str, int] = {"S": 5, "A": 4, "B": 3, "C": 2, "D": 1}
EXCEL_EPOCH = date(1899, 12, 30)  # Excel day 0, with the 1900 leap-year bug folded in

# --- Scorecard thresholds ----------------------------------------------------
# From the prototype scorecard in docs/specs/hr-insight (draft D4). They were set
# after looking at the sample workbook: a starting point, not validated cut-offs.

WINDOW_MONTHS = 12
WINDOW_DAYS = 365
LATE_WARN = 5
LATE_HIGH = 7
ABSENT_MIN = 1
LOW_TRAINING_HOURS = 8
COMPA_LOW = 0.97
COMPA_VERY_LOW = 0.92
PAY_STALE_MONTHS = 12
EXPECTATION_GAP_MIN = 1
DAYS_PER_MONTH = 30.44
DAYS_PER_YEAR = 365.25

# --- Tiers -------------------------------------------------------------------
# Calibration aims at about 20% in 상 and 30% in 중; ties go to the higher tier.
HIGH_SHARE = 0.20
HIGH_PLUS_MEDIUM_SHARE = 0.50
# A team is 상 when its 상 share is at least 1.5x the company share and it has at
# least 2 people in 상, 하 when at most 0.5x. Values set in PLAN.md section 5.
TEAM_HIGH_RATIO = 1.5
TEAM_HIGH_MIN_PEOPLE = 2
TEAM_LOW_RATIO = 0.5
# Groups below this size are not broken down anywhere, so counts cannot point at a person.
MIN_GROUP_SIZE = 5

# --- Validation (only when exit labels are present) --------------------------
HORIZON_PRIMARY_DAYS = 180
HORIZON_SECONDARY_DAYS = 90
VALID_HIGH_LIFT = 1.5  # PLAN.md section 7, criterion 1
CONTRACT_NOTICE_DAYS = 90
OVERTIME_RECENT_MONTHS = 3
OVERTIME_RISE_RATIO = 1.2
OVERTIME_HIGH_HOURS = 10.0
TENURE_BANDS: tuple[tuple[float, str], ...] = ((1, "1년 미만"), (3, "1~3년"), (5, "3~5년"), (8, "5~8년"))
TENURE_TOP_BAND = "8년 이상"
AGE_BANDS: tuple[tuple[int, str], ...] = ((30, "30세 미만"), (40, "30대"))
AGE_TOP_BAND = "40세 이상"

DEFAULT_OUT_ROOT = Path("out/hr-risk")
REPORT_FILE = "hr_risk_report.xlsx"
SUMMARY_FILE = "hr_risk_summary.json"
CALIBRATION_FILE = "calibration.json"
SUPPRESSED_LABEL = f"{MIN_GROUP_SIZE}명 미만"
EXIT_INPUT_ERROR = 2


class Tier(Enum):
    """Risk tier shown to HR users, for employees and for teams."""

    HIGH = "상"
    MEDIUM = "중"
    LOW = "하"


class Driver(Enum):
    """Scorecard rule: (code, points, label, condition, first supportive action)."""

    LATE_WARN = ("late_5plus", 1, "지각 5회 이상", f"최근 {WINDOW_MONTHS}개월 지각 {LATE_WARN}회 이상", "업무량과 근무 여건 확인 면담")
    LATE_HIGH = ("late_7plus", 1, "지각 7회 이상", f"최근 {WINDOW_MONTHS}개월 지각 {LATE_HIGH}회 이상 (위 규칙에 더함)", "업무량과 근무 여건 확인 면담")
    ABSENT = ("absent", 1, "결근", f"최근 {WINDOW_MONTHS}개월 결근 {ABSENT_MIN}일 이상", "업무량과 근무 여건 확인 면담")
    LOW_TRAINING = ("low_training", 1, "교육 이수 적음", f"최근 {WINDOW_MONTHS}개월 교육 {LOW_TRAINING_HOURS}시간 이하 (기간 내 입사자 제외)", "성장 경로와 묶은 교육 제안")
    PROMOTION_HELD = ("promotion_held", 1, "승진 보류", "기준일 이전 승진 심사 결과 '보류'", "경력과 승진 경로 면담")
    RATING_DROP = ("rating_drop", 1, "평가 등급 하락", "최근 확정 등급이 직전보다 낮음", "평가 피드백과 등급 보정 면담")
    EXPECTATION_GAP = ("expectation_gap", 1, "자기평가와 차이", f"최근 자기평가가 최종 등급보다 {EXPECTATION_GAP_MIN}단계 이상 높음", "평가 결과 설명과 기대 수준 합의")
    COMPA_LOW = ("compa_lt_0.97", 1, "연봉 밴드 하단", f"기본급 ÷ 밴드 중간값 < {COMPA_LOW}", "연봉 밴드 기준 보상 검토")
    COMPA_VERY_LOW = ("compa_lt_0.92", 1, "연봉 밴드 크게 하단", f"기본급 ÷ 밴드 중간값 < {COMPA_VERY_LOW} (위 규칙에 더함)", "연봉 밴드 기준 보상 검토")
    PAY_STALE = ("pay_stale", 1, "기본급 정체", f"기본급 변동 없이 {PAY_STALE_MONTHS}개월 이상", "연봉 밴드 기준 보상 검토")

    @property
    def code(self) -> str:
        return self.value[0]

    @property
    def points(self) -> int:
        return self.value[1]

    @property
    def label(self) -> str:
        return self.value[2]

    @property
    def condition(self) -> str:
        return self.value[3]

    @property
    def action(self) -> str:
        return self.value[4]


MAX_SCORE = sum(d.points for d in Driver)


# --- Values ------------------------------------------------------------------


def parse_date(text: str) -> date | None:
    """Parse an Excel serial number or ISO date; None for an empty cell.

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
    """Parse a number; None for an empty cell.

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
    """YYYY-MM key ``months`` months before the month of ``day``."""
    total = day.year * 12 + (day.month - 1) - months
    return f"{total // 12:04d}-{total % 12 + 1:02d}"


def band_of(value: float, bands: Sequence[tuple[float, str]], top: str) -> str:
    for upper, label in bands:
        if value < upper:
            return label
    return top


def share(part: int, whole: int) -> float:
    return part / whole if whole else 0.0


def pct(value: float) -> str:
    return f"{value:.1%}"


# --- Records -----------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Employee:
    """One employee. ``employee_id`` is used for joins only and is never written out."""

    employee_id: str
    division: str
    team: str
    job_family: str
    employment_type: str
    hire_date: date | None
    contract_end: date | None


@dataclass(slots=True)
class Signals:
    """Scorecard inputs for one employee, all dated on or before the as-of date."""

    late_count: float = 0.0
    absent_days: float = 0.0
    training_hours: float = 0.0
    training_eligible: bool = True
    promotion_held: bool = False
    ratings: list[tuple[str, int, int | None]] = field(default_factory=list)  # (cycle, final, self)
    compa_ratio: float | None = None
    months_since_pay_change: float | None = None
    overtime_by_month: dict[str, float] = field(default_factory=dict)  # hypotheses only


@dataclass(slots=True)
class QualityLog:
    """Counts of skipped or suspicious records, and notes, reported in the output."""

    counts: Counter[str] = field(default_factory=Counter)
    notes: list[str] = field(default_factory=list)

    def add(self, key: str, amount: int = 1) -> None:
        self.counts[key] += amount


@dataclass(frozen=True, slots=True)
class Calibration:
    """Score cut-offs fixed in the calibration month."""

    scorecard_version: str
    calibrated_as_of: str
    high_min_score: int | None
    medium_min_score: int | None


# --- Scoring -----------------------------------------------------------------


def evaluate(signals: Signals) -> list[Driver]:
    """Return the rules ``signals`` triggers, in Driver order."""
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


def calibrate(scores: Mapping[str, int], as_of: date) -> Calibration:
    """Cut-offs that put about 20% in 상 and 50% in 상+중. Score 0 never counts."""
    ranked = sorted(scores.values(), reverse=True)
    if not ranked or ranked[0] == 0:
        return Calibration(SCORECARD_VERSION, as_of.isoformat(), None, None)
    # When fewer than 20% (or 50%) score above 0, the cut lands on 0; raise it to 1
    # so everyone with a point is placed above 하 rather than nobody.
    high = max(ranked[math.ceil(len(ranked) * HIGH_SHARE) - 1], 1)
    medium = max(ranked[math.ceil(len(ranked) * HIGH_PLUS_MEDIUM_SHARE) - 1], 1)
    return Calibration(SCORECARD_VERSION, as_of.isoformat(), high, medium if medium < high else None)


def tier_of(score: int, calibration: Calibration) -> Tier:
    if calibration.high_min_score is not None and score >= calibration.high_min_score:
        return Tier.HIGH
    if calibration.medium_min_score is not None and score >= calibration.medium_min_score:
        return Tier.MEDIUM
    return Tier.LOW


def load_or_calibrate(path: Path, scores: Mapping[str, int], as_of: date, recalibrate: bool,
                      quality: QualityLog) -> tuple[Calibration, bool]:
    """Reuse the saved calibration when it matches this scorecard; otherwise make and save one.

    Returns the calibration and whether it was created in this run.
    """
    if path.is_file() and not recalibrate:
        try:
            saved = Calibration(**json.loads(path.read_text(encoding="utf-8")))
        except (json.JSONDecodeError, TypeError) as err:
            raise WorkbookError(f"unreadable calibration file {path}: {err}") from err
        if saved.scorecard_version == SCORECARD_VERSION:
            return saved, False
        quality.notes.append(
            f"Saved calibration is for scorecard {saved.scorecard_version}; recalibrated for {SCORECARD_VERSION}."
        )
    fresh = calibrate(scores, as_of)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(asdict(fresh), ensure_ascii=False, indent=2), encoding="utf-8")
    return fresh, True


def team_tier(high: int, size: int, company_high_share: float) -> Tier | None:
    """Team tier by its share of 상 members; None when the team is too small to report."""
    if size < MIN_GROUP_SIZE:
        return None
    team_share = share(high, size)
    if company_high_share > 0 and team_share >= TEAM_HIGH_RATIO * company_high_share and high >= TEAM_HIGH_MIN_PEOPLE:
        return Tier.HIGH
    if team_share <= TEAM_LOW_RATIO * company_high_share:
        return Tier.LOW
    return Tier.MEDIUM


# --- Loading -----------------------------------------------------------------


def load_employees(book: WorkbookReader, quality: QualityLog) -> tuple[list[Employee], date]:
    rows = book.rows(SHEET_EMPLOYEES, REQUIRED_COLUMNS[SHEET_EMPLOYEES])
    as_of_values = {r["as_of"] for r in rows if r["as_of"]}
    if len(as_of_values) != 1:
        raise WorkbookError(f"{SHEET_EMPLOYEES}.as_of must hold one date, found {sorted(as_of_values)}")
    as_of = parse_date(as_of_values.pop())
    if as_of is None:
        raise WorkbookError(f"{SHEET_EMPLOYEES}.as_of is empty")
    seen: set[str] = set()
    employees: list[Employee] = []
    for r in rows:
        if r["employee_id"] in seen:
            quality.add("duplicate_employee_rows")
            continue
        seen.add(r["employee_id"])
        employees.append(Employee(
            employee_id=r["employee_id"],
            division=r["division_name"],
            team=r["org_unit_name"],
            job_family=r["job_family"],
            employment_type=r["employment_type"],
            hire_date=parse_date(r["hire_date"]),
            contract_end=parse_date(r["contract_end_date"]),
        ))
    return employees, as_of


def _add_attendance(book: WorkbookReader, signals: dict[str, Signals], as_of: date, quality: QualityLog) -> None:
    first, last = months_back(as_of, WINDOW_MONTHS - 1), month_key(as_of)
    seen: set[tuple[str, str]] = set()
    for r in book.rows(SHEET_ATTENDANCE, REQUIRED_COLUMNS[SHEET_ATTENDANCE]):
        s = signals.get(r["employee_id"])
        if s is None:
            continue
        key = (r["employee_id"], r["pay_month"])
        if key in seen:
            quality.add("duplicate_attendance_months")
            continue
        seen.add(key)
        if r["pay_month"] > last:
            quality.add("attendance_rows_after_as_of")
            continue
        if r["pay_month"] < first:
            continue
        s.late_count += parse_number(r["late_count"]) or 0.0
        s.absent_days += parse_number(r["absent_days"]) or 0.0
        s.overtime_by_month[r["pay_month"]] = parse_number(r["overtime_hours"]) or 0.0


def _add_training(book: WorkbookReader, signals: dict[str, Signals], as_of: date, quality: QualityLog) -> None:
    window_start = as_of - timedelta(days=WINDOW_DAYS)
    for r in book.rows(SHEET_TRAINING, REQUIRED_COLUMNS[SHEET_TRAINING]):
        s = signals.get(r["employee_id"])
        done = parse_date(r["completed_at"])
        if s is None or r["status"] != TRAINING_STATUS_DONE or done is None:
            continue
        if done > as_of:
            quality.add("training_rows_after_as_of")
        elif done > window_start:
            s.training_hours += parse_number(r["hours"]) or 0.0


def _add_promotions(book: WorkbookReader, signals: dict[str, Signals], as_of: date, quality: QualityLog) -> None:
    results: Counter[str] = Counter()
    for r in book.rows(SHEET_PROMOTIONS, REQUIRED_COLUMNS[SHEET_PROMOTIONS]):
        decided = parse_date(r["decided_at"])
        if decided is None or decided > as_of:
            quality.add("promotion_rows_after_as_of_or_undated")
            continue
        results[r["result"]] += 1
        s = signals.get(r["employee_id"])
        if s is not None and r["result"] == PROMOTION_RESULT_HELD:
            s.promotion_held = True
    if results and set(results) == {PROMOTION_RESULT_HELD}:
        quality.notes.append(
            f"승진 심사 {results[PROMOTION_RESULT_HELD]}건이 모두 '{PROMOTION_RESULT_HELD}'입니다. "
            "승진한 사례가 없어 '승진 보류' 요인은 심사 대상이었는지만 구분합니다."
        )


def _add_reviews(book: WorkbookReader, signals: dict[str, Signals], as_of: date, quality: QualityLog) -> None:
    seen: set[tuple[str, str]] = set()
    for r in book.rows(SHEET_REVIEWS, REQUIRED_COLUMNS[SHEET_REVIEWS]):
        s = signals.get(r["employee_id"])
        finalized = parse_date(r["finalized_at"])
        if s is None or r["status"] != REVIEW_STATUS_FINAL or finalized is None:
            continue
        if finalized > as_of:
            quality.add("reviews_finalized_after_as_of")
            continue
        key = (r["employee_id"], r["cycle_id"])
        if key in seen:
            quality.add("duplicate_reviews")
            continue
        seen.add(key)
        final = RATING_POINTS.get(r["final_rating"])
        if final is None:
            quality.add("reviews_with_unknown_rating")
            continue
        self_score = parse_number(r["self_score"])
        s.ratings.append((r["cycle_id"], final, None if self_score is None else int(self_score)))


def _add_compensation(book: WorkbookReader, signals: dict[str, Signals], by_id: Mapping[str, Employee],
                      as_of: date, quality: QualityLog) -> None:
    for r in book.rows(SHEET_COMPENSATION, REQUIRED_COLUMNS[SHEET_COMPENSATION]):
        s = signals.get(r["employee_id"])
        start, end = parse_date(r["effective_from"]), parse_date(r["effective_to"])
        if s is None or start is None:
            continue
        hired = by_id[r["employee_id"]].hire_date
        if hired is not None and start < hired:
            quality.add("compensation_starts_before_hire")
        if start > as_of or (end is not None and end < as_of):
            continue
        base, low, high = (parse_number(r[c]) for c in ("base_annual_krw10k", "band_min_krw10k", "band_max_krw10k"))
        if base is not None and low is not None and high is not None and low + high > 0:
            s.compa_ratio = base / ((low + high) / 2)
        s.months_since_pay_change = (as_of - start).days / DAYS_PER_MONTH


def build_signals(book: WorkbookReader, employees: Sequence[Employee], as_of: date,
                  quality: QualityLog) -> dict[str, Signals]:
    """Signals per employee. Every record dated after ``as_of`` is skipped and counted."""
    by_id = {e.employee_id: e for e in employees}
    window_start = as_of - timedelta(days=WINDOW_DAYS)
    signals = {
        e.employee_id: Signals(training_eligible=e.hire_date is not None and e.hire_date <= window_start)
        for e in employees
    }
    _add_attendance(book, signals, as_of, quality)
    _add_training(book, signals, as_of, quality)
    _add_promotions(book, signals, as_of, quality)
    _add_reviews(book, signals, as_of, quality)
    _add_compensation(book, signals, by_id, as_of, quality)
    for s in signals.values():
        if not s.ratings:
            quality.add("employees_without_final_review")
        if s.compa_ratio is None:
            quality.add("employees_without_pay_band")
        if not s.training_eligible:
            quality.add("employees_exempt_from_training_rule")
    return signals


# --- Validation and audit (optional sheets) ----------------------------------


def _rate_row(name: str, ids: Iterable[str], left: set[str]) -> dict[str, object]:
    members = list(ids)
    exits = sum(1 for i in members if i in left)
    return {"group": name, "n": len(members), "exits": exits, "rate": round(share(exits, len(members)), 3)}


def voluntary_leavers(book: WorkbookReader, as_of: date, horizon_days: int) -> set[str]:
    leavers: set[str] = set()
    for r in book.rows(SHEET_LABELS, LABEL_COLUMNS):
        left = parse_date(r["left_date"])
        if r["left_type"] == LEFT_VOLUNTARY and left is not None and as_of < left <= as_of + timedelta(days=horizon_days):
            leavers.add(r["employee_id"])
    return leavers


def overtime_rise(s: Signals, as_of: date) -> bool | None:
    recent = [s.overtime_by_month[m] for m in (months_back(as_of, i) for i in range(OVERTIME_RECENT_MONTHS)) if m in s.overtime_by_month]
    prior = [s.overtime_by_month[m] for m in (months_back(as_of, i) for i in range(OVERTIME_RECENT_MONTHS, WINDOW_MONTHS)) if m in s.overtime_by_month]
    if len(recent) < OVERTIME_RECENT_MONTHS or len(prior) < OVERTIME_RECENT_MONTHS:
        return None
    recent_avg, prior_avg = sum(recent) / len(recent), sum(prior) / len(prior)
    return recent_avg >= OVERTIME_RISE_RATIO * prior_avg and recent_avg > 0


def validate(book: WorkbookReader, employees: Sequence[Employee], as_of: date, tiers: Mapping[str, Tier],
             drivers: Mapping[str, list[Driver]], signals: Mapping[str, Signals]) -> dict[str, object]:
    """Compare tiers with exit labels. Labels are read here only, never for scoring."""
    ids = [e.employee_id for e in employees]
    left = {h: voluntary_leavers(book, as_of, h) for h in (HORIZON_PRIMARY_DAYS, HORIZON_SECONDARY_DAYS)}
    primary = left[HORIZON_PRIMARY_DAYS]
    by_tier = {
        f"{h}일": [_rate_row(t.value, (i for i in ids if tiers[i] is t), left[h]) for t in Tier]
        + [_rate_row("전체", ids, left[h])]
        for h in left
    }
    base = share(len(primary & set(ids)), len(ids))
    tier_rates = {row["group"]: row["rate"] for row in by_tier[f"{HORIZON_PRIMARY_DAYS}일"]}
    high_rate = float(tier_rates[Tier.HIGH.value])
    criteria = {
        f"상 퇴사율 ≥ 전체의 {VALID_HIGH_LIFT}배": high_rate >= VALID_HIGH_LIFT * base,
        "퇴사율 상 > 중 > 하": float(tier_rates[Tier.HIGH.value]) > float(tier_rates[Tier.MEDIUM.value]) > float(tier_rates[Tier.LOW.value]),
    }
    baselines = [
        _rate_row("점수표 상", (i for i in ids if tiers[i] is Tier.HIGH), primary),
        _rate_row("지각 5회 이상만", (i for i in ids if Driver.LATE_WARN in drivers[i]), primary),
        _rate_row("연봉 밴드 하단만", (i for i in ids if Driver.COMPA_LOW in drivers[i]), primary),
    ]
    rise = {i: overtime_rise(signals[i], as_of) for i in ids}
    hire = {e.employee_id: e.hire_date for e in employees}
    tenure_groups: dict[str, list[str]] = defaultdict(list)
    for i in ids:
        if hire[i] is not None:
            years = (as_of - hire[i]).days / DAYS_PER_YEAR
            tenure_groups[band_of(years, TENURE_BANDS, TENURE_TOP_BAND)].append(i)
    hypotheses = [
        _rate_row("초과근무 증가 (최근 3개월 ≥ 이전 9개월의 1.2배)", (i for i in ids if rise[i] is True), primary),
        _rate_row("초과근무 증가 없음", (i for i in ids if rise[i] is False), primary),
        *[_rate_row(f"근속 {band}", members, primary) for band, members in tenure_groups.items()],
    ]
    missed = [i for i in ids if tiers[i] is Tier.LOW and i in primary]
    stayed = [i for i in ids if tiers[i] is Tier.HIGH and i not in primary]
    counterexamples = {
        "하_구간_퇴사": {"n": len(missed), "drivers": dict(Counter(d.label for i in missed for d in drivers[i]).most_common())},
        "상_구간_잔류": {"n": len(stayed), "drivers": dict(Counter(d.label for i in stayed for d in drivers[i]).most_common())},
    }
    return {
        "target": f"기준일 후 {HORIZON_PRIMARY_DAYS}일 이내 자발적 퇴사 (보조: {HORIZON_SECONDARY_DAYS}일)",
        "base_rate": round(base, 3),
        "by_tier": by_tier,
        "criteria": criteria,
        "baselines": baselines,
        "hypotheses": hypotheses,
        "counterexamples": counterexamples,
        "caveat": "점수 기준을 같은 표본 데이터를 보고 정했으므로 처음 보는 데이터로 검증한 결과가 아닙니다.",
    }


def fairness_audit(book: WorkbookReader, employees: Sequence[Employee], as_of: date,
                   tiers: Mapping[str, Tier]) -> list[dict[str, object]]:
    """상 share by age band and sex. Read in this pass only; never used for scoring."""
    attrs = {r["employee_id"]: r for r in book.rows(SHEET_PEOPLE, AUDIT_COLUMNS)}
    groups: dict[str, list[str]] = defaultdict(list)
    for e in employees:
        a = attrs.get(e.employee_id)
        if a is None:
            continue
        born = parse_date(a["birth_date"])
        if born is not None:
            groups[f"연령 {band_of((as_of - born).days / DAYS_PER_YEAR, AGE_BANDS, AGE_TOP_BAND)}"].append(e.employee_id)
        if a["sex"]:
            groups[f"성별 {a['sex']}"].append(e.employee_id)
    overall = share(sum(1 for t in tiers.values() if t is Tier.HIGH), len(tiers))
    rows: list[dict[str, object]] = []
    for name in sorted(groups):
        members = groups[name]
        if len(members) < MIN_GROUP_SIZE:
            rows.append({"group": name, "n": SUPPRESSED_LABEL})
            continue
        high = sum(1 for i in members if tiers[i] is Tier.HIGH)
        rows.append({
            "group": name, "n": len(members), "high": high,
            "high_share": round(share(high, len(members)), 3),
            "ratio_to_overall": round(share(high, len(members)) / overall, 2) if overall else None,
        })
    return rows


# --- Report ------------------------------------------------------------------


def previous_summary(out_root: Path, as_of: date) -> dict[str, object] | None:
    """Most recent saved summary with an earlier as-of date, if any."""
    best: tuple[str, dict[str, object]] | None = None
    for path in out_root.glob(f"*/{SUMMARY_FILE}"):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        stamp = str(data.get("as_of", ""))
        if stamp < as_of.isoformat() and (best is None or stamp > best[0]):
            best = (stamp, data)
    return best[1] if best else None


@dataclass(frozen=True, slots=True)
class TeamRow:
    division: str
    team: str
    n: int
    counts: Mapping[Tier, int]
    contracts_ending: int
    tier: Tier | None


def team_rows(employees: Sequence[Employee], tiers: Mapping[str, Tier], ending: set[str]) -> list[TeamRow]:
    members: dict[tuple[str, str], list[Employee]] = defaultdict(list)
    for e in employees:
        members[(e.division, e.team)].append(e)
    company_high = share(sum(1 for t in tiers.values() if t is Tier.HIGH), len(tiers))
    rows: list[TeamRow] = []
    for (division, team), people in sorted(members.items()):
        counts = Counter(tiers[p.employee_id] for p in people)
        rows.append(TeamRow(
            division, team, len(people), {t: counts[t] for t in Tier},
            sum(1 for p in people if p.employee_id in ending),
            team_tier(counts[Tier.HIGH], len(people), company_high),
        ))
    return rows


def three_lines(as_of: date, tier_counts: Mapping[Tier, int], total: int, teams: Sequence[TeamRow],
                high_drivers: Counter[Driver], previous: Mapping[str, object] | None) -> list[str]:
    """The three-line summary, built from the numbers only."""
    high = tier_counts[Tier.HIGH]
    line1 = (
        f"{as_of.isoformat()} 기준 {total}명 중 상 {high}명({share(high, total):.0%}), "
        f"중 {tier_counts[Tier.MEDIUM]}명, 하 {tier_counts[Tier.LOW]}명입니다."
    )
    if previous is not None:
        prev_tiers = previous.get("tiers", {})
        prev_high = int(prev_tiers.get(Tier.HIGH.value, 0)) if isinstance(prev_tiers, dict) else 0
        line1 += f" 지난 분석({previous.get('as_of')}) 대비 상 {high - prev_high:+d}명입니다."
    else:
        line1 += " 이번 달이 비교 기준이 되는 첫 분석입니다."
    shown = [t for t in teams if t.tier is not None]
    flagged = sorted((t for t in shown if t.tier is Tier.HIGH), key=lambda t: -share(t.counts[Tier.HIGH], t.n))
    if flagged:
        names = ", ".join(f"{t.team}({t.counts[Tier.HIGH]}/{t.n}명)" for t in flagged[:3])
        line2 = f"상 비율이 회사 평균의 {TEAM_HIGH_RATIO}배 이상인 팀은 {names}입니다."
    elif shown:
        top = max(shown, key=lambda t: share(t.counts[Tier.HIGH], t.n))
        line2 = f"회사 평균의 {TEAM_HIGH_RATIO}배를 넘는 팀은 없고, 상 비율이 가장 높은 팀은 {top.team}({top.counts[Tier.HIGH]}/{top.n}명)입니다."
    else:
        line2 = f"모든 팀이 {MIN_GROUP_SIZE}명 미만이라 팀별 비교를 하지 않았습니다."
    top_drivers = high_drivers.most_common(2)
    if top_drivers:
        listed = ", ".join(f"{d.label}({c}명)" for d, c in top_drivers)
        line3 = f"상 구간에서 많은 요인은 {listed}입니다. 먼저 권하는 조치는 '{top_drivers[0][0].action}'입니다."
    else:
        line3 = "상 구간에 해당하는 사람이 없습니다."
    return [line1, line2, line3]


def _label_team(e: Employee, team_sizes: Mapping[tuple[str, str], int], division_sizes: Mapping[str, int]) -> tuple[str, str]:
    """Division and team as shown in the individual table; small groups are masked."""
    division = e.division if division_sizes[e.division] >= MIN_GROUP_SIZE else SUPPRESSED_LABEL
    team = e.team if team_sizes[(e.division, e.team)] >= MIN_GROUP_SIZE else f"({SUPPRESSED_LABEL} 팀)"
    return division, team


def _cutoff_text(score: int | None) -> str:
    return "해당 없음" if score is None else f"{score}점 이상"


def build_sheets(summary: Mapping[str, object], lines: Sequence[str], employees: Sequence[Employee],
                 tiers: Mapping[str, Tier], scores: Mapping[str, int], drivers: Mapping[str, list[Driver]],
                 teams: Sequence[TeamRow], ending: set[str], calibration: Calibration,
                 quality: QualityLog) -> dict[str, list[list[Cell]]]:
    total = len(employees)
    tier_counts = Counter(tiers.values())
    summary_sheet: list[list[Cell]] = [["3줄 요약"], *[[line] for line in lines], [],
                                       ["구간", "인원", "비율"]]
    summary_sheet += [[t.value, tier_counts[t], pct(share(tier_counts[t], total))] for t in Tier]
    summary_sheet += [
        [],
        ["기준일", summary["as_of"]],
        ["대상 인원", total],
        ["점수표 버전", SCORECARD_VERSION],
        ["구간 경계", f"상 {_cutoff_text(calibration.high_min_score)}, 중 {_cutoff_text(calibration.medium_min_score)} (만점 {MAX_SCORE}점)"],
        ["경계를 정한 기준일", calibration.calibrated_as_of],
        [f"계약 만료 예정 ({CONTRACT_NOTICE_DAYS}일 이내)", len(ending)],
        ["주의", "구간은 면담 대상을 고르는 순위이며 퇴사 확률이 아닙니다."],
    ]

    team_sheet: list[list[Cell]] = [["본부", "팀", "인원", "상", "중", "하", "상 비율", "팀 구간", f"계약 만료 {CONTRACT_NOTICE_DAYS}일 이내"]]
    for t in teams:
        if t.tier is None:
            team_sheet.append([t.division, t.team, SUPPRESSED_LABEL, None, None, None, None, "가림", None])
        else:
            team_sheet.append([t.division, t.team, t.n, *[t.counts[x] for x in Tier],
                               pct(share(t.counts[Tier.HIGH], t.n)), t.tier.value, t.contracts_ending])

    team_sizes = Counter((e.division, e.team) for e in employees)
    division_sizes = Counter(e.division for e in employees)
    tier_order = {t: i for i, t in enumerate(Tier)}
    people = sorted(
        employees,
        key=lambda e: (tier_order[tiers[e.employee_id]], -scores[e.employee_id], *_label_team(e, team_sizes, division_sizes), e.job_family),
    )
    individual: list[list[Cell]] = [["번호", "본부", "팀", "직군", "고용형태", "구간", "점수", "위험 판단 근거", f"계약 만료 {CONTRACT_NOTICE_DAYS}일 이내"]]
    for n, e in enumerate(people, start=1):
        division, team = _label_team(e, team_sizes, division_sizes)
        individual.append([
            f"R{n:04d}", division, team, e.job_family, e.employment_type, tiers[e.employee_id].value,
            scores[e.employee_id], "; ".join(d.label for d in drivers[e.employee_id]),
            "예" if e.employee_id in ending else "",
        ])

    driver_sheet: list[list[Cell]] = [["요인", *[f"{t.value} 인원" for t in Tier], "먼저 할 조치"]]
    for d in Driver:
        driver_sheet.append([d.label, *[sum(1 for i, t in tiers.items() if t is x and d in drivers[i]) for x in Tier], d.action])

    rules_sheet: list[list[Cell]] = [["코드", "요인", "점수", "기준"]]
    rules_sheet += [[d.code, d.label, d.points, d.condition] for d in Driver]
    rules_sheet += [
        [],
        ["구간", f"첫 분석에서 상 약 {HIGH_SHARE:.0%}, 상+중 약 {HIGH_PLUS_MEDIUM_SHARE:.0%}가 되도록 점수 경계를 정하고 이후 고정. 경계 점수가 같으면 위 구간"],
        ["팀 구간", f"팀의 상 비율이 회사의 {TEAM_HIGH_RATIO}배 이상이고 상이 {TEAM_HIGH_MIN_PEOPLE}명 이상이면 상, {TEAM_LOW_RATIO}배 이하면 하, 그 밖은 중"],
        ["작은 집단", f"{MIN_GROUP_SIZE}명 미만 팀과 본부는 숫자를 가림"],
        ["기준일", "기준일 이후 기록은 쓰지 않음"],
        ["쓰지 않는 정보", "이름, 사번, 성별, 나이, 국적, 결혼 여부, 거주지, 설문 응답, 퇴사 기록"],
    ]

    validation_sheet: list[list[Cell]] = []
    validation = summary.get("validation")
    if isinstance(validation, dict):
        validation_sheet += [["검증 대상", validation["target"]], ["전체 퇴사율", pct(float(validation["base_rate"]))], [], ["기간", "구간", "인원", "퇴사", "퇴사율"]]
        for horizon, rows in validation["by_tier"].items():
            validation_sheet += [[horizon, r["group"], r["n"], r["exits"], pct(float(r["rate"]))] for r in rows]
        validation_sheet += [[], ["완료 기준", "통과"]] + [[k, "예" if v else "아니오"] for k, v in validation["criteria"].items()]
        validation_sheet += [[], ["비교 기준", "인원", "퇴사", "퇴사율"]]
        validation_sheet += [[r["group"], r["n"], r["exits"], pct(float(r["rate"]))] for r in validation["baselines"]]
        validation_sheet += [[], ["가설", "인원", "퇴사", "퇴사율"]]
        validation_sheet += [[r["group"], r["n"], r["exits"], pct(float(r["rate"]))] for r in validation["hypotheses"]]
        validation_sheet += [[], ["반례", "인원", "요인"]]
        validation_sheet += [[k, v["n"], ", ".join(f"{d} {c}" for d, c in v["drivers"].items())] for k, v in validation["counterexamples"].items()]
        validation_sheet += [[], ["주의", validation["caveat"]]]
    else:
        validation_sheet.append(["퇴사 기록 시트가 없어 검증하지 않았습니다."])
    fairness = summary.get("fairness_audit")
    if isinstance(fairness, list) and fairness:
        validation_sheet += [[], ["공정성 점검 (점수에는 쓰지 않음)", "인원", "상", "상 비율", "전체 대비"]]
        validation_sheet += [[r["group"], r["n"], r.get("high"), pct(float(r["high_share"])) if "high_share" in r else None, r.get("ratio_to_overall")] for r in fairness]

    quality_sheet: list[list[Cell]] = [["점검 항목", "건수"]]
    quality_sheet += [[k, v] for k, v in sorted(quality.counts.items())]
    quality_sheet += [[], ["메모"]] + [[note] for note in quality.notes]

    return {
        "요약": summary_sheet, "조직별": team_sheet, "개인별": individual, "위험요인": driver_sheet,
        "판단기준": rules_sheet, "검증": validation_sheet, "데이터점검": quality_sheet,
    }


def run(workbook_path: Path, out_root: Path, recalibrate: bool = False) -> dict[str, object]:
    """Analyse the workbook, write the report and summary, and return the summary.

    Raises:
        WorkbookError: the workbook does not match the expected layout.
    """
    quality = QualityLog()
    with WorkbookReader(workbook_path) as book:
        employees, as_of = load_employees(book, quality)
        signals = build_signals(book, employees, as_of, quality)
        drivers = {i: evaluate(s) for i, s in signals.items()}
        scores = {i: sum(d.points for d in fired) for i, fired in drivers.items()}
        calibration, calibrated_now = load_or_calibrate(out_root / CALIBRATION_FILE, scores, as_of, recalibrate, quality)
        tiers = {i: tier_of(s, calibration) for i, s in scores.items()}
        validation = validate(book, employees, as_of, tiers, drivers, signals) if book.has_sheet(SHEET_LABELS) else None
        fairness = fairness_audit(book, employees, as_of, tiers) if book.has_sheet(SHEET_PEOPLE) else []

    ending = {
        e.employee_id for e in employees
        if CONTRACT_TYPE_MARKER in e.employment_type and e.contract_end is not None
        and as_of < e.contract_end <= as_of + timedelta(days=CONTRACT_NOTICE_DAYS)
    }
    teams = team_rows(employees, tiers, ending)
    tier_counts = Counter(tiers.values())
    previous = previous_summary(out_root, as_of)
    high_drivers = Counter(d for i, t in tiers.items() if t is Tier.HIGH for d in drivers[i])
    lines = three_lines(as_of, tier_counts, len(employees), teams, high_drivers, previous)

    run_dir = out_root / as_of.isoformat()
    run_dir.mkdir(parents=True, exist_ok=True)
    summary: dict[str, object] = {
        "as_of": as_of.isoformat(),
        "employees": len(employees),
        "three_line_summary": lines,
        "tiers": {t.value: tier_counts[t] for t in Tier},
        "calibration": {**asdict(calibration), "created_in_this_run": calibrated_now, "max_score": MAX_SCORE},
        "previous": None if previous is None else {
            "as_of": previous.get("as_of"), "tiers": previous.get("tiers"),
            "same_calibration": previous.get("calibration", {}).get("calibrated_as_of") == calibration.calibrated_as_of
            if isinstance(previous.get("calibration"), dict) else False,
        },
        "teams": [
            {"division": t.division, "team": t.team, "n": t.n, **{x.value: t.counts[x] for x in Tier},
             "team_tier": t.tier.value, "contracts_ending": t.contracts_ending}
            if t.tier is not None else {"division": t.division, "team": t.team, "n": SUPPRESSED_LABEL}
            for t in teams
        ],
        "drivers_by_tier": {t.value: dict(Counter(d.label for i, x in tiers.items() if x is t for d in drivers[i]).most_common()) for t in Tier},
        "driver_actions": {d.label: d.action for d in Driver},
        "contracts_ending_within_days": {"days": CONTRACT_NOTICE_DAYS, "count": len(ending)},
        "validation": validation,
        "fairness_audit": fairness,
        "data_quality": {"counts": dict(sorted(quality.counts.items())), "notes": quality.notes},
        "files": {"report": str(run_dir / REPORT_FILE), "summary": str(run_dir / SUMMARY_FILE)},
    }
    sheets = build_sheets(summary, lines, employees, tiers, scores, drivers, teams, ending, calibration, quality)
    write_workbook(run_dir / REPORT_FILE, sheets)
    (run_dir / SUMMARY_FILE).write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Monthly turnover-risk report (상/중/하) from an HR workbook.")
    parser.add_argument("workbook", type=Path, help="path to the HR .xlsx workbook")
    parser.add_argument("--out-root", type=Path, default=DEFAULT_OUT_ROOT,
                        help=f"folder for monthly results and the calibration file (default: {DEFAULT_OUT_ROOT})")
    parser.add_argument("--recalibrate", action="store_true",
                        help="set new score cut-offs from this workbook instead of reusing the saved ones")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    try:
        summary = run(args.workbook, args.out_root, args.recalibrate)
    except WorkbookError as err:
        logger.error("input error: %s", err)
        return EXIT_INPUT_ERROR
    json.dump(summary, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
