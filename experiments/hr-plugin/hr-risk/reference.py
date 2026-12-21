"""Compute the answer key for the hr-risk consistency experiment.

The hr-risk skill computes these values with the model. This module computes the
same values with code, once, so that every model run can be checked against a
known answer. It is never shipped inside the plugin.

Every definition below is the specification the skill text must state in the
same words. When this module and SKILL.md disagree, one of them is wrong.

Definitions (기준일 = the single `as_of` value of v_employees_current):
- Only rows dated on or before 기준일 are used. 퇴사라벨 is never read.
- 순번ID: employees sorted by employee_id ascending, numbered E001, E002, ...
- 평가 하락: the two most recent review cycles finalized on or before 기준일,
  rating points S=5 A=4 B=3 C=2 D=1, raw = max(0, previous - latest).
  Fewer than two cycles: 판단 불가.
- 자기평가 괴리: latest cycle, raw = max(0, self_score - latest rating points).
  No cycle: 판단 불가.
- 교육 부족: hours of trainings completed in the 365 days up to 기준일,
  raw = max(0, company median - own hours).
- Company median: the middle value, or the mean of the two middle values.
- 승진 정체: years from the last 승진 action (or hire_date if none) to 기준일,
  days / 365.25, raw = max(0, own years - company median).
- 결근: sum of absent_days over 12 pay months. The last one is 기준일's month
  when 기준일 is the last day of that month, otherwise the month before.
  No attendance row in that window: 판단 불가.
- Axis score = 100 * min(1, raw / cap). Caps: 평가 하락 2, 자기평가 괴리 2,
  결근 3, others the nearest-rank p95 of the raw values that are not 판단 불가.
- Nearest-rank percentile p of n sorted values: the value at 1-based position
  ceil(p * n).
- Composite = mean of the available axis scores. Fewer than 3 axes: 판단 불가.
- Grade: judged employees sorted by (composite desc, 순번ID asc). The first
  round_half_up(0.1 * n) are 상, up to round_half_up(0.4 * n) are 중, rest 하.
- 성과 3구간 from the latest rating: S/A 고, B 중, C/D 저, no rating 없음.
- 근속 사분위 from tenure_years with nearest-rank cuts at 0.25, 0.5, 0.75:
  Q1 if <= cut1, Q2 if <= cut2, Q3 if <= cut3, otherwise Q4.
- 휴직 여부: 예 when employment_status is 휴직, 아니오 when it is 재직. Never scored.
- 근태 개월 수: pay months in the 결근 window that hold an absent_days value.
- Organization: members of org_unit_name. Score = mean composite of judged
  members. 상 비율 = 상 members / judged members. Orgs under 10 members are flagged 소규모. Orgs sorted by
  (member count desc, name asc). Organizations get no grade.
- 비교 집단: the employee's grade_title (직급 only).
- 판단 근거: axes scoring above 0, by score desc then axis order, at most 2,
  written `축 원값단위(점수)` with one decimal each. None: 해당 신호 없음.
- 조치 주요 축: among 상 employees, count how often each axis appears in
  판단 근거; the top two by count desc, then axis order.
- 주요 축 (organization): axes whose org mean is above the company mean, by
  difference desc then axis order, at most 2. None: 해당 없음.
- Survey: the latest survey closed on or before 기준일. likert5 becomes
  (v - 1) / 4 * 100, nps0_10 becomes v / 10 * 100. Per org and dimension, the
  mean over answers of respondents (status 응답). 응답률 = 응답 / (응답 + 미응답).
  Orgs with fewer than 5 respondents show 표시 안 함 instead of the means.
  Survey values never enter any score.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import json
import math
import statistics
import sys
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
XLSX_READER_DIR = REPO_ROOT / "plugins" / "hr-plugin" / "make_dashboard" / "scripts"
DEFAULT_OUT = REPO_ROOT.parent / ".workspace" / "hr-plugin" / "hr-risk" / "reference"
# reference.json records the hash of the reference.py that wrote it, so a key
# built by an older version of this file can be told apart and rebuilt.
GENERATOR_KEY = "생성기_해시"

EXCEL_EPOCH = dt.date(1899, 12, 30)
DAYS_PER_YEAR = 365.25
TRAINING_WINDOW_DAYS = 365
ABSENCE_WINDOW_MONTHS = 12

RATING_POINTS: Mapping[str, int] = {"S": 5, "A": 4, "B": 3, "C": 2, "D": 1}
PERFORMANCE_BAND: Mapping[str, str] = {"S": "고", "A": "고", "B": "중", "C": "저", "D": "저"}
NO_RATING_BAND = "없음"
PROMOTION_ACTION = "승진"
LEAVE_LABEL: Mapping[str, str] = {"재직": "아니오", "휴직": "예"}

AXIS_RATING_DROP = "평가 하락"
AXIS_SELF_GAP = "자기평가 괴리"
AXIS_TRAINING = "교육 부족"
AXIS_PROMOTION = "승진 정체"
AXIS_ABSENCE = "결근"
AXES: tuple[str, ...] = (AXIS_RATING_DROP, AXIS_SELF_GAP, AXIS_TRAINING, AXIS_PROMOTION, AXIS_ABSENCE)
FIXED_CAPS: Mapping[str, float] = {AXIS_RATING_DROP: 2.0, AXIS_SELF_GAP: 2.0, AXIS_ABSENCE: 3.0}
CAP_PERCENTILE = 0.95
MIN_AXES = 3
MAX_SCORE = 100.0

HIGH_SHARE = 0.1
HIGH_OR_MID_SHARE = 0.4
GRADE_HIGH, GRADE_MID, GRADE_LOW = "상", "중", "하"
SMALL_ORG_SIZE = 10
TENURE_CUTS: tuple[float, ...] = (0.25, 0.5, 0.75)
SEQ_PREFIX = "E"
SEQ_WIDTH = 3

AXIS_UNITS: Mapping[str, str] = {
    AXIS_RATING_DROP: "단계", AXIS_SELF_GAP: "점", AXIS_TRAINING: "시간", AXIS_PROMOTION: "년", AXIS_ABSENCE: "일",
}
MAX_EVIDENCE = 2
NO_EVIDENCE = "해당 신호 없음"
NO_TOP_AXES = "해당 없음"
MIN_SURVEY_RESPONDENTS = 5
SURVEY_HIDDEN = "표시 안 함"
SURVEY_RESPONDED = "응답"
LIKERT5_MIN, LIKERT5_SPAN = 1.0, 4.0
NPS_MAX = 10.0

Row = Mapping[str, str | None]


@dataclass(frozen=True, slots=True)
class Employee:
    """One employee's reference values, keyed by 순번ID only."""

    seq_id: str
    org: str
    raw: dict[str, float | None]
    scores: dict[str, float | None]
    composite: float | None
    grade: str | None
    performance_band: str
    tenure_quartile: str
    peer_group: str
    evidence: str
    division: str = ""
    on_leave: str = ""
    attendance_months: int = 0


