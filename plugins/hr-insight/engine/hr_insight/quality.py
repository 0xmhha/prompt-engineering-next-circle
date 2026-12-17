"""Data quality audit (counts only) and D24 on-leave active-cohort filtering."""

from __future__ import annotations

import copy
import datetime
import re
from dataclasses import dataclass, field
from typing import Any

from hr_insight.cut import CutResult
from hr_insight.load import ON_LEAVE_STATUSES

_REGULAR_RAISE_REASONS: frozenset[str] = frozenset(
    {"정기인상", "regularraise", "annualraise", "regular"}
)
_HIRE_CHANGE_REASONS: frozenset[str] = frozenset(
    {
        "입사",
        "신규입사",
        "신규채용",
        "신규",
        "채용",
        "초임",
        "초봉",
        "입사초임",
        "최초",
        "hire",
        "newhire",
        "initial",
        "initialhire",
        "onboarding",
        "starting",
    }
)
_APPROVED_LEAVE_STATUSES: frozenset[str] = frozenset({"승인", "approved", "approve"})
_HELD_BACK_RESULTS: frozenset[str] = frozenset(
    {
        "보류",
        "미승진",
        "탈락",
        "불합격",
        "held_back",
        "hold",
        "deferred",
        "rejected",
        "denied",
        "fail",
        "failed",
        "not_promoted",
    }
)
_PROMOTED_RESULTS: frozenset[str] = frozenset(
    {"승진", "합격", "통과", "승인", "가결", "promoted", "pass", "passed", "approved"}
)
_EXIT_ACTION_TYPES: frozenset[str] = frozenset(
    {
        "퇴사",
        "퇴직",
        "자발적퇴사",
        "자발퇴사",
        "자진퇴사",
        "의원면직",
        "비자발적퇴사",
        "비자발퇴사",
        "권고사직",
        "해고",
        "징계해고",
        "계약만료",
        "기간만료",
        "정년퇴직",
        "exit",
        "resignation",
        "voluntaryexit",
        "voluntary",
        "involuntaryexit",
        "involuntary",
        "contractend",
        "quit",
        "termination",
        "dismissal",
        "fired",
        "layoff",
    }
)
_EXIT_ACTION_KEYWORDS: tuple[str, ...] = (
    "퇴사",
    "퇴직",
    "면직",
    "해고",
    "권고사직",
    "계약만료",
    "voluntaryexit",
    "involuntaryexit",
    "resign",
    "terminat",
)
_TEAM_LEAD_CHANGE_TYPES: frozenset[str] = frozenset(
    {
        "팀장변경",
        "팀장교체",
        "팀장임명",
        "팀장선임",
        "부서장변경",
        "리더변경",
        "teamleadchange",
        "managerchange",
        "leadchange",
    }
)
_REGULAR_EMP_TYPES: frozenset[str] = frozenset(
    {"정규직", "정규", "regular", "permanent", "fulltime"}
)
_FIXED_TERM_EMP_TYPES: frozenset[str] = frozenset(
    {
        "계약직",
        "기간제",
        "기간제계약직",
        "촉탁직",
        "비정규직",
        "fixedterm",
        "contract",
        "temporary",
    }
)
_FIXED_TERM_KEYWORDS: tuple[str, ...] = (
    "기간제",
    "계약직",
    "촉탁",
    "비정규",
    "fixedterm",
    "contract",
    "temporary",
)
_REGULAR_KEYWORDS: tuple[str, ...] = ("정규", "regular", "permanent", "fulltime")
_CONTRACT_END_EXIT_TYPES: frozenset[str] = frozenset(
    {"계약만료", "기간만료", "contract_end", "contract_expiry", "end_of_contract"}
)
_NORMALIZED_ON_LEAVE: frozenset[str] = frozenset(s.strip().lower() for s in ON_LEAVE_STATUSES)
_NON_EMPLOYEE_TABLES: frozenset[str] = frozenset({"surveys", "survey_questions"})


