"""The six indicators of analyze-hr-attrition-risk, computed from the HR workbook.

The definitions copy the indicator table of the analysis SKILL.md (0.4.0). When
either changes, change the other, PLAN.md and the check eval (D-13).
"""

import datetime as dt
import re
from collections import defaultdict
from dataclasses import dataclass, field
from statistics import mean
from typing import Final

from errors import CheckFailed, InputRejected
from inputs import HrWorkbook, Result, to_date

__all__ = [
    "INDICATORS",
    "POINTS",
    "Computation",
    "Person",
    "compare_with_result",
    "compute",
    "grade_of",
]

# Names as in the analysis SKILL.md table; the result's 근거 uses these names.
RATING_DOWN: Final = "평가 하락"
LOW_RAISE: Final = "낮은 인상률"
LOW_PAY: Final = "밴드 하단 급여"
OVERTIME_UP: Final = "초과근무 증가"
NO_TRAINING: Final = "교육 미이수"
TALENT_UNDERPAID: Final = "인재 저보상"
INDICATORS: Final = (RATING_DOWN, LOW_RAISE, LOW_PAY, OVERTIME_UP, NO_TRAINING, TALENT_UNDERPAID)
# An indicator that alone doubles the leaver rate on the fixture is worth 2 points (D-19).
POINTS: Final = {RATING_DOWN: 2, LOW_RAISE: 2, LOW_PAY: 1, OVERTIME_UP: 1, NO_TRAINING: 1, TALENT_UNDERPAID: 1}

LOW_RAISE_PCT: Final = 2.0
LOW_PAY_RATIO: Final = 0.95
OVERTIME_UP_HOURS: Final = 1.5
TRAINING_DAYS: Final = 365
NOT_TARGET_DAYS: Final = 180
RECENT_MONTHS: Final = 3
PRIOR_MONTHS: Final = 6
HIGH_FROM: Final = 4
MID_FROM: Final = 2
RATING_ORDER: Final = {"S": 5, "A": 4, "B": 3, "C": 2, "D": 1}
TALENT_RATINGS: Final = ("S", "A")
ON_LEAVE: Final = "휴직"


@dataclass(slots=True)
class Person:
    """One scored person: the values behind each indicator, the points and the reasons."""

    employee_id: str
    name: str
    division: str
    team: str
    monthly: dict[str, float] = field(default_factory=dict)  # YYYY-MM -> overtime, window months only
    ot_recent: float | None = None
    ot_prior: float | None = None
    rating_latest: str | None = None
    rating_prev: str | None = None
    raise_latest: float | None = None
    pay_ratio: float | None = None  # base pay / band midpoint, latest record
    trainings: int = 0  # completed in the 12 months up to the reference date
    hits: tuple[str, ...] = ()
    missing: dict[str, str] = field(default_factory=dict)  # indicator -> why it could not be judged

    @property
    def ot_diff(self) -> float | None:
        if self.ot_recent is None or self.ot_prior is None:
            return None
        return self.ot_recent - self.ot_prior

    @property
    def score(self) -> int:
        return sum(POINTS[h] for h in self.hits)

    @property
    def grade(self) -> str:
        return grade_of(self.score)


@dataclass(slots=True)
class Computation:
    """Everything computed from the HR workbook for one reference date."""

    reference_date: dt.date
    months: list[str]  # the 9-month window, oldest first; the last 3 are the recent window
    people: dict[str, Person]  # scored people by employee number
    not_scored: int
    dropped_attendance_rows: int
    dropped_review_rows: int


def grade_of(score: int) -> str:
    """4 points or more 상, 2 or 3 points 중, 1 point or less 하."""
    return "상" if score >= HIGH_FROM else ("중" if score >= MID_FROM else "하")


def _shift_month(month: str, delta: int) -> str:
    year, mon = int(month[:4]), int(month[5:7])
    total = year * 12 + (mon - 1) + delta
    return f"{total // 12:04d}-{total % 12 + 1:02d}"