@dataclass(frozen=True, slots=True)
class Organization:
    """One organization's reference values."""

    name: str
    members: int
    judged: int
    score: float | None
    high_count: int
    high_ratio: float | None
    small: bool
    axis_means: dict[str, float | None] = field(default_factory=dict)
    top_axes: str = NO_TOP_AXES
    survey: dict[str, object] = field(default_factory=dict)


def round_half_up(value: float) -> int:
    """Round to the nearest integer, halves away from zero (unlike built-in round)."""
    return math.floor(value + 0.5)


def nearest_rank(values: Sequence[float], p: float) -> float:
    """Return the nearest-rank percentile: 1-based position ceil(p * n) of the sorted values."""
    if not values:
        raise ValueError("nearest_rank needs at least one value")
    ordered = sorted(values)
    position = max(1, math.ceil(p * len(ordered)))
    return ordered[position - 1]


def axis_score(raw: float, cap: float) -> float:
    """Scale a raw axis value to 0..100 against its cap."""
    if cap <= 0:
        return 0.0
    return MAX_SCORE * min(1.0, raw / cap)


def to_date(value: str | None) -> dt.date | None:
    """Parse an Excel serial number, YYYY-MM or ISO date string."""
    if value is None or str(value).strip() == "":
        return None
    text = str(value).strip()
    try:
        return EXCEL_EPOCH + dt.timedelta(days=int(float(text)))
    except ValueError:
        pass
    if len(text) == len("YYYY-MM"):
        return dt.date(int(text[:4]), int(text[5:7]), 1)
    return dt.date.fromisoformat(text[:10])