@dataclass
class QualityResult:
    """Data quality counts report (zero PII) plus on-leave-filtered active cohort tables."""

    report: dict[str, Any]
    active_employee_ids: tuple[str, ...]
    on_leave_count: int
    active_tables: dict[str, list[dict[str, Any]]]
    active_audit_tables: dict[str, list[dict[str, Any]]]
    survey_identified: bool = False
    column_classes: dict[str, dict[str, str]] = field(default_factory=dict)


def _norm_token(val: Any) -> str:
    if val is None:
        return ""
    return str(val).strip().lower()


def _norm_compact(val: Any) -> str:
    return re.sub(r"[\s_\-()\[\]]+", "", _norm_token(val))


def _classify_employment_type(val: Any) -> str:
    compact = _norm_compact(val)
    if not compact:
        return "other"
    # Check fixed-term / non-regular first so "비정규직" never matches "정규".
    if compact in _FIXED_TERM_EMP_TYPES or any(kw in compact for kw in _FIXED_TERM_KEYWORDS):
        return "fixed_term"
    if compact in _REGULAR_EMP_TYPES or any(kw in compact for kw in _REGULAR_KEYWORDS):
        return "regular"
    return "other"


def _is_exit_action(val: Any) -> bool:
    compact = _norm_compact(val)
    if not compact:
        return False
    return compact in _EXIT_ACTION_TYPES or any(
        kw in compact for kw in _EXIT_ACTION_KEYWORDS
    )


def _is_regular_raise(row: dict[str, Any]) -> bool:
    return _norm_compact(row.get("change_reason")) in _REGULAR_RAISE_REASONS


def _is_hire_change_reason(row: dict[str, Any]) -> bool:
    compact = _norm_compact(row.get("change_reason"))
    if not compact:
        return False
    if compact in _HIRE_CHANGE_REASONS:
        return True
    return any(tok in compact for tok in ("입사", "초임", "최초", "hire"))


def _audit_compensation(
    comp_rows: list[dict[str, Any]],
    hire_date_by_emp: dict[str, datetime.date],
) -> dict[str, int]:
    total_pay_rows = len(comp_rows)
    pay_rows_before_hire_date = 0
    rows_by_emp: dict[str, list[dict[str, Any]]] = {}

    for row in comp_rows:
        emp_id = row.get("employee_id")
        eff = row.get("effective_from")
        if emp_id is not None:
            rows_by_emp.setdefault(emp_id, []).append(row)
            h_date = hire_date_by_emp.get(emp_id)
            if eff is not None and h_date is not None and eff < h_date:
                pay_rows_before_hire_date += 1

    hire_after = 0
    hire_same_day = 0
    for emp_id, erows in rows_by_emp.items():
        reg_dates = [
            r["effective_from"]
            for r in erows
            if _is_regular_raise(r) and r.get("effective_from") is not None
        ]
        if not reg_dates:
            continue
        earliest_reg = min(reg_dates)

        hire_dates = [
            r["effective_from"]
            for r in erows
            if not _is_regular_raise(r)
            and _is_hire_change_reason(r)
            and r.get("effective_from") is not None
        ]
        if not hire_dates and emp_id in hire_date_by_emp:
            emp_hd = hire_date_by_emp[emp_id]
            hire_dates = [
                r["effective_from"]
                for r in erows
                if not _is_regular_raise(r) and r.get("effective_from") == emp_hd
            ]
        if not hire_dates:
            continue

        earliest_hire = min(hire_dates)
        if earliest_hire > earliest_reg:
            hire_after += 1
        elif earliest_hire == earliest_reg:
            hire_same_day += 1

    return {
        "total_pay_rows": total_pay_rows,
        "pay_rows_before_hire_date": pay_rows_before_hire_date,
        "hire_on_or_after_regular_raise_employees": hire_after + hire_same_day,
        "hire_after_regular_raise_employees": hire_after,
        "hire_same_day_as_regular_raise_employees": hire_same_day,
    }