def _month_key(value: str | None) -> str | None:
    """pay_month as YYYY-MM, from '2026-04', '202604', an ISO date or an Excel serial number."""
    text = (value or "").strip()
    if re.fullmatch(r"\d{4}-\d{2}(-\d{2})?", text):
        return text[:7]
    if re.fullmatch(r"\d{6}", text):
        return f"{text[:4]}-{text[4:]}"
    date = to_date(text)
    return f"{date:%Y-%m}" if date else None


def _number(value: str | None) -> float | None:
    try:
        return float(value) if value not in (None, "") else None
    except ValueError:
        return None


def reference_date_of(hr: HrWorkbook) -> dt.date:
    """The one as_of date of v_employees_current. Raises InputRejected if there is none or several."""
    dates = {to_date(e["as_of"]) for e in hr.employees}
    if len(dates) != 1 or None in dates:
        raise InputRejected("원본 인사 엑셀의 v_employees_current.as_of가 한 날짜가 아닙니다.")
    return dates.pop()


def compute(hr: HrWorkbook) -> Computation:
    """Score every person of the HR workbook the way the analysis skill does."""
    as_of = reference_date_of(hr)
    base_month = f"{as_of:%Y-%m}"
    months = [_shift_month(base_month, -k) for k in range(RECENT_MONTHS + PRIOR_MONTHS - 1, -1, -1)]
    recent, prior = set(months[-RECENT_MONTHS:]), set(months[:PRIOR_MONTHS])

    # Records after the reference date are dropped.
    overtime: dict[str, dict[str, float]] = defaultdict(dict)
    dropped_attendance = 0
    for row in hr.attendance:
        month = _month_key(row["pay_month"])
        if month is None or month > base_month:
            dropped_attendance += 1
            continue
        if month in recent or month in prior:
            hours = _number(row["overtime_hours"])
            if hours is not None:
                overtime[row["employee_id"] or ""][month] = hours

    ratings: dict[str, list[tuple[str, str]]] = defaultdict(list)
    dropped_reviews = 0
    for row in hr.reviews:
        finalized = to_date(row["finalized_at"])
        if finalized is None or finalized > as_of:
            dropped_reviews += 1
            continue
        if (row["final_rating"] or "") in RATING_ORDER:
            ratings[row["employee_id"] or ""].append((row["cycle_id"] or "", row["final_rating"] or ""))

    raises: dict[str, list[tuple[dt.date, float]]] = defaultdict(list)
    pay: dict[str, list[tuple[dt.date, float]]] = defaultdict(list)
    for row in hr.compensation:
        effective = to_date(row["effective_from"])
        if effective is None or effective > as_of:
            continue
        eid = row["employee_id"] or ""
        pct = _number(row["change_pct"])
        if pct is not None:
            raises[eid].append((effective, pct))
        base, low, high = (_number(row[k]) for k in ("base_annual_krw10k", "band_min_krw10k", "band_max_krw10k"))
        if base is not None and low is not None and high is not None and low + high > 0:
            pay[eid].append((effective, base / ((low + high) / 2)))

    trained: dict[str, int] = defaultdict(int)
    since = as_of - dt.timedelta(days=TRAINING_DAYS)
    for row in hr.training:
        done = to_date(row["completed_at"])
        if done is not None and since < done <= as_of:
            trained[row["employee_id"] or ""] += 1

    horizon = as_of + dt.timedelta(days=NOT_TARGET_DAYS)
    people: dict[str, Person] = {}
    not_scored = 0
    for emp in hr.employees:
        contract_end = to_date(emp["contract_end_date"])
        if emp["employment_status"] == ON_LEAVE or (contract_end is not None and as_of < contract_end <= horizon):
            not_scored += 1
            continue
        eid = emp["employee_id"] or ""
        person = Person(eid, emp["name"] or "", emp["division_name"] or "", emp["org_unit_name"] or "")
        hits: list[str] = []

        cycles = sorted(ratings.get(eid, []))
        if cycles:
            person.rating_latest = cycles[-1][1]
        if len(cycles) >= 2:
            person.rating_prev = cycles[-2][1]
            if RATING_ORDER[person.rating_latest] < RATING_ORDER[person.rating_prev]:
                hits.append(RATING_DOWN)
        else:
            person.missing[RATING_DOWN] = "평가 기록 없음" if not cycles else "평가가 한 번뿐"

        low_raise = False
        if raises.get(eid):
            person.raise_latest = max(raises[eid])[1]
            low_raise = person.raise_latest <= LOW_RAISE_PCT
            if low_raise:
                hits.append(LOW_RAISE)
        else:
            person.missing[LOW_RAISE] = "인상률 기록 없음"

        low_pay = False
        if pay.get(eid):
            person.pay_ratio = max(pay[eid])[1]
            low_pay = person.pay_ratio < LOW_PAY_RATIO
            if low_pay:
                hits.append(LOW_PAY)
        else:
            person.missing[LOW_PAY] = "급여 밴드 기록 없음"

        person.monthly = dict(sorted(overtime.get(eid, {}).items()))
        rec = [v for m, v in person.monthly.items() if m in recent]
        pri = [v for m, v in person.monthly.items() if m in prior]
        person.ot_recent = mean(rec) if rec else None
        person.ot_prior = mean(pri) if pri else None
        if person.ot_diff is None:
            person.missing[OVERTIME_UP] = "최근 3개월 기록 없음" if not rec else "직전 6개월 기록 없음"
        elif person.ot_diff >= OVERTIME_UP_HOURS:
            hits.append(OVERTIME_UP)

        person.trainings = trained.get(eid, 0)
        if person.trainings == 0:
            hits.append(NO_TRAINING)

        if person.rating_latest in TALENT_RATINGS and (low_raise or low_pay):
            hits.append(TALENT_UNDERPAID)

        person.hits = tuple(hits)
        people[eid] = person

    return Computation(as_of, months, people, not_scored, dropped_attendance, dropped_reviews)