def to_float(value: str | None) -> float | None:
    """Parse a number, or None for an empty cell."""
    if value is None or str(value).strip() == "":
        return None
    return float(value)


def month_index(day: dt.date) -> int:
    """Count months from year 0 so month windows can be compared as integers."""
    return day.year * 12 + day.month - 1


def reference_date(employees: Sequence[Row]) -> dt.date:
    """Return the single as_of date of the employee sheet."""
    dates = {to_date(r["as_of"]) for r in employees}
    valid = {d for d in dates if d is not None}
    if len(dates) != 1 or len(valid) != 1:
        raise ValueError(f"expected one as_of date, found {len(dates)}")
    return valid.pop()


def assign_seq_ids(employee_ids: Sequence[str]) -> dict[str, str]:
    """Number employees E001.. in ascending employee_id order."""
    return {eid: f"{SEQ_PREFIX}{i:0{SEQ_WIDTH}d}" for i, eid in enumerate(sorted(employee_ids), start=1)}


def rating_raws(reviews: Sequence[Row], cutoff: dt.date) -> tuple[dict[str, float | None], dict[str, float | None], dict[str, str]]:
    """Return 평가 하락 raw, 자기평가 괴리 raw and the latest rating letter per employee."""
    by_emp: dict[str, list[tuple[dt.date, Row]]] = defaultdict(list)
    for r in reviews:
        finalized = to_date(r["finalized_at"])
        if finalized is not None and finalized <= cutoff and r["final_rating"] in RATING_POINTS:
            by_emp[str(r["employee_id"])].append((finalized, r))
    drop: dict[str, float | None] = {}
    gap: dict[str, float | None] = {}
    latest_letter: dict[str, str] = {}
    for eid, items in by_emp.items():
        items.sort(key=lambda item: (item[0], str(item[1]["cycle_id"])))
        latest = items[-1][1]
        latest_points = RATING_POINTS[str(latest["final_rating"])]
        latest_letter[eid] = str(latest["final_rating"])
        self_score = to_float(latest["self_score"])
        gap[eid] = None if self_score is None else max(0.0, self_score - latest_points)
        if len(items) >= 2:
            previous_points = RATING_POINTS[str(items[-2][1]["final_rating"])]
            drop[eid] = float(max(0, previous_points - latest_points))
    return drop, gap, latest_letter


def training_hours(enrollments: Sequence[Row], cutoff: dt.date) -> dict[str, float]:
    """Sum hours of trainings completed in the 365 days up to the cutoff."""
    start = cutoff - dt.timedelta(days=TRAINING_WINDOW_DAYS)
    hours: dict[str, float] = defaultdict(float)
    for r in enrollments:
        done = to_date(r["completed_at"])
        if done is not None and start < done <= cutoff:
            hours[str(r["employee_id"])] += to_float(r["hours"]) or 0.0
    return hours


