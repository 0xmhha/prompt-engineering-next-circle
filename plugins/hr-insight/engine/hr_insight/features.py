"""HR Insight feature registry and pure-stdlib signal computation (FR-10..FR-13, FR-41)."""

from __future__ import annotations

import datetime
import math
import statistics
from dataclasses import dataclass
from typing import Any, Mapping

RATING_ORDER: dict[str, int] = {"S": 5, "A": 4, "B": 3, "C": 2, "D": 1}

_FINALIZED_REVIEW_STATUSES: frozenset[str] = frozenset(
    {
        "final",
        "finalized",
        "complete",
        "completed",
        "confirmed",
        "closed",
        "done",
        "approved",
        "확정",
        "완료",
        "최종",
        "승인",
    }
)
_REGULAR_RAISE_REASONS: frozenset[str] = frozenset(
    {"정기인상", "regular_raise", "annual_raise", "merit_raise"}
)
_HIRE_REASONS: frozenset[str] = frozenset(
    {"신규입사", "입사", "초임", "hire", "new_hire", "initial", "onboarding"}
)
_HELD_BACK_RESULTS: frozenset[str] = frozenset(
    {"보류", "held_back", "deferred", "미승진"}
)
_PROMOTED_RESULTS: frozenset[str] = frozenset(
    {"승진", "promoted", "pass", "passed", "합격", "통과", "확정"}
)
_VOLUNTARY_EXIT_TYPES: frozenset[str] = frozenset(
    {
        "voluntary_exit",
        "voluntary",
        "resignation",
        "quit",
        "자발적퇴사",
        "자발퇴사",
        "의원면직",
        "자진퇴사",
        "퇴사",
        "퇴직",
    }
)
_INVOLUNTARY_OR_CONTRACT_MARKERS: tuple[str, ...] = (
    "해고",
    "징계",
    "권고사직",
    "계약만료",
    "정년",
    "비자발",
    "dismiss",
    "fired",
    "layoff",
    "involuntary",
    "contract_end",
    "terminat",
)
_TEAM_LEAD_ACTION_TYPES: frozenset[str] = frozenset(
    {
        "team_lead_change",
        "lead_change",
        "manager_change",
        "팀장변경",
        "팀장교체",
        "팀장임명",
        "팀장선임",
        "부서장변경",
        "보직변경",
        "리더변경",
    }
)
_GENERIC_APPOINTMENT_TYPES: frozenset[str] = frozenset(
    {"보직", "발령", "인사발령", "appointment", "transfer", "promotion"}
)
_TEAM_LEAD_DESC_MARKERS: tuple[str, ...] = (
    "팀장",
    "부서장",
    "team lead",
    "team_lead",
    "lead change",
    "manager change",
)
_EXCLUDED_HEALTH_SURVEY_MARKERS: tuple[str, ...] = (
    "burnout",
    "stress",
    "wellbeing",
    "well-being",
    "well_being",
    "health",
    "mental",
    "번아웃",
    "스트레스",
    "웰빙",
    "건강",
    "정신건강",
    "피로",
)
_SURVEY_S8B_MARKERS: tuple[str, ...] = (
    "manager",
    "leadership",
    "leader",
    "lmx",
    "supervisor",
    "관리자",
    "리더십",
    "리더",
    "팀장",
    "상사",
)
_SURVEY_S8A_MARKERS: tuple[str, ...] = (
    "engagement",
    "satisfaction",
    "commitment",
    "recommend",
    "enps",
    "nps",
    "loyalty",
    "intent",
    "overall",
    "general",
    "몰입",
    "만족",
    "만족도",
    "헌신",
    "추천",
    "재직의향",
    "애사심",
    "종합",
    "전반",
)
_INVALID_SURVEY_STATUSES: frozenset[str] = frozenset(
    {"incomplete", "draft", "pending", "abandoned", "미응답", "미완료", "작성중"}
)


@dataclass(frozen=True)
class SignalSpec:
    """Metadata specification for one scorecard signal."""

    id: str
    kind: str  # "actionable" | "context"
    required_tables: tuple[str, ...]
    required_columns: dict[str, tuple[str, ...]]
    direction: int
    research_points: int
    survey_gated: bool
    description: str


SIGNAL_REGISTRY: tuple[SignalSpec, ...] = (
    SignalSpec(
        id="S1",
        kind="context",
        required_tables=("employees_current",),
        required_columns={"employees_current": ("tenure_years", "hire_date")},
        direction=1,
        research_points=2,
        survey_gated=False,
        description="Early tenure (< 1.0 year at as_of)",
    ),
    SignalSpec(
        id="S2a",
        kind="actionable",
        required_tables=("employees_current", "compensation"),
        required_columns={
            "employees_current": ("last_rating", "base_annual_krw10k", "job_family", "grade_level", "org_unit_name"),
            "compensation": ("change_reason", "change_pct", "band_min_krw10k", "band_max_krw10k", "effective_from"),
        },
        direction=1,
        research_points=3,
        survey_gated=False,
        description="High performer (S/A) with raise <= peer median and compa_ratio < 1.0",
    ),
    SignalSpec(
        id="S2b",
        kind="actionable",
        required_tables=("employees_current", "compensation"),
        required_columns={
            "employees_current": ("base_annual_krw10k", "tenure_years", "job_family", "grade_level", "org_unit_name"),
            "compensation": ("change_reason", "change_pct", "band_min_krw10k", "band_max_krw10k", "effective_from"),
        },
        direction=1,
        research_points=1,
        survey_gated=False,
        description="General pay lag (not S2a; low raise + compa < 0.95 or >=24m pay freeze)",
    ),
    SignalSpec(
        id="S3",
        kind="actionable",
        required_tables=("employees_current", "performance_reviews"),
        required_columns={
            "performance_reviews": ("employee_id", "status", "final_rating", "finalized_at"),
        },
        direction=1,
        research_points=1,
        survey_gated=False,
        description="Drop of >= 1 grade step across two most recent finalized reviews (latest within 12m)",
    ),
    SignalSpec(
        id="S4",
        kind="actionable",
        required_tables=("employees_current", "promotion_reviews"),
        required_columns={
            "promotion_reviews": ("employee_id", "result", "decided_at"),
        },
        direction=1,
        research_points=2,
        survey_gated=False,
        description="Promotion review held back within trailing 12 months (+1 base, +2 if S/A)",
    ),
    SignalSpec(
        id="S5",
        kind="actionable",
        required_tables=("employees_current", "attendance_monthly"),
        required_columns={
            "attendance_monthly": ("employee_id", "pay_month", "absent_days"),
        },
        direction=1,
        research_points=2,
        survey_gated=False,
        description="Non-medical unexcused absence rise vs own baseline (6m/3m adaptive, trailing >= 2d)",
    ),
    SignalSpec(
        id="S6",
        kind="actionable",
        required_tables=("employees_current", "attendance_monthly"),
        required_columns={
            "employees_current": ("org_unit_name",),
            "attendance_monthly": ("employee_id", "pay_month", "overtime_hours"),
        },
        direction=1,
        research_points=1,
        survey_gated=False,
        description="Sustained 3m overtime rise >= +25% vs prior 3m baseline and > team median (overload proxy)",
    ),
    SignalSpec(
        id="S7a",
        kind="context",
        required_tables=("employees_current", "personnel_actions"),
        required_columns={
            "employees_current": ("org_unit_name",),
            "personnel_actions": ("employee_id", "effective_date", "action_type", "description"),
        },
        direction=1,
        research_points=2,
        survey_gated=False,
        description=">= 1 pre-as_of voluntary exit in team within trailing 6 months",
    ),
    SignalSpec(
        id="S7b",
        kind="context",
        required_tables=("employees_current", "personnel_actions"),
        required_columns={
            "employees_current": ("org_unit_name",),
            "personnel_actions": ("employee_id", "effective_date", "action_type", "description"),
        },
        direction=1,
        research_points=2,
        survey_gated=False,
        description="Team-lead change in employee's team within trailing 12 months",
    ),
    SignalSpec(
        id="S8a",
        kind="actionable",
        required_tables=("employees_current", "surveys", "survey_questions", "survey_responses", "survey_answers"),
        required_columns={
            "surveys": ("survey_id", "closed_at"),
            "survey_questions": ("survey_id", "question_id", "dimension", "scale"),
            "survey_responses": ("response_id", "survey_id", "employee_id", "status"),
            "survey_answers": ("response_id", "question_id", "employee_id", "value"),
        },
        direction=1,
        research_points=2,
        survey_gated=True,
        description="D3-gated standardized engagement/satisfaction/commitment/recommend mean z <= -1.0",
    ),
    SignalSpec(
        id="S8b",
        kind="actionable",
        required_tables=("employees_current", "surveys", "survey_questions", "survey_responses", "survey_answers"),
        required_columns={
            "surveys": ("survey_id", "closed_at"),
            "survey_questions": ("survey_id", "question_id", "dimension", "scale"),
            "survey_responses": ("response_id", "survey_id", "employee_id", "status"),
            "survey_answers": ("response_id", "question_id", "employee_id", "value"),
        },
        direction=1,
        research_points=2,
        survey_gated=True,
        description="D3-gated standardized manager/leadership survey score z <= -1.0",
    ),
    SignalSpec(
        id="S8c",
        kind="actionable",
        required_tables=("employees_current", "surveys", "survey_questions", "survey_responses", "survey_answers"),
        required_columns={
            "surveys": ("survey_id", "closed_at"),
            "survey_questions": ("survey_id", "question_id", "dimension", "scale"),
            "survey_responses": ("response_id", "survey_id", "employee_id", "status"),
            "survey_answers": ("response_id", "question_id", "employee_id", "value"),
        },
        direction=1,
        research_points=1,
        survey_gated=True,
        description="D3-gated cross-wave survey standardized composite decline >= 0.5 SD",
    ),
)