def _audit_leave_requests(leave_rows: list[dict[str, Any]]) -> dict[str, int]:
    all_total = len(leave_rows)
    all_late = 0
    approved_total = 0
    approved_late = 0

    for row in leave_rows:
        req_at = row.get("requested_at")
        start_dt = row.get("start_date")
        is_late = req_at is not None and start_dt is not None and req_at > start_dt
        is_approved = _norm_token(row.get("status")) in _APPROVED_LEAVE_STATUSES
        if is_late:
            all_late += 1
        if is_approved:
            approved_total += 1
            if is_late:
                approved_late += 1

    return {
        "all_total": all_total,
        "all_late_count": all_late,
        "approved_total": approved_total,
        "approved_late_count": approved_late,
    }


def _audit_labels(
    label_rows: list[dict[str, Any]],
    emp_type_by_id: dict[str, str],
) -> dict[str, int]:
    reg_contract_end = 0
    for row in label_rows:
        emp_id = row.get("employee_id")
        left_type = _norm_token(row.get("left_type"))
        if not left_type:
            continue
        # Note: in the fixture convention `left` is 90d voluntary-only, while
        # `left_any_90d` / `left_any_180d` track any exit type (including 계약만료).
        has_exit = (
            row.get("left_any_180d") == 1
            or row.get("left_any_90d") == 1
            or row.get("left") == 1
            or row.get("left_date") is not None
        )
        has_flag_cols = any(
            row.get(k) is not None for k in ("left_any_180d", "left_any_90d", "left", "left_date")
        )
        if has_flag_cols and not has_exit:
            continue
        emp_kind = emp_type_by_id.get(emp_id, "other")
        if emp_kind == "regular" and left_type in _CONTRACT_END_EXIT_TYPES:
            reg_contract_end += 1

    return {
        "total_labels": len(label_rows),
        "regular_with_contract_end_count": reg_contract_end,
        "disagreement_count": reg_contract_end,
    }