def years_since_promotion(actions: Sequence[Row], employees: Sequence[Row], cutoff: dt.date) -> dict[str, float]:
    """Years from the last 승진 (or hire_date) to the cutoff."""
    last: dict[str, dt.date] = {}
    for r in actions:
        when = to_date(r["effective_date"])
        if r["action_type"] == PROMOTION_ACTION and when is not None and when <= cutoff:
            eid = str(r["employee_id"])
            last[eid] = max(when, last.get(eid, when))
    result: dict[str, float] = {}
    for r in employees:
        eid = str(r["employee_id"])
        since = last.get(eid) or to_date(r["hire_date"])
        if since is None:
            raise ValueError("employee without hire_date")
        result[eid] = (cutoff - since).days / DAYS_PER_YEAR
    return result


def absence_window(cutoff: dt.date) -> range:
    """Return the month indexes of the last 12 pay months that ended on or before the cutoff."""
    month_ends = (cutoff + dt.timedelta(days=1)).day == 1
    last_month = month_index(cutoff) if month_ends else month_index(cutoff) - 1
    return range(last_month - ABSENCE_WINDOW_MONTHS + 1, last_month + 1)


def absence_days(attendance: Sequence[Row], cutoff: dt.date) -> dict[str, float]:
    """Sum absent_days over the absence window."""
    window = absence_window(cutoff)
    totals: dict[str, float] = {}
    for r in attendance:
        month = to_date(r["pay_month"])
        if month is not None and month_index(month) in window:
            eid = str(r["employee_id"])
            totals[eid] = totals.get(eid, 0.0) + (to_float(r["absent_days"]) or 0.0)
    return totals


def attendance_months(attendance: Sequence[Row], cutoff: dt.date) -> dict[str, int]:
    """Count the pay months in the absence window that hold an absent_days value."""
    window = absence_window(cutoff)
    months: dict[str, set[int]] = defaultdict(set)
    for r in attendance:
        month = to_date(r["pay_month"])
        if month is not None and month_index(month) in window and to_float(r["absent_days"]) is not None:
            months[str(r["employee_id"])].add(month_index(month))
    return {eid: len(found) for eid, found in months.items()}


def gap_from_median(values: Mapping[str, float], ids: Sequence[str], higher_is_risk: bool) -> tuple[dict[str, float], float]:
    """Return max(0, distance from the company median) in the risky direction, and the median."""
    median = statistics.median(values.get(e, 0.0) for e in ids)
    sign = 1.0 if higher_is_risk else -1.0
    return {e: max(0.0, sign * (values.get(e, 0.0) - median)) for e in ids}, median


def tenure_quartile(tenure: float, cuts: Sequence[float]) -> str:
    """Place a tenure in Q1..Q4 using inclusive upper cuts."""
    for i, cut in enumerate(cuts, start=1):
        if tenure <= cut:
            return f"Q{i}"
    return f"Q{len(cuts) + 1}"


def assign_grades(composites: Mapping[str, float | None]) -> dict[str, str]:
    """Grade judged employees by (composite desc, 순번ID asc)."""
    judged = sorted((s, c) for s, c in composites.items() if c is not None)
    judged.sort(key=lambda item: (-item[1], item[0]))
    n = len(judged)
    n_high = round_half_up(HIGH_SHARE * n)
    n_high_or_mid = round_half_up(HIGH_OR_MID_SHARE * n)
    grades: dict[str, str] = {}
    for rank, (seq, _) in enumerate(judged):
        grades[seq] = GRADE_HIGH if rank < n_high else GRADE_MID if rank < n_high_or_mid else GRADE_LOW
    return grades


def mean_or_none(values: Sequence[float]) -> float | None:
    """Mean of the values, or None when there are none."""
    return statistics.fmean(values) if values else None


def evidence_axes(scores: Mapping[str, float | None]) -> list[str]:
    """Pick up to two axes scoring above 0, highest score first, ties in axis order."""
    ranked = sorted(
        ((s, i, a) for i, a in enumerate(AXES) if (s := scores[a]) is not None and s > 0),
        key=lambda item: (-item[0], item[1]),
    )
    return [a for _, _, a in ranked[:MAX_EVIDENCE]]