RESEARCH_WEIGHTS: dict[str, float] = {spec.id: float(spec.research_points) for spec in SIGNAL_REGISTRY}
_SIGNAL_BY_ID: dict[str, SignalSpec] = {spec.id: spec for spec in SIGNAL_REGISTRY}


@dataclass
class FeatureResult:
    """Computed scorecard signals, per-employee diagnostics, coverage, legal context, and fit state."""

    employee_ids: tuple[str, ...]
    rows: dict[str, dict[str, float | None]]
    details: dict[str, dict[str, dict[str, Any]]]
    signal_coverage: dict[str, dict[str, Any]]
    dataset_skipped_signals: tuple[str, ...]
    legal_context: dict[str, dict[str, Any]]
    fitted_params: dict[str, Any]
    warnings: tuple[str, ...] = ()


def statutory_annual_leave_entitlement(tenure_years: float | None) -> float | None:
    """Compute Korean Labor Standards Act Art. 60 baseline annual leave entitlement."""
    if tenure_years is None:
        return None
    val = float(tenure_years)
    if not math.isfinite(val):
        return None
    if val < 0.0:
        return 0.0
    if val < 1.0:
        return float(min(11, int(val * 12.0)))
    return float(min(25, 15 + int((val - 1.0) // 2.0)))


def _to_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        fval = float(value)
        return fval if math.isfinite(fval) else None
    text = str(value).strip()
    if not text:
        return None
    try:
        fval = float(text.replace(",", ""))
    except ValueError:
        return None
    return fval if math.isfinite(fval) else None


def _parse_date(value: Any) -> datetime.date | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, datetime.datetime):
        return value.date()
    if isinstance(value, datetime.date):
        return value
    text = str(value).strip()
    if not text:
        return None
    text = text.replace("/", "-")
    if "T" in text:
        text = text.split("T", 1)[0]
    if " " in text:
        text = text.split(" ", 1)[0]
    try:
        return datetime.date.fromisoformat(text)
    except ValueError:
        return None


def _parse_month(value: Any) -> tuple[int, int] | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, datetime.datetime):
        return (value.year, value.month)
    if isinstance(value, datetime.date):
        return (value.year, value.month)
    if isinstance(value, int):
        text = str(value)
    else:
        text = str(value).strip().replace("/", "-")
    if not text:
        return None
    if len(text) == 6 and text.isdigit():
        y, m = int(text[:4]), int(text[4:6])
        return (y, m) if 1 <= m <= 12 else None
    parts = text.split("-")
    if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
        y, m = int(parts[0]), int(parts[1])
        return (y, m) if 1 <= m <= 12 else None
    return None


def _month_index(ym: tuple[int, int]) -> int:
    return ym[0] * 12 + (ym[1] - 1)


def _format_month(idx: int) -> str:
    y, m0 = divmod(idx, 12)
    return f"{y:04d}-{m0 + 1:02d}"


def _subtract_months(d: datetime.date, months: int) -> datetime.date:
    total = d.year * 12 + (d.month - 1) - months
    y, m0 = divmod(total, 12)
    m = m0 + 1
    # Clamp day to end of target month
    if m == 12:
        next_first = datetime.date(y + 1, 1, 1)
    else:
        next_first = datetime.date(y, m + 1, 1)
    max_day = (next_first - datetime.timedelta(days=1)).day
    return datetime.date(y, m, min(d.day, max_day))


def _norm_text(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip().lower()


def _resolve_tenure(emp_row: Mapping[str, Any], as_of: datetime.date) -> float | None:
    t = _to_float(emp_row.get("tenure_years"))
    if t is not None:
        return t
    hire = _parse_date(emp_row.get("hire_date"))
    if hire is not None:
        return max(0.0, (as_of - hire).days / 365.25)
    return None


def _resolve_latest_ratings(
    employees: list[dict[str, Any]],
    perf_rows: list[dict[str, Any]],
    as_of: datetime.date,
) -> tuple[dict[str, str], dict[str, list[dict[str, Any]]], bool]:
    """Return latest rating per employee, sorted finalized reviews <= as_of, and whether ratings exist."""
    finalized_by_emp: dict[str, list[dict[str, Any]]] = {}
    has_rating_data = any(e.get("last_rating") is not None for e in employees)

    for row in perf_rows:
        emp_id = str(row.get("employee_id") or "").strip()
        if not emp_id:
            continue
        fdate = _parse_date(row.get("finalized_at"))
        status = _norm_text(row.get("status"))
        rating = str(row.get("final_rating") or "").strip().upper()
        if fdate is None or fdate > as_of:
            continue
        if status not in _FINALIZED_REVIEW_STATUSES:
            continue
        if rating not in RATING_ORDER:
            continue
        has_rating_data = True
        finalized_by_emp.setdefault(emp_id, []).append(
            {
                "finalized_at": fdate,
                "cycle_id": str(row.get("cycle_id") or ""),
                "review_id": str(row.get("review_id") or ""),
                "final_rating": rating,
            }
        )

    for eid, revs in finalized_by_emp.items():
        revs.sort(key=lambda r: (r["finalized_at"], r["cycle_id"], r["review_id"]))

    latest_rating: dict[str, str] = {}
    for emp in employees:
        eid = str(emp.get("employee_id") or "").strip()
        if not eid:
            continue
        revs = finalized_by_emp.get(eid)
        if revs:
            latest_rating[eid] = revs[-1]["final_rating"]
        else:
            raw = str(emp.get("last_rating") or "").strip().upper()
            if raw in RATING_ORDER:
                latest_rating[eid] = raw

    return latest_rating, finalized_by_emp, has_rating_data


def _extract_comp_metrics(
    employees: list[dict[str, Any]],
    comp_rows: list[dict[str, Any]],
    as_of: datetime.date,
) -> tuple[
    dict[str, dict[str, Any]],
    bool,
]:
    """Extract per-employee regular raise, compa_ratio, pay_band_position, and 24m freeze info."""
    comp_by_emp: dict[str, list[dict[str, Any]]] = {}
    has_valid_comp_table = False

    for row in comp_rows:
        eid = str(row.get("employee_id") or "").strip()
        if not eid:
            continue
        eff_from = _parse_date(row.get("effective_from"))
        rec_at = _parse_date(row.get("recorded_at"))
        if eff_from is not None and eff_from > as_of:
            continue
        if rec_at is not None and rec_at > as_of:
            continue
        has_valid_comp_table = True
        comp_by_emp.setdefault(eid, []).append(row)

    has_any_pay_data = has_valid_comp_table or any(
        _to_float(e.get("base_annual_krw10k")) is not None for e in employees
    )

    cutoff_24m = _subtract_months(as_of, 24)
    metrics: dict[str, dict[str, Any]] = {}

    for emp in employees:
        eid = str(emp.get("employee_id") or "").strip()
        rows = comp_by_emp.get(eid, [])
        tenure = _resolve_tenure(emp, as_of)

        # Latest regular raise row (change_reason in _REGULAR_RAISE_REASONS)
        reg_candidates: list[tuple[datetime.date, datetime.date, str, float, dict[str, Any]]] = []
        for r in rows:
            reason = _norm_text(r.get("change_reason"))
            if reason in _REGULAR_RAISE_REASONS:
                pct = _to_float(r.get("change_pct"))
                if pct is not None:
                    eff = _parse_date(r.get("effective_from")) or datetime.date.min
                    rec = _parse_date(r.get("recorded_at")) or datetime.date.min
                    cid = str(r.get("comp_id") or "")
                    reg_candidates.append((eff, rec, cid, pct, r))
        reg_candidates.sort(key=lambda item: (item[0], item[1], item[2]))
        latest_raise_pct: float | None = reg_candidates[-1][3] if reg_candidates else None
        latest_raise_date: datetime.date | None = (
            reg_candidates[-1][0]
            if reg_candidates and reg_candidates[-1][0] != datetime.date.min
            else None
        )

        # Latest band info and salary
        salary = _to_float(emp.get("base_annual_krw10k"))
        band_candidates: list[tuple[int, int, datetime.date, datetime.date, str, float, float, float | None]] = []
        for r in rows:
            bmin = _to_float(r.get("band_min_krw10k"))
            bmax = _to_float(r.get("band_max_krw10k"))
            bsal = _to_float(r.get("base_annual_krw10k"))
            if salary is None and bsal is not None:
                # Track candidate salary too
                pass
            if bmin is not None and bmax is not None and bmax > 0.0:
                eff_to = _parse_date(r.get("effective_to"))
                is_open = 1 if (eff_to is None or eff_to >= as_of) else 0
                is_non_hire = 0 if _norm_text(r.get("change_reason")) in _HIRE_REASONS else 1
                eff = _parse_date(r.get("effective_from")) or datetime.date.min
                rec = _parse_date(r.get("recorded_at")) or datetime.date.min
                cid = str(r.get("comp_id") or "")
                band_candidates.append((is_open, is_non_hire, eff, rec, cid, bmin, bmax, bsal))

        band_min: float | None = None
        band_max: float | None = None
        if band_candidates:
            band_candidates.sort(key=lambda item: (item[0], item[1], item[2], item[3], item[4]))
            _, _, _, _, _, band_min, band_max, fallback_sal = band_candidates[-1]
            if salary is None:
                salary = fallback_sal
        elif salary is None and rows:
            sal_rows = sorted(
                (
                    (
                        0 if _norm_text(r.get("change_reason")) in _HIRE_REASONS else 1,
                        _parse_date(r.get("effective_from")) or datetime.date.min,
                        _parse_date(r.get("recorded_at")) or datetime.date.min,
                        str(r.get("comp_id") or ""),
                        _to_float(r.get("base_annual_krw10k")),
                    )
                    for r in rows
                    if _to_float(r.get("base_annual_krw10k")) is not None
                ),
                key=lambda item: (item[0], item[1], item[2], item[3]),
            )
            if sal_rows:
                salary = sal_rows[-1][4]

        compa_ratio = _to_float(emp.get("compa_ratio"))
        if compa_ratio is None and salary is not None and band_min is not None and band_max is not None:
            band_mid = (band_min + band_max) / 2.0
            if band_mid > 0.0:
                compa_ratio = salary / band_mid

        pay_band_position: float | None = None
        if salary is not None and band_min is not None and band_max is not None and band_max > band_min:
            pay_band_position = (salary - band_min) / (band_max - band_min)

        # 24-month base-pay freeze check (requires >= 2.0y tenure or >= 24m pay history)
        hire_date = _parse_date(emp.get("hire_date"))
        earliest_comp_date: datetime.date | None = None
        for r in rows:
            eff = _parse_date(r.get("effective_from"))
            if eff is not None and (hire_date is None or eff >= hire_date):
                if earliest_comp_date is None or eff < earliest_comp_date:
                    earliest_comp_date = eff

        eligible_24m = has_valid_comp_table and (
            (tenure >= 2.0)
            if tenure is not None
            else (earliest_comp_date is not None and earliest_comp_date <= cutoff_24m)
        )
        no_raise_24m: bool | None = None
        last_positive_raise_date: datetime.date | None = None
        if eligible_24m:
            # Sort non-hire rows chronologically to also detect base salary increases when change_pct is None
            ordered_rows = sorted(
                (
                    (
                        _parse_date(r.get("effective_from")) or datetime.date.min,
                        _parse_date(r.get("recorded_at")) or datetime.date.min,
                        str(r.get("comp_id") or ""),
                        r,
                    )
                    for r in rows
                ),
                key=lambda item: (item[0], item[1], item[2]),
            )
            prev_base: float | None = None
            for eff, _, _, r in ordered_rows:
                if hire_date is not None and eff < hire_date:
                    continue
                reason = _norm_text(r.get("change_reason"))
                pct = _to_float(r.get("change_pct"))
                cur_base = _to_float(r.get("base_annual_krw10k"))
                is_hire = reason in _HIRE_REASONS
                is_raise = False
                if not is_hire and eff != datetime.date.min:
                    if pct is not None:
                        is_raise = pct > 0.0
                    elif cur_base is not None and prev_base is not None:
                        is_raise = cur_base > prev_base
                if is_raise:
                    if last_positive_raise_date is None or eff > last_positive_raise_date:
                        last_positive_raise_date = eff
                if cur_base is not None:
                    prev_base = cur_base

            no_raise_24m = (
                last_positive_raise_date is None or last_positive_raise_date <= cutoff_24m
            )

        metrics[eid] = {
            "latest_raise_pct": latest_raise_pct,
            "latest_raise_date": latest_raise_date,
            "compa_ratio": compa_ratio,
            "pay_band_position": pay_band_position,
            "no_raise_24m": no_raise_24m,
            "last_positive_raise_date": last_positive_raise_date,
            "has_emp_comp_rows": bool(rows),
            "tenure": tenure,
        }

    return metrics, has_any_pay_data


def _fit_peer_medians(
    employees: list[dict[str, Any]],
    comp_metrics: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    by_jg: dict[tuple[str, str], list[float]] = {}
    by_team: dict[str, list[float]] = {}
    all_raises: list[float] = []

    for emp in employees:
        eid = str(emp.get("employee_id") or "").strip()
        pct = comp_metrics.get(eid, {}).get("latest_raise_pct")
        if pct is None:
            continue
        all_raises.append(pct)
        jf = str(emp.get("job_family") or "").strip()
        gl = emp.get("grade_level")
        team = str(emp.get("org_unit_name") or "").strip()
        if jf and gl is not None and str(gl).strip() != "":
            by_jg.setdefault((jf, str(gl).strip()), []).append(pct)
        if team:
            by_team.setdefault(team, []).append(pct)

    fitted_jg: dict[str, dict[str, float]] = {}
    for (jf, gl), vals in by_jg.items():
        if len(vals) >= 5:
            fitted_jg.setdefault(jf, {})[gl] = float(statistics.median(vals))

    fitted_team = {
        team: float(statistics.median(vals))
        for team, vals in by_team.items()
        if len(vals) >= 5
    }
    org_med = float(statistics.median(all_raises)) if all_raises else None
    return {
        "by_job_grade": fitted_jg,
        "by_org_unit": fitted_team,
        "org": org_med,
    }


def _lookup_peer_median(emp: Mapping[str, Any], peer_medians: Mapping[str, Any]) -> float | None:
    jf = str(emp.get("job_family") or "").strip()
    gl = emp.get("grade_level")
    gl_key = str(gl).strip() if gl is not None and str(gl).strip() != "" else ""
    by_jg = peer_medians.get("by_job_grade") or {}
    if jf and gl_key and jf in by_jg and gl_key in by_jg[jf]:
        return _to_float(by_jg[jf][gl_key])
    team = str(emp.get("org_unit_name") or "").strip()
    by_team = peer_medians.get("by_org_unit") or {}
    if team and team in by_team:
        return _to_float(by_team[team])
    return _to_float(peer_medians.get("org"))


def _extract_attendance_metrics(
    employees: list[dict[str, Any]],
    att_rows: list[dict[str, Any]],
    as_of: datetime.date,
) -> tuple[dict[str, dict[str, float | str | None]], bool, bool]:
    """Compute S5 absence windows and S6 overtime windows without ever reading sick_days."""
    as_of_ym = _month_index((as_of.year, as_of.month))
    emp_absent: dict[str, dict[int, float]] = {}
    emp_overtime: dict[str, dict[int, float]] = {}
    has_absent_col = False
    has_ot_col = False
    max_ym_seen: int | None = None

    for row in att_rows:
        eid = str(row.get("employee_id") or "").strip()
        if not eid:
            continue
        pm = _parse_month(row.get("pay_month"))
        if pm is None:
            continue
        m_idx = _month_index(pm)
        if m_idx > as_of_ym:
            continue
        if max_ym_seen is None or m_idx > max_ym_seen:
            max_ym_seen = m_idx

        ab = _to_float(row.get("absent_days"))
        if ab is not None:
            has_absent_col = True
            emp_absent.setdefault(eid, {})[m_idx] = emp_absent.get(eid, {}).get(m_idx, 0.0) + ab

        ot = _to_float(row.get("overtime_hours"))
        if ot is not None:
            has_ot_col = True
            emp_overtime.setdefault(eid, {})[m_idx] = emp_overtime.get(eid, {}).get(m_idx, 0.0) + ot

    anchor_ym = max_ym_seen if max_ym_seen is not None else as_of_ym
    out: dict[str, dict[str, float | str | None]] = {}

    for emp in employees:
        eid = str(emp.get("employee_id") or "").strip()
        ab_map = emp_absent.get(eid, {})
        ot_map = emp_overtime.get(eid, {})

        # S5: adaptive 6m vs 6m (>=12m history) or 3m vs 3m (6-11m history)
        s5_eligible = False
        s5_trailing: float | None = None
        s5_prior: float | None = None
        s5_window: str | None = None
        if len(ab_map) >= 12:
            t_vals = [v for m, v in ab_map.items() if anchor_ym - 5 <= m <= anchor_ym]
            p_vals = [v for m, v in ab_map.items() if anchor_ym - 11 <= m <= anchor_ym - 6]
            if len(t_vals) >= 5 and len(p_vals) >= 5:
                s5_eligible = True
                s5_trailing = float(sum(t_vals))
                s5_prior = float(sum(p_vals))
                s5_window = "6m_vs_6m"
        elif len(ab_map) >= 6:
            t_vals = [v for m, v in ab_map.items() if anchor_ym - 2 <= m <= anchor_ym]
            p_vals = [v for m, v in ab_map.items() if anchor_ym - 5 <= m <= anchor_ym - 3]
            if len(t_vals) >= 2 and len(p_vals) >= 2:
                s5_eligible = True
                s5_trailing = float(sum(t_vals))
                s5_prior = float(sum(p_vals))
                s5_window = "3m_vs_3m"

        # S6: 3m vs 3m overtime mean (>=6m history)
        s6_eligible = False
        ot_trailing_mean: float | None = None
        ot_prior_mean: float | None = None
        ot_change_pct: float | None = None
        if len(ot_map) >= 6:
            t_ot = [v for m, v in ot_map.items() if anchor_ym - 2 <= m <= anchor_ym]
            p_ot = [v for m, v in ot_map.items() if anchor_ym - 5 <= m <= anchor_ym - 3]
            if len(t_ot) >= 2 and len(p_ot) >= 2:
                s6_eligible = True
                ot_trailing_mean = float(sum(t_ot) / len(t_ot))
                ot_prior_mean = float(sum(p_ot) / len(p_ot))
                if ot_prior_mean > 0.0:
                    ot_change_pct = ((ot_trailing_mean - ot_prior_mean) / ot_prior_mean) * 100.0
                elif ot_trailing_mean == 0.0:
                    ot_change_pct = 0.0

        out[eid] = {
            "s5_eligible": 1.0 if s5_eligible else 0.0,
            "s5_trailing": s5_trailing,
            "s5_prior": s5_prior,
            "s5_window": s5_window,
            "s6_eligible": 1.0 if s6_eligible else 0.0,
            "ot_trailing_mean": ot_trailing_mean,
            "ot_prior_mean": ot_prior_mean,
            "ot_change_pct": ot_change_pct,
            "anchor_month": _format_month(anchor_ym),
        }

    return out, has_absent_col, has_ot_col


def _fit_team_overtime_medians(
    employees: list[dict[str, Any]],
    att_metrics: dict[str, dict[str, float | str | None]],
) -> dict[str, Any]:
    by_team: dict[str, list[float]] = {}
    by_div: dict[str, list[float]] = {}
    all_ot: list[float] = []

    for emp in employees:
        eid = str(emp.get("employee_id") or "").strip()
        m = att_metrics.get(eid, {})
        if m.get("s6_eligible") != 1.0:
            continue
        tmean = _to_float(m.get("ot_trailing_mean"))
        if tmean is None:
            continue
        all_ot.append(tmean)
        team = str(emp.get("org_unit_name") or "").strip()
        div = str(emp.get("division_name") or "").strip()
        if team:
            by_team.setdefault(team, []).append(tmean)
        if div:
            by_div.setdefault(div, []).append(tmean)

    return {
        "by_org_unit": {
            t: float(statistics.median(vals))
            for t, vals in by_team.items()
            if len(vals) >= 2
        },
        "by_division": {
            d: float(statistics.median(vals))
            for d, vals in by_div.items()
            if len(vals) >= 2
        },
        "org": float(statistics.median(all_ot)) if all_ot else None,
    }


def _lookup_team_overtime_median(emp: Mapping[str, Any], ot_medians: Mapping[str, Any]) -> float | None:
    team = str(emp.get("org_unit_name") or "").strip()
    by_team = ot_medians.get("by_org_unit") or {}
    if team and team in by_team:
        return _to_float(by_team[team])
    div = str(emp.get("division_name") or "").strip()
    by_div = ot_medians.get("by_division") or {}
    if div and div in by_div:
        return _to_float(by_div[div])
    return _to_float(ot_medians.get("org"))


def _classify_personnel_action_team(
    row: Mapping[str, Any],
    emp_team_map: Mapping[str, str],
    known_teams_desc: tuple[str, ...],
) -> str | None:
    explicit_team = str(row.get("org_unit_name") or row.get("team") or "").strip()
    if explicit_team:
        return explicit_team
    eid = str(row.get("employee_id") or "").strip()
    if eid and eid in emp_team_map:
        return emp_team_map[eid]
    desc = str(row.get("description") or "").strip()
    if desc:
        for team in known_teams_desc:
            if team and team in desc:
                return team
    return None


def _is_voluntary_exit_action(action_type: str, description: str) -> bool:
    combined = f"{action_type} {description}"
    if any(marker in combined for marker in _INVOLUNTARY_OR_CONTRACT_MARKERS):
        return False
    return action_type in _VOLUNTARY_EXIT_TYPES or any(
        tok in action_type for tok in ("voluntary_exit", "자발적퇴사", "자발퇴사", "의원면직")
    )


def _is_team_lead_change_action(action_type: str, description: str) -> bool:
    if action_type in _TEAM_LEAD_ACTION_TYPES:
        return True
    if action_type in _GENERIC_APPOINTMENT_TYPES or not action_type:
        if any(marker in description for marker in _TEAM_LEAD_DESC_MARKERS):
            return True
    return False


def _classify_survey_dimension(dimension: str) -> str | None:
    """Return 'excluded', 's8b', 's8a', or None."""
    dim = dimension.strip().lower()
    if not dim:
        return None
    if any(marker in dim for marker in _EXCLUDED_HEALTH_SURVEY_MARKERS):
        return "excluded"
    if any(marker in dim for marker in _SURVEY_S8B_MARKERS):
        return "s8b"
    if any(marker in dim for marker in _SURVEY_S8A_MARKERS):
        return "s8a"
    return None


def _compute_survey_signals(
    employees: list[dict[str, Any]],
    active_tables: Mapping[str, list[dict[str, Any]]],
    as_of: datetime.date,
    *,
    survey_identified: bool,
    fitted_survey_stats: Mapping[str, Any] | None,
) -> tuple[dict[str, dict[str, Any]], dict[str, Any], set[str]]:
    """Compute D3-gated S8a, S8b, S8c using per-item z-scores and zero fold leakage."""
    if not survey_identified:
        return {}, {}, {"S8a", "S8b", "S8c"}

    surveys_raw = active_tables.get("surveys") or []
    questions_raw = active_tables.get("survey_questions") or []
    responses_raw = active_tables.get("survey_responses") or []
    answers_raw = active_tables.get("survey_answers") or []

    closed_waves: list[tuple[datetime.date, str]] = []
    for srow in surveys_raw:
        sid = str(srow.get("survey_id") or "").strip()
        cdate = _parse_date(srow.get("closed_at"))
        if sid and cdate is not None and cdate <= as_of:
            closed_waves.append((cdate, sid))
    closed_waves.sort(key=lambda item: (item[0], item[1]))

    if not closed_waves or not questions_raw or not answers_raw:
        return {}, {}, {"S8a", "S8b", "S8c"}

    wave_dates = {sid: cdate for cdate, sid in closed_waves}
    closed_wave_ids = {sid for _, sid in closed_waves}
    latest_date, latest_wave = closed_waves[-1]
    prev_wave = closed_waves[-2][1] if len(closed_waves) >= 2 else None

    # Map (survey_id, question_id) -> {"group": "s8a"|"s8b", "dimension": str, "scale": str}
    q_meta: dict[tuple[str, str], dict[str, str]] = {}
    q_by_qid_fallback: dict[str, dict[str, str]] = {}
    for qrow in questions_raw:
        sid = str(qrow.get("survey_id") or "").strip()
        qid = str(qrow.get("question_id") or "").strip()
        if not qid:
            continue
        dim = str(qrow.get("dimension") or "").strip()
        scale = str(qrow.get("scale") or "").strip()
        grp = _classify_survey_dimension(dim)
        if grp in ("s8a", "s8b"):
            info = {"group": grp, "dimension": dim, "scale": scale}
            if sid:
                q_meta[(sid, qid)] = info
            q_by_qid_fallback.setdefault(qid, info)

    # Map response_id -> (survey_id, employee_id) for valid responses in closed waves <= as_of
    resp_meta: dict[str, tuple[str, str]] = {}
    for rrow in responses_raw:
        rid = str(rrow.get("response_id") or "").strip()
        sid = str(rrow.get("survey_id") or "").strip()
        eid = str(rrow.get("employee_id") or "").strip()
        status = _norm_text(rrow.get("status"))
        if not rid or sid not in closed_wave_ids:
            continue
        if status in _INVALID_SURVEY_STATUSES:
            continue
        resp_meta[rid] = (sid, eid)

    active_emp_ids = {str(e.get("employee_id") or "").strip() for e in employees}
    # Collect answers: (survey_id, question_id, employee_id, float_val)
    parsed_answers: list[tuple[str, str, str, float, dict[str, str]]] = []
    item_values: dict[str, dict[str, list[float]]] = {}

    for arow in answers_raw:
        rid = str(arow.get("response_id") or "").strip()
        qid = str(arow.get("question_id") or "").strip()
        val = _to_float(arow.get("value"))
        if not qid or val is None:
            continue
        if rid in resp_meta:
            sid, resp_eid = resp_meta[rid]
            eid = str(arow.get("employee_id") or resp_eid).strip()
        else:
            sid = str(arow.get("survey_id") or "").strip()
            eid = str(arow.get("employee_id") or "").strip()
        if not eid or eid not in active_emp_ids or sid not in closed_wave_ids:
            continue

        meta = q_meta.get((sid, qid)) or q_by_qid_fallback.get(qid)
        if meta is None:
            continue
        parsed_answers.append((sid, qid, eid, val, meta))
        item_values.setdefault(sid, {}).setdefault(qid, []).append(val)

    # Fit or reuse per-item mean and SD (FR-11)
    if fitted_survey_stats is not None:
        item_stats: dict[str, dict[str, dict[str, Any]]] = {
            str(sid): dict(qdict) for sid, qdict in fitted_survey_stats.items()
        }
    else:
        item_stats = {}
        for sid, qdict in item_values.items():
            for qid, vals in qdict.items():
                mean_q = float(sum(vals) / len(vals))
                sd_q = float(statistics.stdev(vals)) if len(vals) >= 2 else 0.0
                meta = q_meta.get((sid, qid)) or q_by_qid_fallback.get(qid) or {}
                item_stats.setdefault(sid, {})[qid] = {
                    "mean": mean_q,
                    "sd": sd_q,
                    "dimension": meta.get("dimension", ""),
                    "scale": meta.get("scale", ""),
                    "group": meta.get("group", ""),
                }

    # Standardize every answer using per-item z-score before combining
    # emp_wave_z[eid][sid][group] -> list[z]
    emp_wave_z: dict[str, dict[str, dict[str, list[float]]]] = {}
    has_s8a_items = any(
        meta["group"] == "s8a" for sid_q, meta in q_meta.items() if sid_q[0] == latest_wave
    ) or (not q_meta and any(m["group"] == "s8a" for m in q_by_qid_fallback.values()))
    has_s8b_items = any(
        meta["group"] == "s8b" for sid_q, meta in q_meta.items() if sid_q[0] == latest_wave
    ) or (not q_meta and any(m["group"] == "s8b" for m in q_by_qid_fallback.values()))

    for sid, qid, eid, val, meta in parsed_answers:
        stat = item_stats.get(sid, {}).get(qid)
        if stat is None:
            continue
        mean_q = float(stat["mean"])
        sd_q = float(stat["sd"])
        z = (val - mean_q) / sd_q if sd_q > 0.0 else 0.0
        grp = meta["group"]
        emp_wave_z.setdefault(eid, {}).setdefault(sid, {}).setdefault(grp, []).append(z)
        emp_wave_z[eid][sid].setdefault("all", []).append(z)

    skipped: set[str] = set()
    if not has_s8a_items:
        skipped.add("S8a")
    if not has_s8b_items:
        skipped.add("S8b")
    if prev_wave is None:
        skipped.add("S8c")

    per_emp: dict[str, dict[str, Any]] = {}
    for emp in employees:
        eid = str(emp.get("employee_id") or "").strip()
        latest_groups = emp_wave_z.get(eid, {}).get(latest_wave, {})

        s8a_z_list = latest_groups.get("s8a", [])
        s8a_mean = (sum(s8a_z_list) / len(s8a_z_list)) if s8a_z_list else None

        s8b_z_list = latest_groups.get("s8b", [])
        s8b_mean = (sum(s8b_z_list) / len(s8b_z_list)) if s8b_z_list else None

        s8c_drop: float | None = None
        if prev_wave is not None:
            prev_all = emp_wave_z.get(eid, {}).get(prev_wave, {}).get("all", [])
            curr_all = latest_groups.get("all", [])
            if prev_all and curr_all:
                prev_comp = sum(prev_all) / len(prev_all)
                curr_comp = sum(curr_all) / len(curr_all)
                s8c_drop = prev_comp - curr_comp

        per_emp[eid] = {
            "s8a_mean_z": s8a_mean,
            "s8b_mean_z": s8b_mean,
            "s8c_drop": s8c_drop,
            "latest_closed_at": latest_date.isoformat(),
        }

    return per_emp, item_stats, skipped


def _detail(
    *,
    eligible: bool,
    fired: bool | None,
    actual_value: Any,
    event_date: str | None,
    points: float,
    **extra: Any,
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "eligible": eligible,
        "fired": fired,
        "actual_value": actual_value,
        "event_date": event_date,
        "points": float(points),
    }
    if extra:
        out.update(extra)
    return out


def compute_features(
    active_tables: dict[str, list[dict[str, Any]]],
    as_of: datetime.date,
    *,
    survey_identified: bool = False,
    fitted_params: dict[str, Any] | None = None,
) -> FeatureResult:
    """Compute scorecard S1-S8c signals, coverage, legal context, and fit state."""
    employees = list(active_tables.get("employees_current") or [])
    employee_ids = tuple(str(e.get("employee_id") or "").strip() for e in employees if str(e.get("employee_id") or "").strip())

    perf_rows = list(active_tables.get("performance_reviews") or [])
    comp_rows = list(active_tables.get("compensation") or [])
    promo_rows = list(active_tables.get("promotion_reviews") or [])
    att_rows = list(active_tables.get("attendance_monthly") or [])
    action_rows = list(active_tables.get("personnel_actions") or [])

    latest_ratings, finalized_reviews_by_emp, has_rating_data = _resolve_latest_ratings(
        employees, perf_rows, as_of
    )
    comp_metrics, has_any_pay_data = _extract_comp_metrics(employees, comp_rows, as_of)
    att_metrics, has_absent_col, has_ot_col = _extract_attendance_metrics(employees, att_rows, as_of)

    if fitted_params is not None:
        peer_medians = dict(fitted_params.get("peer_medians") or {})
        team_ot_medians = dict(fitted_params.get("team_overtime_medians") or {})
        fitted_survey = fitted_params.get("survey_item_stats")
    else:
        peer_medians = _fit_peer_medians(employees, comp_metrics)
        team_ot_medians = _fit_team_overtime_medians(employees, att_metrics)
        fitted_survey = None

    # Pre-as_of promotion reviews & zero-contrast guard
    valid_promo_by_emp: dict[str, list[tuple[datetime.date, str, str]]] = {}
    has_any_promo_rows = False
    has_promoted_contrast = False
    cutoff_12m = _subtract_months(as_of, 12)
    cutoff_6m = _subtract_months(as_of, 6)

    for prow in promo_rows:
        decided_at = _parse_date(prow.get("decided_at"))
        if decided_at is None or decided_at > as_of:
            continue
        has_any_promo_rows = True
        raw_res = str(prow.get("result") or "").strip()
        norm_res = raw_res.lower()
        if norm_res in _PROMOTED_RESULTS:
            has_promoted_contrast = True
        eid = str(prow.get("employee_id") or "").strip()
        if eid and decided_at >= cutoff_12m:
            valid_promo_by_emp.setdefault(eid, []).append((decided_at, norm_res, raw_res))

    warnings: list[str] = []
    if has_any_promo_rows and not has_promoted_contrast:
        warnings.append(
            "promotion_reviews contains zero promoted/passed rows <= as_of (no promoted contrast)"
        )

    # Pre-as_of personnel actions for S7a / S7b
    emp_team_map = {
        str(e.get("employee_id") or "").strip(): str(e.get("org_unit_name") or "").strip()
        for e in employees
        if str(e.get("employee_id") or "").strip() and str(e.get("org_unit_name") or "").strip()
    }
    known_teams_desc = tuple(sorted(set(emp_team_map.values()), key=len, reverse=True))
    has_pre_asof_exits = False
    has_pre_asof_lead_changes = False
    team_exits_6m: dict[str, list[tuple[datetime.date, str]]] = {}
    team_lead_changes_12m: dict[str, list[datetime.date]] = {}

    for act in action_rows:
        eff = _parse_date(act.get("effective_date"))
        if eff is None or eff > as_of:
            continue
        atype = _norm_text(act.get("action_type"))
        desc = _norm_text(act.get("description"))
        team = _classify_personnel_action_team(act, emp_team_map, known_teams_desc)
        act_eid = str(act.get("employee_id") or "").strip()

        if _is_voluntary_exit_action(atype, desc):
            has_pre_asof_exits = True
            if team and eff >= cutoff_6m:
                team_exits_6m.setdefault(team, []).append((eff, act_eid))

        if _is_team_lead_change_action(atype, desc):
            has_pre_asof_lead_changes = True
            if team and eff >= cutoff_12m:
                team_lead_changes_12m.setdefault(team, []).append(eff)

    # Survey signals S8a-S8c
    survey_emp, survey_item_stats, survey_skipped = _compute_survey_signals(
        employees,
        active_tables,
        as_of,
        survey_identified=survey_identified,
        fitted_survey_stats=fitted_survey,
    )

    dataset_skipped: set[str] = set(survey_skipped)
    if not has_any_pay_data:
        dataset_skipped.update(("S2a", "S2b"))
    if not has_rating_data:
        dataset_skipped.add("S2a")
    if not finalized_reviews_by_emp:
        dataset_skipped.add("S3")
    if not has_any_promo_rows:
        dataset_skipped.add("S4")
    if not has_absent_col:
        dataset_skipped.add("S5")
    if not has_ot_col:
        dataset_skipped.add("S6")
    if not has_pre_asof_exits:
        dataset_skipped.add("S7a")
    if not has_pre_asof_lead_changes:
        dataset_skipped.add("S7b")

    rows: dict[str, dict[str, float | None]] = {}
    details: dict[str, dict[str, dict[str, Any]]] = {}
    signal_coverage: dict[str, dict[str, Any]] = {}
    legal_context: dict[str, dict[str, Any]] = {}

    for emp in employees:
        eid = str(emp.get("employee_id") or "").strip()
        if not eid:
            continue

        emp_row_vals: dict[str, float | None] = {}
        emp_details: dict[str, dict[str, Any]] = {}
        tenure = comp_metrics.get(eid, {}).get("tenure")
        if tenure is None:
            tenure = _resolve_tenure(emp, as_of)
        rating = latest_ratings.get(eid)
        cm = comp_metrics.get(eid, {})
        am = att_metrics.get(eid, {})
        team = str(emp.get("org_unit_name") or "").strip()

        # --- S1: Early tenure (< 1.0 year) ---
        hire_dt = _parse_date(emp.get("hire_date"))
        s1_date = hire_dt.isoformat() if hire_dt is not None else as_of.isoformat()
        if tenure is None:
            emp_row_vals["S1"] = None
            emp_details["S1"] = _detail(eligible=False, fired=None, actual_value=None, event_date=None, points=0.0)
        else:
            fired = tenure < 1.0
            emp_row_vals["S1"] = 1.0 if fired else 0.0
            emp_details["S1"] = _detail(
                eligible=True,
                fired=fired,
                actual_value=round(tenure, 4),
                event_date=s1_date,
                points=2.0 if fired else 0.0,
            )

        # --- S2a & S2b: Pay signals (mutually exclusive) ---
        raise_pct = cm.get("latest_raise_pct")
        raise_date = cm.get("latest_raise_date")
        compa_ratio = cm.get("compa_ratio")
        peer_med = _lookup_peer_median(emp, peer_medians)
        no_raise_24m = cm.get("no_raise_24m")

        # S2a evaluation
        if "S2a" in dataset_skipped:
            emp_row_vals["S2a"] = None
            emp_details["S2a"] = _detail(eligible=False, fired=None, actual_value=None, event_date=None, points=0.0)
        elif rating in ("S", "A"):
            has_raise_pair = raise_pct is not None and peer_med is not None
            if has_raise_pair and compa_ratio is not None:
                s2a_fired = (raise_pct <= peer_med) and (compa_ratio < 1.0)
                s2a_eligible = True
            elif compa_ratio is None and has_raise_pair:
                s2a_fired = raise_pct <= peer_med
                s2a_eligible = True
            elif not has_raise_pair and compa_ratio is not None:
                s2a_fired = compa_ratio < 0.95
                s2a_eligible = True
            else:
                s2a_fired = False
                s2a_eligible = False

            if not s2a_eligible:
                emp_row_vals["S2a"] = None
                emp_details["S2a"] = _detail(eligible=False, fired=None, actual_value=None, event_date=None, points=0.0)
            else:
                emp_row_vals["S2a"] = 1.0 if s2a_fired else 0.0
                emp_details["S2a"] = _detail(
                    eligible=True,
                    fired=s2a_fired,
                    actual_value={
                        "rating": rating,
                        "raise_pct": raise_pct,
                        "peer_median": peer_med,
                        "compa_ratio": round(compa_ratio, 4) if compa_ratio is not None else None,
                    },
                    event_date=raise_date.isoformat() if raise_date else as_of.isoformat(),
                    points=3.0 if s2a_fired else 0.0,
                )
        else:
            # Non-S/A (or no rating yet when company tracks ratings) -> S2a cannot fire
            if raise_pct is None and compa_ratio is None and not cm.get("has_emp_comp_rows"):
                emp_row_vals["S2a"] = None
                emp_details["S2a"] = _detail(eligible=False, fired=None, actual_value=None, event_date=None, points=0.0)
            else:
                emp_row_vals["S2a"] = 0.0
                emp_details["S2a"] = _detail(
                    eligible=True,
                    fired=False,
                    actual_value={"rating": rating, "raise_pct": raise_pct, "compa_ratio": compa_ratio},
                    event_date=raise_date.isoformat() if raise_date else None,
                    points=0.0,
                )

        # S2b evaluation (mutually exclusive with S2a)
        if "S2b" in dataset_skipped:
            emp_row_vals["S2b"] = None
            emp_details["S2b"] = _detail(eligible=False, fired=None, actual_value=None, event_date=None, points=0.0)
        elif emp_row_vals["S2a"] == 1.0:
            emp_row_vals["S2b"] = 0.0
            emp_details["S2b"] = _detail(
                eligible=True,
                fired=False,
                actual_value={"suppressed_by": "S2a"},
                event_date=None,
                points=0.0,
            )
        else:
            has_raise_pair = raise_pct is not None and peer_med is not None
            cond1_evaluable = has_raise_pair and compa_ratio is not None
            cond1 = cond1_evaluable and (raise_pct <= peer_med) and (compa_ratio < 0.95)
            cond2 = bool(no_raise_24m)
            if not cond1_evaluable and no_raise_24m is None and compa_ratio is None and raise_pct is None:
                emp_row_vals["S2b"] = None
                emp_details["S2b"] = _detail(eligible=False, fired=None, actual_value=None, event_date=None, points=0.0)
            else:
                s2b_fired = cond1 or cond2
                last_pos = cm.get("last_positive_raise_date")
                ev_date = (
                    raise_date.isoformat()
                    if cond1 and raise_date is not None
                    else (last_pos.isoformat() if last_pos is not None else as_of.isoformat())
                )
                emp_row_vals["S2b"] = 1.0 if s2b_fired else 0.0
                emp_details["S2b"] = _detail(
                    eligible=True,
                    fired=s2b_fired,
                    actual_value={
                        "raise_pct": raise_pct,
                        "peer_median": peer_med,
                        "compa_ratio": round(compa_ratio, 4) if compa_ratio is not None else None,
                        "no_raise_24m": no_raise_24m,
                    },
                    event_date=ev_date if s2b_fired else None,
                    points=1.0 if s2b_fired else 0.0,
                )

        # --- S3: Rating drop >= 1 step across two most recent finalized reviews ---
        revs = finalized_reviews_by_emp.get(eid, [])
        if "S3" in dataset_skipped or len(revs) < 2:
            emp_row_vals["S3"] = None
            emp_details["S3"] = _detail(eligible=False, fired=None, actual_value=None, event_date=None, points=0.0)
        else:
            prev_r = revs[-2]
            curr_r = revs[-1]
            in_window = curr_r["finalized_at"] >= cutoff_12m
            step_drop = RATING_ORDER[prev_r["final_rating"]] - RATING_ORDER[curr_r["final_rating"]]
            s3_fired = in_window and (step_drop >= 1)
            emp_row_vals["S3"] = 1.0 if s3_fired else 0.0
            emp_details["S3"] = _detail(
                eligible=True,
                fired=s3_fired,
                actual_value=f"{prev_r['final_rating']}->{curr_r['final_rating']}",
                event_date=curr_r["finalized_at"].isoformat(),
                points=1.0 if s3_fired else 0.0,
            )

        # --- S4: Promotion held back within trailing 12m (+1 base, +2 if S/A) ---
        if "S4" in dataset_skipped:
            emp_row_vals["S4"] = None
            emp_details["S4"] = _detail(eligible=False, fired=None, actual_value=None, event_date=None, points=0.0)
        else:
            p_events = sorted(valid_promo_by_emp.get(eid, []), key=lambda x: x[0])
            held_events = [ev for ev in p_events if ev[1] in _HELD_BACK_RESULTS]
            if held_events:
                dec_dt, _, raw_res = held_events[-1]
                sa_bonus = rating in ("S", "A")
                pts = 2.0 if sa_bonus else 1.0
                emp_row_vals["S4"] = 1.0 if sa_bonus else 0.5
                emp_details["S4"] = _detail(
                    eligible=True,
                    fired=True,
                    actual_value={"result": raw_res, "rating": rating, "sa_bonus": sa_bonus},
                    event_date=dec_dt.isoformat(),
                    points=pts,
                    sa_bonus=sa_bonus,
                )
            else:
                emp_row_vals["S4"] = 0.0
                emp_details["S4"] = _detail(
                    eligible=True,
                    fired=False,
                    actual_value=p_events[-1][2] if p_events else None,
                    event_date=p_events[-1][0].isoformat() if p_events else None,
                    points=0.0,
                    sa_bonus=False,
                )

        # --- S5: Unexcused absence rise vs own baseline ---
        if "S5" in dataset_skipped or am.get("s5_eligible") != 1.0:
            emp_row_vals["S5"] = None
            emp_details["S5"] = _detail(eligible=False, fired=None, actual_value=None, event_date=None, points=0.0)
        else:
            t_abs = float(am["s5_trailing"])  # type: ignore[arg-type]
            p_abs = float(am["s5_prior"])     # type: ignore[arg-type]
            s5_fired = (t_abs > p_abs) and (t_abs >= 2.0)
            emp_row_vals["S5"] = 1.0 if s5_fired else 0.0
            emp_details["S5"] = _detail(
                eligible=True,
                fired=s5_fired,
                actual_value={"trailing_days": t_abs, "prior_days": p_abs, "window": am.get("s5_window")},
                event_date=str(am.get("anchor_month")),
                points=2.0 if s5_fired else 0.0,
            )

        # --- S6: Sustained 3m overtime rise vs own baseline and > team median ---
        ot_tmean = _to_float(am.get("ot_trailing_mean"))
        ot_pmean = _to_float(am.get("ot_prior_mean"))
        team_ot_med = _lookup_team_overtime_median(emp, team_ot_medians)
        if "S6" in dataset_skipped or am.get("s6_eligible") != 1.0 or ot_tmean is None or ot_pmean is None:
            emp_row_vals["S6"] = None
            emp_details["S6"] = _detail(eligible=False, fired=None, actual_value=None, event_date=None, points=0.0)
        else:
            rise_ok = (ot_tmean >= 1.25 * ot_pmean) if ot_pmean > 0.0 else (ot_tmean > 0.0)
            med_ok = (team_ot_med is not None) and (ot_tmean > team_ot_med)
            s6_fired = rise_ok and med_ok
            emp_row_vals["S6"] = 1.0 if s6_fired else 0.0
            emp_details["S6"] = _detail(
                eligible=True,
                fired=s6_fired,
                actual_value={
                    "trailing_3m_mean": round(ot_tmean, 2),
                    "prior_3m_mean": round(ot_pmean, 2),
                    "team_median": round(team_ot_med, 2) if team_ot_med is not None else None,
                },
                event_date=str(am.get("anchor_month")),
                points=1.0 if s6_fired else 0.0,
            )

        # --- S7a: Pre-as_of voluntary exit in team (trailing 6m) ---
        if "S7a" in dataset_skipped or not team:
            emp_row_vals["S7a"] = None
            emp_details["S7a"] = _detail(eligible=False, fired=None, actual_value=None, event_date=None, points=0.0)
        else:
            exits = [(dt, leaver) for dt, leaver in team_exits_6m.get(team, []) if leaver != eid]
            s7a_fired = len(exits) >= 1
            latest_exit = max((dt for dt, _ in exits), default=None)
            emp_row_vals["S7a"] = 1.0 if s7a_fired else 0.0
            emp_details["S7a"] = _detail(
                eligible=True,
                fired=s7a_fired,
                actual_value={"team_exits_6m": len(exits), "team": team},
                event_date=latest_exit.isoformat() if latest_exit else None,
                points=2.0 if s7a_fired else 0.0,
            )

        # --- S7b: Team-lead change in team (trailing 12m) ---
        if "S7b" in dataset_skipped or not team:
            emp_row_vals["S7b"] = None
            emp_details["S7b"] = _detail(eligible=False, fired=None, actual_value=None, event_date=None, points=0.0)
        else:
            changes = team_lead_changes_12m.get(team, [])
            s7b_fired = len(changes) >= 1
            latest_chg = max(changes, default=None)
            emp_row_vals["S7b"] = 1.0 if s7b_fired else 0.0
            emp_details["S7b"] = _detail(
                eligible=True,
                fired=s7b_fired,
                actual_value={"lead_changes_12m": len(changes), "team": team},
                event_date=latest_chg.isoformat() if latest_chg else None,
                points=2.0 if s7b_fired else 0.0,
            )

        # --- S8a, S8b, S8c: D3-gated standardized survey signals ---
        semp = survey_emp.get(eid, {})
        for sid, key, cutoff, pts, op in (
            ("S8a", "s8a_mean_z", -1.0, 2.0, "le"),
            ("S8b", "s8b_mean_z", -1.0, 2.0, "le"),
            ("S8c", "s8c_drop", 0.5, 1.0, "ge"),
        ):
            val = semp.get(key)
            if sid in dataset_skipped or val is None:
                emp_row_vals[sid] = None
                emp_details[sid] = _detail(eligible=False, fired=None, actual_value=None, event_date=None, points=0.0)
            else:
                fval = float(val)
                fired = (fval <= cutoff) if op == "le" else (fval >= cutoff)
                emp_row_vals[sid] = 1.0 if fired else 0.0
                emp_details[sid] = _detail(
                    eligible=True,
                    fired=fired,
                    actual_value=round(fval, 4),
                    event_date=semp.get("latest_closed_at"),
                    points=pts if fired else 0.0,
                )

        # Coverage accounting (respecting S2a/S2b mutual exclusion max=3)
        applicable = tuple(s.id for s in SIGNAL_REGISTRY if emp_row_vals[s.id] is not None)
        skipped = tuple(s.id for s in SIGNAL_REGISTRY if emp_row_vals[s.id] is None)
        max_pts = 0
        has_s2a = emp_row_vals["S2a"] is not None
        has_s2b = emp_row_vals["S2b"] is not None
        if has_s2a and has_s2b:
            max_pts += 3
        elif has_s2a:
            max_pts += _SIGNAL_BY_ID["S2a"].research_points
        elif has_s2b:
            max_pts += _SIGNAL_BY_ID["S2b"].research_points

        for spec in SIGNAL_REGISTRY:
            if spec.id in ("S2a", "S2b"):
                continue
            if emp_row_vals[spec.id] is not None:
                max_pts += spec.research_points

        rows[eid] = emp_row_vals
        details[eid] = emp_details
        signal_coverage[eid] = {
            "applicable_signals": applicable,
            "applicable_max_points": max_pts,
            "skipped_signals": skipped,
        }

        # Legal / fallback context (FR-10, D21)
        entitlement = statutory_annual_leave_entitlement(tenure)
        leave_used = _to_float(emp.get("annual_leave_used"))
        leave_ratio = (
            leave_used / entitlement
            if leave_used is not None and entitlement is not None and entitlement > 0.0
            else None
        )
        legal_context[eid] = {
            "statutory_leave_entitlement": entitlement,
            "leave_use_ratio": leave_ratio,
            "overtime_change_pct": _to_float(am.get("ot_change_pct")),
            "pay_band_position": cm.get("pay_band_position"),
            "compa_ratio": cm.get("compa_ratio"),
        }

    ordered_dataset_skipped = tuple(s.id for s in SIGNAL_REGISTRY if s.id in dataset_skipped)
    out_fitted = {
        "peer_medians": peer_medians,
        "team_overtime_medians": team_ot_medians,
        "survey_item_stats": survey_item_stats,
        "warnings": list(warnings),
    }

    return FeatureResult(
        employee_ids=employee_ids,
        rows=rows,
        details=details,
        signal_coverage=signal_coverage,
        dataset_skipped_signals=ordered_dataset_skipped,
        legal_context=legal_context,
        fitted_params=out_fitted,
        warnings=tuple(warnings),
    )
