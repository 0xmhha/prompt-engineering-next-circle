"""Canonical HR Insight data schema, column classes, and per-table dating rules."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class ColumnClass(StrEnum):
    """Canonical privacy and handling classification for workbook columns."""

    HARD_DROP = "hard_drop"
    IDENTIFIER = "identifier"
    AUDIT_ONLY = "audit_only"
    AGGREGATE_ONLY = "aggregate_only"
    FEATURE = "feature"
    LABEL = "label"


VALID_COLUMN_CLASSES: frozenset[str] = frozenset(c.value for c in ColumnClass)


@dataclass(frozen=True)
class ColumnSpec:
    """Metadata specification for one canonical column."""

    canonical_table: str
    canonical_column: str
    column_class: str
    value_type: str


@dataclass(frozen=True)
class TableSpec:
    """Metadata specification for one canonical table."""

    name: str
    columns: dict[str, ColumnSpec]
    dating_columns: tuple[str, ...]
    future_known_columns: tuple[str, ...]


def _build_table(
    name: str,
    col_defs: list[tuple[str, ColumnClass, str]],
    *,
    dating_columns: tuple[str, ...] = (),
    future_known_columns: tuple[str, ...] = (),
) -> TableSpec:
    cols = {
        col_name: ColumnSpec(
            canonical_table=name,
            canonical_column=col_name,
            column_class=col_class.value,
            value_type=val_type,
        )
        for col_name, col_class, val_type in col_defs
    }
    return TableSpec(
        name=name,
        columns=cols,
        dating_columns=dating_columns,
        future_known_columns=future_known_columns,
    )


_F = ColumnClass.FEATURE
_I = ColumnClass.IDENTIFIER
_A = ColumnClass.AUDIT_ONLY
_G = ColumnClass.AGGREGATE_ONLY
_L = ColumnClass.LABEL


CANONICAL_TABLES: dict[str, TableSpec] = {
    "employees_current": _build_table(
        "employees_current",
        [
            ("employee_id", _I, "str"),
            ("as_of", _F, "date"),
            ("name", _I, "str"),
            ("division_name", _F, "str"),
            ("org_unit_name", _F, "str"),
            ("job_family", _F, "str"),
            ("grade_level", _F, "int"),
            ("grade_title", _F, "str"),
            ("role_title", _F, "str"),
            ("work_schedule", _F, "str"),
            ("employment_type", _F, "str"),
            ("contract_end_date", _F, "date"),
            ("employment_status", _F, "str"),
            ("base_annual_krw10k", _F, "float"),
            ("hire_date", _F, "date"),
            ("tenure_years", _F, "float"),
            ("age", _A, "int"),
            ("annual_leave_granted", _F, "float"),
            ("annual_leave_used", _F, "float"),
            ("last_rating", _F, "str"),
        ],
        dating_columns=("as_of", "contract_end_date"),
        future_known_columns=("contract_end_date",),
    ),
    "employees_master": _build_table(
        "employees_master",
        [
            ("employee_id", _I, "str"),
            ("name", _I, "str"),
            ("sex", _A, "str"),
            ("birth_date", _A, "date"),
            ("hire_date", _F, "date"),
            ("hire_type", _F, "str"),
            ("recruit_channel", _F, "str"),
            ("education", _F, "str"),
            ("nationality", _A, "str"),
            ("marital_status", _A, "str"),
            ("residence_district", _A, "str"),
        ],
    ),
    "compensation": _build_table(
        "compensation",
        [
            ("comp_id", _F, "str"),
            ("employee_id", _I, "str"),
            ("effective_from", _F, "date"),
            ("effective_to", _F, "date"),
            ("base_annual_krw10k", _F, "float"),
            ("pay_band_code", _F, "str"),
            ("band_min_krw10k", _F, "float"),
            ("band_max_krw10k", _F, "float"),
            ("change_reason", _F, "str"),
            ("change_pct", _F, "float"),
            ("recorded_at", _F, "date"),
        ],
        dating_columns=("effective_from", "recorded_at", "effective_to"),
        future_known_columns=("effective_to",),
    ),
    "promotion_reviews": _build_table(
        "promotion_reviews",
        [
            ("promotion_review_id", _F, "str"),
            ("employee_id", _I, "str"),
            ("review_year", _F, "int"),
            ("from_level", _F, "int"),
            ("to_level", _F, "int"),
            ("eligible", _F, "bool"),
            ("result", _F, "str"),
            ("reason", _F, "str"),
            ("decided_at", _F, "date"),
            ("effective_date", _F, "date"),
        ],
        dating_columns=("decided_at", "effective_date"),
        future_known_columns=("effective_date",),
    ),
    "personnel_actions": _build_table(
        "personnel_actions",
        [
            ("action_id", _F, "str"),
            ("employee_id", _I, "str"),
            ("effective_date", _F, "date"),
            ("action_type", _F, "str"),
            ("description", _F, "str"),
        ],
        dating_columns=("effective_date",),
    ),
    "performance_reviews": _build_table(
        "performance_reviews",
        [
            ("review_id", _F, "str"),
            ("cycle_id", _F, "str"),
            ("employee_id", _I, "str"),
            ("reviewer_ref", _F, "str"),
            ("status", _F, "str"),
            ("self_score", _F, "float"),
            ("manager_rating", _F, "str"),
            ("final_rating", _F, "str"),
            ("finalized_at", _F, "date"),
        ],
        dating_columns=("finalized_at", "status"),
    ),
    "attendance_monthly": _build_table(
        "attendance_monthly",
        [
            ("employee_id", _I, "str"),
            ("pay_month", _F, "month"),
            ("scheduled_days", _F, "float"),
            ("attended_days", _F, "float"),
            ("overtime_hours", _F, "float"),
            ("late_count", _F, "int"),
            ("absent_days", _F, "float"),
            ("sick_days", _A, "float"),
            ("recognized_hours", _F, "float"),
        ],
        dating_columns=("pay_month",),
    ),
    "leave_requests": _build_table(
        "leave_requests",
        [
            ("request_id", _F, "str"),
            ("employee_id", _I, "str"),
            ("leave_type", _F, "str"),
            ("start_date", _F, "date"),
            ("requested_days", _F, "float"),
            ("status", _F, "str"),
            ("requested_at", _F, "date"),
        ],
        dating_columns=("requested_at", "start_date", "status"),
    ),
    "training_enrollments": _build_table(
        "training_enrollments",
        [
            ("enrollment_id", _F, "str"),
            ("employee_id", _I, "str"),
            ("course_code", _F, "str"),
            ("status", _F, "str"),
            ("completed_at", _F, "date"),
            ("hours", _F, "float"),
        ],
        dating_columns=("completed_at",),
    ),
    "oncall_shifts": _build_table(
        "oncall_shifts",
        [
            ("oncall_shift_id", _F, "str"),
            ("employee_id", _I, "str"),
            ("week_start", _F, "date"),
        ],
        dating_columns=("week_start",),
    ),
    "surveys": _build_table(
        "surveys",
        [
            ("survey_id", _F, "str"),
            ("closed_at", _F, "date"),
        ],
        dating_columns=("closed_at",),
    ),
    "survey_questions": _build_table(
        "survey_questions",
        [
            ("survey_id", _F, "str"),
            ("question_id", _F, "str"),
            ("seq", _F, "int"),
            ("dimension", _F, "str"),
            ("scale", _F, "str"),
        ],
    ),
    "survey_responses": _build_table(
        "survey_responses",
        [
            ("response_id", _F, "str"),
            ("survey_id", _F, "str"),
            ("employee_id", _I, "str"),
            ("status", _F, "str"),
        ],
        dating_columns=("surveys.closed_at",),
    ),
    "survey_answers": _build_table(
        "survey_answers",
        [
            ("answer_id", _F, "str"),
            ("response_id", _F, "str"),
            ("question_id", _F, "str"),
            ("employee_id", _I, "str"),
            ("value", _G, "float"),
        ],
        dating_columns=("surveys.closed_at",),
    ),
    "exit_labels": _build_table(
        "exit_labels",
        [
            ("employee_id", _L, "str"),
            ("left", _L, "int"),
            ("left_any_90d", _L, "int"),
            ("left_any_180d", _L, "int"),
            ("left_date", _L, "date"),
            ("left_type", _L, "str"),
            ("observed_until", _L, "date"),
            ("label_definition", _L, "str"),
        ],
    ),
}


FIXTURE_SHEET_TO_TABLE: dict[str, str] = {
    "v_employees_current": "employees_current",
    "hr_employees": "employees_master",
    "hr_compensation_history": "compensation",
    "hr_promotion_reviews": "promotion_reviews",
    "hr_personnel_actions": "personnel_actions",
    "hr_performance_reviews": "performance_reviews",
    "v_attendance_monthly": "attendance_monthly",
    "hr_leave_requests": "leave_requests",
    "hr_training_enrollments": "training_enrollments",
    "hr_oncall_shifts": "oncall_shifts",
    "hr_surveys": "surveys",
    "hr_survey_questions": "survey_questions",
    "hr_survey_responses": "survey_responses",
    "hr_survey_answers": "survey_answers",
    "퇴사라벨": "exit_labels",
}

IGNORED_FIXTURE_SHEETS: dict[str, tuple[str, ...]] = {
    "개요": ("항목", "내용"),
}


def get_column_spec(table: str, column: str) -> ColumnSpec | None:
    """Return the ColumnSpec for a canonical table/column pair, if defined."""
    tspec = CANONICAL_TABLES.get(table)
    if tspec is None:
        return None
    return tspec.columns.get(column)