def evidence_text(raw: Mapping[str, float | None], scores: Mapping[str, float | None]) -> str:
    """List the evidence axes as `축 원값단위(점수)`."""
    axes = evidence_axes(scores)
    if not axes:
        return NO_EVIDENCE
    return ", ".join(f"{a} {raw[a]:.1f}{AXIS_UNITS[a]}({scores[a]:.1f})" for a in axes)


def action_axes(people: Sequence[Employee]) -> list[tuple[str, int]]:
    """Count evidence axes among 상 employees; return the top two (count desc, axis order)."""
    counts = {a: 0 for a in AXES}
    for p in people:
        if p.grade == GRADE_HIGH:
            for a in evidence_axes(p.scores):
                counts[a] += 1
    ranked = sorted(((n, i, a) for i, a in enumerate(AXES) if (n := counts[a]) > 0), key=lambda item: (-item[0], item[1]))
    return [(a, n) for n, _, a in ranked[:MAX_EVIDENCE]]


def top_axes(org_means: Mapping[str, float | None], company_means: Mapping[str, float | None]) -> str:
    """List up to two axes where the org mean exceeds the company mean, largest gap first."""
    gaps = []
    for i, a in enumerate(AXES):
        om, cm = org_means.get(a), company_means.get(a)
        if om is not None and cm is not None and om > cm:
            gaps.append((om - cm, i, a))
    gaps.sort(key=lambda item: (-item[0], item[1]))
    return ", ".join(a for _, _, a in gaps[:MAX_EVIDENCE]) or NO_TOP_AXES


def scale_answer(value: float, scale: str) -> float:
    """Convert a survey answer to 0..100 satisfaction."""
    if scale == "likert5":
        return MAX_SCORE * (value - LIKERT5_MIN) / LIKERT5_SPAN
    if scale == "nps0_10":
        return MAX_SCORE * value / NPS_MAX
    raise ValueError(f"unknown survey scale: {scale}")


def survey_by_org(workbook: Mapping[str, Sequence[Row]], cutoff: dt.date, org_of: Mapping[str, str]) -> dict[str, dict[str, object]]:
    """Aggregate the latest survey closed by the cutoff per organization."""
    closed = [(to_date(r["closed_at"]), str(r["survey_id"])) for r in workbook["hr_surveys"]]
    eligible = sorted((d, sid) for d, sid in closed if d is not None and d <= cutoff)
    if not eligible:
        return {}
    survey_id = eligible[-1][1]
    questions = {str(q["question_id"]): q for q in workbook["hr_survey_questions"] if q["survey_id"] == survey_id}
    dimensions = [str(q["dimension"]) for q in sorted(questions.values(), key=lambda q: float(q["seq"] or 0))]
    targets: dict[str, int] = defaultdict(int)
    respondents: dict[str, set[str]] = defaultdict(set)
    responded_ids: set[str] = set()
    for r in workbook["hr_survey_responses"]:
        if r["survey_id"] != survey_id:
            continue
        org = org_of[str(r["employee_id"])]
        targets[org] += 1
        if r["status"] == SURVEY_RESPONDED:
            respondents[org].add(str(r["employee_id"]))
            responded_ids.add(str(r["response_id"]))
    values: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    for a in workbook["hr_survey_answers"]:
        question = questions.get(str(a["question_id"]))
        answer = to_float(a["value"])
        if question is None or answer is None or str(a["response_id"]) not in responded_ids:
            continue
        values[org_of[str(a["employee_id"])]][str(question["dimension"])].append(scale_answer(answer, str(question["scale"])))
    result: dict[str, dict[str, object]] = {}
    for org, total in targets.items():
        count = len(respondents[org])
        row: dict[str, object] = {"설문": survey_id, "응답자 수": count, "응답률": 100.0 * count / total}
        for dim in dimensions:
            row[f"설문 {dim}"] = SURVEY_HIDDEN if count < MIN_SURVEY_RESPONDENTS else mean_or_none(values[org][dim])
        result[org] = row
    return result


