"""The input contract: which sheets and columns are read, refused, or protected.

Only the columns listed in SPECS ever reach the analysis. Everything else in the
workbook is ignored, so a new column in the export cannot change a score.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import Enum
from typing import Final

from rules import Factor
from xlsx_io import Sheet

__all__ = [
    "ACTIONS",
    "ATTENDANCE",
    "EMPLOYEES",
    "FACTOR_INPUTS",
    "IDENTIFIER_COLUMNS",
    "IdentifierKind",
    "LABELS",
    "REVIEWS",
    "SPECS",
    "SheetClasses",
    "SheetSpec",
    "classify_sheets",
    "protected_columns_present",
]


@dataclass(frozen=True, slots=True)
class SheetSpec:
    """One allowed sheet: whether it must exist and which columns are read."""

    name: str
    needed: bool
    required: tuple[str, ...]
    optional: tuple[str, ...] = ()

    @property
    def columns(self) -> tuple[str, ...]:
        """All columns read from this sheet."""
        return self.required + self.optional


EMPLOYEES: Final = SheetSpec(
    "v_employees_current", True, ("employee_id", "division_name", "org_unit_name", "hire_date"), ("as_of",)
)
ATTENDANCE: Final = SheetSpec("v_attendance_monthly", True, ("employee_id", "pay_month", "overtime_hours"))
REVIEWS: Final = SheetSpec(
    "hr_performance_reviews", True, ("employee_id", "cycle_id", "final_rating", "finalized_at", "status")
)
ACTIONS: Final = SheetSpec("hr_personnel_actions", False, ("employee_id", "effective_date", "action_type"))
LABELS: Final = SheetSpec("퇴사라벨", False, ("employee_id", "left", "left_any_90d"))
SPECS: Final = (EMPLOYEES, ATTENDANCE, REVIEWS, ACTIONS, LABELS)

# Input columns each factor depends on. Too much missing data in one of them
# turns the factor off. MANAGER_CHANGE has no input: it is always off.
FACTOR_INPUTS: Final[Mapping[Factor, tuple[tuple[str, str], ...]]] = {
    Factor.OT_INCREASE: ((ATTENDANCE.name, "pay_month"), (ATTENDANCE.name, "overtime_hours")),
    Factor.OT_SUSTAINED: ((ATTENDANCE.name, "pay_month"), (ATTENDANCE.name, "overtime_hours")),
    Factor.RATING_DROP: tuple((REVIEWS.name, column) for column in REVIEWS.required[1:]),
    Factor.EARLY_TENURE: ((EMPLOYEES.name, "hire_date"),),
    Factor.PROMOTION_GAP: ((ACTIONS.name, "effective_date"), (ACTIONS.name, "action_type")),
    Factor.MANAGER_CHANGE: (),
}

# Sheets with names, leave records, or survey answers are never loaded.
REFUSED_SHEETS: Final = frozenset(
    {"hr_employees", "hr_leave_requests", "hr_surveys", "hr_survey_questions", "hr_survey_responses", "hr_survey_answers"}
)
REFUSED_SHEET_PREFIX: Final = "hr_survey"


class IdentifierKind(Enum):
    """What an identifier is, as named in check messages."""

    EMPLOYEE_NUMBER = "employee number"
    NAME = "name"
    EMAIL = "email"
    PHONE = "phone"


# Read only by the result check, from the employees sheet.
IDENTIFIER_COLUMNS: Final = {
    "employee_id": IdentifierKind.EMPLOYEE_NUMBER,
    "name": IdentifierKind.NAME,
    "email": IdentifierKind.EMAIL,
    "phone": IdentifierKind.PHONE,
}

# Never read, wherever they appear; listed as present but not used.
# employment_status marks people on leave, so it is protected too.
PROTECTED_COLUMNS: Final = frozenset(
    {
        "sex", "gender", "age", "birth_date", "birthdate", "date_of_birth", "dob", "birth_year",
        "marital_status", "married", "nationality", "residence", "address", "home_address",
        "sick_days", "sick_leave", "union_member", "union_membership", "parental_leave",
        "leave_type", "leave_status", "on_leave", "employment_status",
        "성별", "나이", "연령", "생년월일", "출생연도", "결혼여부", "혼인여부", "국적", "거주지",
        "주소", "병가", "병가일수", "노조", "노조가입", "육아휴직", "휴가유형", "휴직", "휴직유형",
        "재직상태",
    }
)  # fmt: skip


@dataclass(frozen=True, slots=True)
class SheetClasses:
    """Sheet names of a workbook, sorted into used, ignored, and refused."""

    used: tuple[str, ...]
    ignored: tuple[str, ...]
    refused: tuple[str, ...]


def _is_refused(sheet_name: str) -> bool:
    return sheet_name in REFUSED_SHEETS or sheet_name.startswith(REFUSED_SHEET_PREFIX)


def classify_sheets(sheet_names: Iterable[str]) -> SheetClasses:
    """Sort the workbook's sheet names into used, ignored, and refused."""
    allowed = {spec.name for spec in SPECS}
    names = list(sheet_names)
    return SheetClasses(
        used=tuple(name for name in names if name in allowed),
        ignored=tuple(name for name in names if name not in allowed and not _is_refused(name)),
        refused=tuple(name for name in names if _is_refused(name)),
    )


def _normalize(column: str) -> str:
    return column.strip().lower().replace(" ", "_").replace("-", "_")


def protected_columns_present(workbook: Mapping[str, Sheet]) -> list[str]:
    """Return 'sheet.column' for every protected column in the workbook, in sheet order."""
    return [
        f"{sheet.name}.{column}"
        for sheet in workbook.values()
        for column in sheet.header
        if _normalize(column) in PROTECTED_COLUMNS
    ]