def run_quality_audit(
    cut_result: CutResult,
    *,
    loaded_raw_tables: dict[str, list[dict[str, Any]]] | None = None,
    include_labels_check: bool = False,
    labels: list[dict[str, Any]] | None = None,
) -> QualityResult:
    """Compute counts-only quality report and exclude on-leave employees from active tables."""
    tables = cut_result.tables
    audit_tables = cut_result.audit_tables

    emp_current = tables.get("employees_current", [])
    hire_date_by_emp: dict[str, datetime.date] = {}
    for row in tables.get("employees_master", []):
        eid = row.get("employee_id")
        hd = row.get("hire_date")
        if eid is not None and hd is not None:
            hire_date_by_emp[eid] = hd
    for row in emp_current:
        eid = row.get("employee_id")
        hd = row.get("hire_date")
        if eid is not None and hd is not None:
            hire_date_by_emp[eid] = hd

    # Employment type & on-leave classification across all current employees
    emp_type_counts = {"regular": 0, "fixed_term": 0, "other": 0}
    emp_type_by_id: dict[str, str] = {}
    active_ids: list[str] = []
    seen_active: set[str] = set()
    on_leave_ids: set[str] = set()
    on_leave_count = 0

    for row in emp_current:
        eid = row.get("employee_id")
        emp_kind = _classify_employment_type(row.get("employment_type"))
        if eid is not None:
            emp_type_by_id[eid] = emp_kind
        emp_type_counts[emp_kind] += 1

        status = _norm_token(row.get("employment_status"))
        if status in _NORMALIZED_ON_LEAVE:
            if eid is None or eid not in on_leave_ids:
                on_leave_count += 1
                if eid is not None:
                    on_leave_ids.add(eid)
        elif eid is not None and eid not in seen_active:
            seen_active.add(eid)
            active_ids.append(eid)

    active_id_set = set(active_ids)

    # Compensation anomalies
    comp_report = _audit_compensation(tables.get("compensation", []), hire_date_by_emp)

    # Late leave requests (feature + health-leave rows <= as_of)
    all_cut_leave = list(tables.get("leave_requests", [])) + list(
        audit_tables.get("health_leave_requests", [])
    )
    leave_report = _audit_leave_requests(all_cut_leave)

    # Promotion contrast
    promo_rows = tables.get("promotion_reviews", [])
    promo_held_back = sum(
        1 for r in promo_rows if _norm_token(r.get("result")) in _HELD_BACK_RESULTS
    )
    promo_promoted = sum(
        1 for r in promo_rows if _norm_token(r.get("result")) in _PROMOTED_RESULTS
    )
    promo_has_contrast = promo_held_back > 0 and promo_promoted > 0

    # Empty pre-as-of history checks
    pa_rows = tables.get("personnel_actions", [])
    pre_exits = sum(1 for r in pa_rows if _is_exit_action(r.get("action_type")))
    pre_lead_changes = sum(
        1 for r in pa_rows if _norm_compact(r.get("action_type")) in _TEAM_LEAD_CHANGE_TYPES
    )

    report: dict[str, Any] = {
        "total_employees": len(emp_current),
        "active_employees": len(active_ids),
        "on_leave_count": on_leave_count,
        "employment_type_counts": emp_type_counts,
        "dropped_rows": dict(cut_result.dropped_counts),
        "dropped_rows_total": sum(cut_result.dropped_counts.values()),
        "compensation": comp_report,
        "leave_requests": leave_report,
        "promotion_reviews": {
            "total": len(promo_rows),
            "held_back": promo_held_back,
            "promoted": promo_promoted,
            "has_contrast": promo_has_contrast,
        },
        "empty_history": {
            "pre_as_of_exits_count": pre_exits,
            "pre_as_of_team_lead_changes_count": pre_lead_changes,
            "has_pre_as_of_exits": pre_exits > 0,
            "has_pre_as_of_team_lead_changes": pre_lead_changes > 0,
        },
    }

    if loaded_raw_tables is not None:
        report["pre_cut_row_counts"] = {
            t: len(rows)
            for t, rows in sorted(loaded_raw_tables.items())
            if t != "exit_labels"
        }

    if include_labels_check:
        lbl_rows = labels if labels is not None else tables.get("exit_labels", [])
        report["label_check"] = _audit_labels(lbl_rows, emp_type_by_id)

    # Filter tables & audit_tables to active employees ONLY (D24 / FR-9a)
    active_response_ids = {
        r.get("response_id")
        for r in tables.get("survey_responses", [])
        if r.get("employee_id") in active_id_set and r.get("response_id") is not None
    }
    active_tables: dict[str, list[dict[str, Any]]] = {}
    for tname, rows in tables.items():
        if tname in _NON_EMPLOYEE_TABLES:
            active_tables[tname] = [dict(r) for r in rows]
        elif tname == "personnel_actions":
            # Preserve former-employee actions for S7a; exclude only currently on-leave employees (D24).
            # Objecting IDs (D31) were already purged at load time.
            active_tables[tname] = [
                dict(r) for r in rows if r.get("employee_id") not in on_leave_ids
            ]
        elif tname == "survey_answers":
            active_tables[tname] = [
                dict(r)
                for r in rows
                if (
                    r.get("employee_id") in active_id_set
                    if "employee_id" in r and r.get("employee_id") is not None
                    else r.get("response_id") in active_response_ids
                )
            ]
        else:
            active_tables[tname] = [
                dict(r) for r in rows if r.get("employee_id") in active_id_set
            ]

    active_audit_tables: dict[str, list[dict[str, Any]]] = {}
    for aname, rows in audit_tables.items():
        active_audit_tables[aname] = [
            dict(r) for r in rows if r.get("employee_id") in active_id_set
        ]

    return QualityResult(
        report=report,
        active_employee_ids=tuple(active_ids),
        on_leave_count=on_leave_count,
        active_tables=active_tables,
        active_audit_tables=active_audit_tables,
        survey_identified=cut_result.survey_identified,
        column_classes=copy.deepcopy(cut_result.column_classes),
    )