def compute(workbook: Mapping[str, Sequence[Row]]) -> tuple[dict[str, object], dict[str, str]]:
    """Compute every reference value, and the 순번ID-to-employee_id mapping kept apart from it."""
    employees = workbook["v_employees_current"]
    cutoff = reference_date(employees)
    ids = [str(r["employee_id"]) for r in employees]
    seq = assign_seq_ids(ids)

    drop, gap, latest_letter = rating_raws(workbook["hr_performance_reviews"], cutoff)
    training_gap, training_median = gap_from_median(training_hours(workbook["hr_training_enrollments"], cutoff), ids, higher_is_risk=False)
    promo_gap, promo_median = gap_from_median(years_since_promotion(workbook["hr_personnel_actions"], employees, cutoff), ids, higher_is_risk=True)
    absences = absence_days(workbook["v_attendance_monthly"], cutoff)
    months = attendance_months(workbook["v_attendance_monthly"], cutoff)
    leave_of = {str(r["employee_id"]): LEAVE_LABEL[str(r["employment_status"])] for r in employees}

    raw_by_axis: dict[str, Callable[[str], float | None]] = {
        AXIS_RATING_DROP: drop.get,
        AXIS_SELF_GAP: gap.get,
        AXIS_TRAINING: training_gap.get,
        AXIS_PROMOTION: promo_gap.get,
        AXIS_ABSENCE: absences.get,
    }
    raws = {e: {axis: raw_by_axis[axis](e) for axis in AXES} for e in ids}
    caps: dict[str, float] = {}
    for axis in AXES:
        present = [v for v in (raws[e][axis] for e in ids) if v is not None]
        caps[axis] = FIXED_CAPS.get(axis) or nearest_rank(present, CAP_PERCENTILE)

    scores = {e: {a: None if raws[e][a] is None else axis_score(raws[e][a], caps[a]) for a in AXES} for e in ids}
    composites: dict[str, float | None] = {}
    for e in ids:
        available = [s for s in scores[e].values() if s is not None]
        composites[seq[e]] = mean_or_none(available) if len(available) >= MIN_AXES else None
    grades = assign_grades(composites)

    tenure = {str(r["employee_id"]): float(r["tenure_years"] or 0) for r in employees}
    cuts = tuple(nearest_rank(list(tenure.values()), p) for p in TENURE_CUTS)
    org_of = {str(r["employee_id"]): str(r["org_unit_name"]) for r in employees}
    peer_of = {str(r["employee_id"]): str(r["grade_title"]) for r in employees}
    division_of = {str(r["employee_id"]): str(r["division_name"]) for r in employees}

    people = [
        Employee(
            seq_id=seq[e],
            org=org_of[e],
            raw=raws[e],
            scores=scores[e],
            composite=composites[seq[e]],
            grade=grades.get(seq[e]),
            performance_band=PERFORMANCE_BAND.get(latest_letter.get(e, ""), NO_RATING_BAND),
            tenure_quartile=tenure_quartile(tenure[e], cuts),
            peer_group=peer_of[e],
            evidence=evidence_text(raws[e], scores[e]),
            division=division_of[e],
            on_leave=leave_of[e],
            attendance_months=months.get(e, 0),
        )
        for e in sorted(ids, key=lambda x: seq[x])
    ]
    company_means = {a: mean_or_none([p.scores[a] for p in people if p.scores[a] is not None]) for a in AXES}
    surveys = survey_by_org(workbook, cutoff, org_of)
    return {
        GENERATOR_KEY: generator_digest(),
        "기준일": cutoff.isoformat(),
        "대상": len(people),
        "정의값": {
            "상한": caps,
            "교육시간_회사중앙값": training_median,
            "승진후경과년_회사중앙값": promo_median,
            "근속_사분위_경계": list(cuts),
        },
        "회사_축평균": company_means,
        "등급_인원": {g: sum(1 for p in people if p.grade == g) for g in (GRADE_HIGH, GRADE_MID, GRADE_LOW)},
        "판단불가_인원": sum(1 for p in people if p.composite is None),
        "위험x성과": matrix(people),
        "조치_주요축": action_axes(people),
        "조직": [asdict(o) for o in organizations(people, company_means, surveys)],
        "직원": [asdict(p) for p in people],
    }, {seq[e]: e for e in ids}