def compare_with_result(result: Result, id_map: dict[str, str], comp: Computation) -> int:
    """Check that the result workbook is what the indicators give (D-13). Returns the people checked.

    Raises:
        InputRejected: id_map.csv does not belong to this result or this HR workbook.
        CheckFailed: a score, grade, reason, team or the 대상 아님 count differs.
            The message gives counts per kind, never who.
    """
    pids = {row.pid for row in result.rows}
    if pids != set(id_map):
        raise InputRejected(
            "가명 대응표의 가명ID가 결과 엑셀의 '직원' 시트와 맞지 않습니다. 같은 분석 실행의 id_map.csv인지 확인하세요."
        )
    differences: dict[str, int] = defaultdict(int)
    for row in result.rows:
        person = comp.people.get(id_map[row.pid])
        if person is None:
            differences["결과에는 있지만 스크립트가 대상 아님으로 보거나 원본에 없는 사람"] += 1
            continue
        if row.score != person.score:
            differences["점수가 다른 사람"] += 1
        if row.grade != person.grade:
            differences["등급이 다른 사람"] += 1
        if set(row.reasons) != set(person.hits):
            differences["근거가 다른 사람"] += 1
        if (row.division, row.team) != (person.division, person.team):
            differences["본부나 팀이 다른 사람"] += 1
    unscored = len(set(comp.people) - set(id_map.values()))
    if unscored:
        differences["스크립트는 채점했지만 결과에 없는 사람"] += unscored
    stated = result.summary_int("대상 아님")
    if stated is not None and stated != comp.not_scored:
        differences[f"대상 아님 인원(요약 {stated}명, 원본으로 다시 센 값 {comp.not_scored}명)"] += 1
    if differences:
        detail = ", ".join(f"{kind} {n}" for kind, n in differences.items())
        raise CheckFailed(
            "결과 엑셀이 원본 인사 엑셀로 다시 계산한 값과 다릅니다: " + detail
            + ". 대시보드를 만들지 않았습니다. 분석을 다시 실행하거나, 같은 달의 원본인지 확인하세요."
        )
    return len(result.rows)