def generator_digest() -> str:
    """Return the SHA-256 of this file, the version stamp written into reference.json."""
    return hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


def matrix(people: Sequence[Employee]) -> dict[str, dict[str, int]]:
    """Count employees per grade and performance band."""
    bands = ("고", "중", "저", NO_RATING_BAND)
    return {g: {b: sum(1 for p in people if p.grade == g and p.performance_band == b) for b in bands} for g in (GRADE_HIGH, GRADE_MID, GRADE_LOW)}


def organizations(
    people: Sequence[Employee],
    company_means: Mapping[str, float | None],
    surveys: Mapping[str, dict[str, object]],
) -> list[Organization]:
    """Aggregate members per organization, sorted by (members desc, name asc)."""
    groups: dict[str, list[Employee]] = defaultdict(list)
    for p in people:
        groups[p.org].append(p)
    result = []
    for name, members in sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        judged = [m.composite for m in members if m.composite is not None]
        high = sum(1 for m in members if m.grade == GRADE_HIGH)
        means = {a: mean_or_none([m.scores[a] for m in members if m.scores[a] is not None]) for a in AXES}
        result.append(
            Organization(
                name=name,
                members=len(members),
                judged=len(judged),
                score=mean_or_none(judged),
                high_count=high,
                high_ratio=high / len(judged) if judged else None,
                small=len(members) < SMALL_ORG_SIZE,
                axis_means=means,
                top_axes=top_axes(means, company_means),
                survey=surveys.get(name, {}),
            )
        )
    return result


def load_workbook(path: Path) -> dict[str, list[dict[str, str | None]]]:
    """Read the workbook with the plugin's standard-library reader."""
    sys.dont_write_bytecode = True  # leave no __pycache__ in the plugin folder
    sys.path.insert(0, str(XLSX_READER_DIR))
    from xlsx_read import read_workbook  # noqa: PLC0415 - path is set just above

    return read_workbook(path)


def write_outputs(result: Mapping[str, object], mapping: Mapping[str, str], out_dir: Path) -> tuple[Path, Path]:
    """Write reference.json and the private 순번ID-사번 mapping beside it."""
    out_dir.mkdir(parents=True, exist_ok=True)
    reference_path = out_dir / "reference.json"
    reference_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    private_dir = out_dir / "private"
    private_dir.mkdir(exist_ok=True)
    mapping_path = private_dir / "대응표.csv"
    with mapping_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["순번ID", "사번"])
        writer.writerows(sorted(mapping.items()))
    mapping_path.chmod(0o600)
    return reference_path, mapping_path


def main(argv: Sequence[str] | None = None) -> int:
    """Compute the reference from a workbook and print only aggregates."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("workbook", type=Path)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args(argv)

    result, mapping = compute(load_workbook(args.workbook))
    reference_path, mapping_path = write_outputs(result, mapping, args.out)
    summary = {k: result[k] for k in ("기준일", "대상", "정의값", "회사_축평균", "등급_인원", "판단불가_인원", "위험x성과")}
    sys.stdout.write(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
    sys.stdout.write(f"reference: {reference_path}\nmapping: {mapping_path}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
